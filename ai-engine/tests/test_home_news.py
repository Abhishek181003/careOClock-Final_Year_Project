"""Comprehensive Unit Tests for Layer 1 Modified Home-NEWS & Care Additions."""

import os
from fastapi.testclient import TestClient
from app.main import app
from app.models.vitals import VitalsReading
from app.scoring.home_news import (
    compute_home_news,
    score_respiration_rate,
    score_spo2_scale1,
    score_spo2_scale2,
    score_systolic_bp,
    score_heart_rate,
    score_temperature,
    score_hypertension,
    score_symptoms,
    score_adherence,
)

client = TestClient(app)
VALID_KEY = os.getenv("AI_ENGINE_INTERNAL_KEY", "careoclock-internal-secret-key-dev")
AUTH_HEADERS = {"X-Internal-Service-Key": VALID_KEY}


def test_respiration_rate_scoring():
    assert score_respiration_rate(None) is None
    assert score_respiration_rate(8.0) == 3
    assert score_respiration_rate(10.0) == 1
    assert score_respiration_rate(16.0) == 0
    assert score_respiration_rate(22.0) == 2
    assert score_respiration_rate(26.0) == 3


def test_spo2_scale1_scoring():
    assert score_spo2_scale1(90.0) == 3
    assert score_spo2_scale1(92.0) == 2
    assert score_spo2_scale1(94.0) == 1
    assert score_spo2_scale1(98.0) == 0


def test_spo2_scale2_scoring_copd():
    # Target 88-92% on oxygen
    assert score_spo2_scale2(90.0, on_oxygen=True) == 0
    assert score_spo2_scale2(82.0, on_oxygen=True) == 3
    assert score_spo2_scale2(85.0, on_oxygen=True) == 2
    assert score_spo2_scale2(94.0, on_oxygen=True) == 1
    assert score_spo2_scale2(98.0, on_oxygen=True) == 3


def test_systolic_bp_scoring():
    assert score_systolic_bp(85.0) == 3
    assert score_systolic_bp(95.0) == 2
    assert score_systolic_bp(105.0) == 1
    assert score_systolic_bp(120.0) == 0
    assert score_systolic_bp(225.0) == 3


def test_heart_rate_scoring():
    assert score_heart_rate(38.0) == 3
    assert score_heart_rate(45.0) == 1
    assert score_heart_rate(72.0) == 0
    assert score_heart_rate(95.0) == 1
    assert score_heart_rate(115.0) == 2
    assert score_heart_rate(135.0) == 3


def test_temperature_scoring():
    assert score_temperature(34.5) == 3
    assert score_temperature(35.5) == 1
    assert score_temperature(36.8) == 0
    assert score_temperature(38.4) == 1
    assert score_temperature(39.5) == 2


def test_care_hypertension_staging():
    # Normal BP
    pts, urgency, _ = score_hypertension(120.0, 80.0)
    assert pts == 1  # DBP 80 is Stage 1
    assert not urgency

    pts, urgency, _ = score_hypertension(118.0, 75.0)
    assert pts == 0
    assert not urgency

    # Stage 2 HTN (SBP >= 140 or DBP >= 90)
    pts, urgency, _ = score_hypertension(145.0, 92.0)
    assert pts == 2
    assert not urgency

    # Hypertensive Crisis / Urgency (SBP >= 180 or DBP >= 120)
    pts, urgency, _ = score_hypertension(185.0, 110.0)
    assert pts == 3
    assert urgency


def test_care_symptoms_scoring():
    pts, esc = score_symptoms([])
    assert pts == 0
    assert esc == []

    pts, esc = score_symptoms(["dyspnea"])
    assert pts == 1
    assert esc == []

    pts, esc = score_symptoms(["chest_pain"])
    assert pts == 1
    assert "chest_pain" in esc


def test_out_of_vocabulary_symptoms_ignored_by_layer1():
    """Verify symptom strings outside the closed 7-symptom vocabulary are ignored by Layer 1."""
    # Personas 11, 12, 19, and 20 emit "fatigue" and "headache" outside CLINICAL_SYMPTOMS
    pts, esc = score_symptoms(["fatigue", "headache", "unknown_symptom"])
    assert pts == 0
    assert esc == []

    # Mixed valid + out-of-vocabulary only counts valid closed-vocabulary symptoms
    pts_mixed, esc_mixed = score_symptoms(["fatigue", "dyspnea", "headache"])
    assert pts_mixed == 1
    assert esc_mixed == []

    base_reading = VitalsReading(
        patientId="pat-vocab-test",
        systolicBp=120.0,
        diastolicBp=78.0,
        heartRate=70.0,
        spo2=97.0,
        temperatureC=36.6,
        respirationRate=16.0,
        symptomFlags=[],
    )
    oov_reading = VitalsReading(
        patientId="pat-vocab-test",
        systolicBp=120.0,
        diastolicBp=78.0,
        heartRate=70.0,
        spo2=97.0,
        temperatureC=36.6,
        respirationRate=16.0,
        symptomFlags=["fatigue", "headache"],
    )
    res_base = compute_home_news(base_reading)
    res_oov = compute_home_news(oov_reading)
    assert res_oov.care_component_points["symptoms"] == 0
    assert res_oov.layer1_tier == res_base.layer1_tier
    assert res_oov.care_additions_subtotal == res_base.care_additions_subtotal
    assert res_oov.escalators_triggered == res_base.escalators_triggered
    assert res_oov.plain_language_reason == res_base.plain_language_reason


