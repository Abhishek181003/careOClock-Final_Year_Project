# Directory - ai-engine/benchmarks/v3_task2_robust_redesign.py

"""Task 2: Re-diagnose the 'robust baseline fails' claim on Design Seeds 201-230 only.

Measures instead of assumes:
1. Per vital and design seed (201-230), fraction of 28-day and 7-14-day (plus 7, 14, 21)
   baselines with MAD = 0, and distribution of 1.4826 * MAD / sample SD on stable personas
   (1, 6-9, 16-18, 21, 22).
2. False-alert rates on those stable personas for:
   - Sample SD (current v2)
   - MAD * 1.4826
   - MAD with floor: max(1.4826 * MAD, 0.5 * sample SD)
   - 10% trimmed SD with exact standard-normal truncation consistency correction
   - 10% winsorized SD with exact standard-normal winsorization consistency correction
3. Re-runs A2 ablation across all Personas 1-24 (Tune 201-215, Validate 216-230) under
   Integrity Rule 3 without modifying the frozen production model (v2).
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
from scipy import stats

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.scoring.constants import (  # noqa: E402
    EWMA_LAMBDA,
    EWMA_LOOKBACK_DAYS,
    L2_TIER_THRESHOLDS,
    MATURE_WINDOW_DAYS,
    MIN_DAYS_TO_ACTIVATE,
    TRACKED_VITALS,
)
from benchmarks.fast_eval import (  # noqa: E402
    CohortData,
    L2Spec,
    TIER_RANK,
    evaluate_arm,
    l2_variant,
    load_or_build_cohort,
)
from benchmarks.v3_design_ablation import check_rule3_level  # noqa: E402

DESIGN_SEEDS = list(range(201, 231))
TUNE_SEEDS = list(range(201, 216))
VAL_SEEDS = list(range(216, 231))
STABLE_PIDS = (1, 6, 7, 8, 9, 16, 17, 18, 21, 22)
OUT_DIR = os.path.join(os.path.dirname(__file__), "results", "chapter")


def exact_normal_consistency_factors(alpha: float = 0.10) -> Tuple[float, float]:
    """Compute exact asymptotic Gaussian scale factors for symmetric alpha-trim and alpha-winsorization."""
    a = float(stats.norm.ppf(alpha))
    b = float(stats.norm.ppf(1.0 - alpha))
    c_trim = float(stats.truncnorm.std(a, b))
    # Winsorized Gaussian: density (1 - 2*alpha) truncated inside [-b, b] + two point masses of alpha at +-b
    var_win = (1.0 - 2.0 * alpha) * (c_trim ** 2) + 2.0 * alpha * (b ** 2)
    c_win = float(np.sqrt(var_win))
    return c_trim, c_win


def _compute_baseline_custom(
    w: np.ndarray,
    mode: str,
    c_trim: float,
    c_win: float,
    min_days: int = MIN_DAYS_TO_ACTIVATE,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute (mu, sd, active_mask) over window w of shape (S, P, W_len, 6)."""
    valid = ~np.isnan(w)
    cnt = valid.sum(axis=2)
    active = cnt >= min_days

    s_n, p_n, _, v_n = w.shape
    if mode == "sample_sd":
        w_c = np.ascontiguousarray(w.transpose(0, 1, 3, 2))
        if bool(np.all(valid)):
            mu = np.mean(w_c, axis=-1)
            sd = np.std(w_c, axis=-1, ddof=1) if w_c.shape[-1] > 1 else np.zeros_like(mu)
        else:
            with np.errstate(all="ignore"):
                mu = np.nanmean(w_c, axis=-1)
                sd = np.where(cnt > 1, np.nanstd(w_c, axis=-1, ddof=1), 0.0)
        return mu, sd, active

    if mode in ("mad_raw", "mad_floor05"):
        w_c = np.ascontiguousarray(w.transpose(0, 1, 3, 2))
        with np.errstate(all="ignore"):
            mu = np.nanmedian(w_c, axis=-1)
            mad = np.nanmedian(np.abs(w_c - mu[..., None]), axis=-1)
            mad_sd = np.where(cnt > 1, 1.4826 * mad, 0.0)
            if mode == "mad_floor05":
                samp_sd = (
                    np.std(w_c, axis=-1, ddof=1)
                    if bool(np.all(valid)) and w_c.shape[-1] > 1
                    else np.where(cnt > 1, np.nanstd(w_c, axis=-1, ddof=1), 0.0)
                )
                sd = np.maximum(mad_sd, 0.5 * samp_sd)
            else:
                sd = mad_sd
        return mu, sd, active

    mu = np.full((s_n, p_n, v_n), np.nan, dtype=np.float64)
    sd = np.zeros((s_n, p_n, v_n), dtype=np.float64)
    flat_w = w.transpose(0, 1, 3, 2).reshape(-1, w.shape[2])
    flat_mu = mu.reshape(-1)
    flat_sd = sd.reshape(-1)

    for idx in range(flat_w.shape[0]):
        row = flat_w[idx]
        row = row[~np.isnan(row)]
        n = row.size
        if n == 0:
            continue
        rs = np.sort(row)
        k = int(np.floor(0.10 * n))
        if mode == "trimmed10_corr":
            sub = rs[k : n - k] if (n - 2 * k >= 2) else rs
            flat_mu[idx] = float(np.mean(sub))
            flat_sd[idx] = (float(np.std(sub, ddof=1)) / c_trim) if sub.size > 1 else 0.0
        elif mode == "winsor10_corr":
            if k > 0 and (n - 2 * k >= 2):
                ws = rs.copy()
                ws[:k] = rs[k]
                ws[n - k :] = rs[n - 1 - k]
            else:
                ws = rs
            flat_mu[idx] = float(np.mean(ws))
            flat_sd[idx] = (float(np.std(ws, ddof=1)) / c_win) if ws.size > 1 else 0.0
        else:
            raise ValueError(f"Unknown mode: {mode}")

    return flat_mu.reshape(s_n, p_n, v_n), flat_sd.reshape(s_n, p_n, v_n), active


