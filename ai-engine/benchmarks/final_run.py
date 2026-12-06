# Directory - ai-engine/benchmarks/final_run.py

"""Phase 6: Frozen Final Evaluation on Held-Out Final Seeds (401-430).

Preconditions:
- Must find valid ai-engine/FREEZE.json matching SHA-256 of all .py files in app/ and benchmarks/.
- Touches final seeds 401-430 and held-out personas 25-32 ONCE after FREEZE.

Evaluates:
- Cohorts: (A) Personas 1-24, (B) Held-out Personas 25-32, (C) All Personas 1-32.
- Arms: Layer 1; Layer 2 v1, v2, v3 (=v2), Fuzzy_Tuned; Hybrid v1, v2, v3 (=v2), Hybrid Fuzzy;
  IF_Default, IF_Tuned, IF_Window, LOF_Default, LOF_Tuned, LOF_Window.
- Alert levels: Moderate+ and High+, plus matched-burden (0.5 and 1.0 FA/wk).
- Stress suites on final seeds 401-430: whole-day missingness, per-vital missingness,
  device noise k=0..2, cold-start/maturity timeline-trim, and drift-rate sweep.
- Per-persona lead times across all 6+3 drift personas (5, 10, 11, 12, 23, 24, 25, 29, 31).
- Paired two-sided Wilcoxon vs Hybrid v3 (=v2), Holm correction across pre-declared family,
  matched-pairs rank-biserial effect, 95% t-CI, and 10,000-resample bootstrap 95% CI.
- Final 20-triple fast-path vs real engine equality check.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import warnings
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy import stats

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.config import get_settings  # noqa: E402
from app.models.vitals import HistoricalVitalsReading, Layer2ScoringRequest  # noqa: E402
from app.scoring.constants import MATURE_WINDOW_DAYS, TRACKED_VITALS  # noqa: E402
from app.scoring.home_news import (  # noqa: E402
    classify_tier,
    compute_home_news,
    score_adherence,
    score_heart_rate,
    score_hypertension,
    score_respiration_rate,
    score_spo2_scale1,
    score_spo2_scale2,
    score_symptoms,
    score_temperature,
    score_systolic_bp,
)
from app.scoring.personalized_anomaly import compute_personalized_anomaly  # noqa: E402
from benchmarks.cohort_ext import (  # noqa: E402
    ACUTE_EVENT_DAY,
    ALL_COHORT_METADATA,
    DRIFT_CRASH_DAY,
    apply_stress_wrappers,
    generate_drift_rate_sweep_persona,
    generate_extended_persona,
    generate_timeline_trimmed_persona,
)
from benchmarks.fast_eval import (  # noqa: E402
    CACHE_DIR,
    CohortData,
    L2Spec,
    TIER_RANK,
    evaluate_arm,
    l2_variant,
    load_or_build_cohort,
)
from benchmarks.v3_ml_baselines import run_ml_configs  # noqa: E402

warnings.filterwarnings("ignore")

FINAL_SEEDS = list(range(401, 431))
FREEZE_PATH = os.path.join(ROOT_DIR, "FREEZE.json")
CHAPTER_DIR = os.path.join(os.path.dirname(__file__), "results", "chapter")

# Pre-declared Holm family comparing Hybrid v3 (= v2) against all 12 distinct comparator arms
HOLM_COMPARATORS = [
    "Layer 1",
    "Layer 2 v1",
    "Layer 2 v2",
    "Fuzzy_Tuned",
    "Hybrid v1",
    "Hybrid Fuzzy",
    "IF_Default",
    "IF_Tuned",
    "IF_Window",
    "LOF_Default",
    "LOF_Tuned",
    "LOF_Window",
]

ALL_DRIFT_PIDS = (5, 10, 11, 12, 23, 24, 25, 29, 31)


def compute_code_hash() -> str:
    """Compute deterministic SHA-256 over all .py files in app/ and benchmarks/."""
    hasher = hashlib.sha256()
    py_files: List[str] = []
    for sub in ("app", "benchmarks"):
        base = os.path.join(ROOT_DIR, sub)
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", ".cache", "results")]
            for fn in files:
                if fn.endswith(".py"):
                    py_files.append(os.path.join(root, fn))
    for fpath in sorted(py_files):
        rel = os.path.relpath(fpath, ROOT_DIR).replace("\\", "/")
        hasher.update(rel.encode("utf-8"))
        with open(fpath, "rb") as f:
            hasher.update(f.read())
    return hasher.hexdigest()


def get_git_info() -> Tuple[str, str]:
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT_DIR, stderr=subprocess.DEVNULL).decode().strip()
        branch = subprocess.check_output(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT_DIR, stderr=subprocess.DEVNULL).decode().strip()
        return commit, branch
    except Exception:
        return "unknown", "unknown"


def create_freeze_file() -> None:
    """Write FREEZE.json locking code SHA-256 and all chosen hyperparameters before Phase 6."""
    design_meta_path = os.path.join(CHAPTER_DIR, "v3_design_metadata.json")
    ml_sel_path = os.path.join(CHAPTER_DIR, "v3_ml_selected.json")
    matched_path = os.path.join(CHAPTER_DIR, "v3_matched_burden_validate.csv")

    with open(design_meta_path, encoding="utf-8") as f:
        design_meta = json.load(f)
    with open(ml_sel_path, encoding="utf-8") as f:
        ml_sel = json.load(f)
    df_matched = pd.read_csv(matched_path)

    tune_taus: Dict[str, Dict[str, float]] = {}
    for _, row in df_matched.iterrows():
        b = str(row["Target_FA_wk"])
        arm = str(row["Arm"])
        tune_taus.setdefault(b, {})[arm] = float(row["Tune_tau"])

    commit, branch = get_git_info()
    freeze_payload = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": commit,
        "git_branch": branch,
        "code_sha256": compute_code_hash(),
        "v3_equals_v2": True,
        "v3_components_accepted": [],
        "layer2_v3_hyperparameters": {
            "layer2_version": "v2",
            "mature_window_days": 28,
            "min_days_to_activate": 7,
            "ewma_lambda": 0.3,
            "ewma_lookback_days": 14,
            "baseline_mode": "mean_std_unrounded",
            "missing_day_mode": "z_zero",
            "thresholds": {"Moderate": 1.8, "High": 2.5, "Critical": 3.5},
            "spike_guard_today_z": 3.5,
        },
        "fuzzy_comparator_hyperparameters": design_meta["a6_fuzzy_tuned_params"],
        "ml_default_configs": {
            "IF_Default": {"name": "IF_Default", "algo": "IF", "window": False, "contamination": 0.05, "n_estimators": 100},
            "LOF_Default": {"name": "LOF_Default", "algo": "LOF", "window": False, "contamination": 0.05, "n_neighbors": 20},
        },
        "ml_selected_configs": ml_sel["selected_configs"],
        "tune_matched_burden_taus": tune_taus,
        "final_seeds": FINAL_SEEDS,
        "holm_comparators": HOLM_COMPARATORS,
    }
    with open(FREEZE_PATH, "w", encoding="utf-8") as f:
        json.dump(freeze_payload, f, indent=2)
    print(f"Created FREEZE.json at {FREEZE_PATH} (code_sha256={freeze_payload['code_sha256']})")


def verify_freeze_file() -> Dict[str, Any]:
    """Verify FREEZE.json exists and matches current code SHA-256. Abort on mismatch."""
    if not os.path.exists(FREEZE_PATH):
        print(f"FATAL: Missing freeze file {FREEZE_PATH}. Run with --create-freeze first.", file=sys.stderr)
        sys.exit(1)
    with open(FREEZE_PATH, encoding="utf-8") as f:
        freeze = json.load(f)
    current_hash = compute_code_hash()
    expected_hash = freeze.get("code_sha256")
    if current_hash != expected_hash:
        print(
            f"FATAL: Freeze hash mismatch!\n  Expected: {expected_hash}\n  Current:  {current_hash}",
            file=sys.stderr,
        )
        sys.exit(1)
    print(f"FREEZE.json verified OK (code_sha256={current_hash[:16]}...)", flush=True)
    return freeze


def slice_cohort(data: CohortData, p_indices: Sequence[int]) -> CohortData:
    """Slice a CohortData object by persona indices without recomputing."""
    idx = np.asarray(list(p_indices), dtype=int)
    return CohortData(
        seeds=data.seeds,
        persona_ids=data.persona_ids[idx],
        categories=data.categories[idx],
        vals=data.vals[:, idx, :, :],
        labels=data.labels[:, idx, :],
        l1_tiers=data.l1_tiers[:, idx, :],
        l1_scores=data.l1_scores[:, idx, :],
        scored_mask=data.scored_mask[:, idx, :],
        history_present=data.history_present[:, idx, :],
        eval_start=data.eval_start,
        total_days=data.total_days,
    )


def bootstrap_ci(vals: np.ndarray, n_boot: int = 10000, seed: int = 401) -> Tuple[float, float]:
    """10,000-resample percentile bootstrap 95% CI across seeds."""
    arr = np.asarray(vals, dtype=float)
    arr = arr[~np.isnan(arr)]
    if arr.size == 0:
        return np.nan, np.nan
    if arr.size == 1:
        return float(arr[0]), float(arr[0])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, arr.size, size=(n_boot, arr.size))
    means = np.mean(arr[idx], axis=1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def add_bootstrap_to_summary(df_seed: pd.DataFrame, df_sum: pd.DataFrame) -> pd.DataFrame:
    """Augment summary DataFrame with 10,000-resample bootstrap 95% CIs across seeds."""
    df_out = df_sum.copy()
    for col in ("sensitivity", "specificity", "alerts_per_week", "auroc", "auprc", "ep_detection_rate", "ep_fa_per_week"):
        lo_list, hi_list = [], []
        for _, r in df_out.iterrows():
            sub = df_seed[(df_seed["threshold"] == r["Threshold"]) & (df_seed["arm"] == r["Arm"])]
            lo, hi = bootstrap_ci(sub[col].to_numpy(dtype=float))
            lo_list.append(round(lo, 4) if not np.isnan(lo) else np.nan)
            hi_list.append(round(hi, 4) if not np.isnan(hi) else np.nan)
        df_out[f"{col}_boot_lo"] = lo_list
        df_out[f"{col}_boot_hi"] = hi_list
    return df_out


def holm_adjust(p_vals: Sequence[float]) -> List[float]:
    """Holm-Bonferroni step-down p-value adjustment."""
    k = len(p_vals)
    order = np.argsort(p_vals)
    adj = np.empty(k, dtype=float)
    running_max = 0.0
    for rank, orig_idx in enumerate(order):
        val = (k - rank) * float(p_vals[orig_idx])
        running_max = max(running_max, val)
        adj[orig_idx] = min(1.0, running_max)
    return [float(x) for x in adj]


def wilcoxon_holm_table(
    df_seed: pd.DataFrame,
    cohort_name: str,
    ref_arm: str = "Hybrid v3",
    comparators: Sequence[str] = HOLM_COMPARATORS,
) -> pd.DataFrame:
    """Compute paired two-sided Wilcoxon, rank-biserial r, and Holm-adjusted p vs ref_arm."""
    rows: List[Dict[str, Any]] = []
    for level in ("Moderate+", "High+"):
        ref_sub = df_seed[(df_seed["threshold"] == level) & (df_seed["arm"] == ref_arm)].sort_values("seed")
        for metric in ("sensitivity", "specificity", "alerts_per_week"):
            x_ref = ref_sub[metric].to_numpy(dtype=float)
            raw_ps = []
            temp = []
            for comp in comparators:
                c_sub = df_seed[(df_seed["threshold"] == level) & (df_seed["arm"] == comp)].sort_values("seed")
                x_c = c_sub[metric].to_numpy(dtype=float)
                diff = x_ref - x_c
                nz = diff[diff != 0.0]
                if nz.size == 0:
                    p_raw, w_stat, r_rb = 1.0, 0.0, 0.0
                else:
                    w_res = stats.wilcoxon(x_ref, x_c, zero_method="wilcox", alternative="two-sided")
                    p_raw, w_stat = float(w_res.pvalue), float(w_res.statistic)
                    ranks = stats.rankdata(np.abs(nz))
                    w_pos = float(np.sum(ranks[nz > 0]))
                    w_neg = float(np.sum(ranks[nz < 0]))
                    r_rb = (w_pos - w_neg) / (w_pos + w_neg)
                raw_ps.append(p_raw)
                temp.append(
                    {
                        "Cohort": cohort_name,
                        "Threshold": level,
                        "Metric": metric,
                        "Comparison": f"{ref_arm} vs {comp}",
                        "diff_mean": round(float(np.mean(diff)), 4),
                        "w_stat": round(w_stat, 2),
                        "rank_biserial_r": round(r_rb, 4),
                        "p_raw": p_raw,
                    }
                )
            adj_ps = holm_adjust(raw_ps)
            for rec, p_h in zip(temp, adj_ps):
                rec["p_holm"] = p_h
                rec["sig_holm_05"] = bool(p_h < 0.05)
                rows.append(rec)
    return pd.DataFrame(rows)


def compute_drift_lead_times(
    data: CohortData,
    arm_tiers: Dict[str, np.ndarray],
    target_pids: Sequence[int] = ALL_DRIFT_PIDS,
) -> pd.DataFrame:
    """Compute lead time & detection rate across seeds for every drift persona."""
    rows: List[Dict[str, Any]] = []
    n_s = len(data.seeds)
    for pid in target_pids:
        pi_matches = np.where(data.persona_ids == pid)[0]
        if pi_matches.size == 0:
            continue
        pi = int(pi_matches[0])
        lb = data.labels[:, pi, :]
        # Locate contiguous label=1 episode in persona (identical day span across seeds)
        ev_idx = np.flatnonzero(lb[0] == 1)
        ep_start, ep_end = int(ev_idx[0]), int(ev_idx[-1])
        pname = ALL_COHORT_METADATA[pid].name

        for arm_name, t_arr in arm_tiers.items():
            for level, thr_r in (("Moderate+", 1), ("High+", 2)):
                # ML arms only produce 0/2; still report once or at both levels cleanly
                leads_all: List[int] = []
                leads_det: List[int] = []
                ttfa_det: List[int] = []
                no_alert = 0
                for si in range(n_s):
                    seg = (t_arr[si, pi, ep_start : ep_end + 1] >= thr_r)
                    hits = np.flatnonzero(seg)
                    if hits.size > 0:
                        rel_first = int(hits[0])
                        lt = (ep_end - ep_start) - rel_first
                        leads_all.append(lt)
                        leads_det.append(lt)
                        ttfa_det.append(rel_first)
                    else:
                        no_alert += 1
                        leads_all.append(0)
                t_crit = float(stats.t.ppf(0.975, df=n_s - 1))
                mean_all = float(np.mean(leads_all))
                ci_all = t_crit * float(stats.sem(leads_all))
                rows.append(
                    {
                        "persona_id": pid,
                        "persona_name": pname,
                        "ep_length_days": ep_end - ep_start + 1,
                        "Threshold": level,
                        "Arm": arm_name,
                        "ep_det_rate": round((n_s - no_alert) / n_s, 4),
                        "n_no_alert": no_alert,
                        "lead_time_all_mean": round(mean_all, 2),
                        "lead_time_all_ci95": round(ci_all, 2),
                        "lead_time_det_mean": round(float(np.mean(leads_det)), 2) if leads_det else np.nan,
                        "ttfa_det_mean": round(float(np.mean(ttfa_det)), 2) if ttfa_det else np.nan,
                    }
                )
    return pd.DataFrame(rows)


def _safe_layer1_fallback_components(r: Any) -> Tuple[str, int, int, bool, float]:
    """Component-level Layer 1 evaluation matching home_news sub-scorers directly."""
    comp_pts: Dict[str, int] = {}
    params_used: List[str] = []
    escalators: List[str] = []
    if r.respiration_rate is not None:
        pts = score_respiration_rate(r.respiration_rate)
        if pts is not None:
            comp_pts["respiration_rate"] = pts
            params_used.append("respiration_rate")
            if pts == 3:
                escalators.append("news2_red_flag_respiration_rate")
    if r.spo2 is not None:
        pts = score_spo2_scale2(r.spo2, bool(r.on_supplemental_oxygen)) if r.spo2_scale == 2 else score_spo2_scale1(r.spo2)
        comp_pts["spo2"] = pts
        params_used.append("spo2")
        if pts == 3:
            escalators.append("news2_red_flag_spo2")
    if r.systolic_bp is not None:
        pts = score_systolic_bp(r.systolic_bp)
        comp_pts["systolic_bp"] = pts
        params_used.append("systolic_bp")
        if pts == 3:
            escalators.append("news2_red_flag_systolic_bp")
    if r.heart_rate is not None:
        pts = score_heart_rate(r.heart_rate)
        comp_pts["heart_rate"] = pts
        params_used.append("heart_rate")
        if pts == 3:
            escalators.append("news2_red_flag_heart_rate")
    if r.temperature_c is not None:
        pts = score_temperature(r.temperature_c)
        comp_pts["temperature_c"] = pts
        params_used.append("temperature_c")
        if pts == 3:
            escalators.append("news2_red_flag_temperature")
    news2_sub = sum(comp_pts.values())
    red_flag = any(p >= 3 for p in comp_pts.values())
    max_pos = len(params_used) * 3
    htn_pts, htn_urg, _ = score_hypertension(r.systolic_bp, r.diastolic_bp)
    if htn_urg:
        escalators.append("hypertensive_urgency")
    sym_pts, sym_esc = score_symptoms(r.symptom_flags)
    for s in sym_esc:
        escalators.append(f"symptom_{s}")
    adh_pts, _ = score_adherence(r.adherence_rate_7d)
    care_sub = htn_pts + sym_pts + adh_pts
    care_esc = [e for e in escalators if not e.startswith("news2_red_flag_")]
    tier_str = classify_tier(news2_sub, max_pos, red_flag, care_esc, care_sub)
    sc = float(news2_sub) + (3.0 if red_flag else 0.0) + (4.0 if "chest_pain" in r.symptom_flags else 0.0)
    return tier_str, news2_sub, care_sub, red_flag, sc


def _safe_layer1_eval(r: Any) -> Tuple[int, float]:
    """Evaluate Layer 1 tier rank and score, guarding partial-vital explanation TypeError.

    Note: In app/scoring/home_news.py (unmodified), generate_plain_language_reason() raises
    TypeError if systolic_bp is None and diastolic_bp >= 120 (hypertensive_urgency).
    When that occurs under per-vital missingness, compute exact Layer 1 scoring components
    directly via home_news sub-functions without altering app/scoring/home_news.py.
    """
    try:
        res_l1 = compute_home_news(r)
        sc = float(res_l1.news2_subtotal)
        if res_l1.red_flag_triggered:
            sc += 3.0
        if "chest_pain" in r.symptom_flags:
            sc += 4.0
        return TIER_RANK[res_l1.layer1_tier], sc
    except TypeError:
        tier_str, _, _, _, sc = _safe_layer1_fallback_components(r)
        return TIER_RANK[tier_str], sc


def build_stressed_cohort(
    seeds: Sequence[int],
    persona_ids: Sequence[int],
    p_day_missing: float = 0.0,
    p_vital_missing: float = 0.0,
    noise_k: float = 0.0,
) -> CohortData:
    """Build stressed CohortData using cohort_ext.apply_stress_wrappers (exact Layer 1 recomputed)."""
    n_s, n_p, n_t = len(seeds), len(persona_ids), 75
    vals = np.full((n_s, n_p, n_t, 6), np.nan, dtype=np.float64)
    labels = np.zeros((n_s, n_p, n_t), dtype=np.int8)
    l1_tiers = np.zeros((n_s, n_p, n_t), dtype=np.int8)
    l1_scores = np.zeros((n_s, n_p, n_t), dtype=np.float64)
    scored_mask = np.zeros((n_s, n_p, n_t), dtype=bool)
    history_present = np.ones((n_s, n_p, n_t), dtype=bool)
    cats = np.array([ALL_COHORT_METADATA[int(pid)].category for pid in persona_ids], dtype=str)

    for si, seed in enumerate(seeds):
        for pi, pid in enumerate(persona_ids):
            r_list, lbls = generate_extended_persona(int(pid), int(seed), total_days=n_t)
            sr_list, _, sm, hp = apply_stress_wrappers(
                r_list, lbls, int(pid), int(seed),
                p_day_missing=p_day_missing, p_vital_missing=p_vital_missing, noise_k=noise_k
            )
            labels[si, pi] = np.asarray(lbls, dtype=np.int8)
            sm_eval = sm.copy()
            sm_eval[:7] = False
            scored_mask[si, pi] = sm_eval
            history_present[si, pi] = hp
            for t, r in enumerate(sr_list):
                if r is None:
                    continue
                for vi, attr in enumerate(TRACKED_VITALS):
                    v = getattr(r, attr)
                    if v is not None:
                        vals[si, pi, t, vi] = float(v)
                l1_tiers[si, pi, t], l1_scores[si, pi, t] = _safe_layer1_eval(r)

    return CohortData(
        seeds=np.asarray(list(seeds), dtype=int),
        persona_ids=np.asarray(list(persona_ids), dtype=int),
        categories=cats,
        vals=vals,
        labels=labels,
        l1_tiers=l1_tiers,
        l1_scores=l1_scores,
        scored_mask=scored_mask,
        history_present=history_present,
        eval_start=7,
        total_days=n_t,
    )


def run_stress_suites(
    seeds: Sequence[int],
    clean_c: CohortData,
    fuzzy_params: Dict[str, Any],
) -> Dict[str, pd.DataFrame]:
    """Run missingness, noise, cold-start/maturity, and drift-rate stress suites on final seeds."""
    v2_spec = L2Spec(name="Layer 2 v2/v3", mode="ewma")
    fz_spec = L2Spec(name="Fuzzy_Tuned", mode="fuzzy", fuzzy_params=fuzzy_params)

    def _eval_cohort_arms(d: CohortData, tag_name: str, tag_val: Any) -> List[Dict[str, Any]]:
        recs = []
        for coh_name, d_sub in [("C_1_32", d), ("A_1_24", slice_cohort(d, range(0, 24)))]:
            out_v2 = l2_variant(d_sub, v2_spec)
            out_fz = l2_variant(d_sub, fz_spec)
            arms = [
                ("Layer 1", d_sub.l1_tiers, d_sub.l1_scores),
                ("Layer 2 v2/v3", out_v2["tiers"], out_v2["t_star"]),
                ("Hybrid v2/v3", np.maximum(d_sub.l1_tiers, out_v2["tiers"]), d_sub.l1_scores + np.maximum(0.0, out_v2["t_star"] - 1.0) * 2.0),
                ("Fuzzy_Tuned", out_fz["tiers"], out_fz["t_star"]),
            ]
            for arm_name, t_arr, s_arr in arms:
                _, dsum = evaluate_arm(d_sub, t_arr, s_arr, arm_name)
                for _, row in dsum.iterrows():
                    recs.append({"Cohort": coh_name, tag_name: tag_val, **row.to_dict()})
        return recs

    # 1. Whole-day missingness (Cohort C 1-32)
    miss_day_rows: List[Dict[str, Any]] = []
    for p in (0.0, 0.1, 0.2, 0.3):
        dc = clean_c if p == 0.0 else build_stressed_cohort(seeds, range(1, 33), p_day_missing=p)
        miss_day_rows.extend(_eval_cohort_arms(dc, "p_day_missing", p))
    df_miss_day = pd.DataFrame(miss_day_rows)

    # 2. Per-vital missingness (Cohort C 1-32)
    miss_vit_rows: List[Dict[str, Any]] = []
    for p in (0.0, 0.1, 0.2, 0.3):
        dc = clean_c if p == 0.0 else build_stressed_cohort(seeds, range(1, 33), p_vital_missing=p)
        miss_vit_rows.extend(_eval_cohort_arms(dc, "p_vital_missing", p))
    df_miss_vit = pd.DataFrame(miss_vit_rows)

    # 3. Device noise k=0,1,2 (Cohort C 1-32)
    noise_rows: List[Dict[str, Any]] = []
    for k in (0, 1, 2):
        dc = clean_c if k == 0 else build_stressed_cohort(seeds, range(1, 33), noise_k=float(k))
        noise_rows.extend(_eval_cohort_arms(dc, "noise_k", k))
    df_noise = pd.DataFrame(noise_rows)

    # 4. Cold-start & maturity suite (eval_start = 0, scored from monitoring day 1)
    cs_rows: List[Dict[str, Any]] = []

    def _run_trimmed_group(pids: Sequence[int], targets: Sequence[int], group_name: str) -> None:
        for td in targets:
            # Build CohortData for this target day (different personas may have slightly different lengths after trim; pad to max_len with scored_mask=False)
            series = []
            max_len = 0
            for s in seeds:
                row_s = []
                for pid in pids:
                    rl, lb = generate_timeline_trimmed_persona(pid, int(s), td)
                    max_len = max(max_len, len(rl))
                    row_s.append((rl, lb))
                series.append(row_s)

            n_s, n_p = len(seeds), len(pids)
            vals = np.full((n_s, n_p, max_len, 6), np.nan, dtype=np.float64)
            labels = np.zeros((n_s, n_p, max_len), dtype=np.int8)
            l1_t = np.zeros((n_s, n_p, max_len), dtype=np.int8)
            l1_s = np.zeros((n_s, n_p, max_len), dtype=np.float64)
            sm = np.zeros((n_s, n_p, max_len), dtype=bool)
            hp = np.zeros((n_s, n_p, max_len), dtype=bool)
            cats = np.array([ALL_COHORT_METADATA[int(pid)].category for pid in pids], dtype=str)

            for si in range(n_s):
                for pi in range(n_p):
                    rl, lb = series[si][pi]
                    L = len(rl)
                    labels[si, pi, :L] = np.asarray(lb, dtype=np.int8)
                    sm[si, pi, :L] = True
                    hp[si, pi, :L] = True
                    for t_idx, r in enumerate(rl):
                        for vi, attr in enumerate(TRACKED_VITALS):
                            v = getattr(r, attr)
                            if v is not None:
                                vals[si, pi, t_idx, vi] = float(v)
                        res1 = compute_home_news(r)
                        l1_t[si, pi, t_idx] = TIER_RANK[res1.layer1_tier]
                        sc = float(res1.news2_subtotal) + (3.0 if res1.red_flag_triggered else 0.0) + (4.0 if "chest_pain" in r.symptom_flags else 0.0)
                        l1_s[si, pi, t_idx] = sc

            d_trim = CohortData(
                seeds=np.asarray(list(seeds), dtype=int),
                persona_ids=np.asarray(list(pids), dtype=int),
                categories=cats,
                vals=vals,
                labels=labels,
                l1_tiers=l1_t,
                l1_scores=l1_s,
                scored_mask=sm,
                history_present=hp,
                eval_start=0,
                total_days=max_len,
            )
            out_v2 = l2_variant(d_trim, v2_spec)
            l2_active_on_events = float(np.mean(out_v2["active_any"][labels == 1]))
            for arm_name, t_arr, s_arr in [
                ("Layer 1", d_trim.l1_tiers, d_trim.l1_scores),
                ("Layer 2 v2/v3", out_v2["tiers"], out_v2["t_star"]),
                ("Hybrid v2/v3", np.maximum(d_trim.l1_tiers, out_v2["tiers"]), d_trim.l1_scores + np.maximum(0.0, out_v2["t_star"] - 1.0) * 2.0),
            ]:
                _, dsum = evaluate_arm(d_trim, t_arr, s_arr, arm_name, include_auroc=False)
                for lvl, thr_r in (("Moderate+", 1), ("High+", 2)):
                    row = dsum[dsum["Threshold"] == lvl].iloc[0]
                    # Also crash-day detection rate (last event day in each persona)
                    crash_hits = []
                    for si in range(n_s):
                        for pi in range(n_p):
                            ev_idx = np.flatnonzero(labels[si, pi] == 1)
                            crash_t = int(ev_idx[-1])
                            crash_hits.append(int(t_arr[si, pi, crash_t] >= thr_r))
                    cs_rows.append(
                        {
                            "Group": group_name,
                            "Target_Day": td,
                            "Threshold": lvl,
                            "Arm": arm_name,
                            "l2_active_on_events": round(l2_active_on_events, 4),
                            "event_day_sens": row["sensitivity_mean"],
                            "crash_day_det": round(float(np.mean(crash_hits)), 4),
                            "ep_det_rate": row["ep_detection_rate_mean"],
                            "fa_per_week": row["alerts_per_week_mean"],
                            "lead_time_days": row["ep_lead_time_days_mean"],
                        }
                    )

    _run_trimmed_group(sorted(ACUTE_EVENT_DAY.keys()), (4, 6, 10, 15, 21, 30), "Acute (P3,4,13,14,15)")
    _run_trimmed_group(sorted(DRIFT_CRASH_DAY.keys()), (10, 20, 30), "Drift (P5,10,11,12,23,24)")
    df_cold = pd.DataFrame(cs_rows)

    # 5. Drift-rate sweep across 401-430
    slopes = (0.2, 0.35, 0.5, 0.75, 1.0, 1.5, 2.5)
    drift_rows: List[Dict[str, Any]] = []
    for sl in slopes:
        n_s, n_t = len(seeds), 75
        vals = np.full((n_s, 1, n_t, 6), np.nan, dtype=np.float64)
        labels = np.zeros((n_s, 1, n_t), dtype=np.int8)
        l1_t = np.zeros((n_s, 1, n_t), dtype=np.int8)
        l1_s = np.zeros((n_s, 1, n_t), dtype=np.float64)
        sm = np.zeros((n_s, 1, n_t), dtype=bool)
        sm[:, :, 7:] = True
        hp = np.ones((n_s, 1, n_t), dtype=bool)
        for si, s in enumerate(seeds):
            rl, lb = generate_drift_rate_sweep_persona(sl, int(s))
            labels[si, 0] = np.asarray(lb, dtype=np.int8)
            for t_idx, r in enumerate(rl):
                for vi, attr in enumerate(TRACKED_VITALS):
                    vals[si, 0, t_idx, vi] = float(getattr(r, attr))
                res1 = compute_home_news(r)
                l1_t[si, 0, t_idx] = TIER_RANK[res1.layer1_tier]
                l1_s[si, 0, t_idx] = float(res1.news2_subtotal) + (3.0 if res1.red_flag_triggered else 0.0)

        d_sl = CohortData(
            seeds=np.asarray(list(seeds), dtype=int),
            persona_ids=np.array([100], dtype=int),
            categories=np.array(["Gradual Drift"], dtype=str),
            vals=vals,
            labels=labels,
            l1_tiers=l1_t,
            l1_scores=l1_s,
            scored_mask=sm,
            history_present=hp,
            eval_start=7,
            total_days=n_t,
        )
        out_v1 = l2_variant(d_sl, L2Spec(name="Layer 2 v1", mode="v1", baseline_mode="v1_rounded"))
        out_v2 = l2_variant(d_sl, v2_spec)
        out_fz = l2_variant(d_sl, fz_spec)
        for arm_name, t_arr, s_arr in [
            ("Layer 1", d_sl.l1_tiers, d_sl.l1_scores),
            ("Layer 2 v1", out_v1["tiers"], out_v1["t_star"]),
            ("Layer 2 v2/v3", out_v2["tiers"], out_v2["t_star"]),
            ("Hybrid v2/v3", np.maximum(d_sl.l1_tiers, out_v2["tiers"]), d_sl.l1_scores + np.maximum(0.0, out_v2["t_star"] - 1.0) * 2.0),
            ("Fuzzy_Tuned", out_fz["tiers"], out_fz["t_star"]),
        ]:
            _, dsum = evaluate_arm(d_sl, t_arr, s_arr, arm_name, include_auroc=False)
            for lvl in ("Moderate+", "High+"):
                row = dsum[dsum["Threshold"] == lvl].iloc[0]
                drift_rows.append(
                    {
                        "slope_sbp_per_day": sl,
                        "slope_hr_per_day": round(0.6 * sl, 2),
                        "Threshold": lvl,
                        "Arm": arm_name,
                        "day_sens": row["sensitivity_mean"],
                        "ep_det_rate": row["ep_detection_rate_mean"],
                        "ep_missed_seeds": int(row["ep_missed_total"]),
                        "lead_time_all_days": row["ep_lead_time_days_mean"],
                        "lead_time_det_days": row["ep_lead_time_detected_days_mean"],
                        "fa_per_week": row["alerts_per_week_mean"],
                    }
                )
    df_drift_sweep = pd.DataFrame(drift_rows)

    return {
        "miss_day": df_miss_day,
        "miss_vital": df_miss_vit,
        "noise": df_noise,
        "cold_start": df_cold,
        "drift_sweep": df_drift_sweep,
    }


def verify_last_20_triples(data_c: CohortData) -> None:
    """Final 20-triple equality check against real compute_personalized_anomaly (ML off)."""
    os.environ["ENABLE_ML_BENCHMARK_ARMS"] = "false"
    get_settings.cache_clear()
    rng = np.random.default_rng(40199)
    v2_out = l2_variant(data_c, L2Spec(name="Layer 2 v2", mode="ewma"))
    mismatches = 0
    for _ in range(20):
        si = int(rng.integers(0, len(data_c.seeds)))
        pi = int(rng.integers(0, len(data_c.persona_ids)))
        t = int(rng.integers(7, 75))
        seed, pid = int(data_c.seeds[si]), int(data_c.persona_ids[pi])
        readings, _ = generate_extended_persona(pid, seed, total_days=75)
        curr = readings[t]
        hist = [
            HistoricalVitalsReading(
                patientId=curr.patient_id,
                recordedAt=r.recorded_at,
                slot="morning",
                systolicBp=r.systolic_bp,
                diastolicBp=r.diastolic_bp,
                heartRate=r.heart_rate,
                spo2=r.spo2,
                temperatureC=r.temperature_c,
                respirationRate=r.respiration_rate,
            )
            for r in readings[max(0, t - MATURE_WINDOW_DAYS) : t]
        ]
        res = compute_personalized_anomaly(
            Layer2ScoringRequest(patientId=curr.patient_id, history=hist, currentReading=curr, currentDate=curr.recorded_at.date())
        )
        if TIER_RANK[res.layer2_tier] != int(v2_out["tiers"][si, pi, t]):
            mismatches += 1
        if abs(float(res.trend_z_score or 0.0) - float(v2_out["t_star"][si, pi, t])) > 1e-4:
            mismatches += 1
    assert mismatches == 0, f"Final 20-triple mismatch count: {mismatches}"
    print("Final 20-triple fast-path vs real engine check (seeds 401-430, personas 1-32): 20/20 (100%) PASS", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 6 Final Frozen Evaluation")
    parser.add_argument("--create-freeze", action="store_true", help="Generate FREEZE.json and exit")
    args = parser.parse_args()

    os.makedirs(CHAPTER_DIR, exist_ok=True)
    if args.create_freeze:
        create_freeze_file()
        return

    t_start = time.perf_counter()
    freeze = verify_freeze_file()

    print("=" * 80, flush=True)
    print("PHASE 6: FINAL EVALUATION ON SEEDS 401-430 (COHORTS 1-24, 25-32, 1-32)", flush=True)
    print("=" * 80, flush=True)

    # 1. Build/load final cohort C (all 32 personas x 30 seeds 401-430)
    data_c = load_or_build_cohort(FINAL_SEEDS, range(1, 33), cache_name="cohort_final_401_430_all32")
    data_a = slice_cohort(data_c, range(0, 24))
    data_b = slice_cohort(data_c, range(24, 32))

    verify_last_20_triples(data_c)

    # 2. Vectorised tier arms across all 32 personas
    v1_out = l2_variant(data_c, L2Spec(name="Layer 2 v1", mode="v1", baseline_mode="v1_rounded"))
    v2_out = l2_variant(data_c, L2Spec(name="Layer 2 v2", mode="ewma"))
    fz_out = l2_variant(data_c, L2Spec(name="Fuzzy_Tuned", mode="fuzzy", fuzzy_params=freeze["fuzzy_comparator_hyperparameters"]))

    # 3. ML baseline arms across all 32 personas (ProcessPoolExecutor, workers = cores - 2, single-threaded BLAS)
    ml_configs = [
        freeze["ml_default_configs"]["IF_Default"],
        {**freeze["ml_selected_configs"]["IF_Std"], "name": "IF_Tuned"},
        {**freeze["ml_selected_configs"]["IF_Win"], "name": "IF_Window"},
        freeze["ml_default_configs"]["LOF_Default"],
        {**freeze["ml_selected_configs"]["LOF_Std"], "name": "LOF_Tuned"},
        {**freeze["ml_selected_configs"]["LOF_Win"], "name": "LOF_Window"},
    ]
    workers = max(1, (os.cpu_count() or 4) - 2)
    ml_cache = os.path.join(CACHE_DIR, "ml_final_401_430_all32.npz")
    if os.path.exists(ml_cache):
        npz = np.load(ml_cache, allow_pickle=False)
        ml_scores = {c["name"]: npz[f"sc_{c['name']}"] for c in ml_configs}
        ml_alerts = {c["name"]: npz[f"al_{c['name']}"] for c in ml_configs}
        ml_sec = float(npz["elapsed_sec"])
    else:
        ml_scores, ml_alerts, ml_sec = run_ml_configs(
            data_c, ml_configs, max_workers=workers, with_window=True, chunk_size=4, label="Final401-430"
        )
        sd: Dict[str, Any] = {"elapsed_sec": np.float64(ml_sec)}
        for c in ml_configs:
            sd[f"sc_{c['name']}"] = ml_scores[c["name"]]
            sd[f"al_{c['name']}"] = ml_alerts[c["name"]]
        np.savez(ml_cache, **sd)
    print(f"ML evaluation across 32 personas x 30 seeds completed in {ml_sec:.2f}s (W={workers})", flush=True)

    # Assemble all arm tiers and scores for Cohort C (sliceable to A & B)
    all_arms: List[Tuple[str, np.ndarray, np.ndarray]] = [
        ("Layer 1", data_c.l1_tiers, data_c.l1_scores),
        ("Layer 2 v1", v1_out["tiers"], v1_out["t_star"]),
        ("Layer 2 v2", v2_out["tiers"], v2_out["t_star"]),
        ("Layer 2 v3", v2_out["tiers"], v2_out["t_star"]),
        ("Fuzzy_Tuned", fz_out["tiers"], fz_out["t_star"]),
        ("Hybrid v1", np.maximum(data_c.l1_tiers, v1_out["tiers"]), data_c.l1_scores + np.maximum(0.0, v1_out["t_star"] - 1.0) * 2.0),
        ("Hybrid v2", np.maximum(data_c.l1_tiers, v2_out["tiers"]), data_c.l1_scores + np.maximum(0.0, v2_out["t_star"] - 1.0) * 2.0),
        ("Hybrid v3", np.maximum(data_c.l1_tiers, v2_out["tiers"]), data_c.l1_scores + np.maximum(0.0, v2_out["t_star"] - 1.0) * 2.0),
        ("Hybrid Fuzzy", np.maximum(data_c.l1_tiers, fz_out["tiers"]), data_c.l1_scores + fz_out["t_star"] * 6.0),
        ("IF_Default", ml_alerts["IF_Default"] * 2, ml_scores["IF_Default"]),
        ("IF_Tuned", ml_alerts["IF_Tuned"] * 2, ml_scores["IF_Tuned"]),
        ("IF_Window", ml_alerts["IF_Window"] * 2, ml_scores["IF_Window"]),
        ("LOF_Default", ml_alerts["LOF_Default"] * 2, ml_scores["LOF_Default"]),
        ("LOF_Tuned", ml_alerts["LOF_Tuned"] * 2, ml_scores["LOF_Tuned"]),
        ("LOF_Window", ml_alerts["LOF_Window"] * 2, ml_scores["LOF_Window"]),
    ]

    # 4. Evaluate Cohorts A (1-24), B (25-32), C (1-32)
    cohort_defs = [
        ("A_1_24", data_a, slice(0, 24)),
        ("B_25_32", data_b, slice(24, 32)),
        ("C_1_32", data_c, slice(0, 32)),
    ]
    wilcoxon_all = []
    for cname, d_sub, p_sl in cohort_defs:
        s_dfs, sum_dfs = [], []
        for arm_name, t_arr, s_arr in all_arms:
            ds, dsum = evaluate_arm(d_sub, t_arr[:, p_sl, :], s_arr[:, p_sl, :], arm_name)
            s_dfs.append(ds)
            sum_dfs.append(dsum)
        df_seed = pd.concat(s_dfs, ignore_index=True)
        df_sum = add_bootstrap_to_summary(df_seed, pd.concat(sum_dfs, ignore_index=True))
        df_seed.to_csv(os.path.join(CHAPTER_DIR, f"final_cohort_{cname}_per_seed.csv"), index=False)
        df_sum.to_csv(os.path.join(CHAPTER_DIR, f"final_cohort_{cname}_summary.csv"), index=False)

        df_wh = wilcoxon_holm_table(df_seed, cname, ref_arm="Hybrid v3", comparators=HOLM_COMPARATORS)
        wilcoxon_all.append(df_wh)

        print(f"\n--- Cohort {cname} Summary (Seeds 401-430) ---", flush=True)
        cols = ["Threshold", "Arm", "sensitivity_mean", "specificity_mean", "alerts_per_week_mean", "auroc_mean", "auprc_mean", "ep_detection_rate_mean", "ep_fa_per_week_mean"]
        print(df_sum[cols].to_string(index=False), flush=True)

    df_wh_all = pd.concat(wilcoxon_all, ignore_index=True)
    df_wh_all.to_csv(os.path.join(CHAPTER_DIR, "final_wilcoxon_holm.csv"), index=False)

    # 5. Matched-burden comparison on Cohort A (1-24) and Cohort C (1-32) using frozen tune taus + final oracle
    mb_rows = []
    tau_map_freeze = freeze["tune_matched_burden_taus"]
    arm_key_lookup = {
        "Layer 1": "Layer 1",
        "Layer 2 v1": "Layer 2 v1",
        "Layer 2 v2/v3": "Layer 2 v2/v3",
        "Hybrid v2/v3": "Hybrid v2/v3",
        "Fuzzy_Tuned": "Fuzzy_Tuned",
        "IF_Default": "IF_Default (c=0.05,n=100)",
        "IF_Tuned": f"IF_Tuned ({freeze['ml_selected_configs']['IF_Std']['name']})",
        "IF_Window": f"IF_Window ({freeze['ml_selected_configs']['IF_Win']['name']})",
        "LOF_Default": "LOF_Default (c=0.05,k=20)",
        "LOF_Tuned": f"LOF_Tuned ({freeze['ml_selected_configs']['LOF_Std']['name']})",
        "LOF_Window": f"LOF_Window ({freeze['ml_selected_configs']['LOF_Win']['name']})",
    }
    score_lookup = {name: s_arr for name, _, s_arr in all_arms}
    score_lookup["Layer 2 v2/v3"] = score_lookup["Layer 2 v2"]
    score_lookup["Hybrid v2/v3"] = score_lookup["Hybrid v2"]

    for cname, d_sub, p_sl in [("A_1_24", data_a, slice(0, 24)), ("C_1_32", data_c, slice(0, 32))]:
        m = d_sub.scored_mask
        y = d_sub.labels[m]
        inl = y == 0
        for b_str in ("0.5", "1.0"):
            b = float(b_str)
            q = 1.0 - (b / 7.0)
            for arm_label, freeze_key in arm_key_lookup.items():
                sc = score_lookup[arm_label][:, p_sl, :][m]
                tau_f = float(tau_map_freeze[b_str][freeze_key])
                al_f = sc >= tau_f if arm_label == "Layer 1" else sc > tau_f
                tau_or = float(np.quantile(np.sort(sc[inl]), q))
                al_or = sc > tau_or
                mb_rows.append(
                    {
                        "Cohort": cname,
                        "Target_FA_wk": b,
                        "Arm": arm_label,
                        "Frozen_Tune_tau": round(tau_f, 4),
                        "Sens_at_frozen_tau": round(float(np.mean(al_f[~inl])), 4),
                        "FA_at_frozen_tau": round(float(np.mean(al_f[inl]) * 7.0), 4),
                        "Oracle_Match_Sens": round(float(np.mean(al_or[~inl])), 4),
                        "Oracle_Match_FA": round(float(np.mean(al_or[inl]) * 7.0), 4),
                    }
                )
    df_mb_final = pd.DataFrame(mb_rows)
    df_mb_final.to_csv(os.path.join(CHAPTER_DIR, "final_matched_burden.csv"), index=False)

    # 6. Lead times for ALL 6+3 drift personas
    lt_tiers = {name: t_arr for name, t_arr, _ in all_arms}
    df_lt = compute_drift_lead_times(data_c, lt_tiers, target_pids=ALL_DRIFT_PIDS)
    df_lt.to_csv(os.path.join(CHAPTER_DIR, "final_drift_lead_times.csv"), index=False)

    # 7. Per-persona category & individual persona breakdown on Cohort C (1-32)
    p_rows = []
    for pi, pid in enumerate(data_c.persona_ids):
        meta = ALL_COHORT_METADATA[int(pid)]
        m_p = data_c.scored_mask[:, pi, :]
        y_p = data_c.labels[:, pi, :][m_p]
        for arm_name, t_arr, _ in all_arms:
            if arm_name in ("Layer 2 v3", "Hybrid v3"):
                continue
            for lvl, thr_r in (("Moderate+", 1), ("High+", 2)):
                al = (t_arr[:, pi, :][m_p] >= thr_r)
                sens_p = float(np.mean(al[y_p == 1])) if np.any(y_p == 1) else np.nan
                fa_p = float(np.mean(al[y_p == 0]) * 7.0) if np.any(y_p == 0) else np.nan
                p_rows.append(
                    {
                        "persona_id": int(pid),
                        "persona_name": meta.name,
                        "category": meta.category,
                        "Threshold": lvl,
                        "Arm": arm_name,
                        "sens": round(sens_p, 4) if not np.isnan(sens_p) else np.nan,
                        "fa_wk": round(fa_p, 4) if not np.isnan(fa_p) else np.nan,
                    }
                )
    pd.DataFrame(p_rows).to_csv(os.path.join(CHAPTER_DIR, "final_per_persona_rates.csv"), index=False)

    # 8. Stress suites
    stress = run_stress_suites(FINAL_SEEDS, data_c, freeze["fuzzy_comparator_hyperparameters"])
    for skey, sdf in stress.items():
        sdf.to_csv(os.path.join(CHAPTER_DIR, f"final_stress_{skey}.csv"), index=False)

    print("\n--- Stress Suite Highlights (Cohort C 1-32, Seeds 401-430) ---", flush=True)
    for skey, col_tag in [("miss_day", "p_day_missing"), ("miss_vital", "p_vital_missing"), ("noise", "noise_k")]:
        sdf = stress[skey]
        sub = sdf[(sdf["Cohort"] == "C_1_32") & (sdf["Arm"].isin(["Layer 1", "Layer 2 v2/v3", "Hybrid v2/v3", "Fuzzy_Tuned"]))]
        print(f"\n[{skey}]", flush=True)
        print(sub[[col_tag, "Threshold", "Arm", "sensitivity_mean", "specificity_mean", "alerts_per_week_mean", "ep_detection_rate_mean"]].to_string(index=False), flush=True)

    print("\n--- Cold-Start / Maturity Suite (Seeds 401-430) ---", flush=True)
    print(stress["cold_start"].to_string(index=False), flush=True)

    print("\n--- Lead Times Across Drift Personas (High+ & Moderate+, Layer 2 v2/v3 & Hybrid v2/v3) ---", flush=True)
    print(df_lt[df_lt["Arm"].isin(["Layer 1", "Layer 2 v1", "Layer 2 v2", "Hybrid v2", "Fuzzy_Tuned", "IF_Default", "IF_Window", "LOF_Default"])].to_string(index=False), flush=True)

    # Report minimum slope reaching >= 50% detection in drift-rate sweep
    df_ds = stress["drift_sweep"]
    print("\n--- Drift-Rate Sweep Summary (Seeds 401-430) ---", flush=True)
    print(df_ds.to_string(index=False), flush=True)
    print("\nMinimum SBP slope reaching >= 50% detection:", flush=True)
    for arm_name in ("Layer 1", "Layer 2 v1", "Layer 2 v2/v3", "Hybrid v2/v3", "Fuzzy_Tuned"):
        for lvl in ("Moderate+", "High+"):
            sub = df_ds[(df_ds["Arm"] == arm_name) & (df_ds["Threshold"] == lvl)].sort_values("slope_sbp_per_day")
            d50 = sub[sub["day_sens"] >= 0.50]
            e50 = sub[sub["ep_det_rate"] >= 0.50]
            min_d = float(d50.iloc[0]["slope_sbp_per_day"]) if len(d50) else None
            min_e = float(e50.iloc[0]["slope_sbp_per_day"]) if len(e50) else None
            print(f"  {arm_name:<15} {lvl:<10}: day>=50% at slope={min_d}, episode>=50% at slope={min_e}", flush=True)

    total_sec = time.perf_counter() - t_start
    with open(os.path.join(CHAPTER_DIR, "final_run_timing.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "total_wall_clock_sec": round(total_sec, 2),
                "ml_32personas_30seeds_sec": round(ml_sec, 2),
                "freeze_sha256": freeze["code_sha256"],
                "git_commit": freeze["git_commit"],
            },
            f,
            indent=2,
        )
    print(f"\nPHASE 6 FINAL EVALUATION COMPLETED IN {total_sec:.2f} s", flush=True)


if __name__ == "__main__":
    main()