def test_care_adherence_scoring():
    pts, _ = score_adherence(None)
    assert pts == 0
    pts, _ = score_adherence(0.95)
    assert pts == 0
    pts, _ = score_adherence(0.70)
    assert pts == 1
    pts, _ = score_adherence(0.40)
    assert pts == 2


def test_full_score_home_news_stable_reading():
    reading = VitalsReading(
        patientId="pat-101",
        systolicBp=120.0,
        diastolicBp=80.0,
        heartRate=72.0,
        spo2=98.0,
        temperatureC=36.6,
        respirationRate=16.0,
    )
    res = compute_home_news(reading)
    assert res.layer1_tier in ["Low", "Moderate"]
    assert res.news2_subtotal == 0
    assert not res.red_flag_triggered


def test_full_score_home_news_red_flag_escalation():
    # Severe tachycardia (HR = 135) triggers Red Flag 3 points
    reading = VitalsReading(
        patientId="pat-102",
        systolicBp=120.0,
        diastolicBp=80.0,
        heartRate=135.0,
        spo2=98.0,
        temperatureC=36.6,
    )
    res = compute_home_news(reading)
    assert res.red_flag_triggered
    assert res.layer1_tier in ["High", "Critical"]


def test_api_layer1_unauthorized_missing_key():
    payload = {
        "patientId": "pat-test",
        "systolicBp": 120.0,
        "diastolicBp": 80.0,
        "heartRate": 72.0,
        "spo2": 98.0,
        "temperatureC": 36.6,
    }
    response = client.post("/api/v1/score/layer1", json=payload)
    assert response.status_code == 401


def test_api_layer1_unauthorized_invalid_key():
    payload = {
        "patientId": "pat-test",
        "systolicBp": 120.0,
        "diastolicBp": 80.0,
        "heartRate": 72.0,
        "spo2": 98.0,
        "temperatureC": 36.6,
    }
    response = client.post(
        "/api/v1/score/layer1",
        json=payload,
        headers={"X-Internal-Service-Key": "wrong-key"},
    )
    assert response.status_code == 401


