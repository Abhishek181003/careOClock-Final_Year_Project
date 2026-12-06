# CareOClock Book Chapter — Empirical Results (`CHAPTER_RESULTS.md`)

> **Experimental Integrity Note:** Every `v3` candidate component was screened strictly on design seeds `201–230` (personas `1–24`, split `201–215` tune / `216–230` validate) before touching final seeds `401–430` or held-out personas `25–32`. Because **zero candidates passed pre-declared Integrity Rule 3 jointly across both halves and operating tiers**, **no `v3` upgrade was adopted** and **`Layer 2 v2` (final, frozen)** remains unchanged (`LAYER2_VERSION` stays `"v2"`, paired with **`Hybrid v2` (final, frozen)**). `A6_Fuzzy_Sugeno_Tuned` (`Fuzzy_Tuned`) is retained strictly as a distinct fuzzy comparator.

---

## Table 1: Layer 2 `v3` Candidate Screening vs. `Layer 2 v2` on Design Seeds (`201–230`, Personas `1–24`)

*Baseline `Layer 2 v2`: Tune (`201–215`) High+ Sens `0.8491` / FA `0.5429/wk`, Mod+ Sens `0.9228` / FA `2.3421/wk`; Validate (`216–230`) High+ Sens `0.8625` / FA `0.5541/wk`, Mod+ Sens `0.9333` / FA `2.4259/wk`. Rule 3 requires EITHER `dFA <= -10%` with `dSens >= -1.0 pt` OR `dSens >= +2.0 pt` with `dFA <= 0%`, jointly at both tiers on both halves.*

| Candidate (Layer 2 Variant) | Tune High+ ΔSens (pt) | Tune High+ ΔFA (%) | Val High+ ΔSens (pt) | Val High+ ΔFA (%) | Tune Mod+ ΔSens (pt) | Tune Mod+ ΔFA (%) | Val Mod+ ΔSens (pt) | Val Mod+ ΔFA (%) | Joint Rule 3 Pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `A1_Calibrated_Budget` (2.05/2.75) | -2.18 | -38.9% | -2.18 | -42.0% | -3.16 | -39.0% | -3.09 | -38.7% | **No** (sens loss > 1 pt) |
| `A1_Sidak_2.06_2.63_3.51` (M=6) | -1.26 | -23.5% | -1.12 | -25.2% | -3.30 | -40.3% | -3.23 | -40.5% | **No** (sens loss > 1 pt) |
| `A2_Median_MAD` | +2.11 | +220.6% | +1.40 | +227.9% | +0.35 | +57.1% | +0.49 | +56.7% | **No** (FA spike) |
| `A2_Trimmed10` | +6.53 | +350.3% | +6.18 | +360.8% | +4.14 | +102.2% | +3.86 | +98.5% | **No** (FA spike) |
| `A2_Guard_g3` | +3.09 | +130.2% | +2.53 | +136.7% | +1.54 | +45.3% | +1.75 | +45.0% | **No** (FA spike) |
| `A2_Guard_g7` | +3.65 | +205.8% | +3.72 | +217.4% | +2.46 | +64.4% | +2.53 | +61.5% | **No** (FA spike) |
| `A3_Concordance_Persist2` | -4.63 | -53.5% | -5.05 | -54.3% | 0.00 | 0.0% | 0.00 | 0.0% | **No** (High+ sens loss) |
| `A4_Skip_Missing_Clean` | 0.00 | -0.2% | 0.00 | -0.5% | 0.00 | -0.3% | 0.00 | -0.1% | **No** (no gain clean) |
| `A5_CUSUM_Only_Budget` | -6.04 | -39.0% | -6.04 | -43.1% | -4.49 | -36.3% | -3.44 | -36.0% | **No** (sens loss) |
| `A5_EWMA_or_CUSUM` | 0.00 | +18.2% | 0.00 | +15.9% | +0.14 | +11.6% | +0.42 | +11.3% | **No** (FA rises) |
| `A6_Fuzzy_Sugeno_Default` | +3.09 | +77.9% | +2.60 | +80.7% | +2.04 | +52.8% | +1.82 | +50.1% | **No** (FA rises) |
| `A6_Fuzzy_Sugeno_Tuned` | -0.14 | -13.6% | -0.77 | -12.8% | -2.74 | -38.7% | -2.88 | -38.2% | **No** (passes High+, fails Mod+ sens) |

No candidate improved upon `Layer 2 v2 (final, frozen)` within the pre-declared safety guardrails across both operating tiers on both design splits, establishing cleanly that **no `v3` upgrade met inclusion criteria**. Threshold calibration and persistence rules successfully cut false alerts (`-39%` to `-54%`) but sacrificed `-2.2` to `-5.1` percentage points of day-level sensitivity, while robust MAD and trimmed/winsorized spread baselines either inflated alert fatigue from finite-sample estimator noise (`MAD`) or still failed Rule 3 even after applying exact normal consistency corrections (`10% trimmed SD` lost `-2.67 pt` High+ and `-2.74 to -3.23 pt` Mod+ sensitivity, and `10% winsorized SD` increased High+ FA `+26–27%`; see Task 2 post-hoc re-diagnosis). Only `A6_Fuzzy_Sugeno_Tuned` met the inclusion rule at `High+` on both splits (`-13%` FA/week for `< 0.8 pt` sensitivity loss), so it was carried forward solely as an independent fuzzy comparator ([Fig. 2](figures/fig2_calibration_curve.png), [Fig. 9](figures/fig9_param_sensitivity_heatmaps.png)).

---

## Table 2: Final Held-Out Performance on Cohort A (Personas `1–24`, Seeds `401–430`)

*Mean ± 95% t-CI across 30 seeds (`48,960` patient-days). `Layer 2 v2 (final, frozen)` and `Hybrid v2 (final, frozen)` reflect the unchanged frozen model (no `v3` upgrade adopted). ML arms operate with a single binary alert threshold (`Moderate+` == `High+`).*

