# Directory - ai-engine/benchmarks/v3_task3_drift_control.py

"""Task 3: Zero-slope control for drift sweep (post-hoc control, same frozen model, seeds 401-430).

Uses the exact frozen Layer 2 v2 model, FREEZE.json fuzzy comparator hyperparameters,
and generate_drift_rate_sweep_persona(0.0, seed) (days 41-55 labeled as event window,
matching final_stress_drift_sweep.csv bit-for-bit on baseline Persona 1 stream).
Also evaluates the empirical probability of >=1 false alert over a 16-day window (days 41-56)
on the no-drift slope=0 trajectory.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List

import numpy as np
import pandas as pd

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.scoring.constants import TRACKED_VITALS  # noqa: E402
from app.scoring.home_news import compute_home_news  # noqa: E402
from benchmarks.cohort_ext import generate_drift_rate_sweep_persona  # noqa: E402
from benchmarks.fast_eval import (  # noqa: E402
    CohortData,
    L2Spec,
    TIER_RANK,
    evaluate_arm,
    l2_variant,
)

FINAL_SEEDS = list(range(401, 431))
CHAPTER_DIR = os.path.join(os.path.dirname(__file__), "results", "chapter")
FREEZE_PATH = os.path.join(ROOT_DIR, "FREEZE.json")


def main() -> None:
    with open(FREEZE_PATH, encoding="utf-8") as f:
        freeze = json.load(f)
    fuzzy_params = freeze["fuzzy_comparator_hyperparameters"]

    # Generate slope = 0.0 cohort across final seeds 401-430 (same 75-day Persona 1 baseline & window)
    n_s, n_t = len(FINAL_SEEDS), 75
    vals = np.full((n_s, 1, n_t, 6), np.nan, dtype=np.float64)
    labels = np.zeros((n_s, 1, n_t), dtype=np.int8)
    l1_t = np.zeros((n_s, 1, n_t), dtype=np.int8)
    l1_s = np.zeros((n_s, 1, n_t), dtype=np.float64)
    sm = np.zeros((n_s, 1, n_t), dtype=bool)
    sm[:, :, 7:] = True
    hp = np.ones((n_s, 1, n_t), dtype=bool)

    for si, s in enumerate(FINAL_SEEDS):
        rl, lb = generate_drift_rate_sweep_persona(0.0, int(s))
        labels[si, 0] = np.asarray(lb, dtype=np.int8)
        for t_idx, r in enumerate(rl):
            for vi, attr in enumerate(TRACKED_VITALS):
                vals[si, 0, t_idx, vi] = float(getattr(r, attr))
            res1 = compute_home_news(r)
            l1_t[si, 0, t_idx] = TIER_RANK[res1.layer1_tier]
            l1_s[si, 0, t_idx] = float(res1.news2_subtotal) + (3.0 if res1.red_flag_triggered else 0.0)

    d_zero = CohortData(
        seeds=np.asarray(FINAL_SEEDS, dtype=int),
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

    out_v1 = l2_variant(d_zero, L2Spec(name="Layer 2 v1", mode="v1", baseline_mode="v1_rounded"))
    out_v2 = l2_variant(d_zero, L2Spec(name="Layer 2 v2", mode="ewma"))
    out_fz = l2_variant(d_zero, L2Spec(name="Fuzzy_Tuned", mode="fuzzy", fuzzy_params=fuzzy_params))

    arm_outputs = [
        ("Layer 1", d_zero.l1_tiers, d_zero.l1_scores),
        ("Layer 2 v1", out_v1["tiers"], out_v1["t_star"]),
        ("Layer 2 v2", out_v2["tiers"], out_v2["t_star"]),
        ("Hybrid v2", np.maximum(d_zero.l1_tiers, out_v2["tiers"]), d_zero.l1_scores + np.maximum(0.0, out_v2["t_star"] - 1.0) * 2.0),
        ("Fuzzy_Tuned", out_fz["tiers"], out_fz["t_star"]),
    ]

    ctrl_rows: List[Dict[str, Any]] = []
    # Note: labels == 1 on days 41..55 (indices 40..54, 15 days) matching generate_drift_rate_sweep_persona;
    # we also evaluate empirical >=1 FA over the 16-day window days 41..56 (indices 40..55).
    for arm_name, t_arr, s_arr in arm_outputs:
        _, dsum = evaluate_arm(d_zero, t_arr, s_arr, arm_name, include_auroc=False)
        for lvl, thr_r in (("Moderate+", 1), ("High+", 2)):
            row = dsum[dsum["Threshold"] == lvl].iloc[0]
            # Empirical 16-day no-drift window [40:56] (days 41-56) across 30 seeds
            win16_alerts = (t_arr[:, 0, 40:56] >= thr_r)
            p_ge1_16d_emp = float(np.mean(np.any(win16_alerts, axis=1)))
            day_alert_16d = float(np.mean(win16_alerts))
            daily_fa = float(row["alerts_per_week_mean"]) / 7.0
            p_ge1_16d_iid = float(1.0 - (1.0 - daily_fa) ** 16)
            ctrl_rows.append(
                {
                    "slope_sbp_per_day": 0.0,
                    "slope_hr_per_day": 0.0,
                    "Threshold": lvl,
                    "Arm": arm_name,
                    "day_sens": float(row["sensitivity_mean"]),
                    "ep_det_rate": float(row["ep_detection_rate_mean"]),
                    "ep_missed_seeds": int(row["ep_missed_total"]),
                    "lead_time_all_days": float(row["ep_lead_time_days_mean"]),
                    "lead_time_det_days": float(row["ep_lead_time_detected_days_mean"]),
                    "fa_per_week": float(row["alerts_per_week_mean"]),
                    "p_ge1_fa_15d_window": float(row["ep_detection_rate_mean"]),
                    "p_ge1_fa_16d_emp": round(p_ge1_16d_emp, 4),
                    "p_ge1_fa_16d_iid": round(p_ge1_16d_iid, 4),
                    "day_alert_16d_emp": round(day_alert_16d, 4),
                }
            )

    df_ctrl = pd.DataFrame(ctrl_rows)

    # Read frozen drift sweep (do not modify it) and normalize display labels v2/v3 -> v2
    df_sweep = pd.read_csv(os.path.join(CHAPTER_DIR, "final_stress_drift_sweep.csv"))
    df_sweep["Arm"] = df_sweep["Arm"].replace({"Layer 2 v2/v3": "Layer 2 v2", "Hybrid v2/v3": "Hybrid v2"})

    # Compute P(>=1 FA in 16d) from slope 0 control row per (Threshold, Arm)
    ctrl_lookup = {(r["Threshold"], r["Arm"]): r for _, r in df_ctrl.iterrows()}
    combined_rows: List[Dict[str, Any]] = []

    for _, r in df_ctrl.iterrows():
        rec = dict(r)
        rec["excess_day_sens"] = 0.0
        rec["excess_ep_det_rate"] = 0.0
        rec["provenance"] = "post-hoc control, same frozen model (seeds 401-430)"
        combined_rows.append(rec)

    for _, r in df_sweep.iterrows():
        c = ctrl_lookup[(r["Threshold"], r["Arm"])]
        rec = dict(r)
        rec["p_ge1_fa_15d_window"] = c["p_ge1_fa_15d_window"]
        rec["p_ge1_fa_16d_emp"] = c["p_ge1_fa_16d_emp"]
        rec["p_ge1_fa_16d_iid"] = c["p_ge1_fa_16d_iid"]
        rec["day_alert_16d_emp"] = c["day_alert_16d_emp"]
        rec["excess_day_sens"] = round(float(r["day_sens"]) - c["day_sens"], 4)
        rec["excess_ep_det_rate"] = round(float(r["ep_det_rate"]) - c["ep_det_rate"], 4)
        rec["provenance"] = "post-hoc control, same frozen model (seeds 401-430)"
        combined_rows.append(rec)

    df_out = pd.DataFrame(combined_rows)
    out_csv = os.path.join(CHAPTER_DIR, "final_stress_drift_sweep_control_posthoc.csv")
    df_out.to_csv(out_csv, index=False)

    print("=" * 80)
    print("TASK 3: ZERO-SLOPE DRIFT SWEEP CONTROL (POST-HOC CONTROL, SAME FROZEN MODEL)")
    print("Seeds 401-430; window matches generate_drift_rate_sweep_persona (days 41-55, 15d)")
    print("Plus 16-day no-drift false-alert probability across days 41-56")
    print("=" * 80)

    print("\n--- Zero-Slope Control Row (slope_sbp = 0.0) ---")
    print(
        df_ctrl[
            ["Threshold", "Arm", "day_sens", "ep_det_rate", "fa_per_week", "p_ge1_fa_16d_emp", "p_ge1_fa_16d_iid"]
        ].to_string(index=False)
    )

    print("\n--- Excess Detection Table (slope - slope 0) ---")
    for lvl in ("Moderate+", "High+"):
        print(f"\n[{lvl}]")
        sub = df_out[df_out["Threshold"] == lvl][
            ["slope_sbp_per_day", "Arm", "day_sens", "excess_day_sens", "ep_det_rate", "excess_ep_det_rate"]
        ]
        print(sub.to_string(index=False))

    print("\n--- Smallest SBP Slope Reaching Excess Day-Level Detection >= +20.0 pt (0.20) ---")
    for arm_name in ("Layer 1", "Layer 2 v1", "Layer 2 v2", "Hybrid v2", "Fuzzy_Tuned"):
        for lvl in ("Moderate+", "High+"):
            sub = df_out[(df_out["Arm"] == arm_name) & (df_out["Threshold"] == lvl) & (df_out["slope_sbp_per_day"] > 0)].sort_values("slope_sbp_per_day")
            hit = sub[sub["excess_day_sens"] >= 0.20 - 1e-12]
            sl_min = float(hit.iloc[0]["slope_sbp_per_day"]) if len(hit) > 0 else None
            ex_val = float(hit.iloc[0]["excess_day_sens"]) if len(hit) > 0 else np.nan
            print(f"  {arm_name:14s} {lvl:9s}: min_slope_excess>=0.20 = {sl_min} (excess={ex_val:.4f})")

    print(f"\nWrote {out_csv}")


if __name__ == "__main__":
    main()
