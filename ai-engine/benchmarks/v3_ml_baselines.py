# Directory - ai-engine/benchmarks/v3_ml_baselines.py

"""Phase 5: Fair ML Baselines (Isolation Forest, LOF, and 14-Day EWMA Window Variants).

Design protocol:
- Uses ONLY design seeds 201-230 (tune half 201-215, validate half 216-230) and personas 1-24.
- Uses ProcessPoolExecutor with workers = max(1, os.cpu_count() - 2) and single-threaded
  BLAS/OpenMP inside each worker (OMP_NUM_THREADS=MKL_NUM_THREADS=OPENBLAS_NUM_THREADS=1).
- Reuses exact base tree ensembles (slicing estimators_[:50] from n_estimators=100) and exact
  contamination offset percentiles (verified 0.0 difference vs separate sklearn fit calls).
- Evaluates standard 1-day feature matrix (matching app/scoring/personalized_anomaly.py) AND
  window-feature matrix appending the 14-day EWMA-smoothed standardized vitals.
- Selects best IF, LOF, IF_Window, LOF_Window on tune half by max sensitivity subject to
  FA/wk <= Layer 2 v2's High+ FA/wk. Confirms on validate half.
- Computes matched-burden sensitivity at 0.5 and 1.0 FA/patient-week across all arms.

Note on contamination-dependent continuous score ranking (Task 4):
For each offset config c, the continuous score stored in `scores_map` is
  `-(test_score - offset_c) = -(score_samples(x_today) - percentile(train_scores, 100 * c))`
Because `offset_c` is recomputed as a per-(patient, day) training-window quantile that varies
across baseline days and contamination values c (e.g., c=0.02 vs c=0.05 vs c=0.10), adding/subtracting
`offset_c` applies a day-varying shift across `(seed, persona, day)` triples. Consequently, "default"
(c=0.05) and "tuned" (c=0.02) offset configurations rank patient-days differently when pooled
globally for AUROC, AUPRC, or matched-burden thresholding. Supporting `rank_only=True` removes
`offset_c` completely and ranks solely by raw `-score_samples(x_today)`.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import sys
import time
import warnings
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.neighbors import LocalOutlierFactor
from sklearn.preprocessing import StandardScaler

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.models.vitals import HistoricalVitalsReading, Layer2ScoringRequest  # noqa: E402
from app.scoring.constants import (  # noqa: E402
    EWMA_LAMBDA,
    EWMA_LOOKBACK_DAYS,
    MATURE_WINDOW_DAYS,
    MIN_DAYS_TO_ACTIVATE,
    RANDOM_SEED,
)
from app.scoring.personalized_anomaly import compute_personalized_anomaly  # noqa: E402
from benchmarks.cohort_config import generate_longitudinal_persona  # noqa: E402
from benchmarks.fast_eval import (  # noqa: E402
    CACHE_DIR,
    CohortData,
    L2Spec,
    evaluate_arm,
    l2_variant,
    load_or_build_cohort,
)

warnings.filterwarnings("ignore")

TUNE_SEEDS = list(range(201, 216))
VAL_SEEDS = list(range(216, 231))


def _worker_init() -> None:
    """Pin single-threaded BLAS/OpenMP inside each worker process to prevent oversubscription."""
    for env_var in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[env_var] = "1"
    try:
        from threadpoolctl import threadpool_limits
        threadpool_limits(limits=1)
    except Exception:
        pass


def _build_window_ewma_features(
    vals_p: np.ndarray,
    hist_pres_p: np.ndarray,
    t: int,
    active_idx: List[int],
    mu: np.ndarray,
    sd: np.ndarray,
    row_days: List[int],
) -> np.ndarray:
    """Compute 14-day EWMA standardized vital features for each day d in row_days, zero leakage."""
    lam = EWMA_LAMBDA
    ewma_sigma = float(np.sqrt(lam / (2.0 - lam)))
    n_rows = len(row_days)
    n_act = len(active_idx)
    out = np.zeros((n_rows, n_act), dtype=np.float64)

    for r_i, d in enumerate(row_days):
        z_seq = np.zeros((EWMA_LOOKBACK_DAYS, n_act), dtype=np.float64)
        for k_idx, dd in enumerate(range(d - EWMA_LOOKBACK_DAYS + 1, d + 1)):
            if dd < 0:
                continue
            if dd < t and not hist_pres_p[dd]:
                continue
            for j, vi in enumerate(active_idx):
                val = vals_p[dd, vi]
                if np.isnan(val):
                    continue
                if sd[j] >= 1e-6:
                    z_seq[k_idx, j] = (val - mu[j]) / sd[j]
                else:
                    diff = val - mu[j]
                    z_seq[k_idx, j] = 0.0 if abs(diff) < 1e-6 else (3.5 if diff > 0 else -3.5)
        s = z_seq[0].copy()
        for k_idx in range(1, EWMA_LOOKBACK_DAYS):
            s = lam * z_seq[k_idx] + (1.0 - lam) * s
        out[r_i, :] = np.round(s / ewma_sigma, 4)
    return out


def _build_matrices_for_step(
    vals_p: np.ndarray,
    hist_pres_p: np.ndarray,
    t: int,
    with_window: bool = False,
) -> Optional[Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
    """Build (X_raw, x_today_raw, X_win, x_today_win) matching personalized_anomaly.py exactly."""
    w_start = max(0, t - MATURE_WINDOW_DAYS)
    hist_days = [d for d in range(w_start, t) if hist_pres_p[d]]
    if len(hist_days) < MIN_DAYS_TO_ACTIVATE:
        return None

    w_vals = vals_p[hist_days, :]
    active_idx = [vi for vi in range(6) if int(np.sum(~np.isnan(w_vals[:, vi]))) >= MIN_DAYS_TO_ACTIVATE]
    if not active_idx:
        return None

    n_hist = len(hist_days)
    n_act = len(active_idx)
    raw_means = w_vals[:, active_idx].copy()
    missing_mask = np.isnan(raw_means)
    mu = np.zeros(n_act, dtype=np.float64)
    sd = np.zeros(n_act, dtype=np.float64)

    for j in range(n_act):
        col = raw_means[:, j]
        valid = col[~missing_mask[:, j]]
        m_j = float(np.mean(valid))
        s_j = float(np.std(valid, ddof=1)) if valid.size > 1 else 0.0
        mu[j] = m_j
        sd[j] = s_j
        if missing_mask[:, j].any():
            last_m = m_j
            for r_i in range(n_hist):
                if missing_mask[r_i, j]:
                    raw_means[r_i, j] = last_m
                else:
                    last_m = raw_means[r_i, j]

    vars_hist = np.zeros((n_hist, n_act), dtype=np.float64)
    X_raw = np.stack([raw_means, vars_hist, missing_mask.astype(np.float64)], axis=2).reshape(n_hist, n_act * 3)

    today_raw = vals_p[t, active_idx]
    today_miss = np.isnan(today_raw)
    today_means = np.where(today_miss, mu, today_raw)
    today_vars = np.zeros(n_act, dtype=np.float64)
    x_today_raw = np.stack([today_means, today_vars, today_miss.astype(np.float64)], axis=1).reshape(1, n_act * 3)

    if not with_window:
        return X_raw, x_today_raw, X_raw, x_today_raw

    ewma_all = _build_window_ewma_features(vals_p, hist_pres_p, t, active_idx, mu, sd, hist_days + [t])
    X_win = np.hstack([X_raw, ewma_all[:-1, :]])
    x_today_win = np.hstack([x_today_raw, ewma_all[-1:, :]])
    return X_raw, x_today_raw, X_win, x_today_win


def _eval_ml_chunk_worker(
    task: Tuple[int, int, int, np.ndarray, np.ndarray, np.ndarray, int, List[Dict[str, Any]], bool]
) -> Dict[str, Any]:
    """Evaluate requested ML configs on a chunk of personas [p_start, p_end) for one seed."""
    seed_idx, p_start, p_end, vals_chunk, hp_chunk, scored_chunk, eval_start, configs, with_window = task
    n_p_c, n_t, _ = vals_chunk.shape

    scores_map: Dict[str, np.ndarray] = {c["name"]: np.zeros((n_p_c, n_t), dtype=np.float64) for c in configs}
    alerts_map: Dict[str, np.ndarray] = {c["name"]: np.zeros((n_p_c, n_t), dtype=np.int8) for c in configs}

    # Partition configs into IF groups (key: win_flag, fit max n_estimators once) and LOF groups (key: win_flag, k)
    if_groups: Dict[bool, List[Dict[str, Any]]] = {}
    lof_groups: Dict[Tuple[bool, int], List[Dict[str, Any]]] = {}
    for c in configs:
        if c["algo"] == "IF":
            if_groups.setdefault(bool(c["window"]), []).append(c)
        else:
            lof_groups.setdefault((bool(c["window"]), int(c["n_neighbors"])), []).append(c)

    for pi in range(n_p_c):
        vals_p = vals_chunk[pi]
        hp_p = hp_chunk[pi]
        for t in range(eval_start, n_t):
            if not scored_chunk[pi, t]:
                continue
            mats = _build_matrices_for_step(vals_p, hp_p, t, with_window=with_window)
            if mats is None:
                continue
            X_raw, x_today_raw, X_win, x_today_win = mats

            scaler_raw = StandardScaler().fit(X_raw)
            Xr_s = scaler_raw.transform(X_raw)
            xr_t = scaler_raw.transform(x_today_raw)

            if with_window:
                scaler_win = StandardScaler().fit(X_win)
                Xw_s = scaler_win.transform(X_win)
                xw_t = scaler_win.transform(x_today_win)
            else:
                Xw_s, xw_t = Xr_s, xr_t

            n_samples = Xr_s.shape[0]

            # Isolation Forest: fit max n_estimators once and slice estimators_[:n_est]
            for win_flag, grp in if_groups.items():
                X_tr, x_te = (Xw_s, xw_t) if win_flag else (Xr_s, xr_t)
                max_est = max(int(c["n_estimators"]) for c in grp)
                base_if = IsolationForest(
                    random_state=RANDOM_SEED,
                    contamination=0.05,
                    n_estimators=max_est,
                ).fit(X_tr)
                orig_est, orig_feat = base_if.estimators_, base_if.estimators_features_
                X_both = np.vstack([X_tr, x_te])

                # Group by n_estimators inside grp
                by_est: Dict[int, List[Dict[str, Any]]] = {}
                for c in grp:
                    by_est.setdefault(int(c["n_estimators"]), []).append(c)

                for n_est, c_list in by_est.items():
                    if n_est != max_est:
                        base_if.estimators_ = orig_est[:n_est]
                        base_if.estimators_features_ = orig_feat[:n_est]
                    sc_both = base_if.score_samples(X_both)
                    train_sc = sc_both[:-1]
                    test_sc = float(sc_both[-1])
                    if n_est != max_est:
                        base_if.estimators_ = orig_est
                        base_if.estimators_features_ = orig_feat

                    for c in c_list:
                        cname = c["name"]
                        if c.get("rank_only", False):
                            # Rank-only: raw -score_samples(x_today) with zero per-(patient,day) offset_c shift
                            scores_map[cname][pi, t] = -test_sc
                            alerts_map[cname][pi, t] = 0
                        else:
                            # Offset score: -(test_sc - offset_c), where offset_c depends on both day window and contamination c
                            offset_c = float(np.percentile(train_sc, 100.0 * c["contamination"]))
                            df_val = test_sc - offset_c
                            scores_map[cname][pi, t] = -df_val
                            alerts_map[cname][pi, t] = int(df_val < 0.0)

            # LOF: fit once per (win_flag, n_neighbors) and evaluate all contaminations / rank-only
            for (win_flag, param_k), grp in lof_groups.items():
                X_tr, x_te = (Xw_s, xw_t) if win_flag else (Xr_s, xr_t)
                k_nb = min(param_k, max(1, n_samples - 1))
                base_lof = LocalOutlierFactor(
                    novelty=True,
                    contamination=0.05,
                    n_neighbors=k_nb,
                ).fit(X_tr)
                train_sc = base_lof.negative_outlier_factor_
                test_sc = float(base_lof.score_samples(x_te)[0])
                for c in grp:
                    cname = c["name"]
                    if c.get("rank_only", False):
                        scores_map[cname][pi, t] = -test_sc
                        alerts_map[cname][pi, t] = 0
                    else:
                        offset_c = float(np.percentile(train_sc, 100.0 * c["contamination"]))
                        df_val = test_sc - offset_c
                        scores_map[cname][pi, t] = -df_val
                        alerts_map[cname][pi, t] = int(df_val < 0.0)

    return {
        "seed_idx": seed_idx,
        "p_start": p_start,
        "p_end": p_end,
        "scores": scores_map,
        "alerts": alerts_map,
    }


def run_ml_configs(
    data: CohortData,
    configs: List[Dict[str, Any]],
    max_workers: Optional[int] = None,
    with_window: bool = True,
    chunk_size: int = 4,
    label: str = "ML",
) -> Tuple[Dict[str, np.ndarray], Dict[str, np.ndarray], float]:
    """Run ML configs across all (seeds, personas) in chunked parallel tasks."""
    n_s, n_p, n_t, _ = data.vals.shape
    tasks = []
    for si in range(n_s):
        for p_start in range(0, n_p, chunk_size):
            p_end = min(n_p, p_start + chunk_size)
            tasks.append(
                (
                    si,
                    p_start,
                    p_end,
                    data.vals[si, p_start:p_end],
                    data.history_present[si, p_start:p_end],
                    data.scored_mask[si, p_start:p_end],
                    data.eval_start,
                    configs,
                    with_window,
                )
            )

    scores_all: Dict[str, np.ndarray] = {c["name"]: np.zeros((n_s, n_p, n_t), dtype=np.float64) for c in configs}
    alerts_all: Dict[str, np.ndarray] = {c["name"]: np.zeros((n_s, n_p, n_t), dtype=np.int8) for c in configs}

    t0 = time.perf_counter()
    total_tasks = len(tasks)
    if max_workers is not None and max_workers > 1:
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=max_workers, initializer=_worker_init
        ) as executor:
            futs = [executor.submit(_eval_ml_chunk_worker, tk) for tk in tasks]
            done = 0
            for fut in concurrent.futures.as_completed(futs):
                res = fut.result()
                si, ps, pe = res["seed_idx"], res["p_start"], res["p_end"]
                for c in configs:
                    cn = c["name"]
                    scores_all[cn][si, ps:pe] = res["scores"][cn]
                    alerts_all[cn][si, ps:pe] = res["alerts"][cn]
                done += 1
                if done % 15 == 0 or done == total_tasks:
                    print(f"  [{label}] {done}/{total_tasks} chunks ({time.perf_counter() - t0:.1f}s)", flush=True)
    else:
        _worker_init()
        for idx, tk in enumerate(tasks, 1):
            res = _eval_ml_chunk_worker(tk)
            si, ps, pe = res["seed_idx"], res["p_start"], res["p_end"]
            for c in configs:
                cn = c["name"]
                scores_all[cn][si, ps:pe] = res["scores"][cn]
                alerts_all[cn][si, ps:pe] = res["alerts"][cn]
    elapsed = time.perf_counter() - t0
    return scores_all, alerts_all, elapsed


def verify_ml_fastpath_vs_engine(n_triples: int = 30) -> None:
    """Verify _build_matrices_for_step + IF/LOF matches compute_personalized_anomaly(..., ML=True)."""
    os.environ["ENABLE_ML_BENCHMARK_ARMS"] = "true"
    from app.config import get_settings
    get_settings.cache_clear()
    _worker_init()
    data = load_or_build_cohort(TUNE_SEEDS[:5], range(1, 25), cache_name="cohort_design_tune_201_215_check")
    rng = np.random.default_rng(555)
    max_diff = 0.0
    for _ in range(n_triples):
        si = int(rng.integers(0, len(data.seeds)))
        pi = int(rng.integers(0, len(data.persona_ids)))
        t = int(rng.integers(7, 75))
        seed, pid = int(data.seeds[si]), int(data.persona_ids[pi])
        readings, _ = generate_longitudinal_persona(pid, seed, total_days=75)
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
        res_eng = compute_personalized_anomaly(
            Layer2ScoringRequest(patientId=curr.patient_id, history=hist, currentReading=curr, currentDate=curr.recorded_at.date())
        )
        mats = _build_matrices_for_step(data.vals[si, pi], data.history_present[si, pi], t, with_window=False)
        X_raw, x_today_raw, _, _ = mats
        sc = StandardScaler().fit(X_raw)
        Xs, xt = sc.transform(X_raw), sc.transform(x_today_raw)
        if_m = IsolationForest(random_state=RANDOM_SEED, contamination=0.05, n_estimators=100).fit(Xs)
        lof_m = LocalOutlierFactor(novelty=True, contamination=0.05, n_neighbors=min(20, Xs.shape[0] - 1)).fit(Xs)
        d_if = abs(round(float(if_m.decision_function(xt)[0]), 4) - res_eng.evaluation_metadata.isolation_forest_decision_function)
        d_lof = abs(round(float(lof_m.decision_function(xt)[0]), 4) - res_eng.evaluation_metadata.lof_decision_function)
        max_diff = max(max_diff, d_if, d_lof)
    os.environ["ENABLE_ML_BENCHMARK_ARMS"] = "false"
    get_settings.cache_clear()
    assert max_diff < 1e-4, f"ML fastpath mismatch: {max_diff}"
    print(f"ML fastpath vs engine equivalence check ({n_triples} random triples): max diff = {max_diff:.6f} -> PASS", flush=True)


def matched_burden_metrics(
    tune_scores: Dict[str, np.ndarray],
    val_scores: Dict[str, np.ndarray],
    tune_data: CohortData,
    val_data: CohortData,
    budgets: Tuple[float, ...] = (0.5, 1.0),
) -> pd.DataFrame:
    """Calibrate score threshold tau on tune half to hit target FA/wk, then evaluate on validate half."""
    m_t = tune_data.scored_mask
    y_t = tune_data.labels[m_t]
    inlier_t = y_t == 0

    m_v = val_data.scored_mask
    y_v = val_data.labels[m_v]
    inlier_v = y_v == 0

    rows = []
    for arm_name in tune_scores:
        sc_t = tune_scores[arm_name][m_t]
        sc_v = val_scores[arm_name][m_v]

        inl_t_sorted = np.sort(sc_t[inlier_t])
        inl_v_sorted = np.sort(sc_v[inlier_v])

        for b in budgets:
            fpr_target = b / 7.0
            q = max(0.0, min(1.0, 1.0 - fpr_target))
            tau_tune = float(np.quantile(inl_t_sorted, q))
            fa_t_gt = float(np.mean(sc_t[inlier_t] > tau_tune) * 7.0)
            fa_t_ge = float(np.mean(sc_t[inlier_t] >= tau_tune) * 7.0)
            use_ge = abs(fa_t_ge - b) < abs(fa_t_gt - b)

            al_v = (sc_v >= tau_tune) if use_ge else (sc_v > tau_tune)
            sens_val = float(np.mean(al_v[~inlier_v]))
            fa_val = float(np.mean(al_v[inlier_v]) * 7.0)

            tau_val_or = float(np.quantile(inl_v_sorted, q))
            al_or = sc_v > tau_val_or
            sens_or = float(np.mean(al_or[~inlier_v]))
            fa_or = float(np.mean(al_or[inlier_v]) * 7.0)

            rows.append(
                {
                    "Target_FA_wk": b,
                    "Arm": arm_name,
                    "Tune_tau": round(tau_tune, 4),
                    "Val_sens_at_tune_tau": round(sens_val, 4),
                    "Val_FA_at_tune_tau": round(fa_val, 4),
                    "Val_sens_oracle_match": round(sens_or, 4),
                    "Val_FA_oracle_match": round(fa_or, 4),
                }
            )
    return pd.DataFrame(rows)


def main() -> None:
    print("=" * 80, flush=True)
    print("PHASE 5: FAIR ML BASELINES (DESIGN SEEDS 201-230, PERSONAS 1-24)", flush=True)
    print("=" * 80, flush=True)

    verify_ml_fastpath_vs_engine(30)

    tune_data = load_or_build_cohort(TUNE_SEEDS, range(1, 25), cache_name="cohort_design_tune_201_215")
    val_data = load_or_build_cohort(VAL_SEEDS, range(1, 25), cache_name="cohort_design_val_216_230")
    design_all = load_or_build_cohort(TUNE_SEEDS + VAL_SEEDS, range(1, 25), cache_name="cohort_design_all_201_230")

    configs: List[Dict[str, Any]] = []
    for win_flag, prefix in [(False, "std"), (True, "win")]:
        for cont in (0.02, 0.05, 0.10):
            for n_est in (50, 100):
                configs.append(
                    {
                        "name": f"IF_{prefix}_c{cont}_n{n_est}",
                        "algo": "IF",
                        "window": win_flag,
                        "contamination": cont,
                        "n_estimators": n_est,
                    }
                )
            for k_nb in (10, 20):
                configs.append(
                    {
                        "name": f"LOF_{prefix}_c{cont}_k{k_nb}",
                        "algo": "LOF",
                        "window": win_flag,
                        "contamination": cont,
                        "n_neighbors": k_nb,
                    }
                )

    cores = os.cpu_count() or 4
    workers = max(1, cores - 2)
    print(f"Hardware cores: {cores}, ProcessPoolExecutor workers: {workers} (single-threaded BLAS/OpenMP)", flush=True)

    # Measure parallel speedup cleanly on 14 1-persona trajectories (14 seeds x Persona 1 = 952 evaluations of IF_std_n100 + LOF_std_k20)
    sp_data = load_or_build_cohort(TUNE_SEEDS[:14], [1])
    sp_cfgs = [
        {"name": "IF_std_c0.05_n100", "algo": "IF", "window": False, "contamination": 0.05, "n_estimators": 100},
        {"name": "LOF_std_c0.05_k20", "algo": "LOF", "window": False, "contamination": 0.05, "n_neighbors": 20},
    ]
    _, _, t_sp_par = run_ml_configs(sp_data, sp_cfgs, max_workers=workers, with_window=False, chunk_size=1, label="Speedup-Par")
    _, _, t_sp_ser = run_ml_configs(sp_data, sp_cfgs, max_workers=1, with_window=False, chunk_size=1, label="Speedup-Ser")
    speedup = t_sp_ser / max(t_sp_par, 1e-6)
    print(
        f"Parallel speedup (14 tasks x 68 steps = 952 IF+LOF fits): "
        f"serial={t_sp_ser:.2f}s, W={workers}={t_sp_par:.2f}s -> measured speedup={speedup:.2f}x",
        flush=True,
    )

    # Check if full 30-seed ML cache exists, else compute all 30 design seeds in one balanced pool
    os.makedirs(CACHE_DIR, exist_ok=True)
    ml_cache_path = os.path.join(CACHE_DIR, "ml_design_201_230.npz")
    if os.path.exists(ml_cache_path):
        npz = np.load(ml_cache_path, allow_pickle=False)
        all_scores_map = {c["name"]: npz[f"sc_{c['name']}"] for c in configs}
        all_alerts_map = {c["name"]: npz[f"al_{c['name']}"] for c in configs}
        t_all_sec = float(npz["elapsed_sec"])
        print(f"Loaded cached 30-seed ML grid ({t_all_sec:.1f}s original runtime)", flush=True)
    else:
        all_scores_map, all_alerts_map, t_all_sec = run_ml_configs(
            design_all, configs, max_workers=workers, with_window=True, chunk_size=4, label="Design201-230"
        )
        save_dict: Dict[str, Any] = {"elapsed_sec": np.float64(t_all_sec)}
        for c in configs:
            cn = c["name"]
            save_dict[f"sc_{cn}"] = all_scores_map[cn]
            save_dict[f"al_{cn}"] = all_alerts_map[cn]
        np.savez(ml_cache_path, **save_dict)

    n_tune = len(TUNE_SEEDS)
    t_scores_map = {cn: arr[:n_tune] for cn, arr in all_scores_map.items()}
    t_alerts_map = {cn: arr[:n_tune] for cn, arr in all_alerts_map.items()}
    v_scores_map = {cn: arr[n_tune:] for cn, arr in all_scores_map.items()}
    v_alerts_map = {cn: arr[n_tune:] for cn, arr in all_alerts_map.items()}

    # Layer 2 v3 (= v2) High+ FA/wk ceiling on tune half
    v2_t_out = l2_variant(tune_data, L2Spec(name="Layer 2 v2", mode="ewma"))
    v2_v_out = l2_variant(val_data, L2Spec(name="Layer 2 v2", mode="ewma"))
    _, v2_t_sum = evaluate_arm(tune_data, v2_t_out["tiers"], v2_t_out["t_star"], "Layer 2 v2")
    v3_tune_fa_cap = float(v2_t_sum[v2_t_sum["Threshold"] == "High+"]["alerts_per_week_mean"].iloc[0])

    grid_rows = []
    for c in configs:
        cname = c["name"]
        _, ds_t_sum = evaluate_arm(tune_data, t_alerts_map[cname] * 2, t_scores_map[cname], cname)
        _, ds_v_sum = evaluate_arm(val_data, v_alerts_map[cname] * 2, v_scores_map[cname], cname)
        rt = ds_t_sum[ds_t_sum["Threshold"] == "High+"].iloc[0]
        rv = ds_v_sum[ds_v_sum["Threshold"] == "High+"].iloc[0]
        grid_rows.append(
            {
                "Config": cname,
                "Algo": f"{c['algo']}_{'Win' if c['window'] else 'Std'}",
                "cont": c["contamination"],
                "param": c.get("n_estimators", c.get("n_neighbors")),
                "Tune_sens": rt["sensitivity_mean"],
                "Tune_spec": rt["specificity_mean"],
                "Tune_FA": rt["alerts_per_week_mean"],
                "Tune_AUROC": rt["auroc_mean"],
                "Tune_AUPRC": rt["auprc_mean"],
                "Val_sens": rv["sensitivity_mean"],
                "Val_spec": rv["specificity_mean"],
                "Val_FA": rv["alerts_per_week_mean"],
                "Val_AUROC": rv["auroc_mean"],
                "Val_AUPRC": rv["auprc_mean"],
                "Under_v3_FA_cap": float(rt["alerts_per_week_mean"]) <= v3_tune_fa_cap,
            }
        )
    df_grid = pd.DataFrame(grid_rows)
    print(f"\n--- Full ML Tuning Grid (v3=v2 Tune High+ FA cap = {v3_tune_fa_cap:.4f}/wk) ---", flush=True)
    print(df_grid.to_string(index=False), flush=True)

    selected: Dict[str, Dict[str, Any]] = {}
    for fam in ("IF_Std", "IF_Win", "LOF_Std", "LOF_Win"):
        sub = df_grid[(df_grid["Algo"] == fam) & (df_grid["Under_v3_FA_cap"])]
        if len(sub) == 0:
            sub = df_grid[df_grid["Algo"] == fam].sort_values(["Tune_FA", "Tune_sens"], ascending=[True, False])
        else:
            sub = sub.sort_values(["Tune_sens", "Tune_AUROC"], ascending=[False, False])
        best_row = sub.iloc[0]
        best_cfg = next(c for c in configs if c["name"] == best_row["Config"])
        selected[fam] = {"config": best_cfg, "metrics": best_row.to_dict()}

    print("\n--- Selected Tuned ML Configs (Tune-Half Selection, Validate Confirmation) ---", flush=True)
    sel_df = pd.DataFrame([v["metrics"] for v in selected.values()])
    print(sel_df.to_string(index=False), flush=True)

    fuzz_spec = L2Spec(
        name="Fuzzy_Tuned",
        mode="fuzzy",
        fuzzy_params=json.load(
            open(os.path.join(os.path.dirname(__file__), "results", "chapter", "v3_design_metadata.json"), encoding="utf-8")
        )["a6_fuzzy_tuned_params"],
    )
    fz_t_out = l2_variant(tune_data, fuzz_spec)
    fz_v_out = l2_variant(val_data, fuzz_spec)
    v1_t_out = l2_variant(tune_data, L2Spec(name="Layer 2 v1", mode="v1", baseline_mode="v1_rounded"))
    v1_v_out = l2_variant(val_data, L2Spec(name="Layer 2 v1", mode="v1", baseline_mode="v1_rounded"))

    tune_arm_scores = {
        "Layer 1": tune_data.l1_scores,
        "Layer 2 v1": v1_t_out["t_star"],
        "Layer 2 v2/v3": v2_t_out["t_star"],
        "Hybrid v2/v3": tune_data.l1_scores + np.maximum(0.0, v2_t_out["t_star"] - 1.0) * 2.0,
        "Fuzzy_Tuned": fz_t_out["t_star"],
        "IF_Default (c=0.05,n=100)": t_scores_map["IF_std_c0.05_n100"],
        "LOF_Default (c=0.05,k=20)": t_scores_map["LOF_std_c0.05_k20"],
        f"IF_Tuned ({selected['IF_Std']['config']['name']})": t_scores_map[selected["IF_Std"]["config"]["name"]],
        f"IF_Window ({selected['IF_Win']['config']['name']})": t_scores_map[selected["IF_Win"]["config"]["name"]],
        f"LOF_Tuned ({selected['LOF_Std']['config']['name']})": t_scores_map[selected["LOF_Std"]["config"]["name"]],
        f"LOF_Window ({selected['LOF_Win']['config']['name']})": t_scores_map[selected["LOF_Win"]["config"]["name"]],
    }
    val_arm_scores = {
        "Layer 1": val_data.l1_scores,
        "Layer 2 v1": v1_v_out["t_star"],
        "Layer 2 v2/v3": v2_v_out["t_star"],
        "Hybrid v2/v3": val_data.l1_scores + np.maximum(0.0, v2_v_out["t_star"] - 1.0) * 2.0,
        "Fuzzy_Tuned": fz_v_out["t_star"],
        "IF_Default (c=0.05,n=100)": v_scores_map["IF_std_c0.05_n100"],
        "LOF_Default (c=0.05,k=20)": v_scores_map["LOF_std_c0.05_k20"],
        f"IF_Tuned ({selected['IF_Std']['config']['name']})": v_scores_map[selected["IF_Std"]["config"]["name"]],
        f"IF_Window ({selected['IF_Win']['config']['name']})": v_scores_map[selected["IF_Win"]["config"]["name"]],
        f"LOF_Tuned ({selected['LOF_Std']['config']['name']})": v_scores_map[selected["LOF_Std"]["config"]["name"]],
        f"LOF_Window ({selected['LOF_Win']['config']['name']})": v_scores_map[selected["LOF_Win"]["config"]["name"]],
    }

    df_matched = matched_burden_metrics(tune_arm_scores, val_arm_scores, tune_data, val_data, budgets=(0.5, 1.0))
    print("\n--- Matched-Burden Comparison on Validate Half (0.5 and 1.0 FA/week) ---", flush=True)
    print(df_matched.to_string(index=False), flush=True)

    chapter_dir = os.path.join(os.path.dirname(__file__), "results", "chapter")
    os.makedirs(chapter_dir, exist_ok=True)
    df_grid.to_csv(os.path.join(chapter_dir, "v3_ml_tuning_grid_design.csv"), index=False)
    sel_df.to_csv(os.path.join(chapter_dir, "v3_ml_selected_design.csv"), index=False)
    df_matched.to_csv(os.path.join(chapter_dir, "v3_matched_burden_validate.csv"), index=False)

    with open(os.path.join(chapter_dir, "v3_ml_selected.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "selected_configs": {k: v["config"] for k, v in selected.items()},
                "v3_tune_fa_cap": v3_tune_fa_cap,
                "parallel_benchmark": {
                    "cores": cores,
                    "workers": workers,
                    "speedup_952steps_serial_sec": round(t_sp_ser, 3),
                    "speedup_952steps_par_sec": round(t_sp_par, 3),
                    "measured_speedup": round(speedup, 3),
                    "full_30seeds_24cfg_sec": round(t_all_sec, 3),
                },
            },
            f,
            indent=2,
        )


if __name__ == "__main__":
    main()