| Tier | Arm | Day Sensitivity (±CI) | Day Specificity (±CI) | FA / Patient-Wk (±CI) | AUROC | AUPRC | Ep. Det Rate | Ep. FA / Wk |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Moderate+ | Layer 1 | 0.5165 (±0.0083) | 0.8283 (±0.0022) | 1.2022 (±0.0156) | 0.6604 | 0.3092 | 1.0000 | 0.5615 |
| Moderate+ | Layer 2 v1 | 0.9214 (±0.0078) | 0.5938 (±0.0043) | 2.8434 (±0.0301) | 0.8743 | 0.3903 | 1.0000 | 1.6590 |
| Moderate+ | **Layer 2 v2 (final, frozen)** | **0.9270 (±0.0107)** | 0.6598 (±0.0053) | 2.3816 (±0.0370) | **0.9343** | **0.7908** | 1.0000 | 1.2553 |
| Moderate+ | Fuzzy_Tuned | 0.9028 (±0.0107) | 0.7892 (±0.0048) | 1.4756 (±0.0336) | 0.9299 | 0.6072 | 1.0000 | 0.9587 |
| Moderate+ | Hybrid v1 | 0.9274 (±0.0080) | 0.5023 (±0.0040) | 3.4838 (±0.0281) | 0.8692 | 0.4747 | 1.0000 | 1.5996 |
| Moderate+ | **Hybrid v2 (final, frozen)** | **0.9333 (±0.0098)** | 0.5572 (±0.0055) | 3.0997 (±0.0382) | 0.9257 | 0.7767 | 1.0000 | 1.3015 |
| Moderate+ | Hybrid Fuzzy | 0.9105 (±0.0103) | 0.6637 (±0.0051) | 2.3541 (±0.0360) | 0.9182 | 0.6334 | 1.0000 | 1.1330 |
| High+ | Layer 1 | 0.3453 (±0.0074) | **0.9988 (±0.0004)** | **0.0087 (±0.0025)** | 0.6604 | 0.3092 | 1.0000 | **0.0083** |
| High+ | Layer 2 v1 | 0.6898 (±0.0138) | 0.8772 (±0.0035) | 0.8599 (±0.0248) | 0.8743 | 0.3903 | 1.0000 | 0.7452 |
| High+ | **Layer 2 v2 (final, frozen)** | **0.8502 (±0.0093)** | 0.9193 (±0.0023) | 0.5649 (±0.0163) | **0.9343** | **0.7908** | 1.0000 | 0.4430 |
| High+ | Fuzzy_Tuned | 0.8467 (±0.0102) | 0.9292 (±0.0026) | 0.4955 (±0.0179) | 0.9299 | 0.6072 | 1.0000 | 0.3653 |
| High+ | Hybrid v1 | 0.7295 (±0.0147) | 0.8764 (±0.0037) | 0.8649 (±0.0256) | 0.8692 | 0.4747 | 1.0000 | 0.7493 |
| High+ | **Hybrid v2 (final, frozen)** | **0.8502 (±0.0093)** | 0.9184 (±0.0023) | 0.5711 (±0.0164) | 0.9257 | 0.7767 | 1.0000 | 0.4483 |
| High+ | Hybrid Fuzzy | 0.8467 (±0.0102) | 0.9283 (±0.0026) | 0.5019 (±0.0181) | 0.9182 | 0.6334 | 1.0000 | 0.3710 |
| Both | IF_Default | 0.6112 (±0.0169) | 0.9187 (±0.0026) | 0.5693 (±0.0181) | 0.8630 | 0.4510 | 0.9788 | 0.5127 |
| Both | IF_Tuned | 0.4540 (±0.0159) | 0.9552 (±0.0021) | 0.3138 (±0.0148) | 0.8629 | 0.4013 | 0.9636 | 0.2910 |
| Both | IF_Window | 0.6246 (±0.0170) | 0.9320 (±0.0020) | 0.4761 (±0.0139) | 0.8925 | 0.4528 | 0.9667 | 0.4103 |
| Both | LOF_Default | 0.7414 (±0.0124) | 0.8839 (±0.0030) | 0.8125 (±0.0207) | 0.8500 | 0.5244 | 1.0000 | 0.7103 |
| Both | LOF_Tuned | 0.5137 (±0.0189) | 0.9254 (±0.0024) | 0.5219 (±0.0165) | 0.8155 | 0.3824 | 1.0000 | 0.4664 |
| Both | LOF_Window | 0.7007 (±0.0149) | 0.8758 (±0.0028) | 0.8697 (±0.0195) | 0.8668 | 0.4506 | 1.0000 | 0.6520 |

On Cohort A, `Layer 2 v2 (final, frozen)` and `Hybrid v2 (final, frozen)` substantially outperform `Layer 1`, `v1`, and all unsupervised ML baselines on AUROC (`0.934` / `0.926`), AUPRC (`0.791` / `0.777`), and High+ sensitivity (`0.850` vs `0.345–0.741`). Adding `Layer 1` via `Hybrid` lifts Moderate+ day sensitivity to `0.9333` with minimal cost to High+ burden (`+0.0062/wk`), though Moderate+ false alerts climb from `2.38/wk` to `3.10/wk` (`spec = 0.5572`) due to chronic COPD/tachypneic baseline flags. `Fuzzy_Tuned` cuts High+ alert fatigue by `12.3%` (`0.4955 vs 0.5649/wk`) at statistically indistinguishable High+ sensitivity (`0.8467 vs 0.8502`, Holm `p = 0.836`), yet trails `Layer 2 v2 (final, frozen)` on AUPRC (`0.607` vs `0.791`) ([Fig. 1a–b](figures/fig1_sens_vs_fa.png)).

---

## Table 3: Held-Out Cohort B (`Personas 25–32`) & Combined Cohort C (`1–32`) on Final Seeds `401–430`

