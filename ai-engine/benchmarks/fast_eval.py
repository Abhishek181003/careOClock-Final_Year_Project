# Directory - ai-engine/benchmarks/fast_eval.py

"""Vectorised Fast Evaluation Core for CareOClock Layer 2 Research & Chapter Benchmarking.

Metric Definitions
------------------
Day-level metrics (computed per seed across all evaluated persona-days):
  - sensitivity: TP / (TP + FN), fraction of label=1 days producing an alert.
  - specificity: TN / (TN + FP), fraction of label=0 days with no alert.
  - fpr: 1 - specificity.
  - alerts_per_week (false alerts / patient-week): (FP / total_non_event_days) * 7.0.
  - auroc: ROC-AUC computed per seed from continuous arm score vs binary label.
  - auprc: Average Precision (PR-AUC) computed per seed from continuous arm score vs binary label.
  - Categorical breakdowns:
      * sens_crisis: mean alert rate on label=1 days in "Acute Crisis" personas.
      * sens_drift: mean alert rate on label=1 days in "Gradual Drift" personas.
      * spec_stable: 1 - mean alert rate on label=0 days in "Stable Inlier" personas.
      * spec_hard_neg: 1 - mean alert rate on label=0 days in "Hard Negative" personas.
      * fa_blip_rate: mean alert rate on label=0 days in "Transient Blip" personas.

Episode-level metrics (computed per seed across all evaluated personas):
  - event episode: a maximal contiguous run of scored days with label == 1 in a persona.
  - detected episode: an event episode in which >= 1 day inside the run triggers an alert.
  - ep_detection_rate: (detected event episodes) / (total event episodes).
  - ep_ttfa_days: mean (first_alert_index - episode_start_index) across detected episodes
    (0.0 means alerted on the first event day).
  - ep_lead_time_days: (episode_end_index - first_alert_index) across event episodes,
    matching the convention in comparative_benchmark_v2.py (0 for undetected episodes);
    ep_lead_time_detected_days excludes missed episodes; ep_missed_episodes counts how many
    event episodes had zero alerts in that seed (and seeds_no_alert sums across seeds).
  - false-alert episode: a maximal contiguous run of scored non-event days (label == 0)
    where alert == 1; consecutive non-event alert days count as one false-alert episode.
  - ep_fa_per_week: (total false-alert episodes / total_non_event_days) * 7.0.

Summary rows across seeds report mean and 95% two-sided Student's t confidence intervals
(t_0.975, df=n_seeds-1 * SEM).
"""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.metrics import average_precision_score, roc_auc_score

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.models.vitals import (  # noqa: E402
    HistoricalVitalsReading,
    Layer2ScoringRequest,
)
from app.scoring.constants import (  # noqa: E402
    MATURE_WINDOW_DAYS,
    MIN_DAYS_TO_ACTIVATE,
    TRACKED_VITALS,
)
from app.scoring.home_news import compute_home_news  # noqa: E402
from app.scoring.personalized_anomaly import compute_personalized_anomaly  # noqa: E402
from benchmarks.cohort_ext import ALL_COHORT_METADATA, generate_extended_persona  # noqa: E402


TIER_NAMES = ("Low", "Moderate", "High", "Critical")
TIER_RANK = {"Low": 0, "Moderate": 1, "High": 2, "Critical": 3, "not yet available": 0}
CACHE_DIR = os.path.join(os.path.dirname(__file__), ".cache")


@dataclass
class CohortData:
    """Cached numeric and Layer 1 tensor representation of a longitudinal cohort."""

    seeds: np.ndarray            # (S,) int
    persona_ids: np.ndarray      # (P,) int
    categories: np.ndarray       # (P,) str
    vals: np.ndarray             # (S, P, T, 6) float64, NaN if missing
    labels: np.ndarray           # (S, P, T) int8
    l1_tiers: np.ndarray         # (S, P, T) int8 (0..3)
    l1_scores: np.ndarray        # (S, P, T) float64
    scored_mask: np.ndarray      # (S, P, T) bool (False if day missing entirely or outside eval window)
    history_present: np.ndarray  # (S, P, T) bool (False if reading absent from history)
    eval_start: int = 7          # first index t evaluated (day 8 when 0-indexed)
    total_days: int = 75


@dataclass
class L2Spec:
    """Parameter specification for vectorised Layer 2 variants."""

    name: str = "Layer 2 v2"
    mode: str = "ewma"                 # "v1" | "ewma" | "cusum" | "ewma_or_cusum" | "fuzzy"
    lam: float = 0.3
    lookback: int = 14
    mature_window: int = 28
    min_days: int = 7
    baseline_mode: str = "mean_std"    # "mean_std" | "v1_rounded" | "median_mad" | "trimmed10"
    guard_band: int = 0                # exclude most recent g days from baseline when >= min_days + g exist
    missing_mode: str = "zero"         # "zero" | "skip" | "carry_decay"
    carry_decay: float = 0.7           # decay factor for carry_decay mode
    mod_thr: float = 1.8
    high_thr: float = 2.5
    crit_thr: float = 3.5
    spike_guard: Optional[float] = 3.5
    concordance_rule: str = "none"     # "none" | "concordant2_or_persist2"
    round_outputs: bool = True         # match engine round(smoothed_z, 4) and round(today_z, 2)
    # Optional CUSUM settings
    cusum_k: float = 0.5
    cusum_mod_thr: float = 2.5
    cusum_high_thr: float = 4.0
    cusum_crit_thr: float = 6.0
    # Optional fuzzy inference parameters
    fuzzy_params: Optional[Dict[str, Any]] = None


def _ensure_cache_dir() -> None:
    os.makedirs(CACHE_DIR, exist_ok=True)
    gi = os.path.join(CACHE_DIR, ".gitignore")
    if not os.path.exists(gi):
        with open(gi, "w", encoding="utf-8") as f:
            f.write("*\n")