def run_ewma_with_mode(data: CohortData, mode: str, c_trim: float, c_win: float) -> Tuple[np.ndarray, np.ndarray]:
    """Run vectorised Layer 2 EWMA using specified baseline estimator, matching l2_variant."""
    n_s, n_p, n_t, n_v = data.vals.shape
    vals_hist = np.where(data.history_present[:, :, :, None], data.vals, np.nan)
    ewma_sigma = float(np.sqrt(EWMA_LAMBDA / (2.0 - EWMA_LAMBDA)))

    t_star = np.zeros((n_s, n_p, n_t), dtype=np.float64)
    tiers = np.zeros((n_s, n_p, n_t), dtype=np.int8)

    def _z(x: np.ndarray, mu_a: np.ndarray, sd_a: np.ndarray, act_a: np.ndarray) -> np.ndarray:
        with np.errstate(all="ignore"):
            raw_z = (x - mu_a) / sd_a
            diff = x - mu_a
            clamp_z = np.where(np.abs(diff) < 1e-6, 0.0, np.where(diff > 0, 3.5, -3.5))
            z = np.where(sd_a >= 1e-6, raw_z, clamp_z)
        return np.where(act_a & (~np.isnan(x)), z, 0.0)

    for t in range(data.eval_start, n_t):
        w_start = max(0, t - MATURE_WINDOW_DAYS)
        w = vals_hist[:, :, w_start:t, :]
        hist_day_cnt = data.history_present[:, :, w_start:t].sum(axis=2)
        mu, sd, active_v = _compute_baseline_custom(w, mode=mode, c_trim=c_trim, c_win=c_win)
        gate_ok = np.any(active_v, axis=2) & (hist_day_cnt >= MIN_DAYS_TO_ACTIVATE)

        x_today = data.vals[:, :, t, :]
        z_today_raw = _z(x_today, mu, sd, active_v)
        td_max = np.where(gate_ok, np.round(np.max(np.abs(np.round(z_today_raw, 2)), axis=2), 2), 0.0)

        lb_start = t - EWMA_LOOKBACK_DAYS + 1
        z_seq = np.zeros((n_s, n_p, EWMA_LOOKBACK_DAYS, n_v), dtype=np.float64)
        for k_idx, d in enumerate(range(lb_start, t + 1)):
            if d < 0:
                continue
            z_seq[:, :, k_idx, :] = z_today_raw if d == t else _z(vals_hist[:, :, d, :], mu, sd, active_v)

        s_state = z_seq[:, :, 0, :].copy()
        for k_idx in range(1, EWMA_LOOKBACK_DAYS):
            s_state = EWMA_LAMBDA * z_seq[:, :, k_idx, :] + (1.0 - EWMA_LAMBDA) * s_state
        smoothed_v = np.where(gate_ok[:, :, None], np.round(s_state / ewma_sigma, 4), 0.0)
        tz = np.where(gate_ok, np.round(np.max(np.abs(smoothed_v), axis=2), 4), 0.0)

        tr = np.zeros((n_s, n_p), dtype=np.int8)
        tr = np.where(tz >= L2_TIER_THRESHOLDS["Moderate"], TIER_RANK["Moderate"], tr)
        tr = np.where(tz >= L2_TIER_THRESHOLDS["High"], TIER_RANK["High"], tr)
        tr = np.where(tz >= L2_TIER_THRESHOLDS["Critical"], TIER_RANK["Critical"], tr)
        tr = np.where(gate_ok & (td_max >= L2_TIER_THRESHOLDS["Critical"]), TIER_RANK["Critical"], tr)
        tr = np.where(gate_ok, tr, 0)

        t_star[:, :, t] = tz
        tiers[:, :, t] = tr

    return tiers, t_star