def test_api_layer1_authorized_success():
    payload = {
        "patientId": "pat-test",
        "systolicBp": 120.0,
        "diastolicBp": 80.0,
        "heartRate": 72.0,
        "spo2": 98.0,
        "temperatureC": 36.6,
    }
    response = client.post(
        "/api/v1/score/layer1",
        json=payload,
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["layer1_tier"] in ["Low", "Moderate"]
    assert data["news2_subtotal"] == 0


def test_hypertensive_urgency_missing_systolic_bp():
    """Exact crash case: systolic_bp=None with diastolic_bp>=120 must not raise TypeError."""
    from app.scoring.home_news import generate_plain_language_reason

    reading = VitalsReading(
        patientId="pat-partial-bp",
        systolicBp=None,
        diastolicBp=125.0,
        heartRate=74.0,
        spo2=97.0,
        temperatureC=36.6,
        respirationRate=16.0,
    )
    res = compute_home_news(reading)
    assert "hypertensive_urgency" in res.escalators_triggered
    assert res.layer1_tier in ("High", "Critical")
    assert "Diastolic 125 mmHg" in res.plain_language_reason
    assert "None" not in res.plain_language_reason

    for sym, expected_phrase in [("chest_pain", "chest pain"), ("confusion", "confusion")]:
        r_sym = VitalsReading(
            patientId="pat-partial-bp",
            systolicBp=None,
            diastolicBp=122.0,
            heartRate=74.0,
            spo2=97.0,
            temperatureC=36.6,
            symptomFlags=[sym],
        )
        res_sym = compute_home_news(r_sym)
        assert "hypertensive_urgency" in res_sym.escalators_triggered
        assert "Diastolic 122 mmHg" in res_sym.plain_language_reason
        assert expected_phrase in res_sym.plain_language_reason

    # Defensive check: direct call with missing red-flag vitals omits missing numbers cleanly
    all_rf = {k: 3 for k in ("temperature_c", "respiration_rate", "heart_rate", "spo2", "systolic_bp")}
    msg_multi = generate_plain_language_reason(
        "Critical", all_rf, {"hypertension": 0, "symptoms": 0, "adherence": 0}, [], reading
    )
    assert "None" not in msg_multi and msg_multi.startswith("Critical Risk:")
    single_rf_reading = VitalsReading(patientId="pat-only-dbp", diastolicBp=80.0)
    for k in ("temperature_c", "respiration_rate", "heart_rate", "spo2", "systolic_bp"):
        msg_s = generate_plain_language_reason(
            "High", {k: 3}, {"hypertension": 0, "symptoms": 0, "adherence": 0}, [], single_rf_reading
        )
        assert "None" not in msg_s and msg_s.startswith("High Risk:")


def test_safe_layer1_eval_equivalence_complete_and_partial():
    """Verify _safe_layer1_fallback_components matches compute_home_news 100% on 10k complete + 10k partial readings."""
    import numpy as np
    from app.scoring.constants import CLINICAL_SYMPTOMS
    from benchmarks.fast_eval import TIER_RANK
    from benchmarks.final_run import _safe_layer1_eval, _safe_layer1_fallback_components

    rng = np.random.default_rng(999)
    sym_keys = list(CLINICAL_SYMPTOMS.keys())

    def _random_reading(partial: bool, force_crash_case: bool = False) -> VitalsReading:
        if force_crash_case:
            sbp = None
            dbp = float(round(rng.uniform(120.0, 155.0), 1))
        else:
            drop_sbp = partial and rng.random() < 0.35
            drop_dbp = partial and rng.random() < 0.35
            dbp = None if drop_dbp else float(round(rng.uniform(40.0, 145.0), 1))
            if drop_sbp:
                sbp = None
            else:
                lo = 60.0 if dbp is None else max(60.0, dbp + 12.0)
                sbp = float(round(rng.uniform(lo, 240.0), 1))

        hr = None if (partial and rng.random() < 0.35) else float(round(rng.uniform(35.0, 160.0), 1))
        spo2 = None if (partial and rng.random() < 0.35) else float(round(rng.uniform(75.0, 100.0), 1))
        temp = None if (partial and rng.random() < 0.35) else float(round(rng.uniform(33.0, 41.0), 1))
        rr = None if (rng.random() < (0.45 if partial else 0.15)) else float(round(rng.uniform(6.0, 35.0), 1))

        if all(v is None for v in (sbp, dbp, hr, spo2, temp, rr)):
            dbp = float(round(rng.uniform(120.0, 140.0), 1))

        spo2_scale = int(rng.choice([1, 2], p=[0.85, 0.15]))
        on_o2 = bool(rng.integers(0, 2)) if spo2_scale == 2 else None
        role = "doctor" if spo2_scale == 2 else "patient"
        n_sym = int(rng.integers(0, 3))
        syms = list(rng.choice(sym_keys, size=n_sym, replace=False)) if n_sym > 0 else []
        adh = None if rng.random() < 0.3 else float(round(rng.uniform(0.0, 1.0), 2))
        return VitalsReading(
            patientId="pat-equiv",
            systolicBp=sbp,
            diastolicBp=dbp,
            heartRate=hr,
            spo2=spo2,
            temperatureC=temp,
            respirationRate=rr,
            spo2Scale=spo2_scale,
            onSupplementalOxygen=on_o2,
            requestingRole=role,
            symptomFlags=syms,
            adherenceRate7d=adh,
        )

    for label, n_cases, is_partial in [("complete", 10_000, False), ("partial", 10_000, True)]:
        matched = 0
        for idx in range(n_cases):
            r = _random_reading(is_partial, force_crash_case=(is_partial and idx < 250))
            res = compute_home_news(r)
            tier_fb, news2_fb, care_fb, rf_fb, sc_fb = _safe_layer1_fallback_components(r)
            tier_rk, sc_eval = _safe_layer1_eval(r)
            assert tier_fb == res.layer1_tier, f"{label}[{idx}] tier mismatch"
            assert news2_fb == res.news2_subtotal, f"{label}[{idx}] news2 mismatch"
            assert care_fb == res.care_additions_subtotal, f"{label}[{idx}] care mismatch"
            assert rf_fb == res.red_flag_triggered, f"{label}[{idx}] red_flag mismatch"
            assert tier_rk == TIER_RANK[res.layer1_tier] and abs(sc_eval - sc_fb) < 1e-12
            matched += 1
        assert matched == n_cases
