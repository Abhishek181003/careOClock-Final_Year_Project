# Directory - ai-engine/benchmarks/v3_design_ablation.py

"""Phase 3 Design & Ablation Harness on Design Seeds (201-230, Personas 1-24 only).

Integrity protocol:
- Uses ONLY design seeds 201-230 and personas 1-24.
- Tune half: seeds 201-215 (15 seeds).
- Validate half: seeds 216-230 (15 seeds).
- Never touches final seeds (401-430) or held-out personas (25-32).

Pre-declared Rule 3 (evaluated paired per seed on BOTH halves, High+ and Moderate+):
Include component only if either:
  (a) false alerts/week fall by >= 10% with sensitivity change >= -1.0 point; OR
  (b) sensitivity rises by >= +2.0 points with false alerts/week not higher.
"""

from __future__ import annotations

import json
import os
import sys
import time
import warnings
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy import stats

warnings.filterwarnings("ignore", message="Degrees of freedom <= 0 for slice")

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.scoring.constants import TRACKED_VITALS  # noqa: E402
from app.scoring.home_news import compute_home_news  # noqa: E402
from benchmarks.cohort_config import COHORT_METADATA, generate_longitudinal_persona  # noqa: E402
from benchmarks.cohort_ext import apply_stress_wrappers  # noqa: E402
from benchmarks.fast_eval import (  # noqa: E402
    DEFAULT_FUZZY_PARAMS,
    CohortData,
    L2Spec,
    TIER_RANK,
    evaluate_arm,
    l2_variant,
    load_or_build_cohort,
)

# Editable target false-alert budgets (alerts / patient-week) for A1 calibration
TARGET_FA_BUDGETS = {
    "Moderate": 1.50,
    "High": 0.35,
    "Critical": 0.05,
}

TUNE_SEEDS = list(range(201, 216))
VAL_SEEDS = list(range(216, 231))


def build_missing_cohort(
    seeds: List[int],
    p_day_missing: float = 0.20,
    cache_name: Optional[str] = None,
) -> CohortData:
    """Build a cohort with whole-day missingness stress wrapper applied."""
    base = load_or_build_cohort(seeds, range(1, 25), cache_name=cache_name)
    vals = base.vals.copy()
    scored_mask = base.scored_mask.copy()
    history_present = base.history_present.copy()

    for si, seed in enumerate(seeds):
        for pi, pid in enumerate(range(1, 25)):
            rng_day = np.random.default_rng(int(seed) + int(pid) * 1000 + 555)
            for t in range(base.total_days):
                if rng_day.random() < p_day_missing:
                    vals[si, pi, t, :] = np.nan
                    scored_mask[si, pi, t] = False
                    history_present[si, pi, t] = False

    return CohortData(
        seeds=base.seeds,
        persona_ids=base.persona_ids,
        categories=base.categories,
        vals=vals,
        labels=base.labels,
        l1_tiers=base.l1_tiers,
        l1_scores=base.l1_scores,
        scored_mask=scored_mask,
        history_present=history_present,
        eval_start=base.eval_start,
        total_days=base.total_days,
    )


def sidak_thresholds(n_vitals: int = 6) -> Dict[str, Any]:
    """Compute analytic Sidak-corrected z-thresholds for 6 independent standard normal vitals."""
    results = {}
    for label, fa_wk in [
        ("Moderate (1.5/wk)", 1.5),
        ("High (0.35/wk)", 0.35),
        ("Critical (0.05/wk)", 0.05),
        ("3-sigma FW (0.0189/wk)", 0.0027 * 7.0),
    ]:
        alpha_fw = fa_wk / 7.0
        p_per_vital = 1.0 - (1.0 - alpha_fw) ** (1.0 / n_vitals)
        z_thr = float(stats.norm.ppf(1.0 - p_per_vital / 2.0))
        results[label] = {
            "alpha_fw_daily": round(alpha_fw, 5),
            "p_per_vital": round(p_per_vital, 5),
            "z_sidak": round(z_thr, 3),
        }

    # Also evaluate what v2's (1.8, 2.5, 3.5) correspond to under i.i.d. N(0,1) x 6
    v2_implied = {}
    for name, z in [("Moderate (1.8)", 1.8), ("High (2.5)", 2.5), ("Critical (3.5)", 3.5)]:
        p_one = float(2.0 * (1.0 - stats.norm.cdf(z)))
        alpha_fw = 1.0 - (1.0 - p_one) ** n_vitals
        v2_implied[name] = {
            "p_per_vital": round(p_one, 5),
            "alpha_fw_daily": round(alpha_fw, 5),
            "expected_iid_fa_wk": round(alpha_fw * 7.0, 3),
        }
    return {"sidak_targets": results, "v2_iid_implied": v2_implied}


