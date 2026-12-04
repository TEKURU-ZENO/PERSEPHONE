# PERSEPHONE Phase 3: Mechanistic Model Rigor & Clinical Validation Report

> **Execution Metadata**
> - **Git Commit:** `aa14a7ef6afe7013bddcdfee4e0887f996ac1b86`
> - **Random Seed:** `42`
> - **Execution Command:** `python scripts/run_phase3.py --restarts 20 --seed 42`
> - **Timestamp:** `2026-12-04T16:32:52.174934+00:00`
> - **Total Runtime:** `1227.29 seconds`
> - **Dataset Checksum (SHA-256):** `845683954e99253ddf68e488a48223e89c19247a92aec27daa79130d8f46904f`

---

## 1. Executive Summary & Clinical Provenance

This report tests PERSEPHONE's Lotka-Volterra competition model on real longitudinal PSA data. It is a retrospective test on one cohort, using PSA alone, and is not evidence that any regimen improves outcomes for patients.
All empirical benchmarks are executed on authentic human longitudinal clinical data from Nicholas Bruchovsky's intermittent androgen suppression (IAS) trial (**Bruchovsky et al., Cancer 2006; 107:389–395**; **Tanaka et al., Phil. Trans. R. Soc. A 2010; 368:5029–5044**), comprising 90 patients (72 Bruchovsky + 18 Shaw).

