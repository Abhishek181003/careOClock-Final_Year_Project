# Plain-Language Glossary & Reviewer Defense Guide (`EXPLAIN_FOR_AUTHORS.md`)

This guide translates every statistical, signal-processing, and machine-learning concept in the CareOClock study into language that clinical or interdisciplinary authors can explain and defend without an ML background. Each entry contains **(1) 3–4 plain sentences**, **(2) a real-life analogy**, and **(3) a likely peer-reviewer question with a concise defense**.

---

## 1. Personalised z-Score (`z = (x - mean) / SD`)

**In plain words:**  
A z-score measures how many of a patient's own typical daily fluctuations ("standard deviations", SD) today's reading sits away from their personal normal average. Instead of comparing everyone to one textbook range (like blood pressure > 140), it asks whether *this specific person* has shifted relative to their own 28-day baseline. Dividing by the patient's personal spread (SD) puts all six vital signs (blood pressure, heart rate, oxygen, temperature, breathing rate) on the same dimensionless scale. Because CareOClock uses two-sided deviations (`|z|`), both unusually high and unusually low readings count symmetrically unless a clinical rule says otherwise.

**Real-life analogy:**  
A daily walk taking 40 minutes is nothing unusual for someone who normally takes 35–45 minutes, but it is a major delay for someone whose commute is reliably 10 ± 1 minute. A z-score measures the delay in units of *that person's* usual scatter rather than a universal clock cutoff.

**Likely reviewer question → short answer:**  
*Q: Why use each patient's mean and SD instead of population-wide abnormal thresholds?*  
*A:* Population cutoffs miss subtle personal deteriorations in people whose baseline sits low (e.g., an athletic senior at 50 bpm resting heart rate) and over-alert on people whose stable baseline sits slightly elevated (e.g., chronic borderline tachypnoea in Persona 18). Using z-scores lets Layer 2 catch personal trends while Layer 1 keeps universal emergency cutoffs intact.

---

## 2. Exponentially Weighted Moving Average (EWMA) & Steady-State SD

**In plain words:**  
Rather than reacting only to today's noisy reading (`v1`), an EWMA updates a running weighted average over the past 14 days where today gets weight `λ = 0.30`, yesterday gets `0.30 × 0.70 = 0.21`, and older days decay exponentially. Averaging consecutive days cancels out random day-to-day measurement noise while allowing a small, persistent upward or downward drift to build up over several days. However, averaging makes consecutive readings smaller in typical scatter than raw single-day readings, so multiplying or dividing to rescale the EWMA by its theoretical "steady-state" spread factor $\sqrt{\lambda / (2 - \lambda)} \approx 0.4201$ puts the smoothed score right back on the familiar standard-normal z-score scale (`1.8, 2.5, 3.5`). Without that rescaling, an unscaled EWMA of ±0.8 looks small even when it represents a major multi-day shift.

**Real-life analogy:**  
When checking if the weather is genuinely warming up in spring rather than having one odd sunny afternoon, you look at a rolling average skewed toward this past week rather than yesterday alone—and then compare that weekly average against how much *weekly averages* normally wobble from week to week, not how much individual afternoons wobble.

**Likely reviewer question → short answer:**  
*Q: Why does EWMA (`v2`) beat single-day z-scores (`v1`) on gradual drifts, yet increase false alerts on positively autocorrelated days (Persona 27)?*  
*A:* The scaling formula $\sqrt{\lambda/(2-\lambda)}$ assumes baseline-residual noise is independent from day to day; when noise is independent, smoothing cuts false alerts and amplifies persistent drift (`Cohort A AUROC 0.934 vs 0.874`). When day-to-day fluctuations are positively correlated (`AR(1), φ = 0.6`), random excursions stick around across consecutive days so the EWMA treats short clusters like genuine shifts, pushing Persona 27 High+ false alerts from `1.23/wk` (`v1`) to `3.06/wk` (`v2`).