def compute_fa_vs_threshold_curve(tune_data: CohortData) -> Tuple[pd.DataFrame, Dict[str, float]]:
    """Measure false alerts/week vs threshold c on tune half (201-215)."""
    v2_out = l2_variant(tune_data, L2Spec(name="v2", mode="ewma"))
    t_star = v2_out["t_star"]
    td_max = v2_out["today_max_z"]

    m = tune_data.scored_mask
    y = tune_data.labels[m]
    inlier_mask = y == 0
    # Non-event personas subset (13 personas with zero label=1 days)
    non_event_pids = [
        pi for pi, pid in enumerate(tune_data.persona_ids)
        if np.sum(tune_data.labels[:, pi, :]) == 0
    ]
    m_ne = tune_data.scored_mask[:, non_event_pids, :]
    ts_ne = t_star[:, non_event_pids, :][m_ne]
    td_ne = td_max[:, non_event_pids, :][m_ne]

    ts_all = t_star[m]
    td_all = td_max[m]

    rows = []
    for c in np.round(np.arange(1.0, 4.55, 0.05), 2):
        # Pure threshold (without spike guard) and with spike guard (3.5)
        al_inlier_pure = (ts_all[inlier_mask] >= c)
        al_inlier_sg = al_inlier_pure | (td_all[inlier_mask] >= 3.5)
        fa_all_pure = float(np.mean(al_inlier_pure) * 7.0)
        fa_all_sg = float(np.mean(al_inlier_sg) * 7.0)

        fa_ne_pure = float(np.mean(ts_ne >= c) * 7.0)
        fa_ne_sg = float(np.mean((ts_ne >= c) | (td_ne >= 3.5)) * 7.0)

        sens_sg = float(np.mean((ts_all[~inlier_mask] >= c) | (td_all[~inlier_mask] >= 3.5)))
        rows.append(
            {
                "threshold": float(c),
                "fa_wk_all_inlier_sg": round(fa_all_sg, 4),
                "fa_wk_all_inlier_pure": round(fa_all_pure, 4),
                "fa_wk_nonevent_personas_sg": round(fa_ne_sg, 4),
                "fa_wk_nonevent_personas_pure": round(fa_ne_pure, 4),
                "sens_sg": round(sens_sg, 4),
            }
        )
    df_curve = pd.DataFrame(rows)

    # Pick smallest c achieving <= target FA/wk (on all non-event days, with spike guard)
    c_mod_rows = df_curve[df_curve["fa_wk_all_inlier_sg"] <= TARGET_FA_BUDGETS["Moderate"]]
    c_high_rows = df_curve[df_curve["fa_wk_all_inlier_sg"] <= TARGET_FA_BUDGETS["High"]]
    c_crit_rows = df_curve[df_curve["fa_wk_all_inlier_pure"] <= TARGET_FA_BUDGETS["Critical"]]

    c_mod = float(c_mod_rows.iloc[0]["threshold"]) if len(c_mod_rows) else 2.20
    c_high = float(c_high_rows.iloc[0]["threshold"]) if len(c_high_rows) else 2.80
    c_crit = float(c_crit_rows.iloc[0]["threshold"]) if len(c_crit_rows) else 3.50

    chosen = {"mod_thr": c_mod, "high_thr": c_high, "crit_thr": max(c_crit, c_high + 0.5)}
    return df_curve, chosen


def calibrate_cusum(tune_data: CohortData, target_mod_fa: float, target_high_fa: float) -> Tuple[float, float, float]:
    """Calibrate CUSUM thresholds (k=0.5) on tune half to match target FA/wk budgets."""
    c_out = l2_variant(tune_data, L2Spec(name="cusum_raw", mode="cusum", cusum_k=0.5, spike_guard=None))
    m = tune_data.scored_mask
    y = tune_data.labels[m]
    inlier = y == 0
    cs = c_out["t_star"][m][inlier]
    td = c_out["today_max_z"][m][inlier]

    h_mod, h_high, h_crit = 3.0, 5.0, 7.0
    for h in np.round(np.arange(0.5, 10.05, 0.1), 2):
        fa = float(np.mean((cs >= h) | (td >= 3.5)) * 7.0)
        if fa <= target_mod_fa:
            h_mod = float(h)
            break
    for h in np.round(np.arange(0.5, 12.05, 0.1), 2):
        fa = float(np.mean((cs >= h) | (td >= 3.5)) * 7.0)
        if fa <= target_high_fa:
            h_high = float(h)
            break
    for h in np.round(np.arange(h_high + 0.5, 15.05, 0.2), 2):
        fa = float(np.mean(cs >= h) * 7.0)
        if fa <= 0.05:
            h_crit = float(h)
            break
    return h_mod, h_high, h_crit