def load_or_build_cohort(
    seeds: Sequence[int],
    persona_ids: Optional[Sequence[int]] = None,
    total_days: int = 75,
    eval_start: int = 7,
    cache_name: Optional[str] = None,
    use_cache: bool = True,
) -> CohortData:
    """Generate (or load from .npz cache) numeric arrays and cached Layer 1 outputs."""
    if persona_ids is None:
        persona_ids = list(range(1, 25))
    seeds_arr = np.asarray(list(seeds), dtype=int)
    pids_arr = np.asarray(list(persona_ids), dtype=int)

    if cache_name and use_cache:
        _ensure_cache_dir()
        cache_path = os.path.join(CACHE_DIR, f"{cache_name}.npz")
        if os.path.exists(cache_path):
            npz = np.load(cache_path, allow_pickle=False)
            if (
                np.array_equal(npz["seeds"], seeds_arr)
                and np.array_equal(npz["persona_ids"], pids_arr)
                and int(npz["total_days"]) == total_days
                and int(npz["eval_start"]) == eval_start
            ):
                return CohortData(
                    seeds=npz["seeds"],
                    persona_ids=npz["persona_ids"],
                    categories=npz["categories"],
                    vals=npz["vals"],
                    labels=npz["labels"],
                    l1_tiers=npz["l1_tiers"],
                    l1_scores=npz["l1_scores"],
                    scored_mask=npz["scored_mask"],
                    history_present=npz["history_present"],
                    eval_start=int(npz["eval_start"]),
                    total_days=int(npz["total_days"]),
                )

    n_s, n_p = len(seeds_arr), len(pids_arr)
    vals = np.full((n_s, n_p, total_days, 6), np.nan, dtype=np.float64)
    labels = np.zeros((n_s, n_p, total_days), dtype=np.int8)
    l1_tiers = np.zeros((n_s, n_p, total_days), dtype=np.int8)
    l1_scores = np.zeros((n_s, n_p, total_days), dtype=np.float64)
    scored_mask = np.zeros((n_s, n_p, total_days), dtype=bool)
    scored_mask[:, :, eval_start:] = True
    history_present = np.ones((n_s, n_p, total_days), dtype=bool)

    categories = np.array(
        [ALL_COHORT_METADATA[int(pid)].category if int(pid) in ALL_COHORT_METADATA else "Unknown" for pid in pids_arr],
        dtype=str,
    )

    for si, seed in enumerate(seeds_arr):
        for pi, pid in enumerate(pids_arr):
            readings, lbls = generate_extended_persona(int(pid), int(seed), total_days=total_days)
            labels[si, pi, :] = np.asarray(lbls, dtype=np.int8)
            for t, r in enumerate(readings):
                for vi, attr in enumerate(TRACKED_VITALS):
                    v = getattr(r, attr)
                    if v is not None:
                        vals[si, pi, t, vi] = float(v)
                res_l1 = compute_home_news(r)
                l1_tiers[si, pi, t] = TIER_RANK[res_l1.layer1_tier]
                sc = float(res_l1.news2_subtotal)
                if res_l1.red_flag_triggered:
                    sc += 3.0
                if "chest_pain" in r.symptom_flags:
                    sc += 4.0
                l1_scores[si, pi, t] = sc

    cohort = CohortData(
        seeds=seeds_arr,
        persona_ids=pids_arr,
        categories=categories,
        vals=vals,
        labels=labels,
        l1_tiers=l1_tiers,
        l1_scores=l1_scores,
        scored_mask=scored_mask,
        history_present=history_present,
        eval_start=eval_start,
        total_days=total_days,
    )

    if cache_name and use_cache:
        _ensure_cache_dir()
        cache_path = os.path.join(CACHE_DIR, f"{cache_name}.npz")
        np.savez(
            cache_path,
            seeds=cohort.seeds,
            persona_ids=cohort.persona_ids,
            categories=cohort.categories,
            vals=cohort.vals,
            labels=cohort.labels,
            l1_tiers=cohort.l1_tiers,
            l1_scores=cohort.l1_scores,
            scored_mask=cohort.scored_mask,
            history_present=cohort.history_present,
            eval_start=np.int64(cohort.eval_start),
            total_days=np.int64(cohort.total_days),
        )

    return cohort


