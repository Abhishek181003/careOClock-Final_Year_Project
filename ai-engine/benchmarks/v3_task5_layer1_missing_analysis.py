# Directory - ai-engine/benchmarks/v3_task5_layer1_missing_analysis.py

"""Task 5: Diagnose why Layer 1 raises more false alerts when vitals are missing (Design Seeds 201-230).

Tests the hypothesis that proportional tier thresholds (`get_tier_thresholds(max_possible_news2)`
scaling with measured NEWS2 parameters) cause High+ false alerts to rise under per-vital
missingness, alongside examining k=2 additive device noise on stable baselines.

Evaluates strictly on Design Seeds 201-230 across all non-event / stable personas
(both strict stable cohort P1,2,6-9,16-18,21,22 and stable pre-event periods of P1-24).
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List

import numpy as np
import pandas as pd

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.scoring.constants import TRACKED_VITALS  # noqa: E402
from app.scoring.home_news import (  # noqa: E402
    classify_tier,
    compute_home_news,
    get_tier_thresholds,
    score_adherence,
    score_hypertension,
    score_symptoms,
)
from benchmarks.cohort_ext import apply_stress_wrappers, generate_extended_persona  # noqa: E402

DESIGN_SEEDS = list(range(201, 231))
STABLE_PIDS = (1, 2, 6, 7, 8, 9, 16, 17, 18, 21, 22)
OUT_DIR = os.path.join(os.path.dirname(__file__), "results", "chapter")


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)

    # 1. Layer 1 tier thresholds for each count
    print("=" * 80)
    print("TASK 5: LAYER 1 HIGH+ FALSE ALERTS VS MISSING VITALS & PROPORTIONAL THRESHOLDS")
    print("Design Seeds 201-230; Stable Personas (1, 2, 6-9, 16-18, 21, 22)")
    print("=" * 80)

    thr_rows = []
    for k_news2 in range(0, 6):
        max_pts = k_news2 * 3
        m_min, h_min, c_min = get_tier_thresholds(max_pts)
        thr_rows.append(
            {
                "NEWS2_Vitals_Present": k_news2,
                "Max_Possible_NEWS2": max_pts,
                "Moderate_Min": m_min,
                "High_Min": h_min,
                "Critical_Min": c_min,
            }
        )
    df_thr = pd.DataFrame(thr_rows)
    print("\n--- Layer 1 Proportional Tier Thresholds (get_tier_thresholds) ---")
    print(df_thr.to_string(index=False))

    # 2. Simulate stable personas under clean, p_vital_missing=0.30, and noise_k=2.0
    # Track exact counts stratified by:
    #  (a) tracked vitals present k in 1..6 (among SBP, DBP, HR, SpO2, Temp, RR)
    #  (b) NEWS2 parameters present k_news2 in 0..5
    #  (c) counterfactual tier with fixed (1, 4, 6) full-panel NEWS2 thresholds vs proportional
    records: List[Dict[str, Any]] = []
    cond_specs = [
        ("Clean (p=0, k=0)", 0.0, 0.0),
        ("Per-vital missing (p=0.3)", 0.30, 0.0),
        ("Device noise (k=2)", 0.0, 2.0),
    ]

    for cond_name, p_vit, nk in cond_specs:
        for seed in DESIGN_SEEDS:
            for pid in STABLE_PIDS:
                rl, lb = generate_extended_persona(pid, seed, total_days=75)
                sr, _, sm, _ = apply_stress_wrappers(
                    rl, lb, pid, seed, p_day_missing=0.0, p_vital_missing=p_vit, noise_k=nk
                )
                for t in range(7, 75):
                    if not sm[t] or sr[t] is None:
                        continue
                    r = sr[t]
                    n_tracked = sum(1 for attr in TRACKED_VITALS if getattr(r, attr) is not None)
                    res = compute_home_news(r)
                    k_news2 = int(res.data_completeness["parameters_present"])
                    is_high_prop = int(res.layer1_tier in ("High", "Critical"))
                    is_mod_prop = int(res.layer1_tier in ("Moderate", "High", "Critical"))

                    # Counterfactual with fixed 5-vital full thresholds (1, 4, 6), keeping escalators/care rules unchanged
                    htn_pts, htn_urg, _ = score_hypertension(r.systolic_bp, r.diastolic_bp)
                    sym_pts, sym_esc = score_symptoms(r.symptom_flags)
                    adh_pts, _ = score_adherence(r.adherence_rate_7d)
                    care_esc = list(res.escalators_triggered)
                    care_esc = [e for e in care_esc if not e.startswith("news2_red_flag_")]
                    care_sub = htn_pts + sym_pts + adh_pts
                    fixed_tier = classify_tier(res.news2_subtotal, 15, res.red_flag_triggered, care_esc, care_sub)
                    is_high_fixed = int(fixed_tier in ("High", "Critical"))

                    records.append(
                        {
                            "Condition": cond_name,
                            "seed": seed,
                            "pid": pid,
                            "n_tracked_vitals": n_tracked,
                            "n_news2_vitals": k_news2,
                            "high_prop": is_high_prop,
                            "mod_prop": is_mod_prop,
                            "high_fixed": is_high_fixed,
                            "red_flag": int(res.red_flag_triggered),
                            "htn_urg": int(htn_urg),
                            "news2_sub": int(res.news2_subtotal),
                        }
                    )

    df_rec = pd.DataFrame(records)

    # Summary by Condition: proportional vs fixed counterfactual
    cond_rows = []
    for cond_name, _, _ in cond_specs:
        sub = df_rec[df_rec["Condition"] == cond_name]
        cond_rows.append(
            {
                "Condition": cond_name,
                "Days": int(len(sub)),
                "High_Prop_FA_wk": round(float(sub["high_prop"].mean() * 7.0), 4),
                "High_Fixed15_FA_wk": round(float(sub["high_fixed"].mean() * 7.0), 4),
                "Mod_Prop_FA_wk": round(float(sub["mod_prop"].mean() * 7.0), 4),
                "RedFlag_Rate_wk": round(float(sub["red_flag"].mean() * 7.0), 4),
                "HTN_Urgency_wk": round(float(sub["htn_urg"].mean() * 7.0), 4),
            }
        )
    df_cond = pd.DataFrame(cond_rows)
    print("\n--- Overall Layer 1 Stable-Persona FA/wk: Proportional vs Fixed Full-Panel Thresholds ---")
    print(df_cond.to_string(index=False))

    # Breakdown by number of tracked vitals present (1..6) under p_vital_missing=0.30
    sub_miss = df_rec[df_rec["Condition"] == "Per-vital missing (p=0.3)"]
    by_tracked = []
    for k in range(1, 7):
        sk = sub_miss[sub_miss["n_tracked_vitals"] == k]
        # Note max_possible_news2 can be k*3 (if DBP missing when k<=5) or (k-1)*3 (if DBP present)
        # Report weighted threshold range & exact NEWS2 High+ FA/wk
        thr_range = (
            f"high>={get_tier_thresholds(min(k, 5) * 3)[1]}"
            if k == 6
            else f"high>={get_tier_thresholds((k - 1) * 3)[1]} or >={get_tier_thresholds(min(k, 5) * 3)[1]}"
        )
        by_tracked.append(
            {
                "Tracked_Vitals_Present": k,
                "Layer1_High_Threshold_Rule": thr_range,
                "Days": int(len(sk)),
                "Share_pct": round(float(len(sk) / len(sub_miss) * 100.0), 2),
                "High_Prop_FA_wk": round(float(sk["high_prop"].mean() * 7.0), 4) if len(sk) > 0 else np.nan,
                "High_Fixed15_FA_wk": round(float(sk["high_fixed"].mean() * 7.0), 4) if len(sk) > 0 else np.nan,
                "High_Prop_pct": round(float(sk["high_prop"].mean() * 100.0), 3) if len(sk) > 0 else np.nan,
            }
        )
    df_tracked = pd.DataFrame(by_tracked)
    print("\n--- Layer 1 High+ False-Alert Rate by Tracked Vitals Present (1-6) under p_vital_missing=0.3 ---")
    print(df_tracked.to_string(index=False))

    # Breakdown by exact NEWS2 parameters present (0..5) under p_vital_missing=0.30
    by_news2 = []
    for k in range(0, 6):
        sk = sub_miss[sub_miss["n_news2_vitals"] == k]
        m_min, h_min, c_min = get_tier_thresholds(k * 3)
        by_news2.append(
            {
                "NEWS2_Params_Present": k,
                "Max_Possible_NEWS2": k * 3,
                "Thresholds_Mod_High_Crit": f"{m_min} / {h_min} / {c_min}",
                "Days": int(len(sk)),
                "High_Prop_FA_wk": round(float(sk["high_prop"].mean() * 7.0), 4) if len(sk) > 0 else np.nan,
                "High_Fixed15_FA_wk": round(float(sk["high_fixed"].mean() * 7.0), 4) if len(sk) > 0 else np.nan,
                "RedFlag_FA_wk": round(float(sk["red_flag"].mean() * 7.0), 4) if len(sk) > 0 else np.nan,
            }
        )
    df_news2 = pd.DataFrame(by_news2)
    print("\n--- Layer 1 High+ False-Alert Rate by Exact NEWS2 Parameters Present (0-5) under p_vital_missing=0.3 ---")
    print(df_news2.to_string(index=False))

    df_cond.to_csv(os.path.join(OUT_DIR, "v3_task5_layer1_missing_summary_design.csv"), index=False)
    df_tracked.to_csv(os.path.join(OUT_DIR, "v3_task5_layer1_by_tracked_vitals_design.csv"), index=False)
    df_news2.to_csv(os.path.join(OUT_DIR, "v3_task5_layer1_by_news2_count_design.csv"), index=False)


if __name__ == "__main__":
    main()