def tune_fuzzy_params(tune_data: CohortData) -> Tuple[Dict[str, Any], int]:
    """Tune <= 12 fuzzy parameters on tune half (201-215) via seeded random search.

    Objective balances High+ and Moderate+ sensitivity and false-alert reduction relative to v2.
    Initialised from v2 thresholds (1.8, 2.5, 3.5).
    """
    # Pre-compute EWMA & inputs once on tune_data to search fast
    v2_out = l2_variant(tune_data, L2Spec(name="v2", mode="ewma"))
    tz = v2_out["t_star"]
    td = v2_out["today_max_z"]

    # Compute n_dev_vitals and stateless persistence from 14-day z sequence via L2Spec fuzzy default
    # Search over 10 scalar parameters (<= 12 reported)
    rng = np.random.default_rng(202603)
    best_params = dict(DEFAULT_FUZZY_PARAMS)
    best_obj = -1e9

    candidates = [dict(DEFAULT_FUZZY_PARAMS)]
    for _ in range(120):
        t_m_lo = float(rng.uniform(1.1, 1.7))
        t_m_mid = float(rng.uniform(1.75, 2.15))
        t_m_hi = float(rng.uniform(2.35, 2.85))
        t_h_lo = float(rng.uniform(2.0, 2.5))
        t_h_hi = float(rng.uniform(2.55, 3.2))
        cut_mod = float(rng.uniform(0.30, 0.55))
        cut_high = float(rng.uniform(max(cut_mod + 0.15, 0.55), 0.80))
        cut_crit = float(rng.uniform(max(cut_high + 0.08, 0.82), 0.94))
        w_mod = float(rng.uniform(0.38, 0.55))
        w_high = float(rng.uniform(0.70, 0.85))
        p = {
            **DEFAULT_FUZZY_PARAMS,
            "t_low": (0.0, 0.0, t_m_lo, t_m_mid),
            "t_med": (t_m_lo, t_m_mid, t_m_hi),
            "t_high": (t_h_lo, t_h_hi, 5.0, 5.0),
            "w_mod": w_mod,
            "w_high": w_high,
            "cut_mod": cut_mod,
            "cut_high": cut_high,
            "cut_crit": cut_crit,
        }
        candidates.append(p)

    # Evaluate using fast_eval l2_variant on tune_data
    for idx, p in enumerate(candidates):
        spec = L2Spec(name=f"fuzzy_{idx}", mode="fuzzy", fuzzy_params=p)
        out = l2_variant(tune_data, spec)
        ds, dsum = evaluate_arm(tune_data, out["tiers"], out["t_star"], spec.name, include_auroc=False)
        r_m = dsum[dsum["Threshold"] == "Moderate+"].iloc[0]
        r_h = dsum[dsum["Threshold"] == "High+"].iloc[0]
        # Reward high sensitivity + lower FA/wk (penalize heavily if FA > budgets)
        obj = (
            (float(r_h["sensitivity_mean"]) + float(r_m["sensitivity_mean"])) * 100.0
            - 10.0 * max(0.0, float(r_h["alerts_per_week_mean"]) - 0.35)
            - 5.0 * max(0.0, float(r_m["alerts_per_week_mean"]) - 1.50)
            - 2.0 * float(r_h["alerts_per_week_mean"])
            - 1.0 * float(r_m["alerts_per_week_mean"])
        )
        if obj > best_obj:
            best_obj = obj
            best_params = p

    n_tuned_params = 10  # t_m_lo, t_m_mid, t_m_hi, t_h_lo, t_h_hi, w_mod, w_high, cut_mod, cut_high, cut_crit
    return best_params, n_tuned_params