def _compute_baseline_vectorised(
    w: np.ndarray,
    baseline_mode: str,
    min_days: int,
    guard_band: int,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute (mu, sd, active_mask) over window w of shape (S, P, W_len, 6)."""
    # Full window counts determine cold-start gate (unchanged even if guard_band > 0)
    valid_full = ~np.isnan(w)
    cnt_full = valid_full.sum(axis=2)
    active = cnt_full >= min_days

    w_eff = w
    if guard_band > 0 and w.shape[2] > guard_band:
        w_pre = w[:, :, :-guard_band, :]
        cnt_pre = (~np.isnan(w_pre)).sum(axis=2)
        # Exclude most recent g days when >= min_days + g days exist (and >= min_days remain pre-guard)
        use_guard = (cnt_full >= (min_days + guard_band)) & (cnt_pre >= min_days)
        # Build masked array per cell
        w_guard = w.copy()
        w_guard[:, :, -guard_band:, :] = np.nan
        w_eff = np.where(use_guard[:, :, None, :], w_guard, w)

    valid_eff = ~np.isnan(w_eff)
    cnt_eff = valid_eff.sum(axis=2)

    if baseline_mode in ("mean_std", "v1_rounded"):
        # Transpose so the window axis is contiguous (-1), matching 1D np.mean/np.std pairwise summation
        w_c = np.ascontiguousarray(w_eff.transpose(0, 1, 3, 2))
        if bool(np.all(valid_eff)):
            mu = np.mean(w_c, axis=-1)
            sd = np.std(w_c, axis=-1, ddof=1) if w_c.shape[-1] > 1 else np.zeros_like(mu)
        else:
            with np.errstate(all="ignore"):
                mu = np.nanmean(w_c, axis=-1)
                sd = np.where(cnt_eff > 1, np.nanstd(w_c, axis=-1, ddof=1), 0.0)
        if baseline_mode == "v1_rounded":
            # Match Python's exact decimal round(..., 2) (differs from np.round on exact .xx5 floats like 90.025)
            mu = np.array([round(float(x), 2) if not np.isnan(x) else np.nan for x in mu.ravel()], dtype=np.float64).reshape(mu.shape)
            sd = np.array([round(float(x), 2) if not np.isnan(x) else np.nan for x in sd.ravel()], dtype=np.float64).reshape(sd.shape)
    elif baseline_mode == "median_mad":
        with np.errstate(all="ignore"):
            mu = np.nanmedian(w_eff, axis=2)
            mad = np.nanmedian(np.abs(w_eff - mu[:, :, None, :]), axis=2)
            sd = 1.4826 * mad
            sd = np.where(cnt_eff > 1, sd, 0.0)
    elif baseline_mode == "trimmed10":
        # 10% symmetric trim on valid values per (s, p, v)
        s_n, p_n, _, v_n = w_eff.shape
        mu = np.full((s_n, p_n, v_n), np.nan, dtype=np.float64)
        sd = np.zeros((s_n, p_n, v_n), dtype=np.float64)
        flat_w = w_eff.transpose(0, 1, 3, 2).reshape(-1, w_eff.shape[2])
        flat_mu = mu.reshape(-1)
        flat_sd = sd.reshape(-1)
        for idx in range(flat_w.shape[0]):
            row = flat_w[idx]
            row = row[~np.isnan(row)]
            n = row.size
            if n == 0:
                continue
            row_sorted = np.sort(row)
            k = int(np.floor(0.10 * n))
            if n - 2 * k >= 2:
                trimmed = row_sorted[k : n - k]
            else:
                trimmed = row_sorted
            flat_mu[idx] = float(np.mean(trimmed))
            flat_sd[idx] = float(np.std(trimmed, ddof=1)) if trimmed.size > 1 else 0.0
        mu = flat_mu.reshape(s_n, p_n, v_n)
        sd = flat_sd.reshape(s_n, p_n, v_n)
    else:
        raise ValueError(f"Unknown baseline_mode: {baseline_mode}")

    return mu, sd, active


def _z_from_values(
    x: np.ndarray,
    mu: np.ndarray,
    sd: np.ndarray,
    active: np.ndarray,
    eps: float = 1e-6,
) -> np.ndarray:
    """Compute standardized z with zero-variance clamp and NaN->0 handling."""
    with np.errstate(all="ignore"):
        raw_z = (x - mu) / sd
        diff = x - mu
        clamp_z = np.where(np.abs(diff) < eps, 0.0, np.where(diff > 0, 3.5, -3.5))
        z = np.where(sd >= eps, raw_z, clamp_z)
    valid_x = ~np.isnan(x)
    return np.where(active & valid_x, z, 0.0)


def _trimf(x: np.ndarray, a: float, b: float, c: float) -> np.ndarray:
    """Triangular membership function."""
    res = np.zeros_like(x, dtype=np.float64)
    if b > a:
        m1 = (x > a) & (x < b)
        res = np.where(m1, (x - a) / (b - a), res)
    if c > b:
        m2 = (x > b) & (x < c)
        res = np.where(m2, (c - x) / (c - b), res)
    res = np.where(x == b, 1.0, res)
    if a == b:
        res = np.where(x <= b, 1.0, res)
    if b == c:
        res = np.where(x >= b, 1.0, res)
    return np.clip(res, 0.0, 1.0)


def _trapmf(x: np.ndarray, a: float, b: float, c: float, d: float) -> np.ndarray:
    """Trapezoidal membership function (supports left/right open shoulders)."""
    res = np.zeros_like(x, dtype=np.float64)
    if b > a:
        res = np.where((x > a) & (x < b), (x - a) / (b - a), res)
    res = np.where((x >= b) & (x <= c), 1.0, res)
    if d > c:
        res = np.where((x > c) & (x < d), (d - x) / (d - c), res)
    if a == b:
        res = np.where(x <= b, 1.0, res)
    if c == d:
        res = np.where(x >= c, 1.0, res)
    return np.clip(res, 0.0, 1.0)


DEFAULT_FUZZY_PARAMS: Dict[str, Any] = {
    # Linguistic membership breakpoints: Low / Medium / High
    "t_low": (0.0, 0.0, 1.2, 1.8),
    "t_med": (1.2, 1.8, 2.5),
    "t_high": (2.1, 2.6, 5.0, 5.0),
    "z_low": (0.0, 0.0, 1.2, 1.8),
    "z_med": (1.2, 1.8, 2.5),
    "z_high": (2.0, 2.6, 5.0, 5.0),
    "v_low": (0.0, 0.0, 0.5, 1.5),
    "v_med": (0.5, 1.5, 2.5),
    "v_high": (1.5, 2.5, 6.0, 6.0),
    "p_low": (0.0, 0.0, 0.5, 1.5),
    "p_med": (0.5, 1.5, 3.0),
    "p_high": (2.0, 3.5, 14.0, 14.0),
    # Zero-order Sugeno output weights (in [0, 1])
    "w_low": 0.10,
    "w_mod": 0.45,
    "w_high": 0.78,
    "w_crit": 0.96,
    # Tier cutoffs on output risk score in [0, 1]
    "cut_mod": 0.35,
    "cut_high": 0.65,
    "cut_crit": 0.88,
}


def _eval_fuzzy_sugeno(
    t_star: np.ndarray,
    today_max_z: np.ndarray,
    n_dev_vitals: np.ndarray,
    persist_days: np.ndarray,
    params: Optional[Dict[str, Any]] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """Evaluate 10-rule zero-order Sugeno fuzzy inference system vectorised over (S, P).

    Rules (plain English):
      R1: IF trend is Low AND today is Low AND deviating_vitals is Low -> Low
      R2: IF trend is Medium AND persistence is Low AND deviating_vitals is Low -> Low/Mod (Mod*0.7)
      R3: IF trend is Medium AND persistence is Medium -> Moderate
      R4: IF trend is Medium AND deviating_vitals is Medium -> Moderate
      R5: IF trend is Medium AND deviating_vitals is High -> High
      R6: IF trend is High AND deviating_vitals is Low AND persistence is Low -> Moderate
      R7: IF trend is High AND persistence is Medium -> High
      R8: IF trend is High AND deviating_vitals is Medium -> High
      R9: IF trend is High AND persistence is High -> Critical
      R10: IF today is High AND deviating_vitals is High -> High
      R11: IF trend is High AND deviating_vitals is High -> Critical
      R12: IF today is High AND persistence is Low AND trend is Low -> Moderate
    Returns (risk_score, tier_int) where tier_int ignores spike guard (applied by caller).
    """
    p = DEFAULT_FUZZY_PARAMS if params is None else {**DEFAULT_FUZZY_PARAMS, **params}

    tL = _trapmf(t_star, *p["t_low"])
    tM = _trimf(t_star, *p["t_med"])
    tH = _trapmf(t_star, *p["t_high"])

    zL = _trapmf(today_max_z, *p["z_low"])
    zM = _trimf(today_max_z, *p["z_med"])
    zH = _trapmf(today_max_z, *p["z_high"])

    vL = _trapmf(n_dev_vitals, *p["v_low"])
    vM = _trimf(n_dev_vitals, *p["v_med"])
    vH = _trapmf(n_dev_vitals, *p["v_high"])

    pL = _trapmf(persist_days, *p["p_low"])
    pM = _trimf(persist_days, *p["p_med"])
    pH = _trapmf(persist_days, *p["p_high"])

    # Rule strengths (min = Mamdani/Sugeno AND)
    r1 = np.minimum(np.minimum(tL, zL), vL)
    r2 = np.minimum(np.minimum(tM, pL), vL)
    r3 = np.minimum(tM, pM)
    r4 = np.minimum(tM, vM)
    r5 = np.minimum(tM, vH)
    r6 = np.minimum(np.minimum(tH, vL), pL)
    r7 = np.minimum(tH, pM)
    r8 = np.minimum(tH, vM)
    r9 = np.minimum(tH, pH)
    r10 = np.minimum(zH, vH)
    r11 = np.minimum(tH, vH)
    r12 = np.minimum(np.minimum(zH, pL), tL)

    wL, wM, wH, wC = p["w_low"], p["w_mod"], p["w_high"], p["w_crit"]
    w_r2 = 0.5 * (wL + wM)

    weights = [r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11, r12]
    outputs = [wL, w_r2, wM, wM, wH, wM, wH, wH, wC, wH, wC, wM]

    num = np.zeros_like(t_star, dtype=np.float64)
    den = np.zeros_like(t_star, dtype=np.float64)
    for w, out in zip(weights, outputs):
        num += w * out
        den += w

    # Fallback when no rule fires strongly: smooth monotone blend of trend & today
    fallback = np.clip(wL + (wH - wL) * np.clip(t_star / 3.0, 0.0, 1.0), 0.0, 1.0)
    risk = np.where(den > 1e-9, num / np.maximum(den, 1e-9), fallback)

    tiers = np.zeros_like(t_star, dtype=np.int8)
    tiers = np.where(risk >= p["cut_mod"], 1, tiers)
    tiers = np.where(risk >= p["cut_high"], 2, tiers)
    tiers = np.where(risk >= p["cut_crit"], 3, tiers)
    return risk, tiers


def l2_variant(
    data: CohortData,
    spec: L2Spec,
) -> Dict[str, np.ndarray]:
    """Run vectorised Layer 2 evaluation across all (seeds, personas, days).

    Returns dict with shapes (S, P, T) or (S, P, T, 6):
      - "t_star": float64 (S, P, T), primary continuous score (T*, or risk_score for fuzzy, or max|z| for v1)
      - "t_vital": float64 (S, P, T, 6), signed per-vital trend z (or today z for v1)
      - "today_max_z": float64 (S, P, T), today's rounded max |z|
      - "tiers": int8 (S, P, T) in {0, 1, 2, 3}
      - "active_any": bool (S, P, T), whether cold-start gate (>= min_days) passed
      - "concordant_vitals": int8 (S, P, T), count of vitals >= high_thr on day t
      - "persistence_days": int16 (S, P, T), consecutive days ending at t with |T_v| >= high_thr (max across vitals)
    """
    n_s, n_p, n_t, n_v = data.vals.shape
    t_star = np.zeros((n_s, n_p, n_t), dtype=np.float64)
    t_vital = np.zeros((n_s, n_p, n_t, n_v), dtype=np.float64)
    today_max_z = np.zeros((n_s, n_p, n_t), dtype=np.float64)
    tiers = np.zeros((n_s, n_p, n_t), dtype=np.int8)
    active_any = np.zeros((n_s, n_p, n_t), dtype=bool)
    concordant_vitals = np.zeros((n_s, n_p, n_t), dtype=np.int8)
    persistence_days = np.zeros((n_s, n_p, n_t), dtype=np.int16)

    # Mask out any history readings where history_present is False
    vals_hist = np.where(data.history_present[:, :, :, None], data.vals, np.nan)
    lam = spec.lam
    ewma_sigma = float(np.sqrt(lam / (2.0 - lam)))

    # Track per-vital consecutive days above high_thr if needed
    prev_high_vital = np.zeros((n_s, n_p, n_v), dtype=np.int16)

    for t in range(data.eval_start, n_t):
        w_start = max(0, t - spec.mature_window)
        w = vals_hist[:, :, w_start:t, :]  # strictly prior to t
        hist_day_cnt = data.history_present[:, :, w_start:t].sum(axis=2)  # (S, P)

        mu, sd, active_v = _compute_baseline_vectorised(
            w,
            baseline_mode=spec.baseline_mode,
            min_days=spec.min_days,
            guard_band=spec.guard_band,
        )
        gate_ok = np.any(active_v, axis=2) & (hist_day_cnt >= spec.min_days)
        active_any[:, :, t] = gate_ok

        # Today's z
        x_today = data.vals[:, :, t, :]
        if spec.mode == "v1":
            z_today = _z_from_values(x_today, mu, sd, active_v, eps=1e-4 + 1e-12)
            # Match comparative_benchmark_v2: sigma > 1e-4 -> (x-mu)/sigma; abs(diff) < 1e-4 -> 0
            # Build exact v1 semantics:
            with np.errstate(all="ignore"):
                raw_z = (x_today - mu) / sd
                diff = x_today - mu
                clamp_z = np.where(np.abs(diff) < 1e-4, 0.0, np.where(diff > 0, 3.5, -3.5))
                z_v1 = np.where(sd > 1e-4, raw_z, clamp_z)
            z_v1 = np.where(active_v & (~np.isnan(x_today)), z_v1, 0.0)
            z_v1_abs = np.array([round(abs(float(x)), 2) for x in z_v1.ravel()], dtype=np.float64).reshape(z_v1.shape)
            mz = np.max(z_v1_abs, axis=2)
            mz = np.where(gate_ok, mz, 0.0)
            t_star[:, :, t] = mz
            t_vital[:, :, t, :] = np.where(gate_ok[:, :, None], np.round(z_v1, 2), 0.0)
            today_max_z[:, :, t] = mz

            tr = np.zeros((n_s, n_p), dtype=np.int8)
            tr = np.where(mz >= spec.mod_thr, 1, tr)
            tr = np.where(mz >= spec.high_thr, 2, tr)
            tr = np.where(mz >= spec.crit_thr, 3, tr)
            tiers[:, :, t] = np.where(gate_ok, tr, 0)
            continue

        # Today's z for v2 / v3 variants (eps = 1e-6)
        z_today_raw = _z_from_values(x_today, mu, sd, active_v, eps=1e-6)
        z_today_round = np.round(z_today_raw, 2) if spec.round_outputs else z_today_raw
        td_max = np.max(np.abs(z_today_round), axis=2)
        td_max = np.where(gate_ok, np.round(td_max, 2) if spec.round_outputs else td_max, 0.0)
        today_max_z[:, :, t] = td_max

        # Lookback sequence: indices [t - lookback + 1 .. t]
        lb_start = t - spec.lookback + 1
        # Build (S, P, L, 6) array of z values & presence mask
        z_seq = np.zeros((n_s, n_p, spec.lookback, n_v), dtype=np.float64)
        obs_seq = np.zeros((n_s, n_p, spec.lookback, n_v), dtype=bool)
        for k_idx, d in enumerate(range(lb_start, t + 1)):
            if d < 0:
                continue
            if d == t:
                x_d = x_today
                present_d = (~np.isnan(x_d)) & active_v
                z_d = z_today_raw
            else:
                x_d = vals_hist[:, :, d, :]
                present_d = (~np.isnan(x_d)) & active_v
                z_d = _z_from_values(x_d, mu, sd, active_v, eps=1e-6)
            z_seq[:, :, k_idx, :] = z_d
            obs_seq[:, :, k_idx, :] = present_d

        # Compute EWMA (with missing_mode handling) and/or CUSUM
        ewma_traj = np.zeros_like(z_seq)
        if spec.missing_mode == "zero":
            s_state = z_seq[:, :, 0, :].copy()
            ewma_traj[:, :, 0, :] = s_state / ewma_sigma
            for k_idx in range(1, spec.lookback):
                s_state = lam * z_seq[:, :, k_idx, :] + (1.0 - lam) * s_state
                ewma_traj[:, :, k_idx, :] = s_state / ewma_sigma
        elif spec.missing_mode == "skip":
            s_state = np.zeros((n_s, n_p, n_v), dtype=np.float64)
            seen = np.zeros((n_s, n_p, n_v), dtype=bool)
            for k_idx in range(spec.lookback):
                obs_k = obs_seq[:, :, k_idx, :]
                z_k = z_seq[:, :, k_idx, :]
                first_k = obs_k & (~seen)
                update_k = obs_k & seen
                s_state = np.where(first_k, z_k, np.where(update_k, lam * z_k + (1.0 - lam) * s_state, s_state))
                seen = seen | obs_k
                ewma_traj[:, :, k_idx, :] = s_state / ewma_sigma
        elif spec.missing_mode == "carry_decay":
            last_z = np.zeros((n_s, n_p, n_v), dtype=np.float64)
            seen = np.zeros((n_s, n_p, n_v), dtype=bool)
            s_state = np.zeros((n_s, n_p, n_v), dtype=np.float64)
            for k_idx in range(spec.lookback):
                obs_k = obs_seq[:, :, k_idx, :]
                z_k = z_seq[:, :, k_idx, :]
                eff_z = np.where(obs_k, z_k, np.where(seen, spec.carry_decay * last_z, 0.0))
                last_z = eff_z
                if k_idx == 0:
                    s_state = eff_z.copy()
                else:
                    s_state = lam * eff_z + (1.0 - lam) * s_state
                seen = seen | obs_k
                ewma_traj[:, :, k_idx, :] = s_state / ewma_sigma
        else:
            raise ValueError(f"Unknown missing_mode: {spec.missing_mode}")

        smoothed_v = ewma_traj[:, :, -1, :]
        if spec.round_outputs:
            smoothed_v = np.round(smoothed_v, 4)

        smoothed_v = np.where(gate_ok[:, :, None], smoothed_v, 0.0)
        t_vital[:, :, t, :] = smoothed_v

        abs_tv = np.abs(smoothed_v)
        tz = np.max(abs_tv, axis=2)
        if spec.round_outputs:
            tz = np.round(tz, 4)
        tz = np.where(gate_ok, tz, 0.0)

        # Track concordance & persistence across time
        n_high_v = (abs_tv >= spec.high_thr).sum(axis=2).astype(np.int8)
        concordant_vitals[:, :, t] = np.where(gate_ok, n_high_v, 0)

        is_high_v = (abs_tv >= spec.high_thr) & gate_ok[:, :, None]
        # Only reset/advance on scored days (if day t is absent from scoring, hold or reset cleanly)
        cur_high_persist = np.where(is_high_v, prev_high_vital + 1, 0)
        prev_high_vital = cur_high_persist
        max_persist_high = cur_high_persist.max(axis=2).astype(np.int16)
        persistence_days[:, :, t] = np.where(gate_ok, max_persist_high, 0)

        if spec.mode == "ewma":
            t_star[:, :, t] = tz
            tr = np.zeros((n_s, n_p), dtype=np.int8)
            tr = np.where(tz >= spec.mod_thr, 1, tr)
            tr = np.where(tz >= spec.high_thr, 2, tr)
            tr = np.where(tz >= spec.crit_thr, 3, tr)

            if spec.concordance_rule == "concordant2_or_persist2":
                # Escalate to High/Critical only if >= 2 vitals >= high_thr OR same vital >= high_thr 2 consecutive days
                allow_high = (n_high_v >= 2) | (max_persist_high >= 2)
                tr = np.where((tr >= 2) & (~allow_high), 1, tr)
            elif spec.concordance_rule != "none":
                raise ValueError(f"Unknown concordance_rule: {spec.concordance_rule}")

        elif spec.mode in ("cusum", "ewma_or_cusum"):
            c_pos = np.zeros((n_s, n_p, n_v), dtype=np.float64)
            c_neg = np.zeros((n_s, n_p, n_v), dtype=np.float64)
            for k_idx in range(spec.lookback):
                z_k = z_seq[:, :, k_idx, :]
                c_pos = np.maximum(0.0, c_pos + z_k - spec.cusum_k)
                c_neg = np.maximum(0.0, c_neg - z_k - spec.cusum_k)
            c_stat = np.max(np.maximum(c_pos, c_neg), axis=2)
            c_stat = np.where(gate_ok, c_stat, 0.0)

            tr_c = np.zeros((n_s, n_p), dtype=np.int8)
            tr_c = np.where(c_stat >= spec.cusum_mod_thr, 1, tr_c)
            tr_c = np.where(c_stat >= spec.cusum_high_thr, 2, tr_c)
            tr_c = np.where(c_stat >= spec.cusum_crit_thr, 3, tr_c)

            if spec.mode == "cusum":
                t_star[:, :, t] = c_stat
                tr = tr_c
            else:
                # Combined continuous score normalized relative to High thresholds
                t_star[:, :, t] = np.maximum(tz, c_stat * (spec.high_thr / max(spec.cusum_high_thr, 1e-6)))
                tr_e = np.zeros((n_s, n_p), dtype=np.int8)
                tr_e = np.where(tz >= spec.mod_thr, 1, tr_e)
                tr_e = np.where(tz >= spec.high_thr, 2, tr_e)
                tr_e = np.where(tz >= spec.crit_thr, 3, tr_e)
                if spec.concordance_rule == "concordant2_or_persist2":
                    allow_high = (n_high_v >= 2) | (max_persist_high >= 2)
                    tr_e = np.where((tr_e >= 2) & (~allow_high), 1, tr_e)
                tr = np.maximum(tr_e, tr_c)

        elif spec.mode == "fuzzy":
            # Stateless persistence inside the 14-day window: consecutive trailing steps with max_v |T_v(k)| >= mod_thr
            abs_traj = np.max(np.abs(ewma_traj), axis=3)  # (S, P, L)
            persist_win = np.zeros((n_s, n_p), dtype=np.float64)
            active_streak = np.ones((n_s, n_p), dtype=bool)
            for k_idx in range(spec.lookback - 1, -1, -1):
                above_k = abs_traj[:, :, k_idx] >= spec.mod_thr
                active_streak = active_streak & above_k
                persist_win += active_streak.astype(np.float64)
            n_dev_v = np.sum(np.maximum(abs_tv, np.abs(z_today_raw)) >= spec.mod_thr, axis=2).astype(np.float64)
            risk_score, tr = _eval_fuzzy_sugeno(
                t_star=tz,
                today_max_z=td_max,
                n_dev_vitals=n_dev_v,
                persist_days=persist_win,
                params=spec.fuzzy_params,
            )
            t_star[:, :, t] = np.where(gate_ok, risk_score, 0.0)
        else:
            raise ValueError(f"Unknown mode: {spec.mode}")

        # Spike guard: today's max |z| >= spike_guard forces Critical
        if spec.spike_guard is not None:
            tr = np.where(td_max >= spec.spike_guard, 3, tr)

        tiers[:, :, t] = np.where(gate_ok, tr, 0)

    return {
        "t_star": t_star,
        "t_vital": t_vital,
        "today_max_z": today_max_z,
        "tiers": tiers,
        "active_any": active_any,
        "concordant_vitals": concordant_vitals,
        "persistence_days": persistence_days,
    }


def _episode_metrics_one_seed(
    alerts_sp: np.ndarray,   # (P, T) int/bool
    labels_sp: np.ndarray,   # (P, T) int
    mask_sp: np.ndarray,     # (P, T) bool (scored days)
    persona_ids: np.ndarray, # (P,)
) -> Dict[str, float]:
    """Compute episode-level metrics for a single seed across personas."""
    n_episodes = 0
    n_detected = 0
    n_missed = 0
    ttfa_list: List[int] = []
    lead_all_list: List[int] = []
    lead_det_list: List[int] = []

    p5_lead: Optional[int] = None
    p5_no_alert = 0

    fa_episodes = 0
    non_event_days = 0

    n_p = alerts_sp.shape[0]
    for pi in range(n_p):
        m = mask_sp[pi]
        al = alerts_sp[pi][m].astype(np.int8)
        lb = labels_sp[pi][m].astype(np.int8)
        n_len = len(lb)
        if n_len == 0:
            continue

        non_event_days += int(np.sum(lb == 0))

        # False-alert episodes: maximal contiguous runs of (lb == 0) & (al == 1)
        fa_flag = (lb == 0) & (al == 1)
        if np.any(fa_flag):
            starts = fa_flag & (~np.concatenate(([False], fa_flag[:-1])))
            fa_episodes += int(np.sum(starts))

        # Event episodes: maximal contiguous runs of lb == 1
        in_ep = False
        ep_start = 0
        for idx in range(n_len):
            if lb[idx] == 1 and not in_ep:
                in_ep = True
                ep_start = idx
            elif lb[idx] == 0 and in_ep:
                in_ep = False
                ep_end = idx - 1
                n_episodes += 1
                seg = al[ep_start : ep_end + 1]
                hits = np.flatnonzero(seg == 1)
                if hits.size > 0:
                    n_detected += 1
                    first_rel = int(hits[0])
                    ttfa_list.append(first_rel)
                    lead = (ep_end - ep_start) - first_rel
                    lead_all_list.append(lead)
                    lead_det_list.append(lead)
                    if int(persona_ids[pi]) == 5 and p5_lead is None:
                        p5_lead = lead
                else:
                    n_missed += 1
                    lead_all_list.append(0)
        if in_ep:
            ep_end = n_len - 1
            n_episodes += 1
            seg = al[ep_start : ep_end + 1]
            hits = np.flatnonzero(seg == 1)
            if hits.size > 0:
                n_detected += 1
                first_rel = int(hits[0])
                ttfa_list.append(first_rel)
                lead = (ep_end - ep_start) - first_rel
                lead_all_list.append(lead)
                lead_det_list.append(lead)
                if int(persona_ids[pi]) == 5 and p5_lead is None:
                    p5_lead = lead
            else:
                n_missed += 1
                lead_all_list.append(0)

        if int(persona_ids[pi]) == 5 and p5_lead is None:
            p5_no_alert = 1

    ep_det_rate = (n_detected / n_episodes) if n_episodes > 0 else 0.0
    ep_ttfa = float(np.mean(ttfa_list)) if ttfa_list else np.nan
    ep_lead_all = float(np.mean(lead_all_list)) if lead_all_list else 0.0
    ep_lead_det = float(np.mean(lead_det_list)) if lead_det_list else np.nan
    ep_fa_wk = (fa_episodes / max(1, non_event_days)) * 7.0

    return {
        "ep_detection_rate": ep_det_rate,
        "ep_ttfa_days": ep_ttfa,
        "ep_lead_time_days": ep_lead_all,
        "ep_lead_time_detected_days": ep_lead_det,
        "ep_missed_episodes": float(n_missed),
        "ep_fa_per_week": ep_fa_wk,
        "p5_lead_time": float(p5_lead if p5_lead is not None else 0),
        "p5_no_alert": float(p5_no_alert),
    }


def evaluate_arm(
    data: CohortData,
    tiers: np.ndarray,       # (S, P, T) int8
    scores: np.ndarray,      # (S, P, T) float64
    arm_name: str,
    include_auroc: bool = True,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Compute per-seed and summary (mean + 95% t-CI) tables at Moderate+ and High+."""
    n_s, n_p, n_t = tiers.shape
    cat_arr = data.categories  # (P,)
    cat_3d = np.broadcast_to(cat_arr[None, :, None], (n_s, n_p, n_t))

    per_seed_rows: List[Dict[str, Any]] = []
    for si, seed in enumerate(data.seeds):
        m = data.scored_mask[si]
        y_true = data.labels[si][m]
        sc = scores[si][m]
        cats = cat_3d[si][m]
        tr = tiers[si][m]

        inlier = y_true == 0
        total_inlier = max(1, int(np.sum(inlier)))

        crisis_m = (cats == "Acute Crisis") & (y_true == 1)
        drift_m = (cats == "Gradual Drift") & (y_true == 1)
        stable_m = (cats == "Stable Inlier") & (y_true == 0)
        hard_m = (cats == "Hard Negative") & (y_true == 0)
        blip_m = (cats == "Transient Blip") & (y_true == 0)

        if include_auroc and len(np.unique(y_true)) > 1:
            auroc = float(roc_auc_score(y_true, sc))
            auprc = float(average_precision_score(y_true, sc))
        else:
            auroc = np.nan
            auprc = np.nan

        for level_name, thr_rank in (("Moderate+", 1), ("High+", 2)):
            al = (tr >= thr_rank).astype(np.int8)
            tp = int(np.sum((al == 1) & (y_true == 1)))
            fp = int(np.sum((al == 1) & (y_true == 0)))
            fn = int(np.sum((al == 0) & (y_true == 1)))
            tn = int(np.sum((al == 0) & (y_true == 0)))

            sens = tp / (tp + fn) if (tp + fn) > 0 else 0.0
            spec = tn / (tn + fp) if (tn + fp) > 0 else 0.0
            fpr = 1.0 - spec
            fa_wk = (fp / total_inlier) * 7.0

            sens_crisis = float(np.mean(al[crisis_m])) if np.any(crisis_m) else np.nan
            sens_drift = float(np.mean(al[drift_m])) if np.any(drift_m) else np.nan
            spec_stable = float(1.0 - np.mean(al[stable_m])) if np.any(stable_m) else np.nan
            spec_hard = float(1.0 - np.mean(al[hard_m])) if np.any(hard_m) else np.nan
            fa_blip = float(np.mean(al[blip_m])) if np.any(blip_m) else np.nan

            al_sp = (tiers[si] >= thr_rank).astype(np.int8)
            ep_m = _episode_metrics_one_seed(
                al_sp, data.labels[si], data.scored_mask[si], data.persona_ids
            )

            row = {
                "seed": int(seed),
                "threshold": level_name,
                "arm": arm_name,
                "auroc": auroc,
                "auprc": auprc,
                "sensitivity": sens,
                "specificity": spec,
                "fpr": fpr,
                "alerts_per_week": fa_wk,
                "sens_crisis": sens_crisis,
                "sens_drift": sens_drift,
                "spec_stable": spec_stable,
                "spec_hard_neg": spec_hard,
                "fa_blip_rate": fa_blip,
                **ep_m,
            }
            per_seed_rows.append(row)

    df_seed = pd.DataFrame(per_seed_rows)

    metric_cols = [
        "auroc",
        "auprc",
        "sensitivity",
        "specificity",
        "fpr",
        "alerts_per_week",
        "sens_crisis",
        "sens_drift",
        "spec_stable",
        "spec_hard_neg",
        "fa_blip_rate",
        "ep_detection_rate",
        "ep_ttfa_days",
        "ep_lead_time_days",
        "ep_lead_time_detected_days",
        "ep_fa_per_week",
        "p5_lead_time",
    ]
    summary_rows: List[Dict[str, Any]] = []
    for level_name in ("Moderate+", "High+"):
        sub = df_seed[df_seed["threshold"] == level_name]
        srow: Dict[str, Any] = {"Threshold": level_name, "Arm": arm_name}
        for col in metric_cols:
            vals = sub[col].dropna().to_numpy(dtype=float)
            n = vals.size
            if n == 0:
                mean, ci = np.nan, np.nan
            elif n == 1:
                mean, ci = float(vals[0]), 0.0
            else:
                mean = float(np.mean(vals))
                t_crit = float(stats.t.ppf(0.975, df=n - 1))
                ci = t_crit * float(stats.sem(vals))
            srow[f"{col}_mean"] = round(mean, 4) if not np.isnan(mean) else np.nan
            srow[f"{col}_ci95"] = round(ci, 4) if not np.isnan(ci) else np.nan
        srow["ep_missed_total"] = int(sub["ep_missed_episodes"].sum())
        srow["p5_no_alert_seeds"] = int(sub["p5_no_alert"].sum())
        summary_rows.append(srow)

    df_summary = pd.DataFrame(summary_rows)
    return df_seed, df_summary


def run_tier_arms(
    data: CohortData,
    v3_spec: Optional[L2Spec] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Evaluate Layer 1, Layer 2 v1/v2 (+ optional v3), Hybrid v1/v2 (+ optional v3) via fast path."""
    v1_out = l2_variant(
        data,
        L2Spec(
            name="Layer 2 v1",
            mode="v1",
            baseline_mode="v1_rounded",
            round_outputs=True,
        ),
    )
    v2_out = l2_variant(
        data,
        L2Spec(
            name="Layer 2 v2",
            mode="ewma",
            lam=0.3,
            lookback=14,
            baseline_mode="mean_std",
            round_outputs=True,
        ),
    )

    arms_data = [
        ("Layer 1", data.l1_tiers, data.l1_scores),
        ("Layer 2 v1", v1_out["tiers"], v1_out["t_star"]),
        ("Layer 2 v2", v2_out["tiers"], v2_out["t_star"]),
        (
            "Hybrid v1",
            np.maximum(data.l1_tiers, v1_out["tiers"]),
            data.l1_scores + np.maximum(0.0, v1_out["t_star"] - 1.0) * 2.0,
        ),
        (
            "Hybrid v2",
            np.maximum(data.l1_tiers, v2_out["tiers"]),
            data.l1_scores + np.maximum(0.0, v2_out["t_star"] - 1.0) * 2.0,
        ),
    ]

    if v3_spec is not None:
        v3_out = l2_variant(data, v3_spec)
        arms_data.append((v3_spec.name, v3_out["tiers"], v3_out["t_star"]))
        if v3_spec.mode == "fuzzy":
            hyb_score = data.l1_scores + v3_out["t_star"] * 6.0
        else:
            hyb_score = data.l1_scores + np.maximum(0.0, v3_out["t_star"] - 1.0) * 2.0
        arms_data.append((f"Hybrid {v3_spec.name.replace('Layer 2 ', '')}", np.maximum(data.l1_tiers, v3_out["tiers"]), hyb_score))

    seed_dfs = []
    sum_dfs = []
    for name, t_arr, s_arr in arms_data:
        ds, dsum = evaluate_arm(data, t_arr, s_arr, name)
        seed_dfs.append(ds)
        sum_dfs.append(dsum)

    return pd.concat(seed_dfs, ignore_index=True), pd.concat(sum_dfs, ignore_index=True)


def verify_phase1_acceptance() -> bool:
    """Run all four Phase 1 acceptance checks and print outputs."""
    print("=" * 80)
    print("PHASE 1 ACCEPTANCE VERIFICATION")
    print("=" * 80)

    # Cache build vs warm fast-path timing on 301-330
    t_load0 = time.perf_counter()
    data_301 = load_or_build_cohort(range(301, 331), range(1, 25), cache_name="cohort_301_330")
    t_load = time.perf_counter() - t_load0

    t_eval0 = time.perf_counter()
    _, sum_301 = run_tier_arms(data_301)
    t_eval = time.perf_counter() - t_eval0

    # (i) Reproduce v2_benchmark_summary.csv (301-330)
    ref_csv = os.path.join(os.path.dirname(__file__), "results", "v2_benchmark_summary.csv")
    df_ref = pd.read_csv(ref_csv)

    print("\n--- Check (i): Layer 2 v2 & Hybrid v2 vs v2_benchmark_summary.csv (seeds 301-330) ---")
    max_diff_v2 = 0.0
    check_cols = [
        ("sensitivity_mean", "sensitivity_mean"),
        ("specificity_mean", "specificity_mean"),
        ("alerts_per_week_mean", "alerts_per_week_mean"),
        ("auroc_mean", "auroc_mean"),
        ("auprc_mean", "auprc_mean"),
    ]
    rows_i = []
    for thr in ("Moderate+", "High+"):
        for arm in ("Layer 1", "Layer 2 v2", "Hybrid v2"):
            r_fast = sum_301[(sum_301["Threshold"] == thr) & (sum_301["Arm"] == arm)].iloc[0]
            r_ref = df_ref[(df_ref["Threshold"] == thr) & (df_ref["Arm"] == arm)].iloc[0]
            diffs = [abs(float(r_fast[c1]) - float(r_ref[c2])) for c1, c2 in check_cols]
            w_diff = max(diffs)
            if arm in ("Layer 2 v2", "Hybrid v2"):
                max_diff_v2 = max(max_diff_v2, w_diff)
            rows_i.append(
                {
                    "Threshold": thr,
                    "Arm": arm,
                    "sens": r_fast["sensitivity_mean"],
                    "spec": r_fast["specificity_mean"],
                    "FA/wk": r_fast["alerts_per_week_mean"],
                    "AUROC": r_fast["auroc_mean"],
                    "AUPRC": r_fast["auprc_mean"],
                    "ep_det": r_fast["ep_detection_rate_mean"],
                    "ep_FA/wk": r_fast["ep_fa_per_week_mean"],
                    "max_diff_vs_csv": round(w_diff, 6),
                }
            )
    print(pd.DataFrame(rows_i).to_string(index=False))
    pass_i = max_diff_v2 < 1e-4
    print(f"Check (i) max abs diff (L2 v2 & Hybrid v2): {max_diff_v2:.6f} -> {'PASS' if pass_i else 'FAIL'}")

    # (ii) Reproduce v1 on 301-330 (< 1e-4) and Hybrid v1 on 101-130 (0.9302 / 0.5033 / 3.4768 +/- 5e-4)
    print("\n--- Check (ii): Layer 2 v1 & Hybrid v1 on 301-330 and 101-130 ---")
    max_diff_v1_301 = 0.0
    rows_ii = []
    for thr in ("Moderate+", "High+"):
        for arm in ("Layer 2 v1", "Hybrid v1"):
            r_fast = sum_301[(sum_301["Threshold"] == thr) & (sum_301["Arm"] == arm)].iloc[0]
            r_ref = df_ref[(df_ref["Threshold"] == thr) & (df_ref["Arm"] == arm)].iloc[0]
            diffs = [abs(float(r_fast[c1]) - float(r_ref[c2])) for c1, c2 in check_cols]
            w_diff = max(diffs)
            max_diff_v1_301 = max(max_diff_v1_301, w_diff)
            rows_ii.append(
                {
                    "Seeds": "301-330",
                    "Threshold": thr,
                    "Arm": arm,
                    "sens": r_fast["sensitivity_mean"],
                    "spec": r_fast["specificity_mean"],
                    "FA/wk": r_fast["alerts_per_week_mean"],
                    "AUROC": r_fast["auroc_mean"],
                    "AUPRC": r_fast["auprc_mean"],
                    "max_diff_vs_csv": round(w_diff, 6),
                }
            )

    data_101 = load_or_build_cohort(range(101, 131), range(1, 25), cache_name="cohort_101_130")
    _, sum_101 = run_tier_arms(data_101)
    h1_101 = sum_101[(sum_101["Threshold"] == "Moderate+") & (sum_101["Arm"] == "Hybrid v1")].iloc[0]
    diff_101 = max(
        abs(float(h1_101["sensitivity_mean"]) - 0.9302),
        abs(float(h1_101["specificity_mean"]) - 0.5033),
        abs(float(h1_101["alerts_per_week_mean"]) - 3.4768),
    )
    rows_ii.append(
        {
            "Seeds": "101-130",
            "Threshold": "Moderate+",
            "Arm": "Hybrid v1",
            "sens": h1_101["sensitivity_mean"],
            "spec": h1_101["specificity_mean"],
            "FA/wk": h1_101["alerts_per_week_mean"],
            "AUROC": h1_101["auroc_mean"],
            "AUPRC": h1_101["auprc_mean"],
            "max_diff_vs_csv": round(diff_101, 6),
        }
    )
    print(pd.DataFrame(rows_ii).to_string(index=False))
    pass_ii = (max_diff_v1_301 < 1e-4) and (diff_101 <= 5e-4)
    print(
        f"Check (ii) 301-330 max diff={max_diff_v1_301:.6f}, 101-130 Hybrid v1 max diff={diff_101:.6f} "
        f"-> {'PASS' if pass_ii else 'FAIL'}"
    )

    # (iii) Tier equality vs real compute_personalized_anomaly (ML off) on 500 random triples
    print("\n--- Check (iii): 500 Random (persona, seed, day) Triples vs Real Engine ---")
    os.environ["ENABLE_ML_BENCHMARK_ARMS"] = "false"
    from app.config import get_settings

    get_settings.cache_clear()
    rng = np.random.default_rng(202601)
    v2_out = l2_variant(data_301, L2Spec(name="Layer 2 v2", mode="ewma"))
    mismatches = 0
    # Cache generated readings per (seed, persona_id) during check to keep it crisp
    gen_cache: Dict[Tuple[int, int], Any] = {}
    for _ in range(500):
        si = int(rng.integers(0, len(data_301.seeds)))
        pi = int(rng.integers(0, len(data_301.persona_ids)))
        t = int(rng.integers(7, 75))
        seed = int(data_301.seeds[si])
        pid = int(data_301.persona_ids[pi])
        if (seed, pid) not in gen_cache:
            gen_cache[(seed, pid)], _ = generate_extended_persona(pid, seed, total_days=75)
        readings = gen_cache[(seed, pid)]
        curr = readings[t]
        start_w = max(0, t - MATURE_WINDOW_DAYS)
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
            for r in readings[start_w:t]
        ]
        res_engine = compute_personalized_anomaly(
            Layer2ScoringRequest(
                patientId=curr.patient_id,
                history=hist,
                currentReading=curr,
                currentDate=curr.recorded_at.date(),
            )
        )
        engine_tier = TIER_RANK[res_engine.layer2_tier]
        fast_tier = int(v2_out["tiers"][si, pi, t])
        if engine_tier != fast_tier:
            mismatches += 1

    pass_iii = mismatches == 0
    print(f"Check (iii) matches: {500 - mismatches}/500 ({100.0 * (500 - mismatches) / 500:.1f}%) -> {'PASS' if pass_iii else 'FAIL'}")

    # (iv) Wall-clock timing (already measured load/build + vectorised evaluation; also measure warm reload + eval)
    t_warm0 = time.perf_counter()
    data_warm = load_or_build_cohort(range(301, 331), range(1, 25), cache_name="cohort_301_330")
    t_warm_load = time.perf_counter() - t_warm0
    t_v2_only0 = time.perf_counter()
    _ = l2_variant(data_warm, L2Spec(name="Layer 2 v2", mode="ewma"))
    t_v2_only = time.perf_counter() - t_v2_only0

    print("\n--- Check (iv): Wall-Clock Timing (30 seeds x 24 personas = 48,960 evaluations) ---")
    print(f"  Cohort load/build (with Layer 1 caching): {t_load:.3f} s")
    print(f"  Warm cache reload (.npz):                 {t_warm_load:.4f} s")
    print(f"  Full 5-arm tier-only eval + CI metrics:   {t_eval:.3f} s")
    print(f"  Single L2 variant vectorised eval:        {t_v2_only:.4f} s")

    # Side-by-side day-level + episode-level summary preview for 301-330
    print("\n--- Day-level & Episode-level Side-by-Side (Seeds 301-330) ---")
    cols_show = [
        "Threshold",
        "Arm",
        "sensitivity_mean",
        "specificity_mean",
        "alerts_per_week_mean",
        "ep_detection_rate_mean",
        "ep_ttfa_days_mean",
        "ep_lead_time_days_mean",
        "ep_fa_per_week_mean",
        "ep_missed_total",
    ]
    print(sum_301[cols_show].to_string(index=False))

    all_ok = pass_i and pass_ii and pass_iii
    print(f"\nPHASE 1 OVERALL: {'ALL CHECKS PASSED' if all_ok else 'FAILED'}")
    return all_ok


if __name__ == "__main__":
    ok = verify_phase1_acceptance()
    sys.exit(0 if ok else 1)