def diagnose_mad_zero_and_ratios(design_data: CohortData) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Compute MAD = 0 fractions per vital/seed/length and 1.4826*MAD / sample SD distributions."""
    pid_to_idx = {int(pid): i for i, pid in enumerate(design_data.persona_ids)}
    stable_idx = [pid_to_idx[pid] for pid in STABLE_PIDS]
    vals_stable = design_data.vals[:, stable_idx, :, :]  # (30, 10, 75, 6)
    n_s, n_p, _, _ = vals_stable.shape

    length_specs = [
        ("7d (t=7)", [7]),
        ("14d (t=14)", [14]),
        ("7-14d (t=7..14)", list(range(7, 15))),
        ("21d (t=21)", [21]),
        ("28d (t=28..74)", list(range(28, 75))),
        ("28d (t=28 only)", [28]),
    ]

    mad0_rows: List[Dict[str, Any]] = []
    ratio_rows: List[Dict[str, Any]] = []

    for len_label, t_list in length_specs:
        # Collect per-seed per-vital MAD == 0 fractions and ratios
        mad0_by_sv = np.zeros((n_s, 6), dtype=np.float64)
        ratios_by_v: List[List[np.ndarray]] = [[] for _ in range(6)]
        mad0_count_by_v = np.zeros(6, dtype=np.int64)
        total_by_v = np.zeros(6, dtype=np.int64)

        for t in t_list:
            w_start = max(0, t - MATURE_WINDOW_DAYS)
            w = vals_stable[:, :, w_start:t, :]  # (30, 10, L, 6)
            med = np.median(w, axis=2)
            mad = np.median(np.abs(w - med[:, :, None, :]), axis=2)
            sd = np.std(w, axis=2, ddof=1)
            mad_zero = mad == 0.0  # (30, 10, 6)
            for vi in range(6):
                mad0_by_sv[:, vi] += mad_zero[:, :, vi].sum(axis=1)
                mad0_count_by_v[vi] += int(mad_zero[:, :, vi].sum())
                total_by_v[vi] += n_s * n_p
                sd_v = sd[:, :, vi].ravel()
                mad_v = mad[:, :, vi].ravel()
                mask = sd_v > 0.0
                if np.any(mask):
                    ratios_by_v[vi].append(1.4826 * mad_v[mask] / sd_v[mask])

        n_per_seed = n_p * len(t_list)
        for vi, vname in enumerate(TRACKED_VITALS):
            seed_fracs = mad0_by_sv[:, vi] / float(n_per_seed)
            mad0_rows.append(
                {
                    "Window": len_label,
                    "Vital": vname,
                    "Total_Windows": int(total_by_v[vi]),
                    "MAD_Zero_Count": int(mad0_count_by_v[vi]),
                    "MAD_Zero_Frac": round(float(mad0_count_by_v[vi] / total_by_v[vi]), 6),
                    "Seed_Min_Frac": round(float(np.min(seed_fracs)), 6),
                    "Seed_Max_Frac": round(float(np.max(seed_fracs)), 6),
                    "Seeds_With_Any_MAD0": int(np.sum(mad0_by_sv[:, vi] > 0)),
                }
            )
            r_all = np.concatenate(ratios_by_v[vi]) if ratios_by_v[vi] else np.array([], dtype=np.float64)
            ratio_rows.append(
                {
                    "Window": len_label,
                    "Vital": vname,
                    "N": int(r_all.size),
                    "Mean": round(float(np.mean(r_all)), 4),
                    "SD": round(float(np.std(r_all, ddof=1)), 4),
                    "Min": round(float(np.min(r_all)), 4),
                    "P05": round(float(np.percentile(r_all, 5)), 4),
                    "P25": round(float(np.percentile(r_all, 25)), 4),
                    "Median": round(float(np.percentile(r_all, 50)), 4),
                    "P75": round(float(np.percentile(r_all, 75)), 4),
                    "P95": round(float(np.percentile(r_all, 95)), 4),
                    "Max": round(float(np.max(r_all)), 4),
                    "Frac_Below_0.5": round(float(np.mean(r_all < 0.5)), 4),
                }
            )

    return pd.DataFrame(mad0_rows), pd.DataFrame(ratio_rows)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    design_all = load_or_build_cohort(DESIGN_SEEDS, range(1, 25), cache_name="design_201_230")
    n_tune = len(TUNE_SEEDS)
    tune_data = CohortData(
        seeds=design_all.seeds[:n_tune],
        persona_ids=design_all.persona_ids,
        categories=design_all.categories,
        vals=design_all.vals[:n_tune],
        labels=design_all.labels[:n_tune],
        l1_tiers=design_all.l1_tiers[:n_tune],
        l1_scores=design_all.l1_scores[:n_tune],
        scored_mask=design_all.scored_mask[:n_tune],
        history_present=design_all.history_present[:n_tune],
        eval_start=design_all.eval_start,
        total_days=design_all.total_days,
    )
    val_data = CohortData(
        seeds=design_all.seeds[n_tune:],
        persona_ids=design_all.persona_ids,
        categories=design_all.categories,
        vals=design_all.vals[n_tune:],
        labels=design_all.labels[n_tune:],
        l1_tiers=design_all.l1_tiers[n_tune:],
        l1_scores=design_all.l1_scores[n_tune:],
        scored_mask=design_all.scored_mask[n_tune:],
        history_present=design_all.history_present[n_tune:],
        eval_start=design_all.eval_start,
        total_days=design_all.total_days,
    )

    c_trim, c_win = exact_normal_consistency_factors(0.10)
    print(f"Exact Gaussian consistency factors (alpha=0.10): c_trim={c_trim:.6f}, c_win={c_win:.6f}")

    # 1. MAD = 0 fraction & 1.4826*MAD / sample SD distribution
    df_mad0, df_ratio = diagnose_mad_zero_and_ratios(design_all)
    df_mad0.to_csv(os.path.join(OUT_DIR, "v3_task2_mad0_by_vital_length_design.csv"), index=False)
    df_ratio.to_csv(os.path.join(OUT_DIR, "v3_task2_mad_sd_ratio_design.csv"), index=False)

    print("\n--- Task 2.1a: MAD = 0 Fractions on Stable Personas (1, 6-9, 16-18, 21, 22; Seeds 201-230) ---")
    print(df_mad0.to_string(index=False))
    print("\n--- Task 2.1b: Distribution of (1.4826 * MAD) / Sample SD by Baseline Length ---")
    print(df_ratio[df_ratio["Window"].isin(["7d (t=7)", "14d (t=14)", "21d (t=21)", "28d (t=28..74)"])].to_string(index=False))

    # 2. Stable-persona false-alert comparison across all 5 estimators
    pid_to_idx = {int(pid): i for i, pid in enumerate(design_all.persona_ids)}
    stable_idx = [pid_to_idx[pid] for pid in STABLE_PIDS]
    stable_data = CohortData(
        seeds=design_all.seeds,
        persona_ids=design_all.persona_ids[stable_idx],
        categories=design_all.categories[stable_idx],
        vals=design_all.vals[:, stable_idx, :, :],
        labels=design_all.labels[:, stable_idx, :],
        l1_tiers=design_all.l1_tiers[:, stable_idx, :],
        l1_scores=design_all.l1_scores[:, stable_idx, :],
        scored_mask=design_all.scored_mask[:, stable_idx, :],
        history_present=design_all.history_present[:, stable_idx, :],
        eval_start=design_all.eval_start,
        total_days=design_all.total_days,
    )

    estimators = [
        ("Sample SD (v2)", "sample_sd"),
        ("MAD * 1.4826", "mad_raw"),
        ("MAD floor (0.5*SD)", "mad_floor05"),
        ("Trimmed10 (exact corr)", "trimmed10_corr"),
        ("Winsorized10 (exact corr)", "winsor10_corr"),
    ]

    fa_rows: List[Dict[str, Any]] = []
    for est_label, mode in estimators:
        tiers, _ = run_ewma_with_mode(stable_data, mode=mode, c_trim=c_trim, c_win=c_win)
        for lvl, rnk in (("Moderate+", 1), ("High+", 2)):
            mask_eval = stable_data.scored_mask[:, :, stable_data.eval_start :]
            alerts = (tiers[:, :, stable_data.eval_start :] >= rnk) & mask_eval
            fa_per_seed = (alerts.sum(axis=(1, 2)) / mask_eval.sum(axis=(1, 2))) * 7.0
            fa_rows.append(
                {
                    "Estimator": est_label,
                    "Threshold": lvl,
                    "Stable_FA_wk_mean": round(float(np.mean(fa_per_seed)), 4),
                    "Stable_FA_wk_sd": round(float(np.std(fa_per_seed, ddof=1)), 4),
                    "Stable_Spec": round(float(1.0 - np.mean(fa_per_seed) / 7.0), 4),
                }
            )
    df_stable_fa = pd.DataFrame(fa_rows)
    df_stable_fa.to_csv(os.path.join(OUT_DIR, "v3_task2_stable_fa_comparison_design.csv"), index=False)
    print("\n--- Task 2.2: Stable-Persona False-Alert Comparison (Seeds 201-230, Personas 1,6-9,16-18,21,22) ---")
    print(df_stable_fa.to_string(index=False))

    # 3. Re-run A2 ablation on ALL Personas 1-24 under Integrity Rule 3 (Tune 201-215, Validate 216-230)
    b_t_tiers, b_t_sc = run_ewma_with_mode(tune_data, mode="sample_sd", c_trim=c_trim, c_win=c_win)
    ref_v2 = l2_variant(tune_data, L2Spec(name="Layer 2 v2", mode="ewma"))
    assert np.array_equal(b_t_tiers, ref_v2["tiers"]), "Exact Sample SD parity check failed!"
    assert np.allclose(b_t_sc, ref_v2["t_star"]), "Exact Sample SD score parity check failed!"
    b_v_tiers, b_v_sc = run_ewma_with_mode(val_data, mode="sample_sd", c_trim=c_trim, c_win=c_win)
    ds_t_l2_b, _ = evaluate_arm(tune_data, b_t_tiers, b_t_sc, "Sample SD (v2)")
    ds_v_l2_b, _ = evaluate_arm(val_data, b_v_tiers, b_v_sc, "Sample SD (v2)")
    ds_t_hyb_b, _ = evaluate_arm(
        tune_data, np.maximum(tune_data.l1_tiers, b_t_tiers),
        tune_data.l1_scores + np.maximum(0.0, b_t_sc - 1.0) * 2.0, "Hybrid v2"
    )
    ds_v_hyb_b, _ = evaluate_arm(
        val_data, np.maximum(val_data.l1_tiers, b_v_tiers),
        val_data.l1_scores + np.maximum(0.0, b_v_sc - 1.0) * 2.0, "Hybrid v2"
    )

    abl_rows: List[Dict[str, Any]] = []
    for est_label, mode in estimators[1:]:
        ct_tiers, ct_sc = run_ewma_with_mode(tune_data, mode=mode, c_trim=c_trim, c_win=c_win)
        cv_tiers, cv_sc = run_ewma_with_mode(val_data, mode=mode, c_trim=c_trim, c_win=c_win)

        ds_t_l2, _ = evaluate_arm(tune_data, ct_tiers, ct_sc, est_label)
        ds_v_l2, _ = evaluate_arm(val_data, cv_tiers, cv_sc, est_label)
        ds_t_hyb, _ = evaluate_arm(
            tune_data, np.maximum(tune_data.l1_tiers, ct_tiers),
            tune_data.l1_scores + np.maximum(0.0, ct_sc - 1.0) * 2.0, f"Hybrid {est_label}"
        )
        ds_v_hyb, _ = evaluate_arm(
            val_data, np.maximum(val_data.l1_tiers, cv_tiers),
            val_data.l1_scores + np.maximum(0.0, cv_sc - 1.0) * 2.0, f"Hybrid {est_label}"
        )

        for arm_type, dt_c, dv_c, dt_b, dv_b in [
            ("L2", ds_t_l2, ds_v_l2, ds_t_l2_b, ds_v_l2_b),
            ("Hybrid", ds_t_hyb, ds_v_hyb, ds_t_hyb_b, ds_v_hyb_b),
        ]:
            th = check_rule3_level(dt_c, dt_b, "High+")
            tm = check_rule3_level(dt_c, dt_b, "Moderate+")
            vh = check_rule3_level(dv_c, dv_b, "High+")
            vm = check_rule3_level(dv_c, dv_b, "Moderate+")
            strict_pass = th["passes"] and tm["passes"] and vh["passes"] and vm["passes"]
            for half_name, rh, rm in [("Tune (201-215)", th, tm), ("Validate (216-230)", vh, vm)]:
                abl_rows.append(
                    {
                        "Estimator": est_label,
                        "Arm": arm_type,
                        "Half": half_name,
                        "High_Sens": round(rh["sens"], 4),
                        "High_FA_wk": round(rh["fa"], 4),
                        "High_dSens_pt": round(rh["delta_sens_pts"], 2),
                        "High_dFA_pct": round(rh["rel_fa_pct"], 1),
                        "Mod_Sens": round(rm["sens"], 4),
                        "Mod_FA_wk": round(rm["fa"], 4),
                        "Mod_dSens_pt": round(rm["delta_sens_pts"], 2),
                        "Mod_dFA_pct": round(rm["rel_fa_pct"], 1),
                        "Joint_Rule3_Pass": strict_pass,
                    }
                )
    df_abl = pd.DataFrame(abl_rows)
    df_abl.to_csv(os.path.join(OUT_DIR, "v3_task2_a2_ablation_corrected_design.csv"), index=False)
    print("\n--- Task 2.3: Corrected A2 Ablation Under Integrity Rule 3 (Personas 1-24, Seeds 201-230) ---")
    print(df_abl.to_string(index=False))


if __name__ == "__main__":
    main()