| Cohort | Tier | Arm | Day Sensitivity (±CI) | Day Specificity (±CI) | FA / Week (±CI) | AUROC | AUPRC | Ep. Det Rate | Ep. FA / Wk |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| B (25–32) | Moderate+ | Layer 1 | 0.1494 (±0.0084) | 0.9483 (±0.0030) | 0.3621 (±0.0210) | 0.5517 | 0.2096 | 0.7583 | 0.2386 |
| B (25–32) | Moderate+ | Layer 2 v1 | 0.6878 (±0.0181) | 0.5452 (±0.0094) | 3.1837 (±0.0659) | 0.6732 | 0.2635 | 1.0000 | 1.6729 |
| B (25–32) | Moderate+ | Layer 2 v2 (final, frozen) | 0.8567 (±0.0149) | 0.5742 (±0.0091) | 2.9803 (±0.0636) | **0.8205** | **0.4734** | 1.0000 | 1.2144 |
| B (25–32) | Moderate+ | Fuzzy_Tuned | 0.7889 (±0.0193) | 0.6910 (±0.0097) | 2.1627 (±0.0678) | 0.8086 | 0.3580 | 1.0000 | 1.0163 |
| B (25–32) | Moderate+ | Hybrid v2 (final, frozen) | **0.8578 (±0.0151)** | 0.5532 (±0.0082) | 3.1273 (±0.0572) | 0.8153 | 0.4625 | 1.0000 | 1.2506 |
| B (25–32) | High+ | Layer 1 | 0.0772 (±0.0045) | **0.9997 (±0.0003)** | **0.0019 (±0.0019)** | 0.5517 | 0.2096 | 0.7500 | 0.0019 |
| B (25–32) | High+ | Layer 2 v1 | 0.3533 (±0.0165) | 0.8466 (±0.0051) | 1.0741 (±0.0354) | 0.6732 | 0.2635 | 1.0000 | 0.8764 |
| B (25–32) | High+ | Layer 2 v2 & Hybrid v2 (final, frozen) | 0.6400 (±0.0177) | 0.8377 (±0.0076) | 1.1363 (±0.0532) | 0.8205 | 0.4734 | 1.0000 | 0.6118 |
| B (25–32) | High+ | Fuzzy_Tuned & Hybrid Fz | **0.6544 (±0.0174)** | 0.8401 (±0.0076) | 1.1194 (±0.0530) | 0.8086 | 0.3580 | 1.0000 | 0.5211 |
| B (25–32) | Both | IF_Tuned | 0.1722 (±0.0145) | 0.9446 (±0.0040) | 0.3876 (±0.0283) | 0.6827 | 0.2378 | 0.8917 | 0.3481 |
| B (25–32) | Both | IF_Window | 0.2944 (±0.0227) | 0.9161 (±0.0054) | 0.5872 (±0.0378) | 0.7463 | 0.2842 | 0.9833 | 0.4662 |
| B (25–32) | Both | LOF_Window | 0.4017 (±0.0195) | 0.8466 (±0.0060) | 1.0736 (±0.0423) | 0.7031 | 0.3090 | 1.0000 | 0.7024 |
| C (1–32) | Moderate+ | Layer 1 | 0.3744 (±0.0062) | 0.8570 (±0.0018) | 1.0010 (±0.0127) | 0.6086 | 0.2510 | 0.9356 | 0.4842 |
| C (1–32) | Moderate+ | Layer 2 v2 (final, frozen) | 0.8998 (±0.0072) | 0.6393 (±0.0046) | 2.5250 (±0.0323) | **0.9014** | **0.6855** | 1.0000 | 1.2455 |
| C (1–32) | Moderate+ | Hybrid v2 (final, frozen) | **0.9041 (±0.0073)** | 0.5562 (±0.0047) | 3.1063 (±0.0329) | 0.8866 | 0.6576 | 1.0000 | 1.2893 |
| C (1–32) | High+ | Layer 2 v2 (final, frozen) | 0.7688 (±0.0092) | 0.8998 (±0.0027) | 0.7017 (±0.0192) | 0.9014 | 0.6855 | 1.0000 | 0.4834 |
| C (1–32) | High+ | Hybrid v2 (final, frozen) | 0.7688 (±0.0092) | 0.8991 (±0.0027) | 0.7065 (±0.0189) | 0.8866 | 0.6576 | 1.0000 | 0.4874 |
| C (1–32) | High+ | Fuzzy_Tuned | **0.7723 (±0.0095)** | 0.9079 (±0.0028) | 0.6449 (±0.0198) | 0.8923 | 0.4866 | 1.0000 | 0.4026 |
| C (1–32) | Both | IF_Window | 0.4968 (±0.0140) | 0.9282 (±0.0020) | 0.5027 (±0.0142) | 0.8426 | 0.3761 | 0.9711 | 0.4237 |
| C (1–32) | Both | LOF_Default | 0.5959 (±0.0116) | 0.8796 (±0.0025) | 0.8427 (±0.0176) | 0.7656 | 0.4238 | 1.0000 | 0.7239 |

Held-out Cohort B (`25–32`) degrades discrimination across every model (`Layer 2 v2 (final, frozen)` AUROC drops `0.934 -> 0.821`, AUPRC `0.791 -> 0.473`, High+ FA rises to `1.14/wk`), exposing limits of the i.i.d. stationary assumption. In Cohort B, `Layer 2 v2 (final, frozen)` still preserves `100%` episode detection (`0` missed) while `Layer 1` misses `25%` of episodes (`0.750`) and `IF_Tuned` misses `13` episodes (`0.892`), yet `Layer 2 v2 (final, frozen)` suffers `3.06/wk` High+ false alerts on autocorrelated AR(1) days (`P27`, worse than `v1` at `1.23/wk`) and `1.56/wk` on benign medication reductions (`P26`). Across all 32 personas (`Cohort C`), `Layer 2 v2 (final, frozen)` leads AUROC (`0.9014`) and AUPRC (`0.6855`), with `Fuzzy_Tuned` slightly edging High+ day sensitivity (`0.772 vs 0.769`, Holm `p = 0.362`) at lower alert burden (`0.645 vs 0.702/wk`) ([Fig. 1c–d](figures/fig1_sens_vs_fa.png), [Fig. 7](figures/fig7_persona_category_heatmap.png)).

---

## Table 4: Fair Matched-Burden Comparison (`401–430`, Threshold `tau` Frozen on `216–230`)