---

## 3. Robust Baseline & Median Absolute Deviation (MAD)

**In plain words:**  
If a patient happens to have one wild outlier day (or already starts drifting) inside their 28-day baseline window, the ordinary mean and SD get pulled toward that outlier, potentially hiding future problems. "Robust" statistics replace the mean with the middle value (median) and replace the SD with the Median Absolute Deviation (`1.4826 × MAD`), `MAD` with a sample-SD floor, or `10%` trimmed / winsorized SD scaled to be unbiased under a normal distribution. While the generator rounds all six vitals to one decimal place (`0.1`, never integers), making `MAD = 0` rare (`0.00%` across `BP`, `HR`, `SpO₂`, and `RR` at `28` days, and `0.32%` on `temperature_c`; `8.21%` on `7–14` day temperature windows), a `28`-day `MAD` suffers substantially higher finite-sample estimation variance than sample SD (`1.4826 × MAD / SD` averages `0.971–1.022` with `SD 0.163–0.219` and `5th percentile 0.641–0.717`). Whenever a patient's 28-day window draws a small `MAD` by chance across any of 6 monitored vitals, z-scores jump simultaneously—raising stable-persona High+ false alerts more than threefold even with a `0.5 × SD` floor.

**Real-life analogy:**  
Checking only the middle spread (`MAD`) of just 28 daily commutes saves you if one day had a flat tire, but because that middle spread itself wobbles noisily from month to month when built from only 28 days, on unlucky months your yardstick shrinks by a third—making completely ordinary mornings trigger alarms across six vitals at once.

**Likely reviewer question → short answer:**  
*Q: Why did you reject replacing sample SD with MAD or trimmed/winsorized SD as a `v3` candidate (leaving `Layer 2 v2 (final, frozen)` unchanged)?*  
*A:* On design seeds (`201–230`), our initial assumption of "`MAD = 0` from rounding" proved wrong: `MAD = 0` never occurred for five vitals and occurred on only `0.32%` of 28-day temperature windows. Testing **sample SD**, **`1.4826 × MAD`** (`+220.6% / +227.9%` High+ FA), **`max(1.4826 × MAD, 0.5 × SD)`** (`+207.6% / +211.6%` High+ FA), **10% trimmed SD** (the first ablation omitted its exact truncated-normal consistency factor `c = 0.6616`, inflating FA `+350%`; once corrected, finite `floor(0.10×28)=2` trimming slightly over-scaled SD and cut High+ sensitivity `-2.67 pt` and Mod+ sensitivity `-2.74 / -3.23 pt`), and **10% winsorized SD** (exact `c = 0.8238`, still `+26–27%` High+ FA) showed that **none** passed Rule 3.

---

## 4. Tabular CUSUM (Cumulative Sum Control Chart)

**In plain words:**  
CUSUM is a classic industrial quality-control method that tracks two separate cumulative sums—one adding up positive deviations (`z - k`) and one adding up negative deviations (`-z - k`)—resetting cleanly to zero whenever the sum falls below zero. A reference slack parameter (`k = 0.5` SD here) tells the chart to ignore tiny everyday noise under half a standard deviation and only accumulate persistent shifts larger than `k`. Because positive and negative runs are tracked separately and never shrink past zero, CUSUM stays ready to catch an abrupt turn in either direction without "forgetting" sustained slow ramps. In our design ablation at equal false-alert budgets, however, pure EWMA slightly outperformed tabular CUSUM (`-6.04 pt` High+ sensitivity loss for CUSUM), because most simulated drifts grew monotonically over 7–16 days where EWMA's smooth weighting matches the ramp cleanly.