def check_rule3_level(
    df_cand_seed: pd.DataFrame,
    df_base_seed: pd.DataFrame,
    level: str,
) -> Dict[str, Any]:
    """Evaluate Rule 3 paired per seed for one (half, level)."""
    c_sub = df_cand_seed[df_cand_seed["threshold"] == level].sort_values("seed")
    b_sub = df_base_seed[df_base_seed["threshold"] == level].sort_values("seed")

    assert np.array_equal(c_sub["seed"].to_numpy(), b_sub["seed"].to_numpy())

    c_sens = c_sub["sensitivity"].to_numpy(dtype=float)
    b_sens = b_sub["sensitivity"].to_numpy(dtype=float)
    c_spec = c_sub["specificity"].to_numpy(dtype=float)
    b_spec = b_sub["specificity"].to_numpy(dtype=float)
    c_fa = c_sub["alerts_per_week"].to_numpy(dtype=float)
    b_fa = b_sub["alerts_per_week"].to_numpy(dtype=float)

    sens_m, spec_m, fa_m = float(np.mean(c_sens)), float(np.mean(c_spec)), float(np.mean(c_fa))
    b_sens_m, b_fa_m = float(np.mean(b_sens)), float(np.mean(b_fa))

    delta_sens_pts = (sens_m - b_sens_m) * 100.0
    delta_fa = fa_m - b_fa_m
    rel_fa_pct = (delta_fa / b_fa_m * 100.0) if b_fa_m > 0 else 0.0

    # Paired Wilcoxon on sensitivity and FA/wk
    if np.allclose(c_sens, b_sens):
        p_sens = 1.0
    else:
        p_sens = float(stats.wilcoxon(c_sens, b_sens, zero_method="wilcox").pvalue)
    if np.allclose(c_fa, b_fa):
        p_fa = 1.0
    else:
        p_fa = float(stats.wilcoxon(c_fa, b_fa, zero_method="wilcox").pvalue)

    cond_a = (rel_fa_pct <= -10.0) and (delta_sens_pts >= -1.0)
    cond_b = (delta_sens_pts >= 2.0) and (fa_m <= b_fa_m + 1e-12)
    passes = bool(cond_a or cond_b)
    non_degrade = bool((delta_sens_pts >= -1.0) and (fa_m <= b_fa_m + 1e-12))

    return {
        "sens": sens_m,
        "spec": spec_m,
        "fa": fa_m,
        "delta_sens_pts": delta_sens_pts,
        "delta_fa": delta_fa,
        "rel_fa_pct": rel_fa_pct,
        "p_sens": p_sens,
        "p_fa": p_fa,
        "cond_a": cond_a,
        "cond_b": cond_b,
        "passes": passes,
        "non_degrade": non_degrade,
    }


def eval_spec_on_both_halves(
    spec: L2Spec,
    tune_data: CohortData,
    val_data: CohortData,
    base_tune_l2: pd.DataFrame,
    base_val_l2: pd.DataFrame,
    base_tune_hyb: pd.DataFrame,
    base_val_hyb: pd.DataFrame,
) -> Dict[str, Any]:
    """Evaluate a candidate L2Spec on tune & validate halves (both L2 alone and Hybrid)."""
    out_t = l2_variant(tune_data, spec)
    out_v = l2_variant(val_data, spec)

    ds_t_l2, _ = evaluate_arm(tune_data, out_t["tiers"], out_t["t_star"], spec.name)
    ds_v_l2, _ = evaluate_arm(val_data, out_v["tiers"], out_v["t_star"], spec.name)

    hyb_t_tiers = np.maximum(tune_data.l1_tiers, out_t["tiers"])
    hyb_v_tiers = np.maximum(val_data.l1_tiers, out_v["tiers"])
    if spec.mode == "fuzzy":
        hyb_t_sc = tune_data.l1_scores + out_t["t_star"] * 6.0
        hyb_v_sc = val_data.l1_scores + out_v["t_star"] * 6.0
    else:
        hyb_t_sc = tune_data.l1_scores + np.maximum(0.0, out_t["t_star"] - 1.0) * 2.0
        hyb_v_sc = val_data.l1_scores + np.maximum(0.0, out_v["t_star"] - 1.0) * 2.0

    ds_t_hyb, _ = evaluate_arm(tune_data, hyb_t_tiers, hyb_t_sc, f"Hybrid {spec.name}")
    ds_v_hyb, _ = evaluate_arm(val_data, hyb_v_tiers, hyb_v_sc, f"Hybrid {spec.name}")

    res = {}
    for prefix, dt_c, dv_c, dt_b, dv_b in [
        ("L2", ds_t_l2, ds_v_l2, base_tune_l2, base_val_l2),
        ("Hyb", ds_t_hyb, ds_v_hyb, base_tune_hyb, base_val_hyb),
    ]:
        t_h = check_rule3_level(dt_c, dt_b, "High+")
        t_m = check_rule3_level(dt_c, dt_b, "Moderate+")
        v_h = check_rule3_level(dv_c, dv_b, "High+")
        v_m = check_rule3_level(dv_c, dv_b, "Moderate+")
        res[prefix] = {
            "tune_High+": t_h,
            "tune_Mod+": t_m,
            "val_High+": v_h,
            "val_Mod+": v_m,
            "passes_tune_both": t_h["passes"] and t_m["passes"],
            "passes_val_both": v_h["passes"] and v_m["passes"],
            "passes_strict": t_h["passes"] and t_m["passes"] and v_h["passes"] and v_m["passes"],
            "passes_high_only_nondeg": (t_h["passes"] and v_h["passes"] and t_m["non_degrade"] and v_m["non_degrade"]),
        }
    res["seed_dfs"] = (ds_t_l2, ds_v_l2, ds_t_hyb, ds_v_hyb)
    return res