| Cohort | Target FA/wk | Arm | Frozen Tune `tau` | Sens at Frozen `tau` | FA/wk at Frozen `tau` | Oracle Match Sens |
|---|---:|---|---:|---:|---:|---:|
| Cohort A (1–24) | 0.50 | **Fuzzy_Tuned** | 0.7389 | **0.8509** | 0.5121 | 0.8502 |
| Cohort A (1–24) | 0.50 | **Layer 2 v2 (final, frozen)** | 2.5160 | **0.8474** | 0.5148 | 0.8474 |
| Cohort A (1–24) | 0.50 | Hybrid v2 (final, frozen) | 3.6594 | 0.8260 | 0.4957 | 0.8263 |
| Cohort A (1–24) | 0.50 | LOF_Default | 0.0290 | 0.6775 | 0.4922 | 0.6807 |
| Cohort A (1–24) | 0.50 | IF_Window | -0.0018 | 0.6453 | 0.5171 | 0.6386 |
| Cohort A (1–24) | 0.50 | IF_Default | 0.0034 | 0.5877 | 0.4928 | 0.5905 |
| Cohort A (1–24) | 0.50 | Layer 2 v1 | 2.7800 | 0.5386 | 0.4869 | 0.5442 |
| Cohort A (1–24) | 0.50 | Layer 1 | 2.0000 | 0.3439 | 0.6444 | 0.2716 |
| Cohort A (1–24) | 1.00 | **Fuzzy_Tuned** | 0.6126 | **0.8839** | 0.9757 | 0.8839 |
| Cohort A (1–24) | 1.00 | **Layer 2 v2 (final, frozen)** | 2.2080 | **0.8807** | 1.0376 | 0.8765 |
| Cohort A (1–24) | 1.00 | Hybrid v2 (final, frozen) | 2.9425 | 0.8635 | 1.0212 | 0.8632 |
| Cohort A (1–24) | 1.00 | IF_Window | -0.0182 | 0.7860 | 1.0156 | 0.7839 |
| Cohort A (1–24) | 1.00 | LOF_Default | -0.0074 | 0.7554 | 0.9895 | 0.7558 |
| Cohort A (1–24) | 0.50 | Fuzzy_Tuned | 0.7389 | **0.7798** | 0.6543 | **0.7572** (@ 0.500) |
| Cohort C (1–32) | 0.50 | **Layer 2 v2 (final, frozen)** | 2.5160 | **0.7630** | 0.6446 | **0.7378** (@ 0.500) |
| Cohort C (1–32) | 0.50 | Hybrid v2 (final, frozen) | 3.6594 | 0.7062 | 0.5425 | 0.7004 (@ 0.500) |
| Cohort C (1–32) | 0.50 | LOF_Default | 0.0290 | 0.5301 | 0.5153 | 0.5254 (@ 0.500) |
| Cohort C (1–32) | 0.50 | IF_Window | -0.0018 | 0.5159 | 0.5468 | 0.4961 (@ 0.500) |
| Cohort C (1–32) | 1.00 | Fuzzy_Tuned | 0.6126 | **0.8310** | 1.1433 | **0.8176** (@ 0.500) |
| Cohort C (1–32) | 1.00 | **Layer 2 v2 (final, frozen)** | 2.2080 | **0.8269** | 1.2022 | **0.8056** (@ 1.000) |
| Cohort C (1–32) | 1.00 | IF_Window | -0.0182 | 0.6662 | 1.0651 | 0.6510 (@ 1.000) |

When every method's decision cutoff is locked at an identical `~0.5` or `~1.0` false-alert budget without test-set leakage, **`Layer 2 v2 (final, frozen)` and `Fuzzy_Tuned` outperform all default/tuned offset Isolation Forest, LOF, `Layer 2 v1`, and `Layer 1` arms by +10 to +50 percentage points of sensitivity**. (In a post-hoc Task 4 sensitivity audit on Design Validate seeds `216–230`, removing `sklearn`'s per-day contamination `offset_c` via raw `-score_samples` improved all four ML families—raising `LOF_win_rank_k20` to `0.8105` at `0.5/wk` and `0.8779` at `1.0/wk`—yet `Layer 2 v2 (final, frozen)` at `0.8604 / 0.8849` still led every family.) Notably, adding temporal EWMA features transforms Isolation Forest (`IF_Window` beats `IF_Default` by `+5.8` to `+7.7 pt`), yet univariate personal-z EWMA still wins cleanly because fitting 24 correlated window features over <= 28 baseline days suffers from small-sample curse-of-dimensionality. Because held-out Cohort B introduces autocorrelated and regime-shift false alerts, frozen thresholds calibrated strictly on `216–230` overshoot the `0.50` / `1.00` FA/week budget to `~0.65` / `~1.20` on Cohort C (whereas oracle-matched `0.50` sensitivity stays `0.738–0.757`).

---

## Table 5: Paired Statistical Tests — `Hybrid v2 (final, frozen)` vs. Baselines (`401–430`, Wilcoxon + Holm across 12 Pairs)

| Cohort | Tier | Comparison (`Hybrid v2 (final, frozen)` minus Arm) | ΔSens (pt) | `r` (Sens) | Holm `p` (Sens) | ΔFA/wk | `r` (FA) | Holm `p` (FA) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| A (1–24) | Moderate+ | vs Layer 1 | +41.68 | +1.000 | `1.98e-05` | +1.8975 | +1.000 | `1.73e-05` |
| A (1–24) | Moderate+ | vs Layer 2 v1 | +1.19 | +0.530 | `3.55e-02` | +0.2563 | +1.000 | `1.73e-05` |
| A (1–24) | Moderate+ | vs Layer 2 v2 | +0.63 | +1.000 | `6.24e-03` | +0.7181 | +1.000 | `1.73e-05` |
| A (1–24) | Moderate+ | vs Fuzzy_Tuned | +3.05 | +0.989 | `1.98e-05` | +1.6241 | +1.000 | `2.24e-08` |
| A (1–24) | Moderate+ | vs IF_Window | +30.88 | +1.000 | `1.98e-05` | +2.6236 | +1.000 | `1.73e-05` |
| A (1–24) | Moderate+ | vs LOF_Default | +19.19 | +1.000 | `1.98e-05` | +2.2872 | +1.000 | `1.73e-05` |
| A (1–24) | High+ | vs Layer 1 | +50.49 | +1.000 | `2.01e-05` | +0.5625 | +1.000 | `2.07e-05` |
| A (1–24) | High+ | vs Layer 2 v1 | +16.04 | +1.000 | `2.01e-05` | -0.2887 | -1.000 | `2.07e-05` |
| A (1–24) | High+ | vs Layer 2 v2 | 0.00 | 0.000 | `1.000` (NS) | +0.0062 | +1.000 | `1.09e-04` |
| A (1–24) | High+ | vs Fuzzy_Tuned | +0.35 | +0.261 | `0.836` (NS) | +0.0756 | +1.000 | `2.07e-05` |
| A (1–24) | High+ | vs IF_Window | +22.56 | +1.000 | `2.01e-05` | +0.0950 | +1.000 | `2.07e-05` |
| A (1–24) | High+ | vs LOF_Default | +10.88 | +0.996 | `2.01e-05` | -0.2414 | -1.000 | `2.07e-05` |
| B (25–32) | High+ | vs Layer 2 v1 | +28.67 | +1.000 | `2.02e-05` | +0.0622 | +0.428 | `0.244` (NS) |
| B (25–32) | High+ | vs Fuzzy_Tuned | -1.44 | -0.526 | `0.062` (NS) | +0.0169 | +0.342 | `0.340` (NS) |
| B (25–32) | High+ | vs LOF_Window | +23.83 | +1.000 | `2.02e-05` | +0.0627 | +0.402 | `0.244` (NS) |

