# Sensitivity Sweep Timing Note (`SWEEP_NOTE.md`)

## Clarification on `avg_fit_ms` in `sweep_results.csv` and `sweep_pareto_analysis.json`

The existing `sweep_results.csv` and `sweep_pareto_analysis.json` files (frozen from the earlier sweep run) report `avg_fit_ms` around `270.9 ms` for `(contamination=0.05, n_estimators=100)` (ranging from `110.9 ms` at `n_estimators=30` to `272.2 ms` at `n_estimators=100`).

### Why `avg_fit_ms` is ~270 ms rather than `< 5 ms`

1. **Whole-evaluation denominator, not isolated `fit()` latency**: In `benchmarks/sweep_sensitivity.py` (line 227), `avg_fit_ms` is computed as:
   ```python
   round(float(group["elapsed_sec"].mean() / (24 * 68)) * 1000.0, 3)
   ```
   Here `elapsed_sec` measures the entire `evaluate_single_seed()` call across 24 personas x 68 days (`1,632` time steps), which includes longitudinal persona generation, Pydantic `HistoricalVitalsReading` / `Layer2ScoringRequest` instantiation, Layer 1 `compute_home_news` scoring, per-patient `StandardScaler`, `IsolationForest.fit()`, `LocalOutlierFactor.fit()`, and per-seed metric computation.
2. **Thread oversubscription in earlier parallel runs**: In `sweep_pilot_receipt.json`, running 8 worker processes without `OMP_NUM_THREADS=1` / `OPENBLAS_NUM_THREADS=1` / `MKL_NUM_THREADS=1` yielded only `1.282x` parallel speedup (`232.527 s` serial vs `181.392 s` at `W=8` for 2 pilot tasks = `3,264` steps).
3. **Correction applied**: Only the hardcoded `recommendation_rationale` string in `benchmarks/sweep_sensitivity.py` was corrected to remove the inaccurate `<5ms` claim. Existing `sweep_results.csv`, `sweep_pareto_analysis.json`, and `sweep_pilot_receipt.json` files were left untouched.