### Implementing Source Files
- **Dataset Ingestion & Verification:** [`scripts/fetch_ias_data.py`](file:///c:/Users/Dev%20Mehta/Desktop/PERSEPHONE/scripts/fetch_ias_data.py)
- **Clinical Data Loader:** [`ias_loader.py`](file:///c:/Users/Dev%20Mehta/Desktop/PERSEPHONE/backend/python/compute/clinical_validation/calibration/ias_loader.py)
- **Parameter Fitting & Identifiability:** [`fit_ias.py`](file:///c:/Users/Dev%20Mehta/Desktop/PERSEPHONE/backend/python/compute/clinical_validation/calibration/fit_ias.py)
- **Cycle 1 -> Cycle 2 Prediction Benchmark:** [`benchmark_ias.py`](file:///c:/Users/Dev%20Mehta/Desktop/PERSEPHONE/backend/python/compute/clinical_validation/calibration/benchmark_ias.py)
- **MTD vs. Adaptive Trial & Sensitivity:** [`compare_mtd_adaptive.py`](file:///c:/Users/Dev%20Mehta/Desktop/PERSEPHONE/backend/python/compute/clinical_validation/calibration/compare_mtd_adaptive.py)

---

## 2. Parameter Fitting & Identifiability Analysis (Patient #1)

Fitting was conducted on Cycle 1 (both on-treatment and off-treatment phases) using multi-start bounded least squares with 20 random restarts.

### Goodness-of-Fit & Numerical Ill-Conditioning
- **Log-PSA RMSE:** `0.5379`
- **Jacobian Condition Number $\kappa(J)$:** `9.12e+05`
- **Identifiability Status:** Ill-posed inverse problem confirmed. Single-biomarker monitoring (PSA alone) cannot uniquely resolve all cellular growth and competition coefficients independently.

### Point Estimates & 95% Confidence Intervals
| Parameter | Point Estimate | 95% Confidence Interval |
| :--- | :--- | :--- |
| `alpha1` | 0.02870 | not estimable |
| `alpha2` | 0.01000 | not estimable |
| `ES` | 0.05449 | not estimable |
| `aRS` | 2.00000 | not estimable |
| `aSR` | 2.00000 | not estimable |
| `f_R` | 0.01000 | not estimable |

### Detected Collinear Parameter Pairs ($|r| > 0.90$)
| Parameter Pair | Correlation Coefficient ($r$) | Classification |
| :--- | :--- | :--- |
| `alpha1` <-> `ES` | +0.9994 | Collinear / Unidentifiable |
| `alpha1` <-> `aSR` | +0.9008 | Collinear / Unidentifiable |
| `alpha2` <-> `aRS` | +0.9301 | Collinear / Unidentifiable |

### Profile Likelihood Analysis (Key Parameters)
| Parameter | Relative Loss Variation $\Delta L / L_{min}$ | Profile Curvature |
| :--- | :--- | :--- |
| `alpha1` | 0.142 | Curved (Identifiable) |
| `alpha2` | 5.698 | Curved (Identifiable) |
| `aRS` | 0.088 | Curved (Identifiable) |

---

## 3. Out-of-Sample Prediction Benchmark (Cycle 1 $\to$ Cycle 2)

Models were calibrated strictly on Cycle 1 and tasked with predicting the complete trajectory of Cycle 2 given the known subsequent treatment schedule.

### Prediction Benchmark: Cycle 1 -> Cycle 2 Out-of-Sample Performance
*(Evaluated on N = 85 authentic Bruchovsky 2006 / Tanaka 2010 IAS patients with $\ge 2$ cycles; initial condition $V_{0, c2}$ excluded from scoring to eliminate data leakage)*

| Model Architecture | Log-PSA RMSE (Median [IQR]) | Peak PSA MAPE % (Median [IQR]) | Time to Nadir Error Days (Median [IQR]) |
| :--- | :--- | :--- | :--- |
| **Lotka-Volterra** | 1.517 [1.046, 2.257] | 94.2% [46.8%, 705.2%] | 105.0 d [31.0, 184.0] |
| **LVCF** | 2.213 [1.740, 3.029] | 27.8% [10.0%, 73.2%] | 191.0 d [73.0, 254.0] |
| **Linear Extrapolation** | 2.843 [2.395, 3.575] | 184.8% [108.1%, 341.8%] | 194.0 d [75.0, 258.0] |
| **Single Exponential** | 1.647 [1.102, 2.373] | 60.8% [35.0%, 123.8%] | 58.0 d [28.0, 131.0] |

> [!NOTE]
> **Time-to-Progression (TTP) Error Omission**: In Cycle 2 of intermittent androgen suppression, neither observed clinical curves nor mechanistic/statistical models trigger PCWG3 castration-resistant progression (defined as $\ge 25\%$ and $\ge +2.0$ ng/mL above nadir) prior to scheduled cycle conclusion. Because progression did not occur during Cycle 2 observation windows, TTP error collapsed to identical censoring durations across all arms and has been omitted as uninformative.

#### Paired Baseline Comparison (Lotka-Volterra vs. Baselines on Log-PSA RMSE)
| Baseline Model | LV Wins | LV Losses | Ties | LV Win Rate (%) | Wilcoxon W | p-value (one-sided) | p-value (two-sided) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **LVCF** | 66 | 19 | 0 | 77.6% | 651.0 | 1.2672e-07 | 2.5344e-07 |
| **Linear Extrapolation** | 76 | 9 | 0 | 89.4% | 239.0 | 1.6962e-12 | 3.3923e-12 |
| **Single Exponential** | 48 | 37 | 0 | 56.5% | 1503.0 | 0.0775 | 0.1551 |

### Benchmark Findings
- **vs. LVCF:** significantly lower error. Median log-PSA RMSE 1.517 vs. 2.213, 66 wins of 85 patients, two-sided Wilcoxon p < 0.0001.
- **vs. Linear Extrapolation:** significantly lower error. Median log-PSA RMSE 1.517 vs. 2.843, 76 wins of 85 patients, two-sided Wilcoxon p < 0.0001.
- **vs. Single Exponential:** no significant difference. Median log-PSA RMSE 1.517 vs. 1.647, 48 wins of 85 patients, two-sided Wilcoxon p = 0.1551.

---

## 4. In Silico Trial: Continuous MTD vs. Evolutionary Adaptive Therapy

### In Silico Trial: Continuous MTD vs. Evolutionary Adaptive Therapy
*(Evaluated across N = 89 authentic Bruchovsky 2006 / Tanaka 2010 patients with fitted parameters)*

#### 1. Primary Endpoint: Time to Progression (PSA $\ge 1.25 \times V_0$)
- **Adaptive Therapy Superior ($\Delta\text{TTP} > +5\text{ days}$):** 94.4% of cohort
- **Continuous MTD Superior ($\Delta\text{TTP} < -5\text{ days}$):** 0.0% of cohort
- **Equivalent Outcome ($|\Delta\text{TTP}| \le 5\text{ days}$):** 5.6% of cohort
- **Median TTP Difference (Adaptive - MTD):** +33.5 days [IQR: +18.0, +56.0 days]
- **Median Cumulative Dose Reduction:** 42.9% [IQR: 34.5%, 57.6%]

#### 2. Secondary Endpoint: Time to Treatment Failure (PSA $\ge 1.50 \times V_0$)
- **Adaptive Therapy Superior ($\Delta\text{TTF} > +5\text{ days}$):** 94.4% of cohort
- **Continuous MTD Superior ($\Delta\text{TTF} < -5\text{ days}$):** 0.0% of cohort
- **Equivalent Outcome ($|\Delta\text{TTF}| \le 5\text{ days}$):** 5.6% of cohort
- **Median TTF Difference (Adaptive - MTD):** +34.0 days [IQR: +18.5, +56.0 days]

#### 3. Competitive Suppression Sensitivity Grid ($\Delta\text{TTP}$ in Days)
| Interspecific Competition ($a_{RS}$) | $f_R = 0.01\%$ | $f_R = 0.1\%$ | $f_R = 1.0\%$ | $f_R = 5.0\%$ | $f_R = 10.0\%$ |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **$a_{RS} = 0.2$** | +3.0 d | +2.5 d | +0.5 d | +0.0 d | -0.5 d |
| **$a_{RS} = 0.5$** | +8.5 d | +6.0 d | +3.0 d | +1.0 d | +0.5 d |
| **$a_{RS} = 1.0$** | +19.5 d | +13.0 d | +7.0 d | +3.0 d | +1.5 d |
| **$a_{RS} = 1.5$** | +31.5 d | +21.0 d | +11.5 d | +5.0 d | +2.0 d |
| **$a_{RS} = 2.0$** | +45.0 d | +30.0 d | +16.0 d | +7.0 d | +3.5 d |

**How to read this section:** these are simulations of the fitted model, not observed outcomes. The result depends on assumptions the data does not settle, including the carrying capacity K and the absence of a mutation term from sensitive to resistant cells. Use the sensitivity results above, and do not read it as evidence that adaptive therapy is better for patients.

---

## 5. Scope Disclosure & Scientific Integrity Statement

1. **Authentic Prostate Cancer Benchmark:** The intermittent androgen suppression data analyzed in this report reflects verified human clinical trajectories from published peer-reviewed clinical trials.
2. **Simulated Malignancy Disclaimer:** PERSEPHONE demonstration profiles for ovarian cancer, non-small cell lung cancer, and colorectal cancer remain synthetically simulated and are explicitly disclosed across all API responses and user interfaces.
3. **Reproducibility Guarantee:** All statistics, tables, and values in this report were generated directly by executing `python scripts/run_phase3.py` with random seed `42` at commit `aa14a7ef6afe7013bddcdfee4e0887f996ac1b86`.
