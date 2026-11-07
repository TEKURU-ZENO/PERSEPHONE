"""
Tests for external validation. These use synthetic inputs and temporary folders, so they need no
network and never write to the real data or results folders.
"""

import ast
import gzip
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from backend.python.compute.tumor_intelligence import external_validation as ev
from backend.python.compute.tumor_intelligence import genomic_data as gd
from backend.python.compute.tumor_intelligence import gtex_models as gm


class GeneMappingTests(unittest.TestCase):
    def setUp(self):
        self.probe = pd.DataFrame({"id": ["ENSG1.1", "ENSG2.1", "ENSG2_PAR.1", "ENSG3.1"], "gene": ["TP53", "CD99", "CD99", "NEWNAME"]})

    def test_direct_alias_and_unmapped(self):
        mapping = ev.gene_symbol_map(self.probe, ["TP53", "OLDNAME", "MISSING"], {"OLDNAME": "NEWNAME"})
        self.assertEqual(mapping, {"TP53": ["ENSG1.1"], "OLDNAME": ["ENSG3.1"]})

    def test_repeated_ids_keep_the_most_expressed(self):
        frame = pd.DataFrame({"s1": [1.0, 9.0], "s2": [1.0, 9.0]}, index=["ENSG2.1", "ENSG2_PAR.1"])
        mapping = ev.gene_symbol_map(self.probe, ["CD99", "MISSING"], {})
        values = ev.to_gene_matrix(frame, ["CD99", "MISSING"], mapping)
        np.testing.assert_allclose(values[:, 0], [9.0, 9.0])
        self.assertTrue(np.isnan(values[:, 1]).all())


