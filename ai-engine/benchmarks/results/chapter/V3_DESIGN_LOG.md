# Layer 2 Candidate Screening & Rejection Log (`V3_DESIGN_LOG.md`)

## 1. Protocol & Pre-Declared Inclusion Rule (Integrity Rules 1 & 3)

- **Design cohort**: Seeds `201–230`, Personas `1–24` only (`48,960` total day-by-day evaluations across 30 seeds, split into **Tune half `201–215`** and **Validate half `216–230`**). Final seeds (`401–430`) and held-out personas (`25–32`) were untouched.
- **Pre-declared Rule 3**: Evaluated paired per seed on BOTH halves (`201–215` and `216–230`), at BOTH `High+` and `Moderate+`. Include a candidate only if either:
  - **(a)** false alerts/patient-week fall by `>= 10%` with sensitivity change `>= -1.0` percentage point; OR
  - **(b)** sensitivity rises by `>= +2.0` percentage points with false alerts/patient-week not higher.
  - Otherwise reject it and log it. **If nothing passes, no `v3` upgrade is adopted and `Layer 2 v2 (final, frozen)` remains the final model.**

## 2. Baseline (`v2`) Performance on Design Halves

- **Tune (`201–215`)**:
  - Layer 2 v2 `Moderate+`: sens `0.9228`, spec `0.6654`, FA/wk `2.3421`, AUROC `0.9333`, AUPRC `0.7937`
  - Layer 2 v2 `High+`: sens `0.8491`, spec `0.9224`, FA/wk `0.5429`
  - Hybrid v2 `Moderate+`: sens `0.9291`, spec `0.5637`, FA/wk `3.0544`, AUROC `0.9243`, AUPRC `0.7756`
  - Hybrid v2 `High+`: sens `0.8491`, spec `0.9214`, FA/wk `0.5502`
- **Validate (`216–230`)**:
  - Layer 2 v2 `Moderate+`: sens `0.9333`, spec `0.6534`, FA/wk `2.4259`, AUROC `0.9386`, AUPRC `0.8042`
  - Layer 2 v2 `High+`: sens `0.8625`, spec `0.9208`, FA/wk `0.5541`
  - Hybrid v2 `Moderate+`: sens `0.9382`, spec `0.5537`, FA/wk `3.1243`, AUROC `0.9297`, AUPRC `0.7848`
  - Hybrid v2 `High+`: sens `0.8625`, spec `0.9195`, FA/wk `0.5632`

## 3. Candidates Evaluated & Outcomes

| Candidate | Category | Outcome | Reason for Rejection under Rule 3 |
|---|---|---|---|
| `A1_Calibrated_Budget` (`2.05 / 2.75 / 3.45`) | Threshold calibration | **Rejected** | Cuts FA/wk by `-38.9% to -42.0%` (L2) hitting `<=1.5/0.35` budgets, but sensitivity drops `-2.18 pt` (High+) and `-3.09 to -3.16 pt` (Mod+), violating `>= -1.0 pt`. |
| `A1_Sidak_2.06_2.63_3.51` | Analytic Sidak (6 vitals) | **Rejected** | Cuts FA/wk by `-23.5% to -40.5%` (L2), but sensitivity drops `-1.12 to -1.26 pt` (High+) and `-3.23 to -3.30 pt` (Mod+). |
| Fine `T*` nudges (`1.86/2.58`, `1.88/2.60`) | Threshold scan on tune | **Rejected** | `1.86/2.58` passes L2 on Tune (`-0.84 pt, -15.1%/-10.4%`) but fails Validate Mod+ (`-1.12 pt`) and Hybrid Mod+ (`-6.5%`). `1.88/2.60` fails Validate Mod+ (`-1.47 pt`). |
| `A2_Median_MAD` | Robust baseline | **Rejected** | Earlier hypothesis of "`MAD = 0` from rounding" was disproved in Task 2 (`0.00%` `MAD=0` on 5/6 vitals, `0.32%` on 28d temp; generator rounds to `0.1`, not integers). Instead, finite-sample `MAD` variance across 28 days (`1.4826×MAD/SD P05 = 0.641–0.717`) fattened z tails and spiked FA/wk by `+220.6% / +227.9%` High+; adding a `0.5 × SD` floor still raised High+ FA `+207.6% / +211.6%` (`AUROC 0.8957`). |
| `A2_Trimmed10` | Robust baseline | **Rejected** | First ablation omitted the exact truncated-normal consistency factor (`c_trim10 = 0.6616`), shrinking SD and inflating FA/wk `+350%` High+ (`+102%` Mod+, AUPRC `0.5217`). Post-hoc Task 2 re-evaluation with exact `c_trim10` (`-6.7% / -9.5%` High+ FA) still failed Rule 3 due to `-2.67 pt` High+ and `-2.74 / -3.23 pt` Mod+ sensitivity loss; `10% winsorized SD` (`c_win10 = 0.8238`) also failed (`+26–27%` High+ FA). |
| `A2_Guard_g3`, `A2_Guard_g7` | Baseline guard band | **Rejected** | Excluding recent `g` days shrinks baseline size and introduces out-of-sample variance, raising FA/wk by `+130% to +217%` (High+) and dropping AUROC/AUPRC (`0.933 -> 0.921/0.913`, `0.794 -> 0.599/0.561`). |
| `A3_Concordance_Persist2` | Concordance / persistence | **Rejected** | Cuts High+ FA/wk by `-53.5%` (`0.543 -> 0.253/wk`), but delays single-vital drifts (e.g., Persona 12) and early drift days, dropping High+ sensitivity `-4.63 / -5.05 pt` (Mod+ unchanged `0.0%`). |
| `A4_Skip_Missing_Clean` | Missing-day hold | **Rejected** | On clean data (`201–230`), virtually identical to `v2` (`0.00 pt` sens, `-0.2% to -0.5%` FA). Under 20% whole-day missingness, recovers `+0.7 to +1.1 pt` sens (`0.920 vs 0.913` Mod+) while raising FA/wk (`2.25 vs 2.01`). |
| `A4_CarryDecay_Clean` | Missing-day decay=0.7 | **Rejected** | Identical to `v2` on clean data; under 20% missingness raises sens (`0.926` Mod+) and FA (`2.45/wk`). |
| `A5_CUSUM_Only_Budget` (`k=0.5`, `2.9/4.7/6.4`) | Tabular CUSUM | **Rejected** | At matched `1.5/0.35` FA budget, sensitivity drops `-6.04 pt` (High+) and `-3.44 to -4.49 pt` (Mod+) relative to `v2`. |
| `A5_EWMA_or_CUSUM` | EWMA OR CUSUM | **Rejected** | Adds `0.00 to +0.42 pt` sensitivity while raising FA/wk by `+11.3% to +18.2%`. |
| `A6_Fuzzy_Sugeno_Default` | 12-rule Sugeno FIS | **Rejected** | Raises sens `+2.6 to +3.1 pt` (High+) and `+1.8 to +2.0 pt` (Mod+), while inflating FA/wk `+50% to +81%` (AUROC `0.9189`, AUPRC `0.5460` on tune). |
| `A6_Fuzzy_Sugeno_Tuned` (10 params on tune) | Tuned 12-rule Sugeno FIS | **Rejected** (kept as distinct Phase 6 comparator) | **Passes Rule 3 on High+ on both halves** (`-0.14 / -0.77 pt` sens, `-13.6% / -12.8%` FA/wk) and hits `<=1.5/wk` Mod budget (`1.435 / 1.498`), but fails Rule 3 at Moderate+ (`-2.74 / -2.88 pt` sens). |
| Greedy combinations (`A1+A2`, `A1+A3`, `A1+A2+A3`) | Combined variants | **Rejected** | None satisfy Rule 3 at both High+ and Moderate+; e.g. `A1+A2_g3+A3` loses `-3.09 pt` High+ sens with only `-2.4%` FA reduction. |
| Sensitivity grid (`lambda` x `lookback`, `scale`) | Grid alternatives | **Rejected** | `(0.3, 14)` and `(0.3, 21)` tie cleanly; `lam=0.2` loses `-2.45 pt` sens; `lam=0.5` raises FA `+31.6%`; `lam=0.1, lb=7` suffers transient initial-state mismatch (`6.06/wk` FA). |