Across all 30 final seeds, `Hybrid v2 (final, frozen)` delivers large, statistically significant `High+` sensitivity gains over `Layer 1` (`+50.5 pt`, `p_holm = 2.0e-5`), `Layer 2 v1` (`+16.0 pt`), and every tuned ML baseline (`+10.9` to `+39.6 pt`, all `r >= 0.99`). Between `Hybrid v2 (final, frozen)` and `Fuzzy_Tuned` at `High+`, day sensitivity differences are small and non-significant (`Cohort A +0.35 pt`, `p = 0.836`; `Cohort B -1.44 pt`, `p = 0.062`), whereas `Fuzzy_Tuned` significantly trims Cohort A alert burden (`-0.076/wk` High+, `-1.624/wk` Mod+, `p < 3e-5`). At `Moderate+`, `Hybrid v2 (final, frozen)` adds just `+0.63 pt` sensitivity over `Layer 2 v2 (final, frozen)` alone at a statistically significant false-alert penalty of `+0.718/wk` (`p = 1.73e-5`).

---

## Table 6: Stress Suites — Missing Data & Device Measurement Noise (`Cohort C 1–32`, Seeds `401–430`)

| Stress Condition | Parameter | Tier | Layer 1 Sens / FA/wk | Layer 2 v2 (final, frozen) Sens / FA/wk | Hybrid v2 (final, frozen) Sens / FA/wk | Fuzzy_Tuned Sens / FA/wk |
|---|---|---|---:|---:|---:|---:|
| Clean Baseline | `0` | High+ | 0.2415 / 0.0070 | 0.7688 / 0.7017 | 0.7688 / 0.7065 | 0.7723 / 0.6449 |
| Whole-Day Missing | `p = 0.1` | High+ | 0.2397 / 0.0068 | 0.7399 / 0.6405 | 0.7399 / 0.6452 | 0.7387 / 0.5689 |
| Whole-Day Missing | `p = 0.3` | High+ | 0.2447 / 0.0073 | 0.6896 / 0.5309 | 0.6905 / 0.5365 | 0.6718 / 0.4447 |
| Per-Vital Missing | `p = 0.1` | High+ | 0.2323 / 0.0305 | 0.7181 / 0.5987 | 0.7183 / 0.6259 | 0.7161 / 0.5174 |
| Per-Vital Missing | `p = 0.3` | High+ | 0.2190 / 0.1272 | 0.5900 / 0.4130 | 0.5926 / 0.5333 | 0.5754 / 0.3144 |
| Device Noise | `k = 1` (1x SD) | High+ | 0.2409 / 0.0239 | 0.7075 / 0.6381 | 0.7075 / 0.6575 | 0.7095 / 0.5684 |
| Device Noise | `k = 2` (2x SD) | High+ | 0.2501 / 0.0998 | 0.5899 / 0.5803 | 0.5933 / 0.6619 | 0.5888 / 0.5027 |
| Clean Baseline | `0` | Moderate+ | 0.3744 / 1.0010 | 0.8998 / 2.5250 | 0.9041 / 3.1063 | 0.8587 / 1.6401 |
| Whole-Day Missing | `p = 0.3` | Moderate+ | 0.3757 / 1.0081 | 0.8521 / 2.0310 | 0.8580 / 2.7115 | 0.7941 / 1.3450 |
| Per-Vital Missing | `p = 0.3` | Moderate+ | 0.3205 / 0.7020 | 0.7767 / 1.6117 | 0.7823 / 2.1006 | 0.6963 / 0.8991 |
| Device Noise | `k = 2` (2x SD) | Moderate+ | 0.5034 / 2.2829 | 0.7946 / 2.4683 | 0.8374 / 3.7336 | 0.7170 / 1.5338 |

Under missing data up to `30%`, `Layer 2 v2 (final, frozen)` preserves near-perfect episode detection (`99.74%` whole-day missing, `99.11%` per-vital missing High+), because substituting `z = 0` on absent days gently shrinks EWMA magnitude (reducing both sensitivity and false alerts symmetrically rather than spiking nuisance alarms). Per-vital missingness degrades `Layer 2` sensitivity faster than whole-day dropout (`-17.9 pt` vs `-7.9 pt` at `p = 0.3` High+); we state as explicit hypotheses—not directly decomposed per component here—that smaller non-missing baseline sample counts (`n`) in `nanstd` may increase SD estimation variability and that fewer measured vitals on event days reduce opportunities for `max |T_v|` to trigger, while under `k = 2` noise the `-17.9 pt` High+ sensitivity loss is hypothesized to reflect elevated baseline SD masking drift excursions relative to normal jitter. Separately, post-hoc Task 5 measurement (`201–230`, stable personas) verified why `Layer 1` High+ false alerts climb from `0.007` to `0.13–0.20/wk` under `30%` per-vital missingness: proportional tier scaling (`get_tier_thresholds`) lowers the `High` score bar to `>= 2` when only `1–3` NEWS2 parameters are measured (`0.4346 FA/wk` at `3` params vs `0.0056/wk` under fixed `High >= 4`). By contrast, under `k = 2` noise (all 6 vitals present), `Layer 1` High+ (`0.10–0.14/wk`) and Moderate+ (`2.28/wk`, pushing `Hybrid v2 (final, frozen)` to `3.7336/wk`) false alerts rise directly from `2x SD` excursions crossing NEWS2 red flags (`0.0066 -> 0.0986/wk`) and `>= 4` totals ([Fig. 4](figures/fig4_missing_degradation.png), [Fig. 5](figures/fig5_noise_degradation.png)).

---

## Table 7: Cold-Start & Baseline Maturity Results (`Seeds 401–430`, Timeline-Trimmed)