class ReadMatrixTests(unittest.TestCase):
    def test_keeps_only_requested_rows_and_samples(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "m.tsv.gz"
            with gzip.open(path, "wt") as handle:
                handle.write("Ensembl_ID\ta\tb\tc\nENSG1\t1\t2\t3\nENSG2\t4\t5\t6\nENSG3\t7\t8\t9\n")
            names, frame = ev.read_tpm_matrix(path, {"ENSG1", "ENSG3"}, lambda header: [i for i, h in enumerate(header) if h != "b"])
        self.assertEqual(names, ["a", "c"])
        self.assertEqual(frame.index.tolist(), ["ENSG1", "ENSG3"])
        np.testing.assert_allclose(frame.loc["ENSG3"].values, [7.0, 9.0])


class BridgeTests(unittest.TestCase):
    def test_recovers_a_known_line(self):
        rng = np.random.default_rng(0)
        x = rng.normal(5, 2, (500, 3)).astype(np.float32)
        y = 1.5 * x + np.array([2.0, -1.0, 0.0])
        stats = ev._BridgeStats(3)
        stats.update(x[:250], y[:250])
        stats.update(x[250:], y[250:])
        intercept, slope, available = stats.line()
        np.testing.assert_allclose(slope, 1.5, atol=1e-2)
        np.testing.assert_allclose(intercept, [2.0, -1.0, 0.0], atol=0.05)
        self.assertTrue(available.all())

    def test_constant_gene_is_not_converted_and_extreme_slope_is_limited(self):
        rng = np.random.default_rng(0)
        constant = np.ones(100)
        steep = rng.normal(5, 0.1, 100)
        x = np.c_[constant, steep].astype(np.float32)
        y = np.c_[rng.normal(5, 1, 100), 50 * steep]
        stats = ev._BridgeStats(2)
        stats.update(x, y)
        _, slope, available = stats.line()
        self.assertFalse(available[0])
        self.assertTrue(available[1])
        self.assertLessEqual(slope[1], ev.MAX_SLOPE)

    def test_missing_genes_take_the_fill_and_add_no_signal(self):
        bridge = ev.Bridge(["A", "B", "C"], np.array([1.0, 1.0, 1.0]), np.array([2.0, 2.0, 2.0]), np.array([True, False, True]), {})
        values = np.array([[1.0, 1.0, np.nan]])
        np.testing.assert_allclose(bridge.apply(values, np.array([7.0, 8.0, 9.0])), [[3.0, 8.0, 9.0]])

    def test_aligned_returns_the_model_gene_order_and_fill(self):
        bridge = ev.Bridge(["A", "B", "C"], np.zeros(3), np.ones(3), np.array([True, True, False]), {})
        values = np.array([[1.0, 2.0, 3.0]])
        np.testing.assert_allclose(ev.aligned(bridge, values, ["C", "A"], np.array([9.0, 8.0])), [[9.0, 1.0]])

    def test_correlation_scores_agreement_and_rejects_silent_genes(self):
        rng = np.random.default_rng(0)
        x = rng.normal(5, 2, (400, 3)).astype(np.float32)
        y = np.c_[2 * x[:, 0] + 1, rng.normal(5, 2, 400), np.zeros(400)]
        stats = ev._BridgeStats(3)
        stats.update(x, y)
        r = stats.correlation()
        self.assertAlmostEqual(r[0], 1.0, places=3)
        self.assertLess(abs(r[1]), 0.2)
        self.assertEqual(r[2], 0.0)

    def test_gtex_samples_from_one_donor_share_a_patient(self):
        self.assertEqual(gd.patient_of("GTEX-1117F-0226-SM-5GZZ7"), gd.patient_of("GTEX-1117F-3226-SM-5N9CT"))
        self.assertNotEqual(gd.patient_of("GTEX-1117F-0226-SM-5GZZ7"), gd.patient_of("GTEX-111CU-0226-SM-5GZXO"))
        self.assertEqual(gd.patient_of("TCGA-AB-1234-01A"), "TCGA-AB-1234")

    def test_gtex_benchmark_passes_only_when_both_medians_clear(self):
        row = {"status": "tested", "real_normals_called_normal": 0.95, "tumors_called_tumor": 0.95}
        self.assertTrue(gm.summarize_benchmark([row])["passes"])
        self.assertFalse(gm.summarize_benchmark([{**row, "real_normals_called_normal": 0.5}])["passes"])
        self.assertFalse(gm.summarize_benchmark([{**row, "tumors_called_tumor": 0.5}])["passes"])
        self.assertFalse(gm.summarize_benchmark([{"status": "refused"}])["passes"])

    def test_toil_values_convert_to_log2_tpm_plus_one(self):
        tpm = np.array([0.0, 1.0, 100.0])
        np.testing.assert_allclose(gm._to_log2_tpm_plus_one(np.log2(tpm + gm.TOIL_OFFSET)), np.log2(tpm + 1.0), atol=1e-4)

    def test_output_is_never_negative(self):
        bridge = ev.Bridge(["A"], np.array([-5.0]), np.array([1.0]), np.array([True]), {})
        self.assertEqual(bridge.apply(np.array([[1.0]]), np.array([0.0]))[0, 0], 0.0)


class CohortRuleTests(unittest.TestCase):
    def test_lung_histology_and_unmapped_diagnoses(self):
        self.assertEqual(ev._cptac3_type("Bronchus and lung", "Adenocarcinoma, NOS"), "LUAD")
        self.assertEqual(ev._cptac3_type("Bronchus and lung", "Squamous cell carcinoma, NOS"), "LUSC")
        self.assertEqual(ev._cptac3_type("Kidney", "Oncocytoma"), None)
        self.assertEqual(ev._cptac3_type("Unknown", "Adenosquamous carcinoma"), None)

    def test_beataml_keeps_only_acute_myeloid_diagnoses(self):
        self.assertEqual(ev._beataml_type("x", "Acute myeloid leukemia with mutated NPM1"), "LAML")
        self.assertEqual(ev._beataml_type("x", "Mixed phenotype acute leukemia, T/myeloid, NOS"), None)
        self.assertEqual(ev._beataml_type("x", "Myelodysplastic syndrome, unclassifiable"), None)

    def test_cohort_table_drops_recurrences_and_converts_age(self):
        with tempfile.TemporaryDirectory() as folder:
            clinical = Path(folder) / "clinical.tsv"
            pd.DataFrame({
                "sample": ["T1", "N1", "R1", "X1"],
                "primary_site": ["Bronchus and lung"] * 3 + ["Kidney"],
                "primary_diagnosis.diagnoses": ["Adenocarcinoma, NOS"] * 3 + ["Oncocytoma"],
                "sample_type.samples": ["Primary Tumor", "Solid Tissue Normal", "Recurrent Tumor", "Primary Tumor"],
                "age_at_diagnosis.diagnoses": [21915.0] * 4, "ajcc_pathologic_stage.diagnoses": ["Stage IIB"] * 4,
                "figo_stage.diagnoses": [None] * 4, "tumor_grade.diagnoses": ["G2"] * 4,
            }).to_csv(clinical, sep="\t", index=False)
            survival = Path(folder) / "survival.tsv"
            pd.DataFrame({"sample": ["T1", "N1"], "OS.time": [100, 100], "OS": [1, 1], "_PATIENT": ["P1", "P1"]}).to_csv(survival, sep="\t", index=False)
            with mock.patch.object(ev, "ensure_source", lambda name, data_dir=None: survival if "survival" in name else clinical):
                table = ev.load_external_cohort("CPTAC-3")
        self.assertEqual(sorted(table.index), ["N1", "T1"])
        self.assertEqual(table.loc["T1", "tissue"], "TUMOR")
        self.assertEqual(table.loc["N1", "tissue"], "NORMAL")
        self.assertAlmostEqual(table.loc["T1", "age"], 60.0, places=0)
        self.assertEqual(table.loc["T1", "stage"], 2.0)
        self.assertEqual(table.loc["T1", "patient"], "P1")


def _specialist(n_genes=4):
    return {
        "tumor_vs_normal": {"status": "trained", "metrics": {"auroc": 0.99}, "model": {
            "mean": np.zeros(n_genes), "std": np.ones(n_genes), "weights": np.array([1.0] + [0.0] * (n_genes - 1)), "intercept": 0.0,
            "thresholds": {"benign_below": 0.2, "malignant_above": 0.8}}},
        "outcome": {"status": "trained", "endpoint": "PFI", "adds_to_clinical": True, "metrics": {"gain_over_clinical": 0.05},
                    "model": {"feature_set": "transcriptome"},
                    "clinical_model": {"feature_set": "clinical", "clinical_columns": ["age"], "clinical_median": np.array([60.0]),
                                       "clinical_std": np.array([10.0]), "clinical_beta": np.array([0.0])},
                    "genomic_model": {"feature_set": "transcriptome", "clinical_columns": ["age"], "clinical_median": np.array([60.0]),
                                      "clinical_std": np.array([10.0]), "clinical_beta": np.array([0.0]), "gene_index": np.arange(n_genes),
                                      "gene_mean": np.zeros(n_genes), "gene_std": np.ones(n_genes), "gene_weights": np.array([1.0] + [0.0] * (n_genes - 1))}},
    }


class TissueScoringTests(unittest.TestCase):
    def table(self, n_tumor, n_normal):
        return pd.DataFrame({"tissue": ["TUMOR"] * n_tumor + ["NORMAL"] * n_normal})

    def test_separated_groups_meet_the_criteria(self):
        X = np.zeros((40, 4))
        X[:20, 0], X[20:, 0] = 5.0, -5.0
        result = ev._tissue_section(_specialist(), self.table(20, 20), X, 0)
        self.assertEqual(result["auroc"], 1.0)
        self.assertTrue(result["meets_criteria"])

    def test_good_auroc_with_a_shifted_threshold_fails_the_criteria(self):
        """Ranking alone is not enough: locked thresholds must still work on outside data."""
        X = np.zeros((40, 4))
        X[:20, 0], X[20:, 0] = 8.0, 6.0
        result = ev._tissue_section(_specialist(), self.table(20, 20), X, 0)
        self.assertEqual(result["auroc"], 1.0)
        self.assertEqual(result["normal_called_tumor"], 1.0)
        self.assertFalse(result["meets_criteria"])

    def test_too_few_normals_gives_no_verdict(self):
        X = np.zeros((25, 4))
        result = ev._tissue_section(_specialist(), self.table(20, 5), X, 0)
        self.assertIsNone(result["auroc"])
        self.assertIsNone(result["meets_criteria"])

    def test_refused_model_is_not_scored(self):
        specialist = _specialist()
        specialist["tumor_vs_normal"] = {"status": "refused", "reason": "x"}
        self.assertEqual(ev._tissue_section(specialist, self.table(5, 5), np.zeros((10, 4)), 0)["status"], "no_model")


class OutcomeScoringTests(unittest.TestCase):
    def cohort(self, signal=True, n=200):
        rng = np.random.default_rng(1)
        gene = rng.normal(size=n)
        hazard = np.exp(1.5 * gene if signal else 0 * gene)
        time = rng.exponential(1000 / hazard) + 1
        X = np.zeros((n, 4))
        X[:, 0] = gene
        table = pd.DataFrame({"tissue": "TUMOR", "os_time": time, "os_event": rng.random(n) < 0.7, "age": 60.0, "patient": [f"P{i}" for i in range(n)]})
        return table, X

    def test_true_genomic_signal_replicates(self):
        table, X = self.cohort()
        result = ev._outcome_section(_specialist(), table, X, 0)
        self.assertEqual(result["status"], "tested")
        self.assertTrue(result["replicated"])

    def test_no_signal_does_not_replicate(self):
        table, X = self.cohort(signal=False)
        self.assertFalse(ev._outcome_section(_specialist(), table, X, 0)["replicated"])

    def test_repeat_samples_count_a_patient_once(self):
        table, X = self.cohort()
        doubled = pd.concat([table, table], ignore_index=True)
        result = ev._outcome_section(_specialist(), doubled, np.vstack([X, X]), 0)
        self.assertEqual(result["n_patients"], 200)

    def test_normals_are_not_counted_as_patients(self):
        table, X = self.cohort()
        table["tissue"] = "NORMAL"
        result = ev._outcome_section(_specialist(), table, X, 0)
        self.assertEqual(result["status"], "too_few_events")
        self.assertEqual(result["n_patients"], 0)


class AppStatusTests(unittest.TestCase):
    def _result(self, outcome):
        return {"projects": ["CPTAC-3"], "n_samples": 10, "familiarity_refused": 0.1, "outcome": outcome,
                "tumor_vs_normal": {"status": "no_model"},
                "type_check": {"correct_top_choice": 0.9, "own_samples_refused": 0.05, "meets_criteria": True}}

    def test_condense_reports_gain_only_when_outcome_was_tested(self):
        self.assertIsNone(ev.condense_cancer(self._result({"status": "too_few_events"}))["outcome"]["gain"])
        tested = {"status": "tested", "concordance_genomic": 0.6, "concordance_clinical": 0.7, "replicated": False,
                  "adds_to_clinical_in_training": True, "gain_ci95": [-0.2, 0.0]}
        outcome = ev.condense_cancer(self._result(tested))["outcome"]
        self.assertAlmostEqual(outcome["gain"], -0.1)
        self.assertFalse(outcome["replicated"])
        self.assertTrue(outcome["inUse"])

    def test_unapproved_gtex_is_never_used(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(gm.gtex_approved(Path(folder)))


class LockedModelTests(unittest.TestCase):
    def test_validation_code_never_refits_a_model(self):
        """The external step must only apply locked models, so it may not call a training routine."""
        source = Path(ev.__file__).read_text(encoding="utf-8")
        start = source.index("def validate_external")
        called = {node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
                  for node in ast.walk(ast.parse(source[start:])) if isinstance(node, ast.Call)}
        self.assertFalse(called & {"fit", "fit_transform", "cox_fit", "train_cancer", "train_router", "fit_star_bridge"})


if __name__ == "__main__":
    unittest.main()