## 4. Why `v2` Thresholds (`1.8 / 2.5 / 3.5`) Produce Observed False Alerts (Sidak Explanation)

For $M = 6$ independent standard normal vitals:
- `1.8 SD`: single-vital two-sided tail $p = 0.07186 \implies$ daily family-wise error $1 - (1 - p)^6 = 0.3607 \implies 2.525$ FA/week (matching observed `2.34–2.43/wk`).
- `2.5 SD`: single-vital tail $p = 0.01242 \implies$ daily family-wise error $0.0722 \implies 0.506$ FA/week (matching observed `0.54–0.55/wk`).
- `3.5 SD`: single-vital tail $p = 0.00047 \implies$ daily family-wise error $0.00279 \implies 0.020$ FA/week (equivalent to family-wise $3\sigma$, Sidak $z = 3.509$).
- Target-budget Sidak correction yields `(2.06, 2.63, 3.51)` for `(1.5/wk, 0.35/wk, 3-sigma FW)` vs empirical tune-half calibration `(2.05, 2.75, 3.45)`.

## 5. Final Frozen Model Decision (`Layer 2 v2 (final, frozen)`)

Per **Integrity Rule 3** and **Phase 4**, **zero candidate components passed the pre-declared joint inclusion rule**. Therefore:

- **No `v3` upgrade was adopted**: **`Layer 2 v2 (final, frozen)`** remains the unchanged production and chapter model (no production code changes to `app/scoring/personalized_anomaly.py`; `LAYER2_VERSION` stays `"v2"`).
- **Selected `Layer 2 v2 (final, frozen)` hyperparameters**: 28-day trailing baseline (unrounded mean, sample SD `ddof=1`), 14-day lookback, EWMA $\lambda = 0.3$, steady-state standardisation $\sqrt{\lambda / (2 - \lambda)}$, missing days $z = 0$, cold-start gate $\ge 7$ distinct days per vital, tiers `(1.8, 2.5, 3.5)`, spike guard `|z_today| >= 3.5 -> Critical`.
- **`A6_Fuzzy_Sugeno_Tuned`** is retained solely as an explicit distinct comparator arm (`+ fuzzy if distinct`) in Phase 6 final evaluation.
- **Post-hoc re-audit (Task 2, design seeds `201–230`, unchanged frozen model)**: Tested corrected robust spread estimators (`MAD floor max(1.4826×MAD, 0.5×SD)`, consistency-corrected `10% trimmed SD` `c = 0.6616`, `10% winsorized SD` `c = 0.8238`); zero passed Rule 3, leaving the frozen decision unchanged.
