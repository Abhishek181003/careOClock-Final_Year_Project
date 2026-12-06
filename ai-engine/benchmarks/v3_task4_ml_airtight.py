# Directory - ai-engine/benchmarks/v3_task4_ml_airtight.py

"""Task 4: Airtight ML Baseline Comparison (Offset vs. Rank-Only `-score_samples`).

Evaluates strictly on Design Seeds 201-230 (Personas 1-24):
- Calibrates matched-burden thresholds (0.5 and 1.0 FA/week) on Tune half (201-215)
  and evaluates out-of-sample on Validate half (216-230), matching the non-leaky
  Phase 5 protocol without touching final seeds 401-430 or existing result files.
- Reuses cached offset scores from `ml_design_201_230.npz` across all 24 grid configs.
- Computes raw `-score_samples(x_today)` rank-only scores (no per-(patient,day) `offset_c`)
  for every IF, IF-window, LOF, and LOF-window hyperparameter setting (`n in {50,100}`, `k in {10,20}`).
- Produces `v3_task4_ml_rank_grid_design.csv` and `v3_task4_best_ml_per_family_matched_burden.csv`.
"""

from __future__ import annotations

import os
import sys
import time
import warnings
from typing import Any, Dict, List

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from benchmarks.fast_eval import (  # noqa: E402
    CACHE_DIR,
    L2Spec,
    l2_variant,
    load_or_build_cohort,
)
from benchmarks.v3_ml_baselines import (  # noqa: E402
    TUNE_SEEDS,
    VAL_SEEDS,
    matched_burden_metrics,
    run_ml_configs,
)

CHAPTER_DIR = os.path.join(os.path.dirname(__file__), "results", "chapter")