| Group | Event / Drift Onset Day | Tier | L2 Active on Events | Layer 1 Sens / Lead (d) | Layer 2 v2 (final, frozen) Sens / Lead (d) | Hybrid v2 (final, frozen) Sens / Lead (d) | Hybrid FA / Wk |
|---|---:|---|---:|---:|---:|---:|---:|
| Acute (`P3,4,13,14,15`) | **Day 4** | High+ | **0.0%** | **1.0000** / 0.00 | **0.0000** / 0.00 | **1.0000** / 0.00 | 0.2474 |
| Acute (`P3,4,13,14,15`) | **Day 6** | High+ | **0.0%** | **1.0000** / 0.00 | **0.0000** / 0.00 | **1.0000** / 0.00 | 0.2451 |
| Acute (`P3,4,13,14,15`) | Day 10 | High+ | 100.0% | 1.0000 / 0.00 | 1.0000 / 0.00 | 1.0000 / 0.00 | 0.2685 |
| Acute (`P3,4,13,14,15`) | Day 30 | High+ | 100.0% | 1.0000 / 0.00 | 1.0000 / 0.00 | 1.0000 / 0.00 | 0.6214 |
| Drift (`P5,10,11,12,23,24`) | **Day 10** | Moderate+ | **30.0%** | 0.6111 / 5.67 | 0.2739 / 1.78 | **0.6539** / **6.04** | 3.8279 |
| Drift (`P5,10,11,12,23,24`) | **Day 10** | High+ | **30.0%** | 0.4628 / 3.88 | 0.1744 / 0.94 | **0.4811** / **4.11** | 0.2374 |
| Drift (`P5,10,11,12,23,24`) | Day 20 | High+ | 83.3% | 0.3089 / 3.89 | 0.6730 / 10.04 | **0.6756** / **10.04** | 0.2365 |
| Drift (`P5,10,11,12,23,24`) | Day 30 | High+ | 100.0% | 0.3089 / 3.89 | 0.8278 / 11.70 | **0.8278** / **11.70** | 0.5561 |

This cold-start evaluation measures the clinical necessity of the hybrid architecture, which was invisible in Cohorts A/B because all events began after day 40. By explicit design (`L2_COLD_START_STATUS = "not yet available"` before `MIN_DAYS_TO_ACTIVATE = 7` distinct days), `Layer 2 v2 (final, frozen)` is inactive on Days `1–6` (`L2 active = 0%`), so its **`0%` sensitivity on Days `4–6` holds by construction rather than as an empirical finding**. Throughout this designed 6-day activation gap, `Layer 1` gives `Hybrid v2 (final, frozen)` **`100%` acute crash-day detection**. Similarly, when gradual drift begins early on Day 10 (`L2 active = 30%`), `Layer 1` supplies an extra `+2.9` to `+4.3` days of warning (`Hybrid v2 (final, frozen)` High+ `4.11d` vs `Layer 2 v2 (final, frozen)` `0.94d`), before EWMA takes over cleanly once baselines mature by Day 20–30 ([Fig. 6](figures/fig6_cold_start_maturity.png)).

---

## Table 8a: Drift-Rate Sensitivity Sweep (`Seeds 401–430`, Persona 1 Baseline + Paired SBP/HR Slopes)

*Slopes swept over 15 days (`days 41–55`) without symptom overrides (checked against a zero-slope control over the same 15-day label and a 16-day no-drift window `days 41–56` in Task 3). Reported as `Day Sensitivity / Episode Detection Rate (Lead Time in days)`.*

| SBP / HR Slope (mmHg/d ; bpm/d) | Tier | Layer 1 | Layer 2 v1 | Layer 2 v2 (final, frozen) | Hybrid v2 (final, frozen) | Fuzzy_Tuned |
|---|---|---:|---:|---:|---:|---:|
| `0.20 / 0.12` | Moderate+ | 0.011 / 0.133 (0.8d) | 0.436 / 1.000 (12.9d) | 0.444 / 1.000 (12.0d) | **0.449 / 1.000 (12.0d)** | 0.260 / 1.000 (9.4d) |
| `0.35 / 0.21` | Moderate+ | 0.011 / 0.133 (0.8d) | 0.482 / 1.000 (13.0d) | 0.538 / 1.000 (12.4d) | **0.542 / 1.000 (12.4d)** | 0.396 / 1.000 (10.1d) |
| `0.50 / 0.30` | Moderate+ | 0.011 / 0.133 (0.8d) | 0.531 / 1.000 (12.9d) | 0.647 / 1.000 (12.5d) | **0.651 / 1.000 (12.5d)** | 0.509 / 1.000 (10.4d) |
| `0.75 / 0.45` | High+ | 0.000 / 0.000 (0.0d) | 0.231 / 1.000 (9.2d) | **0.509 / 1.000 (8.5d)** | **0.509 / 1.000 (8.5d)** | **0.509 / 1.000 (8.2d)** |
| `1.50 / 0.90` | High+ | 0.000 / 0.000 (0.0d) | 0.427 / 1.000 (11.1d) | **0.767 / 1.000 (11.0d)** | **0.767 / 1.000 (11.0d)** | 0.756 / 1.000 (10.6d) |
| `2.50 / 1.50` | High+ | 0.000 / 0.000 (0.0d) | 0.629 / 1.000 (11.8d) | **0.851 / 1.000 (11.9d)** | **0.851 / 1.000 (11.9d)** | 0.838 / 1.000 (11.7d) |

Without a terminal symptom override, deterministic `Layer 1` misses `87%` to `100%` of drift episodes up to `1.50 mmHg/day` SBP (`High+ = 0.0%` across every slope tested). Crucially, post-hoc zero-slope control (`slope = 0`, `final_stress_drift_sweep_control_posthoc.csv`, same frozen model on seeds `401–430`) reveals that at `Moderate+` the background no-drift alert rate is already **`34.89%` (`2.66 FA/week`)** for `Layer 2 v2 (final, frozen)` (`40.67%` / `3.15/wk` for `v1`; `17.78%` / `1.61/wk` for `Fuzzy_Tuned`), so raw Moderate+ day sensitivity at tiny slopes (`53.78%` at `0.35 mmHg/day`, excess **`+18.89 pp`**; `100%` zero-slope episode detection) reflects largely chance background alerting. Using chance-corrected **excess day-level detection (`slope - zero-slope control`)**, `Layer 2 v2 (final, frozen)` and `Hybrid v2 (final, frozen)` first achieve `>= +20 percentage points` excess signal at **`0.50 mmHg/day` SBP** for both **`Moderate+` (`+29.78 / +30.00 pp`)** and **`High+` (`+27.55 pp` above a `4.89%` High+ control rate and `0.4667` 16-day empirical no-drift episode false-alert probability)**, whereas `Layer 2 v1` requires `0.75` (`Mod+`) and `1.50 mmHg/day` (`High+`) and `Fuzzy_Tuned` requires `0.35` (`Mod+`) and `0.50 mmHg/day` (`High+`) ([Fig. 3](figures/fig3_drift_rate.png)).