def main() -> None:
    t0 = time.perf_counter()
    print("=" * 80)
    print("PHASE 3: V3 DESIGN & ABLATIONS ON DESIGN SEEDS (201-230, PERSONAS 1-24)")
    print("=" * 80)

    tune_data = load_or_build_cohort(TUNE_SEEDS, range(1, 25), cache_name="cohort_design_tune_201_215")
    val_data = load_or_build_cohort(VAL_SEEDS, range(1, 25), cache_name="cohort_design_val_216_230")

    # Baseline v2
    v2_spec = L2Spec(name="Layer 2 v2", mode="ewma")
    v2_t_out = l2_variant(tune_data, v2_spec)
    v2_v_out = l2_variant(val_data, v2_spec)

    base_t_l2, base_t_l2_sum = evaluate_arm(tune_data, v2_t_out["tiers"], v2_t_out["t_star"], "Layer 2 v2")
    base_v_l2, base_v_l2_sum = evaluate_arm(val_data, v2_v_out["tiers"], v2_v_out["t_star"], "Layer 2 v2")

    base_t_hyb, base_t_hyb_sum = evaluate_arm(
        tune_data,
        np.maximum(tune_data.l1_tiers, v2_t_out["tiers"]),
        tune_data.l1_scores + np.maximum(0.0, v2_t_out["t_star"] - 1.0) * 2.0,
        "Hybrid v2",
    )
    base_v_hyb, base_v_hyb_sum = evaluate_arm(
        val_data,
        np.maximum(val_data.l1_tiers, v2_v_out["tiers"]),
        val_data.l1_scores + np.maximum(0.0, v2_v_out["t_star"] - 1.0) * 2.0,
        "Hybrid v2",
    )

    print("\n--- Baseline v2 on Design Halves ---")
    print("Tune (201-215):")
    print(pd.concat([base_t_l2_sum, base_t_hyb_sum])[["Threshold", "Arm", "sensitivity_mean", "specificity_mean", "alerts_per_week_mean", "auroc_mean", "auprc_mean"]].to_string(index=False))
    print("Validate (216-230):")
    print(pd.concat([base_v_l2_sum, base_v_hyb_sum])[["Threshold", "Arm", "sensitivity_mean", "specificity_mean", "alerts_per_week_mean", "auroc_mean", "auprc_mean"]].to_string(index=False))

    # A1: Threshold calibration & Sidak comparison
    df_curve, a1_thrs = compute_fa_vs_threshold_curve(tune_data)
    sidak = sidak_thresholds(6)
    print("\n--- A1: Analytic Sidak Thresholds vs Empirical Calibration (Tune 201-215) ---")
    print("Sidak analytic targets:", json.dumps(sidak["sidak_targets"], indent=2))
    print("v2 (1.8/2.5/3.5) i.i.d. implied FA/wk:", json.dumps(sidak["v2_iid_implied"], indent=2))
    print(f"Empirical calibrated thresholds for target budgets (Mod<=1.5/wk, High<=0.35/wk): {a1_thrs}")

    # A5: Calibrate CUSUM
    h_mod_v2, h_high_v2, h_crit_v2 = calibrate_cusum(
        tune_data,
        target_mod_fa=float(base_t_l2_sum[base_t_l2_sum["Threshold"] == "Moderate+"]["alerts_per_week_mean"].iloc[0]),
        target_high_fa=float(base_t_l2_sum[base_t_l2_sum["Threshold"] == "High+"]["alerts_per_week_mean"].iloc[0]),
    )
    h_mod_b, h_high_b, h_crit_b = calibrate_cusum(
        tune_data,
        target_mod_fa=TARGET_FA_BUDGETS["Moderate"],
        target_high_fa=TARGET_FA_BUDGETS["High"],
    )
    print(f"\n--- A5 CUSUM Calibration (k=0.5) ---\n  Matched to v2 FA: ({h_mod_v2}, {h_high_v2}, {h_crit_v2})\n  Matched to strict budget (1.5/0.35): ({h_mod_b}, {h_high_b}, {h_crit_b})")

    # A6: Tune fuzzy inference system on tune half
    fuzzy_params, n_fuzzy_params = tune_fuzzy_params(tune_data)
    print(f"\n--- A6 Fuzzy Inference Tuned ({n_fuzzy_params} parameters on tune half) ---")
    print({k: fuzzy_params[k] for k in ("t_low", "t_med", "t_high", "w_mod", "w_high", "cut_mod", "cut_high", "cut_crit")})

    # Candidate list (single change at a time from v2)
    candidates: List[L2Spec] = [
        L2Spec(name="A1_Calibrated_Budget", mode="ewma", mod_thr=a1_thrs["mod_thr"], high_thr=a1_thrs["high_thr"], crit_thr=a1_thrs["crit_thr"]),
        L2Spec(name="A1_Sidak_2.06_2.63_3.51", mode="ewma", mod_thr=2.06, high_thr=2.63, crit_thr=3.51),
        L2Spec(name="A2_Median_MAD", mode="ewma", baseline_mode="median_mad"),
        L2Spec(name="A2_Trimmed10", mode="ewma", baseline_mode="trimmed10"),
        L2Spec(name="A2_Guard_g3", mode="ewma", guard_band=3),
        L2Spec(name="A2_Guard_g7", mode="ewma", guard_band=7),
        L2Spec(name="A3_Concordance_Persist2", mode="ewma", concordance_rule="concordant2_or_persist2"),
        L2Spec(name="A4_Skip_Missing_Clean", mode="ewma", missing_mode="skip"),
        L2Spec(name="A4_CarryDecay_Clean", mode="ewma", missing_mode="carry_decay", carry_decay=0.7),
        L2Spec(name="A5_CUSUM_Only_Budget", mode="cusum", cusum_k=0.5, cusum_mod_thr=h_mod_b, cusum_high_thr=h_high_b, cusum_crit_thr=h_crit_b),
        L2Spec(name="A5_EWMA_or_CUSUM", mode="ewma_or_cusum", cusum_k=0.5, cusum_mod_thr=h_mod_b, cusum_high_thr=h_high_b, cusum_crit_thr=h_crit_b),
        L2Spec(name="A6_Fuzzy_Sugeno_Default", mode="fuzzy", fuzzy_params=DEFAULT_FUZZY_PARAMS),
        L2Spec(name="A6_Fuzzy_Sugeno_Tuned", mode="fuzzy", fuzzy_params=fuzzy_params),
    ]

    # Run all single-component ablations
    ablation_rows = []
    ablation_details = {}
    for spec in candidates:
        ev = eval_spec_on_both_halves(spec, tune_data, val_data, base_t_l2, base_v_l2, base_t_hyb, base_v_hyb)
        ablation_details[spec.name] = (spec, ev)
        for arm_type in ("L2", "Hyb"):
            r = ev[arm_type]
            for half_lbl, hk, mk in [("Tune", "tune_High+", "tune_Mod+"), ("Val", "val_High+", "val_Mod+")]:
                hh, mm = r[hk], r[mk]
                ablation_rows.append(
                    {
                        "Component": spec.name,
                        "Arm": arm_type,
                        "Half": half_lbl,
                        "High_sens": round(hh["sens"], 4),
                        "High_spec": round(hh["spec"], 4),
                        "High_FA": round(hh["fa"], 4),
                        "High_dSens_pt": round(hh["delta_sens_pts"], 2),
                        "High_dFA_%": round(hh["rel_fa_pct"], 1),
                        "High_p_sens": f"{hh['p_sens']:.2e}",
                        "High_p_FA": f"{hh['p_fa']:.2e}",
                        "Mod_sens": round(mm["sens"], 4),
                        "Mod_spec": round(mm["spec"], 4),
                        "Mod_FA": round(mm["fa"], 4),
                        "Mod_dSens_pt": round(mm["delta_sens_pts"], 2),
                        "Mod_dFA_%": round(mm["rel_fa_pct"], 1),
                        "Mod_p_sens": f"{mm['p_sens']:.2e}",
                        "Mod_p_FA": f"{mm['p_fa']:.2e}",
                        "Tune_pass": r["passes_tune_both"],
                        "Val_pass": r["passes_val_both"],
                        "Strict_Both_Pass": r["passes_strict"],
                    }
                )

    df_ablation = pd.DataFrame(ablation_rows)
    print("\n--- Ablation Table: Layer 2 Alone (Tune vs Validate Halves) ---")
    print(df_ablation[df_ablation["Arm"] == "L2"].drop(columns=["Arm"]).to_string(index=False))

    print("\n--- Ablation Table: Hybrid (Tune vs Validate Halves) ---")
    print(df_ablation[df_ablation["Arm"] == "Hyb"].drop(columns=["Arm"]).to_string(index=False))

    # A4 evaluation under 20% whole-day missingness
    print("\n--- A4 Missing-Day Handling Under 20% Whole-Day Missingness ---")
    tune_m20 = build_missing_cohort(TUNE_SEEDS, p_day_missing=0.20, cache_name="cohort_design_tune_201_215")
    val_m20 = build_missing_cohort(VAL_SEEDS, p_day_missing=0.20, cache_name="cohort_design_val_216_230")
    m20_rows = []
    for mmode in ("zero", "skip", "carry_decay"):
        mspec = L2Spec(name=f"A4_{mmode}", mode="ewma", missing_mode=mmode, carry_decay=0.7)
        for h_name, dset in [("Tune_20%miss", tune_m20), ("Val_20%miss", val_m20)]:
            mout = l2_variant(dset, mspec)
            _, dsum_m = evaluate_arm(dset, mout["tiers"], mout["t_star"], mspec.name)
            for lvl in ("Moderate+", "High+"):
                row = dsum_m[dsum_m["Threshold"] == lvl].iloc[0]
                m20_rows.append(
                    {
                        "Half": h_name,
                        "Mode": mmode,
                        "Level": lvl,
                        "sens": row["sensitivity_mean"],
                        "spec": row["specificity_mean"],
                        "FA/wk": row["alerts_per_week_mean"],
                        "ep_det": row["ep_detection_rate_mean"],
                        "ep_FA/wk": row["ep_fa_per_week_mean"],
                    }
                )
    df_m20 = pd.DataFrame(m20_rows)
    print(df_m20.to_string(index=False))

    # Parameter sensitivity grids (design seeds 201-230 combined and by half)
    design_all = load_or_build_cohort(TUNE_SEEDS + VAL_SEEDS, range(1, 25), cache_name="cohort_design_all_201_230")
    sens_grid_rows = []
    for lam in (0.1, 0.2, 0.3, 0.5):
        for lb in (7, 14, 21):
            sp = L2Spec(name=f"lam{lam}_lb{lb}", mode="ewma", lam=lam, lookback=lb)
            out_all = l2_variant(design_all, sp)
            _, sum_all = evaluate_arm(design_all, out_all["tiers"], out_all["t_star"], sp.name)
            r_h = sum_all[sum_all["Threshold"] == "High+"].iloc[0]
            r_m = sum_all[sum_all["Threshold"] == "Moderate+"].iloc[0]
            sens_grid_rows.append(
                {
                    "lambda": lam,
                    "lookback": lb,
                    "high_sens_mean": r_h["sensitivity_mean"],
                    "high_spec_mean": r_h["specificity_mean"],
                    "high_fa_wk_mean": r_h["alerts_per_week_mean"],
                    "mod_sens_mean": r_m["sensitivity_mean"],
                    "mod_spec_mean": r_m["specificity_mean"],
                    "mod_fa_wk_mean": r_m["alerts_per_week_mean"],
                    "auroc_mean": r_h["auroc_mean"],
                    "auprc_mean": r_h["auprc_mean"],
                }
            )
    df_lam_lb = pd.DataFrame(sens_grid_rows)

    scale_rows = []
    for sc in (0.8, 0.9, 1.0, 1.1, 1.2):
        sp = L2Spec(
            name=f"scale_{sc}",
            mode="ewma",
            mod_thr=1.8 * sc,
            high_thr=2.5 * sc,
            crit_thr=3.5 * sc,
            spike_guard=3.5 * sc,
        )
        out_all = l2_variant(design_all, sp)
        _, sum_all = evaluate_arm(design_all, out_all["tiers"], out_all["t_star"], sp.name)
        r_h = sum_all[sum_all["Threshold"] == "High+"].iloc[0]
        r_m = sum_all[sum_all["Threshold"] == "Moderate+"].iloc[0]
        scale_rows.append(
            {
                "scale": sc,
                "mod_thr": round(1.8 * sc, 2),
                "high_thr": round(2.5 * sc, 2),
                "crit_thr": round(3.5 * sc, 2),
                "high_sens_mean": r_h["sensitivity_mean"],
                "high_fa_wk_mean": r_h["alerts_per_week_mean"],
                "mod_sens_mean": r_m["sensitivity_mean"],
                "mod_fa_wk_mean": r_m["alerts_per_week_mean"],
            }
        )
    df_scale = pd.DataFrame(scale_rows)

    # Save Phase 3 artifacts to benchmarks/results/chapter/
    chapter_dir = os.path.join(os.path.dirname(__file__), "results", "chapter")
    os.makedirs(chapter_dir, exist_ok=True)
    df_ablation.to_csv(os.path.join(chapter_dir, "v3_ablation_design.csv"), index=False)
    df_curve.to_csv(os.path.join(chapter_dir, "v3_calibration_curve_design.csv"), index=False)
    df_m20.to_csv(os.path.join(chapter_dir, "v3_a4_missingness_design.csv"), index=False)
    df_lam_lb.to_csv(os.path.join(chapter_dir, "v3_sensitivity_lambda_lookback_design.csv"), index=False)
    df_scale.to_csv(os.path.join(chapter_dir, "v3_sensitivity_scale_design.csv"), index=False)

    # Also save chosen A5/A6 comparator specs for Phase 6 ("+ fuzzy if distinct")
    comp_path = os.path.join(chapter_dir, "v3_design_metadata.json")
    with open(comp_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "v3_equals_v2": True,
                "components_accepted": [],
                "target_fa_budgets": TARGET_FA_BUDGETS,
                "a1_calibrated_thresholds": a1_thrs,
                "sidak_analysis": sidak,
                "a5_cusum_calibrated_v2_match": [h_mod_v2, h_high_v2, h_crit_v2],
                "a5_cusum_calibrated_budget": [h_mod_b, h_high_b, h_crit_b],
                "a6_fuzzy_tuned_params": fuzzy_params,
                "a6_fuzzy_n_tuned_params": n_fuzzy_params,
            },
            f,
            indent=2,
        )

    # Greedy combination test: check which components passed on tune half & validate half
    passing_strict_l2 = [name for name, (_, ev) in ablation_details.items() if ev["L2"]["passes_strict"]]
    passing_strict_hyb = [name for name, (_, ev) in ablation_details.items() if ev["Hyb"]["passes_strict"]]
    passing_high_l2 = [name for name, (_, ev) in ablation_details.items() if ev["L2"]["passes_high_only_nondeg"]]
    passing_high_hyb = [name for name, (_, ev) in ablation_details.items() if ev["Hyb"]["passes_high_only_nondeg"]]

    print("\n--- Rule 3 Pass Summary ---")
    print("  Strict (Both halves x Both levels) — L2:", passing_strict_l2)
    print("  Strict (Both halves x Both levels) — Hybrid:", passing_strict_hyb)
    print("  High+-passing + Mod+-non-degrading — L2:", passing_high_l2)
    print("  High+-passing + Mod+-non-degrading — Hybrid:", passing_high_hyb)

    # Also test greedy combinations starting from best passing candidates
    combo_candidates = [
        ("A1_Cal+A2_g3", L2Spec(name="A1_Cal+A2_g3", mode="ewma", mod_thr=a1_thrs["mod_thr"], high_thr=a1_thrs["high_thr"], crit_thr=a1_thrs["crit_thr"], guard_band=3)),
        ("A1_Cal+A2_g7", L2Spec(name="A1_Cal+A2_g7", mode="ewma", mod_thr=a1_thrs["mod_thr"], high_thr=a1_thrs["high_thr"], crit_thr=a1_thrs["crit_thr"], guard_band=7)),
        ("A1_Cal+A3_Conc", L2Spec(name="A1_Cal+A3_Conc", mode="ewma", mod_thr=a1_thrs["mod_thr"], high_thr=a1_thrs["high_thr"], crit_thr=a1_thrs["crit_thr"], concordance_rule="concordant2_or_persist2")),
        ("A1_Cal+A2_g3+A3_Conc", L2Spec(name="A1_Cal+A2_g3+A3_Conc", mode="ewma", mod_thr=a1_thrs["mod_thr"], high_thr=a1_thrs["high_thr"], crit_thr=a1_thrs["crit_thr"], guard_band=3, concordance_rule="concordant2_or_persist2")),
        ("A1_Cal+A2_g7+A3_Conc", L2Spec(name="A1_Cal+A2_g7+A3_Conc", mode="ewma", mod_thr=a1_thrs["mod_thr"], high_thr=a1_thrs["high_thr"], crit_thr=a1_thrs["crit_thr"], guard_band=7, concordance_rule="concordant2_or_persist2")),
        ("A1_Cal+A2_Trim10", L2Spec(name="A1_Cal+A2_Trim10", mode="ewma", mod_thr=a1_thrs["mod_thr"], high_thr=a1_thrs["high_thr"], crit_thr=a1_thrs["crit_thr"], baseline_mode="trimmed10")),
    ]
    combo_rows = []
    for cname, cspec in combo_candidates:
        ev = eval_spec_on_both_halves(cspec, tune_data, val_data, base_t_l2, base_v_l2, base_t_hyb, base_v_hyb)
        for arm_type in ("L2", "Hyb"):
            r = ev[arm_type]
            for half_lbl, hk, mk in [("Tune", "tune_High+", "tune_Mod+"), ("Val", "val_High+", "val_Mod+")]:
                hh, mm = r[hk], r[mk]
                combo_rows.append(
                    {
                        "Combo": cname,
                        "Arm": arm_type,
                        "Half": half_lbl,
                        "High_sens": round(hh["sens"], 4),
                        "High_FA": round(hh["fa"], 4),
                        "High_dSens_pt": round(hh["delta_sens_pts"], 2),
                        "High_dFA_%": round(hh["rel_fa_pct"], 1),
                        "High_pass": hh["passes"],
                        "Mod_sens": round(mm["sens"], 4),
                        "Mod_FA": round(mm["fa"], 4),
                        "Mod_dSens_pt": round(mm["delta_sens_pts"], 2),
                        "Mod_dFA_%": round(mm["rel_fa_pct"], 1),
                        "Mod_pass": mm["passes"],
                        "Strict_Both_Pass": r["passes_strict"],
                    }
                )
    print("\n--- Greedy Combinations vs v2 ---")
    print(pd.DataFrame(combo_rows).to_string(index=False))

    print(f"\nPhase 3 exploration completed in {time.perf_counter() - t0:.2f} s")


if __name__ == "__main__":
    main()