def main() -> None:
    print("=" * 80, flush=True)
    print("TASK 4: AIRTIGHT ML BASELINE COMPARISON (OFFSET VS RANK-ONLY)", flush=True)
    print("Design seeds: Tune 201-215 -> Validate 216-230 (Personas 1-24 only)", flush=True)
    print("=" * 80, flush=True)

    tune_data = load_or_build_cohort(TUNE_SEEDS, range(1, 25), cache_name="cohort_design_tune_201_215")
    val_data = load_or_build_cohort(VAL_SEEDS, range(1, 25), cache_name="cohort_design_val_216_230")
    design_all = load_or_build_cohort(TUNE_SEEDS + VAL_SEEDS, range(1, 25), cache_name="cohort_design_all_201_230")
    n_tune = len(TUNE_SEEDS)

    # 1. Load cached 24 offset configs
    offset_cache_path = os.path.join(CACHE_DIR, "ml_design_201_230.npz")
    if not os.path.exists(offset_cache_path):
        raise FileNotFoundError(f"Expected cached offset grid at {offset_cache_path}")
    npz_off = np.load(offset_cache_path, allow_pickle=False)

    offset_configs: List[Dict[str, Any]] = []
    for win_flag, prefix in [(False, "std"), (True, "win")]:
        fam_if = "IF-window" if win_flag else "IF"
        fam_lof = "LOF-window" if win_flag else "LOF"
        for cont in (0.02, 0.05, 0.10):
            for n_est in (50, 100):
                offset_configs.append({
                    "name": f"IF_{prefix}_c{cont}_n{n_est}",
                    "family": fam_if,
                    "form": "offset",
                    "param": f"c={cont},n={n_est}",
                })
            for k_nb in (10, 20):
                offset_configs.append({
                    "name": f"LOF_{prefix}_c{cont}_k{k_nb}",
                    "family": fam_lof,
                    "form": "offset",
                    "param": f"c={cont},k={k_nb}",
                })

    # 2. Compute or load the 8 rank-only configs (-score_samples, zero per-day offset_c)
    rank_configs: List[Dict[str, Any]] = []
    for win_flag, prefix in [(False, "std"), (True, "win")]:
        fam_if = "IF-window" if win_flag else "IF"
        fam_lof = "LOF-window" if win_flag else "LOF"
        for n_est in (50, 100):
            rank_configs.append({
                "name": f"IF_{prefix}_rank_n{n_est}",
                "algo": "IF",
                "window": win_flag,
                "contamination": 0.05,
                "n_estimators": n_est,
                "rank_only": True,
                "family": fam_if,
                "form": "rank-only",
                "param": f"n={n_est}",
            })
        for k_nb in (10, 20):
            rank_configs.append({
                "name": f"LOF_{prefix}_rank_k{k_nb}",
                "algo": "LOF",
                "window": win_flag,
                "contamination": 0.05,
                "n_neighbors": k_nb,
                "rank_only": True,
                "family": fam_lof,
                "form": "rank-only",
                "param": f"k={k_nb}",
            })

    rank_cache_path = os.path.join(CACHE_DIR, "ml_design_201_230_rank_posthoc.npz")
    if os.path.exists(rank_cache_path):
        npz_rk = np.load(rank_cache_path, allow_pickle=False)
        rank_scores_map = {c["name"]: npz_rk[f"sc_{c['name']}"] for c in rank_configs}
        t_rank_sec = float(npz_rk["elapsed_sec"])
        print(f"Loaded cached rank-only ML scores ({t_rank_sec:.1f}s original runtime)", flush=True)
    else:
        cores = os.cpu_count() or 4
        workers = max(1, cores - 2)
        print(f"Computing 8 rank-only ML configs across 30 design seeds on {workers} workers...", flush=True)
        rank_scores_map, _, t_rank_sec = run_ml_configs(
            design_all, rank_configs, max_workers=workers, with_window=True, chunk_size=4, label="Task4-RankOnly"
        )
        save_dict: Dict[str, Any] = {"elapsed_sec": np.float64(t_rank_sec)}
        for c in rank_configs:
            save_dict[f"sc_{c['name']}"] = rank_scores_map[c["name"]]
        np.savez(rank_cache_path, **save_dict)
        print(f"Saved rank-only ML cache in {t_rank_sec:.1f}s -> {rank_cache_path}", flush=True)

    # 3. Assemble Tune & Validate score dictionaries for ALL ML variants + Layer 2 v2
    v2_t_out = l2_variant(tune_data, L2Spec(name="Layer 2 v2", mode="ewma"))
    v2_v_out = l2_variant(val_data, L2Spec(name="Layer 2 v2", mode="ewma"))

    tune_scores: Dict[str, np.ndarray] = {"Layer 2 v2": v2_t_out["t_star"]}
    val_scores: Dict[str, np.ndarray] = {"Layer 2 v2": v2_v_out["t_star"]}

    meta_by_name: Dict[str, Dict[str, str]] = {
        "Layer 2 v2": {"family": "Layer 2 v2", "form": "ewma", "param": "lam=0.3,lb=14"}
    }

    for c in offset_configs:
        cn = c["name"]
        sc_full = npz_off[f"sc_{cn}"]
        tune_scores[cn] = sc_full[:n_tune]
        val_scores[cn] = sc_full[n_tune:]
        meta_by_name[cn] = {"family": c["family"], "form": c["form"], "param": c["param"]}

    for c in rank_configs:
        cn = c["name"]
        sc_full = rank_scores_map[cn]
        tune_scores[cn] = sc_full[:n_tune]
        val_scores[cn] = sc_full[n_tune:]
        meta_by_name[cn] = {"family": c["family"], "form": c["form"], "param": c["param"]}

    # Also evaluate AUROC & AUPRC on Validate 216-230 for every variant
    from sklearn.metrics import average_precision_score, roc_auc_score
    m_t = tune_data.scored_mask
    y_t = tune_data.labels[m_t]
    m_v = val_data.scored_mask
    y_v = val_data.labels[m_v]

    # Calibrate on Tune (201-215), evaluate on Validate (216-230)
    df_mb = matched_burden_metrics(tune_scores, val_scores, tune_data, val_data, budgets=(0.5, 1.0))

    # Build full grid table with Tune & Val matched-burden + AUROC/AUPRC
    grid_rows: List[Dict[str, Any]] = []
    for arm in tune_scores:
        sc_t_v = tune_scores[arm][m_t]
        sc_v_v = val_scores[arm][m_v]
        val_auroc = float(roc_auc_score(y_v, sc_v_v))
        val_auprc = float(average_precision_score(y_v, sc_v_v))

        r05 = df_mb[(df_mb["Arm"] == arm) & (df_mb["Target_FA_wk"] == 0.5)].iloc[0]
        r10 = df_mb[(df_mb["Arm"] == arm) & (df_mb["Target_FA_wk"] == 1.0)].iloc[0]

        # Also record Tune in-sample matched sensitivity at Tune_tau for honest selection
        inlier_t = y_t == 0
        inl_t_sorted = np.sort(sc_t_v[inlier_t])
        tune_sens = {}
        for b in (0.5, 1.0):
            q = 1.0 - b / 7.0
            tau = float(np.quantile(inl_t_sorted, q))
            fa_gt = float(np.mean(sc_t_v[inlier_t] > tau) * 7.0)
            fa_ge = float(np.mean(sc_t_v[inlier_t] >= tau) * 7.0)
            use_ge = abs(fa_ge - b) < abs(fa_gt - b)
            al_t = (sc_t_v >= tau) if use_ge else (sc_t_v > tau)
            tune_sens[b] = float(np.mean(al_t[~inlier_t]))

        meta = meta_by_name[arm]
        grid_rows.append(
            {
                "Family": meta["family"],
                "Form": meta["form"],
                "Config": arm,
                "Params": meta["param"],
                "Val_AUROC": round(val_auroc, 4),
                "Val_AUPRC": round(val_auprc, 4),
                "Tune_Sens_0.5": round(tune_sens[0.5], 4),
                "Val_Sens_0.5": float(r05["Val_sens_at_tune_tau"]),
                "Val_FA_0.5": float(r05["Val_FA_at_tune_tau"]),
                "Val_Sens_0.5_Oracle": float(r05["Val_sens_oracle_match"]),
                "Tune_Sens_1.0": round(tune_sens[1.0], 4),
                "Val_Sens_1.0": float(r10["Val_sens_at_tune_tau"]),
                "Val_FA_1.0": float(r10["Val_FA_at_tune_tau"]),
                "Val_Sens_1.0_Oracle": float(r10["Val_sens_oracle_match"]),
            }
        )

    df_full = pd.DataFrame(grid_rows)
    out_grid = os.path.join(CHAPTER_DIR, "v3_task4_ml_rank_grid_design.csv")
    df_full.to_csv(out_grid, index=False)

    # Select Best Variant per (Family, Form) by Tune_Sens (at 0.5 / 1.0) AND mark overall family winner on Validate
    best_rows: List[Dict[str, Any]] = []
    # Include Layer 2 v2 reference row at top
    l2_ref = df_full[df_full["Family"] == "Layer 2 v2"].iloc[0].to_dict()
    l2_ref["Winner_in_Family"] = "Reference"
    best_rows.append(l2_ref)

    for fam in ("IF", "IF-window", "LOF", "LOF-window"):
        fam_candidates: List[Dict[str, Any]] = []
        for form in ("offset", "rank-only"):
            sub = df_full[(df_full["Family"] == fam) & (df_full["Form"] == form)]
            # Pick best by mean Tune matched-burden sensitivity (0.5 and 1.0 FA/wk) so selection uses zero Validate leakage
            sub = sub.assign(_score=(sub["Tune_Sens_0.5"] + sub["Tune_Sens_1.0"]) / 2.0).sort_values(
                ["_score", "Val_AUROC"], ascending=[False, False]
            )
            rec = sub.iloc[0].drop("_score").to_dict()
            fam_candidates.append(rec)

        # Compare Validate mean matched sensitivity between best offset and best rank-only in this family
        s_off = fam_candidates[0]["Val_Sens_0.5"] + fam_candidates[0]["Val_Sens_1.0"]
        s_rnk = fam_candidates[1]["Val_Sens_0.5"] + fam_candidates[1]["Val_Sens_1.0"]
        win_idx = 1 if s_rnk > s_off else 0
        for idx, rec in enumerate(fam_candidates):
            rec["Winner_in_Family"] = "WINNER" if idx == win_idx else ""
            best_rows.append(rec)

    df_best = pd.DataFrame(best_rows)
    out_best = os.path.join(CHAPTER_DIR, "v3_task4_best_ml_per_family_matched_burden.csv")
    df_best.to_csv(out_best, index=False)

    print("\n--- Full Grid (Offset & Rank-Only Variants on Design Seeds: Tune 201-215 -> Validate 216-230) ---")
    print(df_full.to_string(index=False))

    print("\n--- Best ML Variant Per Family at Matched Burden (Validate Seeds 216-230; tau calibrated on 201-215) ---")
    print(
        df_best[
            [
                "Family", "Form", "Config", "Val_AUROC", "Val_AUPRC",
                "Val_Sens_0.5", "Val_FA_0.5", "Val_Sens_1.0", "Val_FA_1.0", "Winner_in_Family",
            ]
        ].to_string(index=False)
    )


if __name__ == "__main__":
    main()