---

## Table 8b: Mean Lead Time per Drift Persona (`Seeds 401–430`, `days` before crash / window end)

*All arms except `IF_Window` on P29 (`0.967`, `1` missed episode) achieved `1.000` (`0` missed episodes) across all 30 seeds on these 9 personas.*

| Persona (Cohort, Window) | Tier | Layer 1 | Layer 2 v1 | Layer 2 v2 (final, frozen) | Fuzzy_Tuned | Hybrid v2 (final, frozen) | IF_Window | LOF_Default |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| P5 Cardiovasc (A, 16d) | Moderate+ | 8.40 ± 0.49 | **14.40 ± 0.29** | 14.30 ± 0.33 | 13.97 ± 0.37 | 14.30 ± 0.33 | 13.07 ± 0.40 | 13.70 ± 0.34 |
| P5 Cardiovasc (A, 16d) | High+ | 6.23 ± 0.50 | 13.40 ± 0.39 | 13.00 ± 0.37 | 13.00 ± 0.43 | 13.00 ± 0.37 | 13.07 ± 0.40 | **13.70 ± 0.34** |
| P10 Hypoxic (A, 16d) | High+ | 6.87 ± 0.50 | **12.77 ± 0.59** | 12.47 ± 0.59 | 12.27 ± 0.55 | 12.47 ± 0.59 | 11.63 ± 0.43 | **12.90 ± 0.54** |
| P11 Pyrexia (A, 16d) | High+ | **0.00 ± 0.00** | **12.77 ± 0.58** | 12.23 ± 0.46 | 12.30 ± 0.41 | 12.23 ± 0.46 | 11.87 ± 0.75 | **12.93 ± 0.52** |
| P12 Sys HTN (A, 16d) | High+ | **0.03 ± 0.07** | **13.40 ± 0.60** | 13.30 ± 0.46 | 12.93 ± 0.48 | 13.30 ± 0.46 | 12.63 ± 0.66 | **13.43 ± 0.53** |
| P23 Urosepsis (A, 10d) | High+ | 3.00 ± 0.00 | 7.63 ± 0.36 | 7.17 ± 0.38 | 7.10 ± 0.42 | 7.17 ± 0.38 | 6.80 ± 0.53 | **7.67 ± 0.33** |
| P24 Cardiopulm (A, 16d) | High+ | 7.20 ± 0.18 | 12.73 ± 0.48 | 12.70 ± 0.43 | 12.60 ± 0.37 | 12.70 ± 0.43 | 12.20 ± 0.45 | **12.80 ± 0.44** |
| P25 Slow Drift (B, 32d) | High+ | **0.00 ± 0.00** | 24.50 ± 2.06 | **25.27 ± 1.19** | 24.27 ± 1.58 | **25.27 ± 1.19** | 24.10 ± 1.15 | 22.63 ± 2.14 |
| P29 Two-Vital (B, 16d) | High+ | **0.00 ± 0.00** | 11.90 ± 1.02 | 11.53 ± 0.82 | 11.57 ± 0.87 | 11.53 ± 0.82 | 9.83 ± 1.29 | **12.07 ± 0.83** |
| P31 Fast Hypox (B, 7d) | High+ | 1.73 ± 0.28 | 4.93 ± 0.34 | 4.73 ± 0.26 | 4.57 ± 0.25 | 4.73 ± 0.26 | 3.97 ± 0.44 | **5.13 ± 0.32** |

Across Cohort A and held-out Cohort B drift trajectories, `Layer 2 v2 (final, frozen)` and `Hybrid v2 (final, frozen)` provide `7.17–13.30` days (`10d–16d` Cohort A drifts) and `4.73–25.27` days (Cohort B `7d–32d` drifts) of `High+` warning before crash, whereas `Layer 1` waits until day 15 (`0.00–0.03 d` lead) on occult pyrexia (`P11`), isolated systolic hypertension (`P12`), baseline-absorbed drift (`P25`), and two-vital drift (`P29`). Notably, `Layer 2 v1` and `LOF_Default` trigger ~0.2–0.7 days earlier at `High+` on Cohort A drifts (`P5, 10, 11, 12, 23, 24`) solely because both accept higher background false-alert rates (`0.86/wk` and `0.81/wk` vs `0.56/wk`). On slow 32-day drift (`P25`, Cohort B), EWMA smooths across early noise to deliver `25.27 ± 1.19` days High+ (`29.00–29.10` days Moderate+) warning ([Fig. 8](figures/fig8_lead_time_drift_personas.png)).

---

## Post-hoc Additions (After Freeze; Same Frozen Model Unchanged)

*All five follow-up tasks left **`Layer 2 v2 (final, frozen)`**, thresholds (`1.8 / 2.5 / 3.5`), personas `1–32`, and locked Phase 6 results (`git tag results-locked`, commit `3eee27fb2bb81b2778e48660d95f370b946cfe47`) completely unchanged.*