**Real-life analogy:**  
Imagine a step-counter "debt jar": every day your walk takes more than 5 minutes longer than usual, you drop the excess minutes into a jar; on days you are on time or fast, you take out at most zero (you don't get negative credit). Only when the jar overflows a limit (`h`) does an alarm ring.

**Likely reviewer question → short answer:**  
*Q: If CUSUM is theoretically optimal for detecting step changes, why did EWMA outperform it here?*  
*A:* Wait-free Page-CUSUM with slack `k=0.5` is optimal for detecting a sudden persistent step jump of magnitude `2k = 1.0 SD`, whereas early days of a gradual ramp (`0.2–0.5 mmHg/day` SBP drift) start below `0.5 SD` where CUSUM resets to zero rather than gradually accumulating weight; EWMA accumulates soft fractional evidence immediately across the ramp.

---

## 5. Multi-Vital Concordance & Persistence Rules

**In plain words:**  
CareOClock's current score takes the single highest deviation across any active vital (`T* = max |T_v|`), meaning a fluke on just *one* sensor for just *one* day triggers an alert. A "concordance rule" instead requires at least two vitals to be moderately disturbed simultaneously, while a "persistence rule" requires the disturbance to stay elevated for two consecutive days (`t` and `t-1`). Intuitively, requiring corroboration across sensors or across two consecutive days slashes spurious one-off false alerts—cutting High+ false alerts by `-53.5%` on design seeds (`0.543` to `0.253/wk`). The downside is structural: illnesses that affect primarily one organ system first (like Persona 12 isolated systolic creep or day 1 of a drift) are delayed or suppressed, costing nearly `5 percentage points` of High+ day-level sensitivity.

**Real-life analogy:**  
A smoke detector and a heat detector both going off two minutes in a row guarantees a real fire and almost never burns your toast—but if the fire starts quietly in one back bedroom without heat reaching the hallway yet, waiting for two sensors or two consecutive checks delays the alarm.

**Likely reviewer question → short answer:**  
*Q: Cutting High+ false alerts in half (`-53.5%`) looks clinically attractive—why was concordance/persistence rejected?*  
*A:* Because we locked a pre-declared inclusion rule (`Rule 3`: `>= 10%` FA reduction allowed *at most* `-1.0 pt` sensitivity loss across both operating levels), and persistence/concordance dropped High+ sensitivity by `-4.63` to `-5.05 pt` with zero Moderate+ improvement. For single-vital clinical trajectories like early fever or isolated hypertension, requiring 2-vital concordance imposes a structural blind spot that clinicians would only accept if explicitly trading sensitivity for low alert fatigue.

---

## 6. Fuzzy Inference Membership Functions & Rules (`Sugeno FIS`)

**In plain words:**  
Standard cutoffs are "crisp": `T* = 2.49` is Moderate and `T* = 2.51` suddenly jumps to High. A Fuzzy Inference System replaces hard steps with smooth ramps called "membership functions" (how strongly a patient's readings belong to "Low", "Elevated", or "Alarming"), combines today's Layer 1 urgency, the EWMA trend `T*`, and the acute spike `|z_today|` using 12 human-readable "IF–THEN" rules, and blends all partially active rules into a continuous score from `0` to `1`. A zero-order Sugeno system assigns fixed crisp risk weights to each rule's outcome so the final risk is an interpretable weighted average rather than an opaque black box. When tuned on design seeds, `Fuzzy_Tuned` cut Moderate+ false alerts by nearly `38%` (`2.38 → 1.48/wk` on Cohort A) while essentially matching High+ sensitivity (`0.847 vs 0.850`), though it fell `-2.42 pt` short on Moderate+ day sensitivity (`Rule 3` threshold).

**Real-life analogy:**  
Instead of classifying bathwater strictly as "Cold" below 37.9°C and "Hot" at 38.0°C, a shower mixer treats 37°C as "mostly warm, slightly cool" and blends hot and cold smoothly—avoiding jerky jumps whenever a thermometer hovers near a boundary.

**Likely reviewer question → short answer:**  
*Q: Did fuzzy logic actually add value beyond simply raising EWMA thresholds?*  
*A:* On High+ final Cohort A, `Fuzzy_Tuned` reduced false alerts (`0.496` vs `0.565/wk`) at essentially identical sensitivity (`0.847` vs `0.850`), and at matched burdens (`0.5` and `1.0 FA/wk`) slightly outperformed or tied `Layer 2 v2` (`0.851 vs 0.847`), because combining peak EWMA magnitude with multi-vital spread (`conc`) down-weights isolated 1-day blips near boundary cutoffs. Its disadvantage is slightly lower AUPRC (`0.607 vs 0.791`) due to compressed upper-tier score spacing above `High+`.

---

## 7. False-Alert Budget & Calibration

**In plain words:**  
In home telemonitoring, an accurate detector that cries wolf 3–4 times every week quickly causes caregivers to mute or uninstall the app ("alarm fatigue"). Setting a "false-alert budget" flips the traditional design question: instead of picking arbitrary round cutoffs like `2.0` or `2.5` and living with whatever alerts come out, clinicians first specify an acceptable nuisance ceiling (e.g., at most `0.35` urgent High+ alerts/week ≈ 1 every 3 weeks, and `<= 1.5` Moderate+ alerts/week) and then find the exact threshold along a calibration curve (`FA/week vs threshold`) on non-event days that meets that budget. In `v2`, cutoffs `1.8` and `2.5` were chosen conceptually in SD units without formally checking multi-vital inflation, leaving Moderate+ burden around `2.4/wk` (`3.1/wk` Hybrid). Calibration curves show clinicians the exact price in lost sensitivity for every alert/week saved.

**Real-life analogy:**  
A household sets a monthly grocery budget of \$400 first and then picks items that fit inside it, rather than filling the cart by guesswork and only discovering the bill at the checkout register.

**Likely reviewer question → short answer:**  
*Q: Why didn't you adopt the calibrated `2.05 / 2.75` thresholds that met the `1.5 / 0.35` FA budgets?*  
*A:* Lowering false alerts down to `1.5 / 0.35` forced thresholds up along a smooth monotone ROC tradeoff (`Fig. 2b`), cutting day-level sensitivity by `-2.18 pt` at High+ and `-3.16 pt` at Moderate+. That breached our pre-declared safety limit (`Rule 3`: no more than `-1.0 pt` sensitivity loss), proving transparently that CareOClock cannot simply raise cutoffs to hit `0.35/wk` without sacrificing early drift days.

---

## 8. Multiplicity & the Šidák Correction

**In plain words:**  
If you roll one 20-sided die once, rolling a 20 is fairly rare (`5%` chance); if you roll *six* dice every morning and sound an alarm whenever *any* of the six shows a 20, your chance of at least one false alarm jumps to `1 - 0.95^6 ≈ 26.5%` per morning! CareOClock monitors `M = 6` vitals simultaneously and alerts on the maximum (`max |T_v|`). Even though `2.5 SD` gives only a `1.24%` false-alarm probability on a *single* vital, taking the maximum across 6 vitals multiplies daily false-alert risk roughly sixfold to `~7.2%` per day—or `0.506` false alerts per patient-week—which closely matches the measured `0.55–0.57/wk` in Cohort A! The Šidák correction (`1 - (1 - p)^M`) reverses that math to calculate the stricter single-vital cutoff needed (`z = 2.63` instead of `2.50` for `0.35/wk`, `z = 2.06` instead of `1.80` for `1.5/wk`) to hit a family-wise daily false-alarm target.

**Real-life analogy:**  
Buying one raffle ticket gives you a tiny chance of winning; checking six raffle tickets every day makes "a match on at least one ticket" happen nearly six times as often. Ignoring how many vitals you check (`M = 6`) leads designers to underestimate alert fatigue sixfold.

**Likely reviewer question → short answer:**  
*Q: Doesn't Šidák assume independent vital signs, whereas heart rate, blood pressure, and respiratory rate correlate?*  
*A:* Yes—positive correlation slightly reduces the effective number of independent tests (`M_eff <= 6`), which explains why the analytical `M = 6` Šidák formula slightly overpredicts Moderate+ alerts (`2.53/wk` predicted vs `2.38/wk` observed at `1.8 SD` when spike guard is added alongside quantized HR/SpO₂) yet captures the magnitude within ~5–7%, making it an essential first-order sanity check for multi-vital systems.

---

## 9. Day-Level vs. Episode-Level Metrics

**In plain words:**  
Evaluating every single calendar day independently tells you *fraction-of-days flagged* ("day sensitivity": out of 16 gradual-drift days, how many flashed red?), which heavily rewards systems that keep flashing every day throughout a two-week decline. However, caregivers also care about clinical *events*: if a patient has a 16-day sepsis drift or a 1-day acute crisis, did the system fire **at least once** before the episode ended ("episode detection rate"), how many days passed between onset and the **first** alert ("time-to-first-alert"), and how many days remained before crash ("lead time")? Similarly, seven false alerts on seven *consecutive* days look like one lingering sticky alarm in a patient's inbox, whereas seven isolated false alerts scattered across a month interrupt the caregiver seven separate times ("false-alert episodes/week"). Reporting both day-level and episode-level side by side stops either view from hiding weaknesses (for example, `Layer 1` achieves `100%` High+ episode detection on Cohort A solely because it catches the final crash day, masking `0.345` day sensitivity and much shorter lead time than `Layer 2`'s `6.4 days`).

**Real-life analogy:**  
Checking a storm warning system by counting *hours during a 3-day hurricane that the siren stayed on* (day-level) vs. checking *did the siren go off at least once before landfall, and how many days of warning did residents get?* (episode-level), plus counting how many *separate false-alarm evacuations* (FA episodes) occurred on calm weeks.

**Likely reviewer question → short answer:**  
*Q: How is "lead time" defined if a detector never fires during a drift window?*  
*A:* We report both "lead time across all seeds" (assigning `0` days to undetected episodes and always printing `n_no_alert`, so missed episodes properly penalize the average) and "lead time among detected episodes only." In Cohort A/B clean final runs on all 9 drift personas, EWMA and Hybrid achieved `0` missed episodes across all 30 seeds, whereas on held-out `P29` (`IF_Window`) or ultra-slow drift slopes (`0.20 mmHg/day` High+), non-detections occur and are reported explicitly (`ep_missed_seeds`).

---

## 10. Matched-Burden Comparison (`0.5` and `1.0` FA/week)

**In plain words:**  
If Detector A runs with a trigger-happy threshold (`3.1 false alerts/week`) and Detector B (`Isolation Forest`) runs conservatively (`0.48 false alerts/week`), simply declaring Detector A "more sensitive (`93%` vs `62%`)" is unfair—you haven't separated *true ranking skill* from merely setting a looser dial! A matched-burden comparison dials *every* method's threshold on the separate Design-Validate seeds (`216–230`) so that every detector would sit at the *exact same* nuisance budget (`0.5` or `1.0` false alerts/patient-week), freezes those thresholds, and measures resulting sensitivity on untouched Final seeds (`401–430`). Only when Detector A beats Detector B at the exact same nuisance budget (`0.847` vs `0.645` at `0.5 FA/wk`, `Cohort A`) have you proved a genuine algorithmic advantage rather than a calibration trick.

**Real-life analogy:**  
Comparing two metal detectors at airport security: if one beeps on 30% of all passengers, of course it catches more hidden keys than one that beeps on 2%. To run a fair contest, you adjust both machines' sensitivity dials so each pulls aside the *exact same* 2% of innocent travelers, then count who catches more keys.

**Likely reviewer question → short answer:**  
*Q: Why were thresholds for matched-burden selected on Design-Validate seeds (`216–230`) rather than computed post-hoc on Final seeds (`401–430`)?*  
*A:* Selecting cutoffs on the final test seeds ("oracle matching") leaks test information; tuning cutoffs strictly on `216–230` mimics real prospective deployment where a clinic picks one numeric threshold before seeing future patients. We still report the post-hoc "Oracle" numbers right beside the frozen-threshold numbers so readers can verify both agree cleanly (`0.8474 vs 0.8474` on Cohort A).

*Q: Could the contamination offset inside `sklearn`'s `IsolationForest` and `LocalOutlierFactor` handicap tuned ML configurations?*  
*A:* Yes—in `v3_ml_baselines.py`, the default continuous ML score `-(test_score - offset_c)` adds a per-(patient, day) offset `offset_c` that shifts linearly with the `contamination` percentile (`0.02`, `0.05`, `0.10`), causing `"default"` and `"tuned"` configurations to rank patient-days differently rather than differing only by one cutoff. In a post-hoc audit on Design seeds (`tau` calibrated on `201–215`, validated on `216–230`), adding a **rank-only (`-score_samples`, no per-day offset)** form improved all four ML families (`LOF_win_rank_k20` reached `0.8105` vs `0.8014` at `0.5 FA/wk` and `0.8779` at `1.0 FA/wk`), yet `Layer 2 v2 (final, frozen)` still led every ML variant (`0.8604 @ 0.5/wk`, `0.8849 @ 1.0/wk`, `AUROC 0.9387`, `AUPRC 0.8021`).

---

## 11. Wilcoxon Signed-Rank Test & Holm-Bonferroni Correction

**In plain words:**  
Because alert rates and skewed sensitivity proportions are rarely clean bell-shaped ("normal") curves, comparing two models across the 30 simulation seeds uses the **Wilcoxon signed-rank test**, which pairs both models on the *same* seed (`401`, `402`, ..., `430`) and tests whether differences consistently favor one side without assuming Gaussian distributions. When testing 12 paired comparisons on the same cohort (e.g., `Hybrid v2 (final, frozen)` vs 12 baselines), doing 12 tests at `p < 0.05` creates a high chance (`~46%`) of at least one false-positive "significant" difference by luck alone. The **Holm-Bonferroni step-down correction** sorts the 12 p-values from smallest to largest and checks them against stricter bars (`0.05/12`, `0.05/11`, ..., `0.05/1`) so the probability of *any* false significance claim across the whole table stays strictly `<= 5%`. Alongside `p_holm`, we report the **rank-biserial correlation `r`** (`-1` to `+1`), which shows practical consistency (`r = +1.0` means Model A beat Model B on *every single one* of the 30 seeds).

**Real-life analogy:**  
To compare two runners fairly, you race them head-to-head on 30 different tracks (paired per seed) instead of tossing their times into two separate piles; and if you inspect 12 different race statistics in one table, Holm's rule tightens the pass bar so you don't brag about a lucky fluke in one column.

**Likely reviewer question → short answer:**  
*Q: Why report `rank_biserial_r` and difference in means alongside `p_holm`?*  
*A:* With 30 paired synthetic seeds, tiny systematic differences (like `Hybrid v2` vs `Layer 2 v2` Moderate+ sensitivity `0.9333 vs 0.9270`, `+0.63 pt`) can still hit `p_holm = 0.0062` and `r = +1.0` simply because Layer 1 triggers consistently in one direction across all 30 seeds. Reporting exact mean differences (`diff_mean`) alongside `r` and `p_holm` prevents mistaking small-magnitude shifts for large clinical gains.

---

## 12. Paired Bootstrap Confidence Interval

**In plain words:**  
Alongside traditional parametric t-intervals (`mean ± 1.96 × SD/√30` across seeds), a **bootstrap confidence interval** re-samples the 30 final seeds with replacement `2,000` times (or resamples both seeds and patients cleanly) and reads off the middle 95% (`2.5th` to `97.5th` percentile) of those `2,000` simulated averages. It asks: *"If we ran this entire 30-seed simulation experiment again under the same generator distribution, how much would the headline summary numbers plausibly wobble?"* Because bootstrap makes zero bell-curve assumptions, its uncertainty range remains reliable even for skewed percentages like `100%` episode detection or near-zero false-alert rates (`0.0087/wk` for High+ Layer 1). Note carefully that across-seed confidence intervals reflect simulation repeatability across 30 cohorts rather than across unknown real-world hospitals (`THREATS_TO_VALIDITY.md`).

**Real-life analogy:**  
Instead of predicting election uncertainty from a theoretical math formula, you put your 30 polled districts into a hat, draw 30 slips with replacement 2,000 times, and see how wide the vote share swings across draws.

**Likely reviewer question → short answer:**  
*Q: Why are the bootstrap CIs slightly narrower than some parametric t-intervals?*  
*A:* Here we compute percentile seed-cluster bootstrap CIs (`B = 2,000` resamples over the 30 independent cohort seeds, plus per-seed `t_{29}` intervals reported alongside them) which agree to within a few thousandths on well-behaved metrics (e.g., Cohort A `Layer 2 v2` High+ sensitivity: `t`-CI `0.8409–0.8595`, bootstrap `0.8418–0.8593`), confirming distributional stability without assuming normality.

---

## 13. AUROC vs. AUPRC

**In plain words:**  
**AUROC** (Area Under the Receiver Operating Characteristic Curve) measures ranking quality across all possible cutoffs by asking: *"If I pick one random deteriorating event day and one random healthy non-event day, what is the probability the detector gives the sick day a higher numerical risk score?"* (`0.50` = coin flip, `1.00` = perfect separation). However, in home monitoring where ~85–90% of days are healthy and ~10–15% are deteriorating ("class imbalance"), even a weak detector with modest specificity can still score high AUROC while drowning clinicians in false alerts. **AUPRC** (Area Under the Precision–Recall Curve) replaces specificity with **Precision** ("when the alarm rings, what fraction of alerts are genuine illnesses rather than false alarms?"), which plummets sharply whenever false positives outnumber true positives. For imbalanced early-warning streams, AUPRC exposes separation quality at low false-alert regimes far more starkly than AUROC (e.g., Cohort A `Layer 2 v2` vs `Layer 2 v1`: AUROC `0.934 vs 0.874`, whereas **AUPRC jumps `0.791 vs 0.390`**!).

**Real-life analogy:**  
Imagine screening 1,000 luggage bags where 10 contain contraband: AUROC looks great (`0.90`) if your scanner lets 90% of safe bags through without beeping (`100` false alarms on innocent bags vs `9` real catches)—but AUPRC immediately reveals that **over 91% of your alarms (`100/109`) are false**, meaning precision at the gate is poor!

**Likely reviewer question → short answer:**  
*Q: Why is `Hybrid v2` AUROC (`0.926` on Cohort A) slightly lower than `Layer 2 v2` alone (`0.934`), and why does `Fuzzy_Tuned` have lower AUPRC (`0.607`) than `Layer 2 v2` (`0.791`) despite comparable AUROC (`0.930`)?*  
*A:* Two distinct score-geometry reasons: (1) `Hybrid` (`max(L1, L2)`) introduces discrete ties at low-to-moderate Layer 1 scores (e.g., Chronic COPD P2 Moderate flags on `L1=2` days), creating false-positive ties that slightly degrade continuous rank ordering relative to smooth `T*`; (2) `Fuzzy_Tuned` maps extreme crises and moderate-to-high drifts into a bounded `[0, 1]` Sugeno score ceiling (`0.74–0.92`) with sparser ranking resolution in the top tail where high-precision thresholds sit, lowering AUPRC even though its binary cutoffs perform strongly!
