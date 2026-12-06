# Directory - ai-engine/benchmarks/cohort_ext.py

"""Extended Cohort, Stress Wrappers, Timeline-Trim & Drift-Rate Generators.

All new persona parameters (IDs 25-32) are illustrative stress-test settings
designed to probe failure modes not covered by personas 1-24. They contain no
external citations or fabricated PMIDs/DOIs.

Design guarantees:
- Independent RNG stream per (seed, persona_id): np.random.default_rng(seed + persona_id * 1000).
- Personas 1-24 reproduce generate_longitudinal_persona() bit-for-bit when stress options are off.
- Separate RNG streams for whole-day missingness (offset +555), per-vital missingness (+666),
  and additive device noise (+777) so stress=off leaves originals untouched.
- Respects physiological bounds (SBP >= DBP + 12, SpO2 and temp clipping, closed symptom vocab).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.models.vitals import VitalsReading  # noqa: E402
from app.scoring.constants import PHYSIOLOGICAL_LIMITS, TRACKED_VITALS  # noqa: E402
from benchmarks.cohort_config import (  # noqa: E402
    COHORT_METADATA,
    PersonaMetadata,
    generate_longitudinal_persona,
)


EXTENDED_COHORT_METADATA: Dict[int, PersonaMetadata] = {
    25: PersonaMetadata(
        id=25,
        name="Baseline-Absorbed Slow Drift",
        age=75,
        sex="Male",
        category="Gradual Drift",
        primary_citation="Illustrative stress-test settings (synthetic benchmark probe)",
        citation_identifiers="N/A (illustrative stress-test)",
        clinical_findings="From day 41, SBP +0.5/day and HR +0.3/day for 31 days; crash on day 72 (SBP 185, HR 112, dyspnea).",
    ),
    26: PersonaMetadata(
        id=26,
        name="Benign Regime Shift (New Medication)",
        age=70,
        sex="Female",
        category="Stable Inlier",
        primary_citation="Illustrative stress-test settings (synthetic benchmark probe)",
        citation_identifiers="N/A (illustrative stress-test)",
        clinical_findings="From day 40, SBP shifts -10 mmHg and HR -6 bpm permanently (benign treatment response).",
    ),
    27: PersonaMetadata(
        id=27,
        name="Autocorrelated AR(1) Inlier",
        age=72,
        sex="Male",
        category="Hard Negative",
        primary_citation="Illustrative stress-test settings (synthetic benchmark probe)",
        citation_identifiers="N/A (illustrative stress-test)",
        clinical_findings="Stationary AR(1) noise (phi=0.6) matching Persona 1 stationary SD across all vitals.",
    ),
    28: PersonaMetadata(
        id=28,
        name="Weekly-Pattern Weekend Inlier",
        age=69,
        sex="Female",
        category="Hard Negative",
        primary_citation="Illustrative stress-test settings (synthetic benchmark probe)",
        citation_identifiers="N/A (illustrative stress-test)",
        clinical_findings="Benign weekend elevation (+5 mmHg SBP, +4 bpm HR on Sat/Sun).",
    ),
    29: PersonaMetadata(
        id=29,
        name="Two-Vital Subtle Drift",
        age=77,
        sex="Male",
        category="Gradual Drift",
        primary_citation="Illustrative stress-test settings (synthetic benchmark probe)",
        citation_identifiers="N/A (illustrative stress-test)",
        clinical_findings="HR +0.7/day and RR +0.25/day across days 41-55; crash day 56 with dyspnea.",
    ),
    30: PersonaMetadata(
        id=30,
        name="Heavy-Tailed Student-t Inlier",
        age=73,
        sex="Female",
        category="Hard Negative",
        primary_citation="Illustrative stress-test settings (synthetic benchmark probe)",
        citation_identifiers="N/A (illustrative stress-test)",
        clinical_findings="Student-t (df=4) noise scaled by 1/sqrt(2) to match Persona 1 SD.",
    ),
    31: PersonaMetadata(
        id=31,
        name="Short Fast Decline",
        age=78,
        sex="Male",
        category="Gradual Drift",
        primary_citation="Illustrative stress-test settings (synthetic benchmark probe)",
        citation_identifiers="N/A (illustrative stress-test)",
        clinical_findings="SpO2 -1.0%/day and RR +0.8 br/min/day on days 50-55; crash day 56 (SpO2 86%).",
    ),
    32: PersonaMetadata(
        id=32,
        name="Short Sustained Excursion",
        age=71,
        sex="Female",
        category="Gradual Drift",
        primary_citation="Illustrative stress-test settings (synthetic benchmark probe)",
        citation_identifiers="N/A (illustrative stress-test)",
        clinical_findings="Sustained SBP +14 mmHg excursion across days 45-49, then returns to baseline.",
    ),
}

ALL_COHORT_METADATA: Dict[int, PersonaMetadata] = {**COHORT_METADATA, **EXTENDED_COHORT_METADATA}

DEVICE_NOISE_SD: Dict[str, float] = {
    "systolic_bp": 3.0,
    "diastolic_bp": 2.0,
    "heart_rate": 2.0,
    "spo2": 0.7,
    "temperature_c": 0.1,
    "respiration_rate": 1.0,
}

# Event/crash 1-indexed day in original 75-day series for timeline-trim cold-start suite
ACUTE_EVENT_DAY: Dict[int, int] = {3: 51, 4: 46, 13: 48, 14: 52, 15: 44}
DRIFT_CRASH_DAY: Dict[int, int] = {5: 56, 10: 56, 11: 58, 12: 56, 23: 54, 24: 54}


def _clip_vitals(
    sbp: float,
    dbp: float,
    hr: float,
    spo2: float,
    temp: float,
    rr: float,
) -> Tuple[float, float, float, float, float, float]:
    """Enforce physiological limits and pulse pressure >= 12 mmHg."""
    dbp = min(PHYSIOLOGICAL_LIMITS["diastolic_bp"]["max"] - 15.0, max(PHYSIOLOGICAL_LIMITS["diastolic_bp"]["min"], dbp))
    sbp = min(PHYSIOLOGICAL_LIMITS["systolic_bp"]["max"], max(sbp, dbp + 12.0))
    hr = min(PHYSIOLOGICAL_LIMITS["heart_rate"]["max"], max(PHYSIOLOGICAL_LIMITS["heart_rate"]["min"], hr))
    spo2 = min(100.0, max(75.0, spo2))
    temp = min(42.0, max(34.0, temp))
    rr = min(PHYSIOLOGICAL_LIMITS["respiration_rate"]["max"], max(PHYSIOLOGICAL_LIMITS["respiration_rate"]["min"], rr))
    return sbp, dbp, hr, spo2, temp, rr


def generate_extended_persona(
    persona_id: int,
    seed: int,
    total_days: int = 75,
) -> Tuple[List[VitalsReading], List[int]]:
    """Generate longitudinal readings for persona_id in 1..32.

    For persona_id in 1..24, delegates directly to generate_longitudinal_persona().
    For persona_id in 25..32, uses rng = np.random.default_rng(seed + persona_id * 1000).
    """
    if 1 <= persona_id <= 24:
        return generate_longitudinal_persona(persona_id, seed, total_days=total_days)

    if persona_id not in EXTENDED_COHORT_METADATA:
        raise ValueError(f"Unsupported persona_id={persona_id}; expected 1..32")

    rng = np.random.default_rng(seed + persona_id * 1000)
    readings: List[VitalsReading] = []
    labels: List[int] = []
    start_date = date(2026, 1, 1)

    # Persona 1 baseline means & SDs
    p1_means = np.array([122.0, 78.0, 68.0, 97.0, 36.6, 16.0], dtype=float)
    p1_stds = np.array([3.5, 2.5, 3.0, 0.8, 0.15, 1.0], dtype=float)

    # AR(1) state for persona 27 (initialized from stationary distribution)
    ar_phi = 0.6
    ar_innov_scale = np.sqrt(1.0 - ar_phi**2) * p1_stds
    ar_state = rng.normal(0.0, p1_stds) if persona_id == 27 else None

    for day in range(1, total_days + 1):
        curr_date = start_date + timedelta(days=day - 1)
        dt = datetime.combine(curr_date, datetime.min.time(), tzinfo=timezone.utc)
        patient_id = f"PAT_P{persona_id}_S{seed}"

        if persona_id == 27:
            # Stationary AR(1) inlier
            if day > 1:
                ar_state = ar_phi * ar_state + rng.normal(0.0, ar_innov_scale)
            vals_vec = p1_means + ar_state
            sbp, dbp, hr, spo2, temp, rr = [float(x) for x in vals_vec]
            symptoms: List[str] = []
            is_event = 0
        elif persona_id == 30:
            # Heavy-tailed Student-t df=4 scaled to Persona 1 SD (std(t_4) = sqrt(2))
            t_draws = rng.standard_t(df=4, size=6) / np.sqrt(2.0)
            vals_vec = p1_means + t_draws * p1_stds
            sbp, dbp, hr, spo2, temp, rr = [float(x) for x in vals_vec]
            symptoms = []
            is_event = 0
        else:
            sbp = float(rng.normal(122.0, 3.5))
            dbp = float(rng.normal(78.0, 2.5))
            hr = float(rng.normal(68.0, 3.0))
            spo2 = float(rng.normal(97.0, 0.8))
            temp = float(rng.normal(36.6, 0.15))
            rr = float(rng.normal(16.0, 1.0))
            symptoms = []
            is_event = 0

            if persona_id == 25:
                # Baseline-absorbed slow drift: days 41-71 slope, crash day 72
                if 41 <= day <= 71:
                    step = day - 40
                    sbp += step * 0.5
                    hr += step * 0.3
                    is_event = 1
                elif day == 72:
                    sbp = 185.0
                    hr = 112.0
                    symptoms = ["dyspnea"]
                    is_event = 1
                elif day > 72:
                    sbp = float(rng.normal(134.0, 4.0))
                    hr = float(rng.normal(74.0, 3.0))

            elif persona_id == 26:
                # Benign regime shift from day 40 permanently (new medication)
                if day >= 40:
                    sbp -= 10.0
                    hr -= 6.0

            elif persona_id == 28:
                # Weekly-pattern inlier: weekend (Sat/Sun) SBP +5, HR +4
                if curr_date.weekday() in (5, 6):
                    sbp += 5.0
                    hr += 4.0

            elif persona_id == 29:
                # Two-vital subtle drift: HR +0.7/day, RR +0.25/day days 41-55; crash day 56
                if 41 <= day <= 55:
                    step = day - 40
                    hr += step * 0.7
                    rr += step * 0.25
                    is_event = 1
                elif day == 56:
                    hr = 110.0
                    rr = 26.0
                    spo2 = 91.0
                    symptoms = ["dyspnea"]
                    is_event = 1
                elif day > 56:
                    hr = float(rng.normal(74.0, 3.0))
                    rr = float(rng.normal(17.5, 1.0))

            elif persona_id == 31:
                # Short fast decline: SpO2 -1.0/day and RR +0.8/day, days 50-55; crash day 56 (SpO2 86)
                if 50 <= day <= 55:
                    step = day - 49
                    spo2 -= step * 1.0
                    rr += step * 0.8
                    is_event = 1
                elif day == 56:
                    spo2 = 86.0
                    rr = 28.0
                    hr = 104.0
                    symptoms = ["dyspnea"]
                    is_event = 1
                elif day > 56:
                    spo2 = float(rng.normal(95.0, 1.0))
                    rr = float(rng.normal(18.0, 1.0))

            elif persona_id == 32:
                # Short sustained excursion: SBP +14 for days 45-49, then returns
                if 45 <= day <= 49:
                    sbp += 14.0
                    is_event = 1

        sbp, dbp, hr, spo2, temp, rr = _clip_vitals(sbp, dbp, hr, spo2, temp, rr)

        reading = VitalsReading(
            patientId=patient_id,
            recordedAt=dt,
            systolicBp=round(float(sbp), 1),
            diastolicBp=round(float(dbp), 1),
            heartRate=round(float(hr), 1),
            spo2=round(float(spo2), 1),
            temperatureC=round(float(temp), 1),
            respirationRate=round(float(rr), 1),
            spo2Scale=1,
            onSupplementalOxygen=None,
            requestingRole="patient",
            symptomFlags=symptoms,
        )
        readings.append(reading)
        labels.append(is_event)

    return readings, labels


def apply_stress_wrappers(
    readings: List[VitalsReading],
    labels: List[int],
    persona_id: int,
    seed: int,
    p_day_missing: float = 0.0,
    p_vital_missing: float = 0.0,
    noise_k: float = 0.0,
) -> Tuple[List[Optional[VitalsReading]], List[int], np.ndarray, np.ndarray]:
    """Apply missingness and additive device-noise stress wrappers using separate RNG streams.

    When p_day_missing == 0 and p_vital_missing == 0 and noise_k == 0, returns the original
    readings and labels untouched (bit-for-bit identical).

    Returns:
      - stressed_readings: list of Optional[VitalsReading] (None when day missing or all vitals dropped)
      - labels: unchanged labels list
      - scored_mask: bool array (T,) False when day absent from check-in scoring
      - history_present: bool array (T,) False when day absent from history
    """
    n_t = len(readings)
    if p_day_missing == 0.0 and p_vital_missing == 0.0 and noise_k == 0.0:
        return (
            list(readings),
            list(labels),
            np.ones(n_t, dtype=bool),
            np.ones(n_t, dtype=bool),
        )

    rng_day = np.random.default_rng(seed + persona_id * 1000 + 555)
    rng_vital = np.random.default_rng(seed + persona_id * 1000 + 666)
    rng_noise = np.random.default_rng(seed + persona_id * 1000 + 777)

    stressed: List[Optional[VitalsReading]] = []
    scored_mask = np.ones(n_t, dtype=bool)
    history_present = np.ones(n_t, dtype=bool)

    camel_map = {
        "systolic_bp": "systolicBp",
        "diastolic_bp": "diastolicBp",
        "heart_rate": "heartRate",
        "spo2": "spo2",
        "temperature_c": "temperatureC",
        "respiration_rate": "respirationRate",
    }

    for t, r in enumerate(readings):
        day_dropped = bool(p_day_missing > 0.0 and rng_day.random() < p_day_missing)

        # Draw noise/missingness per vital unconditionally in stream order for stream cleanliness
        noise_draws = (
            {v: float(rng_noise.normal(0.0, noise_k * DEVICE_NOISE_SD[v])) for v in TRACKED_VITALS}
            if noise_k > 0.0
            else {v: 0.0 for v in TRACKED_VITALS}
        )
        vital_drops = (
            {v: bool(rng_vital.random() < p_vital_missing) for v in TRACKED_VITALS}
            if p_vital_missing > 0.0
            else {v: False for v in TRACKED_VITALS}
        )

        if day_dropped:
            stressed.append(None)
            scored_mask[t] = False
            history_present[t] = False
            continue

        vals: Dict[str, Optional[float]] = {}
        for v in TRACKED_VITALS:
            orig_v = getattr(r, v)
            if orig_v is None or vital_drops[v]:
                vals[v] = None
            else:
                vals[v] = float(orig_v) + noise_draws[v]

        # Enforce bounds on any present vitals
        if vals["diastolic_bp"] is not None:
            vals["diastolic_bp"] = min(
                PHYSIOLOGICAL_LIMITS["diastolic_bp"]["max"] - 15.0,
                max(PHYSIOLOGICAL_LIMITS["diastolic_bp"]["min"], vals["diastolic_bp"]),
            )
        if vals["systolic_bp"] is not None:
            min_sbp = (
                max(PHYSIOLOGICAL_LIMITS["systolic_bp"]["min"], vals["diastolic_bp"] + 12.0)
                if vals["diastolic_bp"] is not None
                else PHYSIOLOGICAL_LIMITS["systolic_bp"]["min"]
            )
            vals["systolic_bp"] = min(PHYSIOLOGICAL_LIMITS["systolic_bp"]["max"], max(min_sbp, vals["systolic_bp"]))
        if vals["heart_rate"] is not None:
            vals["heart_rate"] = min(
                PHYSIOLOGICAL_LIMITS["heart_rate"]["max"],
                max(PHYSIOLOGICAL_LIMITS["heart_rate"]["min"], vals["heart_rate"]),
            )
        if vals["spo2"] is not None:
            vals["spo2"] = min(100.0, max(50.0, vals["spo2"]))
        if vals["temperature_c"] is not None:
            vals["temperature_c"] = min(42.0, max(34.0, vals["temperature_c"]))
        if vals["respiration_rate"] is not None:
            vals["respiration_rate"] = min(
                PHYSIOLOGICAL_LIMITS["respiration_rate"]["max"],
                max(PHYSIOLOGICAL_LIMITS["respiration_rate"]["min"], vals["respiration_rate"]),
            )

        if all(vals[v] is None for v in TRACKED_VITALS):
            stressed.append(None)
            scored_mask[t] = False
            history_present[t] = False
            continue

        kwargs: Dict[str, Any] = {
            "patientId": r.patient_id,
            "recordedAt": r.recorded_at,
            "spo2Scale": r.spo2_scale,
            "onSupplementalOxygen": r.on_supplemental_oxygen,
            "requestingRole": r.requesting_role,
            "symptomFlags": list(r.symptom_flags),
            "adherenceRate7d": r.adherence_rate_7d,
        }
        for v in TRACKED_VITALS:
            kwargs[camel_map[v]] = round(vals[v], 1) if vals[v] is not None else None

        stressed.append(VitalsReading(**kwargs))

    return stressed, list(labels), scored_mask, history_present


def generate_timeline_trimmed_persona(
    persona_id: int,
    seed: int,
    target_day: int,
) -> Tuple[List[VitalsReading], List[int]]:
    """Drop the first k stable days so acute event or drift crash lands at 1-indexed target_day.

    No re-implementation of personas: slices generate_longitudinal_persona(persona_id, seed).
    """
    readings, labels = generate_longitudinal_persona(persona_id, seed, total_days=75)
    if persona_id in ACUTE_EVENT_DAY:
        orig_day = ACUTE_EVENT_DAY[persona_id]
    elif persona_id in DRIFT_CRASH_DAY:
        orig_day = DRIFT_CRASH_DAY[persona_id]
    else:
        raise ValueError(f"Persona {persona_id} is not in acute/drift timeline-trim set")

    k = orig_day - target_day
    if k < 0 or k >= len(readings):
        raise ValueError(f"Invalid target_day={target_day} for persona {persona_id} (orig_day={orig_day})")

    return readings[k:], labels[k:]


def generate_drift_rate_sweep_persona(
    slope_sbp: float,
    seed: int,
    stream_id: int = 100,
    total_days: int = 75,
) -> Tuple[List[VitalsReading], List[int]]:
    """Persona-1-like trajectory with 15-day SBP drift slope and HR slope = 0.6 * SBP slope.

    Days 1-40: Persona 1 stable baseline (label=0).
    Days 41-55: 15-day linear drift: SBP +step*slope_sbp, HR +step*(0.6*slope_sbp) (label=1).
    Days 56-75: Return to baseline (label=0). No artificial crash spike so pure drift sensitivity is measured.
    """
    rng = np.random.default_rng(seed + stream_id * 1000)
    readings: List[VitalsReading] = []
    labels: List[int] = []
    start_date = date(2026, 1, 1)
    hr_slope = 0.6 * slope_sbp

    for day in range(1, total_days + 1):
        curr_date = start_date + timedelta(days=day - 1)
        dt = datetime.combine(curr_date, datetime.min.time(), tzinfo=timezone.utc)
        patient_id = f"PAT_DRIFT_{slope_sbp}_S{seed}"

        sbp = float(rng.normal(122.0, 3.5))
        dbp = float(rng.normal(78.0, 2.5))
        hr = float(rng.normal(68.0, 3.0))
        spo2 = float(rng.normal(97.0, 0.8))
        temp = float(rng.normal(36.6, 0.15))
        rr = float(rng.normal(16.0, 1.0))
        is_event = 0

        if 41 <= day <= 55:
            step = day - 40
            sbp += step * slope_sbp
            hr += step * hr_slope
            is_event = 1

        sbp, dbp, hr, spo2, temp, rr = _clip_vitals(sbp, dbp, hr, spo2, temp, rr)
        readings.append(
            VitalsReading(
                patientId=patient_id,
                recordedAt=dt,
                systolicBp=round(sbp, 1),
                diastolicBp=round(dbp, 1),
                heartRate=round(hr, 1),
                spo2=round(spo2, 1),
                temperatureC=round(temp, 1),
                respirationRate=round(rr, 1),
                spo2Scale=1,
                requestingRole="patient",
                symptomFlags=[],
            )
        )
        labels.append(is_event)

    return readings, labels


def verify_phase2_acceptance() -> bool:
    """Verify Phase 2 acceptance criteria using throwaway seeds (999..1028, NOT 401-430)."""
    print("=" * 80)
    print("PHASE 2 ACCEPTANCE VERIFICATION")
    print("=" * 80)

    # 1. Bit-identical check on personas 1-24 x 3 seeds with stress options off
    check_seeds = [201, 202, 203]
    for s in check_seeds:
        for pid in range(1, 25):
            r_orig, l_orig = generate_longitudinal_persona(pid, s, total_days=75)
            r_ext, l_ext = generate_extended_persona(pid, s, total_days=75)
            r_wrap, l_wrap, sm, hp = apply_stress_wrappers(r_ext, l_ext, pid, s, 0.0, 0.0, 0.0)
            assert l_orig == l_ext == l_wrap
            assert bool(np.all(sm)) and bool(np.all(hp))
            assert r_orig == r_ext == r_wrap, f"Mismatch on pid={pid}, seed={s}"
    print("Bit-identical check (personas 1-24 x 3 seeds, stress=off): 72/72 PASS")

    # 2. Validate new personas 25-32 across 30 test seeds (999..1028)
    test_seeds = list(range(999, 1029))
    summary_rows = []
    for pid in range(25, 33):
        meta = EXTENDED_COHORT_METADATA[pid]
        event_counts = []
        for s in test_seeds:
            r_list, l_list = generate_extended_persona(pid, s, total_days=75)
            assert len(r_list) == 75 and len(l_list) == 75
            assert all(isinstance(r, VitalsReading) for r in r_list)
            event_counts.append(sum(l_list))
        assert len(set(event_counts)) == 1
        summary_rows.append(
            {
                "ID": pid,
                "Name": meta.name,
                "Category": meta.category,
                "n_event_days": event_counts[0],
                "Label rationale": meta.clinical_findings,
            }
        )

    df_summary = pd.DataFrame(summary_rows)
    print("\n--- Held-out Personas (25-32) Validated on 30 Throwaway Seeds (999-1028) ---")
    print(df_summary.to_string(index=False))

    # 3. Sanity check stress wrappers, timeline-trim, and drift-rate sweep on seed 999
    r_trim, l_trim = generate_timeline_trimmed_persona(3, 999, target_day=4)
    assert l_trim[3] == 1 and sum(l_trim) == 1
    r_dtrim, l_dtrim = generate_timeline_trimmed_persona(5, 999, target_day=10)
    assert l_dtrim[9] == 1
    for slope in (0.2, 0.35, 0.5, 0.75, 1.0, 1.5, 2.5):
        rd, ld = generate_drift_rate_sweep_persona(slope, 999)
        assert len(rd) == 75 and sum(ld) == 15
    for p_m in (0.1, 0.2, 0.3):
        rs, _, sm, hp = apply_stress_wrappers(r_trim, l_trim, 3, 999, p_day_missing=p_m)
        rs2, _, _, _ = apply_stress_wrappers(r_trim, l_trim, 3, 999, p_vital_missing=p_m, noise_k=2.0)
        assert len(rs) == len(r_trim) and len(rs2) == len(r_trim)
    print("\nStress wrappers, timeline-trim, and drift-rate sweep sanity checks: PASS")
    return True


if __name__ == "__main__":
    ok = verify_phase2_acceptance()
    sys.exit(0 if ok else 1)