- **Task 1 — Partial-BP Layer 1 fix & equivalence test (`branch fix/layer1-partial-bp`, 20,000 synthetic test readings + unit/Hypothesis suite):** Fixed missing-vital `NoneType` formatting in `app/scoring/home_news.py:generate_plain_language_reason` (`SBP`, `DBP`, `HR`, `SpO2`, `RR`, `temperature`) by omitting absent measurements without inventing values; verified `100.00%` tier/score equivalence (`10,000/10,000` complete + `10,000/10,000` partial readings) against `_safe_layer1_eval` in `benchmarks/final_run.py`.
- **Task 2 — Robust baseline re-diagnosis (Design seeds `201–230` only):** Disproved the earlier "`MAD = 0` from rounding" claim (`0.00%` `MAD=0` across BP, HR, SpO₂, and RR; only `temperature_c` hit `MAD=0` in `0.32%` of 28d and `8.21%` of 7–14d windows; all vitals round to `0.1`). Evaluated `sample SD`, `MAD * 1.4826`, `MAD floor max(1.4826 * MAD, 0.5 * SD)`, exact consistency-corrected `10% trimmed SD` (`c_trim10 = 0.6616`), and `10% winsorized SD` (`c_win10 = 0.8238`); zero estimators passed Rule 3 (recorded strictly as future work / post-hoc analysis).
- **Task 3 — Zero-slope drift-sweep control (`post-hoc control, same frozen model`, Final seeds `401–430`):** Saved `final_stress_drift_sweep_control_posthoc.csv`. Quantified `slope = 0` background alerts (`34.89%` Mod+ / `4.89%` High+ day alert rate for `Layer 2 v2 (final, frozen)`, 16-day empirical no-drift `P(>=1 FA) = 0.4667` High+) and established `0.50 mmHg/day` SBP as the smallest slope achieving `>= +20 pp` excess detection at both tiers.
- **Task 4 — Airtight rank-only ML baseline audit (Design seeds `201–230`: `tau` calibrated on `201–215`, validated out-of-sample on `216–230`):** Documented per-(patient, day) `offset_c` contamination dependency in `v3_ml_baselines.py` and added raw `-score_samples` (`rank-only`) across `IF`, `IF-window`, `LOF`, and `LOF-window`. Rank-only won `4/4` ML families (`LOF_win_rank_k20`: `0.8105 @ 0.5 FA/wk`, `0.8779 @ 1.0 FA/wk`, `AUROC 0.9262`, `AUPRC 0.6293`), narrowing the gap without changing `Layer 2 v2 (final, frozen)`'s lead (`0.8604 / 0.8849`, `AUROC 0.9387`, `AUPRC 0.8021`).
- **Task 5 — Layer 1 missingness mechanism audit (Design seeds `201–230`, stable personas `1, 2, 6–9, 16–18, 21, 22`):** Showed proportional scaling (`get_tier_thresholds`) causes `Layer 1` High+ FA inflation under `30%` per-vital missingness (`0.0075 -> 0.1973 FA/wk` vs `0.0056/wk` under fixed `High >= 4`), peaking at `0.4346 FA/wk` at `3` NEWS2 parameters (`High >= 2`).

---

## Claims Supported / Not Supported by This Evidence

### Supported Claims
1. **Combining deterministic rules (`Layer 1`) with EWMA trend scoring (`Layer 2 v2 (final, frozen)`) creates true structural complementarity:** On **Cohort A (`1–24`)**, `Layer 2 v2 (final, frozen)` detects `85.0%` of drift/event days at `High+` with `12.23–13.30` days advance lead time on 16-day drifts (`7.17` days on 10-day `P23`), where `Layer 1` achieves `0.00–7.20` days. On **Held-out Cohort B (`25–32`)**, `Layer 2 v2 (final, frozen)` detects `64.0%` of event days at `High+` with lead times of `25.27` days on 32-day `P25`, `11.53` days on `P29`, and `4.73` days on `P31` (`Layer 1`: `0.00–1.73` days). Meanwhile, during cold-start Days `1–6`—where `Layer 2` returns `"not yet available"` (`0%` sensitivity) **by design**—`Layer 1` gives `Hybrid v2 (final, frozen)` `100%` acute emergency capture.
2. **At equal alert-fatigue budgets (`0.5` and `1.0` FA/patient-week), parametric personalized z-EWMA outperforms multivariate unsupervised ML (`IF`, `LOF`):** On Final seeds (`401–430`) against default/tuned offset ML arms, `Layer 2 v2 (final, frozen)` leads by `+16` to `+31` percentage points on Cohort A and `+20` to `+28` points on Cohort C (`AUROC 0.901` vs `0.753–0.843`); in the post-hoc Task 4 Design Validate (`216–230`) audit with de-offset `rank-only` ML scores (`-score_samples`, `k=20`), `Layer 2 v2 (final, frozen)` still retains the lead at both `0.5 FA/wk` (`0.8604` vs `0.8105`, `+5.0 pp`) and `1.0 FA/wk` (`0.8849` vs `0.8779`, `+0.7 pp`) alongside `AUROC 0.9387` and `AUPRC 0.8021`.
3. **Modifying `Layer 2 v2` via simple rescaling (`2.05 / 2.75`), 2-day persistence, or robust spread estimators fails joint `Rule 3` safety checks:** Every deterministic/statistical variant failed on Design seeds (`201–230`): persistence and Sidak/budget cutoffs breached the `-1.0 pt` sensitivity guardrail, `MAD * 1.4826` (`+221–228%` High+ FA) and `MAD floor (0.5*SD)` (`+208–212%` High+ FA) inflated nuisance alerts from finite-sample estimator noise (not `MAD = 0`, which was `0.00%` on 5/6 vitals and `0.32%` on 28d temp), exact consistency-corrected `10% trimmed SD` (`c = 0.6616`, correcting an uncorrected first ablation) lost `-2.67 pt` High+ / `-2.74 to -3.23 pt` Mod+ sensitivity, and corrected `10% winsorized SD` (`c = 0.8238`) still raised High+ FA `+26–27%`, leaving **`Layer 2 v2 (final, frozen)`** unchanged.
4. **Fuzzy Sugeno scoring (`Fuzzy_Tuned`) is a viable false-alert-trimming alternative at `High+`:** It passed `Rule 3` at `High+` on both design halves (`-13%` FA/wk) and marginally lowered Cohort A `High+` burden (`0.496 vs 0.565/wk`) without statistical loss in `High+` sensitivity, at the cost of lower AUPRC (`0.607 vs 0.791`) and `-2.4 pt` lower Moderate+ sensitivity.

### Claims NOT Supported by This Evidence
1. **Do NOT claim clinical validation or generalisability to hospital patients:** Every cohort is synthetic; held-out Cohort B (`25–32`) drops `Layer 2 v2` AUROC from `0.934` to `0.821` under realistic violations of stationarity (`P25–P28, P30`).
2. **Do NOT claim `Layer 2 v2` solves alert fatigue at `Moderate+` or under autocorrelated noise:** `Hybrid v2` produces `3.10 FA/patient-week` (`spec = 0.557`) at `Moderate+` on Cohort A—driven up to `6.2–6.3/wk` on stable chronic COPD baselines—and suffers `3.06 High+ FA/wk` on AR(1) autocorrelated days (`P27`).
3. **Do NOT claim unsigned `|T_v|` distinguishes benign improvement from deterioration:** Starting new antihypertensive therapy (`Persona 26`, `-10 mmHg SBP`) produces sustained `3.41/wk` Moderate+ and `1.56/wk` High+ false alarms until the 28-day baseline refreshes.
4. **Do NOT claim sub-5ms production `/layer2` API latency:** Benchmark timing reflects vectorised numpy evaluation (`1.84 s` for 5 tier arms across `30 x 24` cohorts) and `5.47x` multicore speedup on `IF/LOF`, leaving live API tail latency untested.
