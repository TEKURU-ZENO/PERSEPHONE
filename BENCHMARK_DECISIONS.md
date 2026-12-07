# PERSEPHONE Benchmark Decisions, Negative Findings & Claim Corrections

Guided by the programme principle — *turn an overclaim into an advantage by producing stronger evidence, not by changing wording until a weak result sounds impressive* — this ledger records every promotion, retention, quarantine, and claim tightening from `d4630ee` to PERSEPHONE.

## 1. Major Evidence Closures (`BM-11` & `BM-13`)

1. **`BM-11-PATHOLOGY-CYTO-TISSUE` (`d4630ee`: `SUPERIORITY_DEMONSTRATED` on mixed WDBC/PCAWG -> PERSEPHONE: `NO_MEANINGFUL_DIFFERENCE` on genuine multi-hospital WSI + cross-scanner H&E):**
   - **What changed:** Separated WDBC (tabular FNA), PCAWG (`+23.6` pts bulk RNA-seq, fixing the `{}` JSON bug), and HPA v25 (`25` IHC rows). Executed 3 preregistered histopathology tasks across `45` TCGA-BRCA diagnostic slide ROIs (`6` unseen hospitals) and `1,436` non-TCGA Mannheim colorectal patches against `Classical-Haralick-LBP`, `DenseNet121-PathCNN`, and `PLIP-ViT-B32`.
   - **Outcome:** Task A (`NON_INFERIORITY_DEMONSTRATED`), Task B External Segmentation (`NO_MEANINGFUL_DIFFERENCE`), Task C1 Unseen Hospitals (`NO_MEANINGFUL_DIFFERENCE`), Task C2 Mannheim Cross-Scanner (`NON_INFERIORITY_DEMONSTRATED`).

2. **`BM-13-TRIAL-CRITERION-ELIGIBILITY` (`d4630ee`: `SUPERIORITY_DEMONSTRATED` on 48 author-constructed pairs -> PERSEPHONE: `NO_MEANINGFUL_DIFFERENCE` on 1,015 NIH/NCBI physician criterion annotations + 51 frozen NCT protocols):**
   - **What changed:** Demoted the 48 internal pairs to a unit regression test. Evaluated 4 systems on `1,015` three-physician annotations (`105` SIGIR idealised clinical vignettes; noting TrialGPT's 183-patient evaluation includes synthetic TREC cases) and `1,152` TCGA incomplete-record missing-data safety checks (strictly bounded to abstention & molecular exclusion safety, not referral accuracy).
   - **Outcome:** `PERSEPHONE-Eligibility` decisively beat `Keyword` (`0.5474` vs `0.3067`) and `Structured-Boolean` (`0.4554`), matched `DeBERTa-v3` on single-criterion F1 (`0.5440`, `NO_MEANINGFUL_DIFFERENCE`), and **eliminated patient-trial False-Positive Eligible calls on Ineligible patients (`0/26 = 0.00%` vs `4/26 = 15.38%` for raw DeBERTa-v3)** while maintaining `0/1,152` silent false-eligible calls on incomplete TCGA records.

## 2. Overclaim Downgrades & Negative Results Preserved

- **`BM-01` (`NO_MEANINGFUL_DIFFERENCE` -> `BASELINE_RETAINED`):** Winnipeg Cycle-2 CI `[+0.7817, +2.1735]` favored `Shrinkage Exponential` / `LVCF` over the mechanistic stack; repaired `null` Cycle-3 delta (`-0.4460`).
- **`BM-02` (`NO_MEANINGFUL_DIFFERENCE` -> `BASELINE_RETAINED`):** Flat `LVCF` beat `Shrinkage Exponential` (`+0.0431`) and tied `Hybrid Neural ODE` (`-0.0007`) on unseen Phase III CT trajectories.
- **`BM-04` (`SUPERIORITY_DEMONSTRATED` -> `EXTERNAL_VALIDATION_PENDING`):** Clinical Age+Stage Cox was validated on internal 70/30 TCGA splits (whereas external ICGC tested transcriptomic signatures, which failed `-0.003` and stay retired), and Stage-only beat Age+Stage on `UCEC` (`0.7542` vs `0.7200`).
- **`BM-06` (`SUPERIORITY_DEMONSTRATED` -> `NON_INFERIORITY_DEMONSTRATED`):** Bounded `N=20` reference-variant panel to deterministic rule conformance.
- **`BM-09` (`GATED_EXPERIMENTAL`):** Preserved CellGemma bulk rejection (`r=0.367 < 0.4049`) and 41-compound Tahoe-100M overlap quarantine.
- **`BM-10` (`SUPERIORITY_DEMONSTRATED` -> `EXTERNAL_VALIDATION_PENDING`):** Bounded RECIST 1.1 `5 mm` progression check (`73` prevented false PDs) to guideline rule conformance pending multi-scanner 3D CT segmentation validation.
- **`BM-14` (`SUPERIORITY_DEMONSTRATED` -> `NON_INFERIORITY_DEMONSTRATED`):** Separated cryptographic replay tamper verification (`40/40`) from clinical AI superiority claims.
- **Evidence Phase B Heuristics (`PERSEPHONE_PHASE_B=0`):** Preserved negative preregistered result (`+3.1` pts, 95% CI `[-8.2, +15.3]`); kept disabled by default.
- **MOSAIC v2 Audit Corrections (Preserving Historical v1 untouched):** Restricted randomized `AIPW ATE` strictly to verified Phase III `OAK` arms (`Study_4_Arm_1` Docetaxel `N=321` vs `Study_4_Arm_2` Atezolizumab `N=368`, `ATE=-0.05233`), removed `len>=5` survivorship bias + inner CATE leakage via fixed `[t0, 75d] -> (75d, 210d]` landmark (`N=674`, `AUROC 0.8597` vs early-kinetics specialist `0.8600`, proving early kinetics rather than mechanistic ODE drives discrimination while ODE improves calibration `ECE=0.0273`), enforced `PatientSpecificCalibrated ==> Identifiable` + training-fit split-conformal intervals (retaining `LVCF` on PSA/CT forecasting), separated AJCC stage from millimeter tumour burden, and reclassified `GDSC2` retrieval cleanly (`GDSC2_Assay_Response_Retrieval_Baseline`).
- **Tahoe-100M Cellular Response Benchmark (`EXPERIMENTAL_CANCER_MODEL`):** Evaluated `Zo1SingleCellOperator` (`arXiv:2612.04139` Sec 4), `Ridge-ChemMoA`, `Mean-Shift`, `Official google/cellgemma-e4b` (`16` GPU-evaluated `A549` conditions), and `AdaptiveCellularResponseRouter` across `15,084` genes: `Zo-1` won Unseen-MoA structure transfer (`Systema 0.2800` vs `Ridge 0.1696`) and beat `CellGemma-E4B` (`Pearson 0.3146` vs `0.0819`, paired CI95 `[0.1885, 0.2746]`), while cross-cell-line zero-shot transfer remained limited (`0.017–0.097`).

