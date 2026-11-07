"""
Tests for the per-cancer specialists. These use synthetic inputs and temporary folders, so they need
no network and never write to the real data or results folders.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from backend.python.compute.tumor_intelligence import cancer_registry, cancer_trainer, genomic_data
from backend.python.compute.tumor_intelligence.cancer_catalog import CANCERS, get_cancer
from backend.python.compute.tumor_intelligence.cancer_models import (
    ClinicalMap,
    GenomeMap,
    benjamini_hochberg,
    concordance,
    cox_fit,
    cox_score_z,
    paired_concordance_bootstrap,
)
from backend.python.compute.tumor_intelligence.genomic_data import (
    MANIFEST_PATH,
    SOURCES,
    ExpressionMatrix,
    atlas_panel,
    parse_grade,
    parse_stage,
    patient_of,
    sample_type,
    site_of,
)


def simulated_survival(n=400, seed=0, effect=1.0):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n, 3))
    hazard = np.exp(effect * x[:, 0])
    event_time = rng.exponential(1000.0 / hazard)
    censor = rng.exponential(1500.0, size=n)
    return x, np.minimum(event_time, censor) + 1.0, (event_time <= censor).astype(int)


def synthetic_cohort(seed=0):
    """Tumors and normals from six sites, with a tumor signal in the first 40 of 300 genes."""
    rng = np.random.default_rng(seed)
    genes = [f"G{i}" for i in range(300)]
    samples, rows = [], []
    for site in range(6):
        for patient in range(25):
            pid = f"TCGA-S{site}-{patient:04d}"
            profile = rng.normal(5.0, 1.0, 300)
            samples.append(f"{pid}-01")
            rows.append(profile + np.r_[np.full(40, 3.0), np.zeros(260)])
            if patient < 6:
                samples.append(f"{pid}-11")
                rows.append(profile + rng.normal(0, 0.3, 300))
    return ExpressionMatrix(genes, samples, np.array(rows, dtype=np.float32))


class CatalogTests(unittest.TestCase):
    def test_every_tcga_type_is_listed_and_has_data_sources(self):
        self.assertEqual(len(CANCERS), 33)
        for code in CANCERS:
            self.assertIn(f"expr_{code}", SOURCES)
            self.assertIn(f"cnv_{code}", SOURCES)

    def test_every_source_has_a_pinned_hash(self):
        pinned = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(pinned), set(SOURCES))
        self.assertTrue(all(len(value) == 64 for value in pinned.values()))

    def test_unknown_cancer_is_rejected(self):
        with self.assertRaises(ValueError):
            get_cancer("NOPE")
        self.assertEqual(get_cancer("brca").code, "BRCA")

    def test_endpoint_and_sample_exceptions(self):
        self.assertEqual(get_cancer("LAML").endpoint, "OS")
        self.assertEqual(get_cancer("LAML").primary_sample_types, ("03",))
        self.assertIn("06", get_cancer("SKCM").primary_sample_types)


class BarcodeAndParsingTests(unittest.TestCase):
    def test_barcode_fields(self):
        barcode = "TCGA-3C-AAAU-01"
        self.assertEqual((sample_type(barcode), site_of(barcode), patient_of(barcode)), ("01", "3C", "TCGA-3C-AAAU"))

    def test_stage_and_grade(self):
        self.assertEqual(parse_stage("Stage IIIB"), 3.0)
        self.assertEqual(parse_stage("Stage IV"), 4.0)
        self.assertEqual(parse_stage("Stage I"), 1.0)
        self.assertTrue(np.isnan(parse_stage("[Not Available]")))
        self.assertEqual(parse_grade("G2"), 2.0)
        self.assertTrue(np.isnan(parse_grade("GX")))


class MutationLoadingTests(unittest.TestCase):
    def test_laml_calls_join_mc3_and_silent_stays_as_background(self):
        header = "sample\tgene\teffect\tAmino_Acid_Change\n"
        with tempfile.TemporaryDirectory() as folder:
            mc3 = Path(folder) / "mc3.tsv"
            mc3.write_text(header + "TCGA-AA-0001-01\tKRAS\tMissense_Mutation\tp.G12D\nTCGA-AA-0001-01\tKRAS\tIntron\t\n", encoding="utf-8")
            laml = Path(folder) / "laml.tsv"
            laml.write_text(header + "TCGA-AB-2802-03\tNPM1\tFrame_Shift_Ins\t\nTCGA-AB-2802-03\tTBX15\tSilent\tp.I59I\n", encoding="utf-8")
            with mock.patch.object(genomic_data, "ensure_source", lambda name, data_dir: mc3 if name == "mc3" else laml):
                frame = genomic_data.load_mutations()
        self.assertEqual(sorted(frame["gene"]), ["KRAS", "NPM1", "TBX15"])
        self.assertEqual(frame.set_index("gene").loc["KRAS", "residue"], 12)
        self.assertFalse(frame.set_index("gene").loc["TBX15", "protein_changing"])


class AtlasLeakageTests(unittest.TestCase):
    def test_panel_uses_organ_and_cancer_class_but_not_prognostic_columns(self):
        atlas = pd.DataFrame({
            "elevated_tissues": [["breast"], ["liver"], [], []],
            "cancer_related": [False, False, True, False],
            "tcga_BRCA": ["unprognostic", "unprognostic", "unprognostic", "prognostic favorable (1e-9)"],
        }, index=["ORGAN", "OTHER", "CANCER", "PROGNOSTIC_ONLY"])
        self.assertEqual(atlas_panel(get_cancer("BRCA"), atlas), {"ORGAN", "CANCER"})


class CoxTests(unittest.TestCase):
    def test_recovers_direction_and_size_of_effect(self):
        x, time, event = simulated_survival(n=1500)
        beta = cox_fit(x, time, event, np.full(3, 1e-3))
        self.assertAlmostEqual(beta[0], 1.0, delta=0.15)
        self.assertLess(np.abs(beta[1:]).max(), 0.15)

    def test_penalty_shrinks_coefficients(self):
        x, time, event = simulated_survival()
        self.assertLess(abs(cox_fit(x, time, event, np.full(3, 1000.0))[0]), abs(cox_fit(x, time, event, np.full(3, 1.0))[0]))

    def test_score_z_finds_the_informative_column(self):
        x, time, event = simulated_survival(n=800)
        z = cox_score_z(x, time, event)
        self.assertEqual(int(np.argmax(np.abs(z))), 0)
        self.assertGreater(abs(z[0]), 5)


class ConcordanceTests(unittest.TestCase):
    def setUp(self):
        self.time = np.array([1.0, 2.0, 3.0, 4.0])
        self.event = np.array([1, 1, 1, 1])

    def test_perfect_reversed_and_tied(self):
        self.assertEqual(concordance(self.time, self.event, np.array([4.0, 3.0, 2.0, 1.0])), 1.0)
        self.assertEqual(concordance(self.time, self.event, np.array([1.0, 2.0, 3.0, 4.0])), 0.0)
        self.assertEqual(concordance(self.time, self.event, np.zeros(4)), 0.5)

    def test_pairs_across_folds_are_excluded(self):
        # The only misordered pairs cross the two folds, so they must not count.
        risk = np.array([2.0, 1.0, 4.0, 3.0])
        self.assertEqual(concordance(self.time, self.event, risk, np.array([0, 0, 1, 1])), 1.0)

    def test_censored_patient_cannot_be_the_earlier_event(self):
        event = np.array([0, 1, 1, 1])
        self.assertEqual(concordance(self.time, event, np.array([0.0, 3.0, 2.0, 1.0])), 1.0)

    def test_bootstrap_excludes_zero_only_for_a_real_gain(self):
        x, time, event = simulated_survival(n=300)
        fold = np.zeros(300, dtype=int)
        noise = np.random.default_rng(3).normal(size=300)
        real = paired_concordance_bootstrap(time, event, x[:, 0], noise, fold, seed=1, n_boot=100)
        self.assertGreater(real["delta_ci95"][0], 0)
        same = paired_concordance_bootstrap(time, event, noise, noise, fold, seed=1, n_boot=100)
        self.assertEqual(same["delta_ci95"], [0.0, 0.0])


class GenomeMapTests(unittest.TestCase):
    def test_gene_weights_match_the_component_model(self):
        rng = np.random.default_rng(0)
        X = rng.normal(size=(100, 50)).astype(np.float32)
        genome = GenomeMap.fit(X, np.arange(50), 5)
        beta = rng.normal(size=genome.components.shape[0])
        np.testing.assert_allclose(genome.transform(X) @ beta, genome.standardized(X) @ genome.gene_weights(beta), rtol=1e-3, atol=1e-3)

    def test_unfamiliar_tissue_has_larger_residual(self):
        rng = np.random.default_rng(0)
        factors = rng.normal(size=(200, 3))
        X = (factors @ rng.normal(size=(3, 100)) + 0.2 * rng.normal(size=(200, 100))).astype(np.float32)
        genome = GenomeMap.fit(X[:150], np.arange(100), 5)
        other = rng.normal(0, 3.0, size=(20, 100)).astype(np.float32)
        self.assertGreater(genome.residual(other).min(), genome.residual(X[150:]).max())

    def test_clinical_map_imputes_with_training_median(self):
        values = np.array([[50.0, 1.0], [60.0, np.nan], [70.0, 3.0]])
        clinical = ClinicalMap.fit(values, ["age", "stage"])
        np.testing.assert_allclose(clinical.transform(np.array([[np.nan, np.nan]]), ["age", "stage"]), [[0.0, 0.0]])

    def test_clinical_map_drops_an_empty_variable(self):
        values = np.array([[50.0, np.nan], [60.0, np.nan], [70.0, np.nan]])
        self.assertEqual(ClinicalMap.fit(values, ["age", "grade"]).columns, ["age"])


class MultipleTestingTests(unittest.TestCase):
    def test_known_values_and_missing_entries(self):
        np.testing.assert_allclose(benjamini_hochberg(np.array([0.01, 0.04, 0.03])), [0.03, 0.04, 0.04])
        adjusted = benjamini_hochberg(np.array([0.01, np.nan]))
        self.assertEqual(adjusted[0], 0.01)
        self.assertTrue(np.isnan(adjusted[1]))


class TumorVsNormalTests(unittest.TestCase):
    def setUp(self):
        self.expression = synthetic_cohort()
        self.tumors = [i for i, s in enumerate(self.expression.samples) if s.endswith("-01")]
        self.normals = [i for i, s in enumerate(self.expression.samples) if s.endswith("-11")]
        self.clinical = pd.DataFrame({"stage": [1.0] * len(self.tumors)}, index=[patient_of(self.expression.samples[i]) for i in self.tumors])

    def test_refuses_too_few_normals(self):
        result = cancer_trainer.train_tumor_vs_normal(get_cancer("BRCA"), self.expression, self.tumors, self.normals[:5],
                                                      self.clinical, np.arange(50), 0)
        self.assertEqual(result["status"], "refused")
        self.assertIn("5 normal", result["reason"])

    def test_holds_out_sites_and_finds_signal(self):
        result = cancer_trainer.train_tumor_vs_normal(get_cancer("BRCA"), self.expression, self.tumors, self.normals,
                                                      self.clinical, np.arange(50), 0)
        self.assertEqual(result["status"], "trained")
        self.assertEqual(result["validation_scheme"], "held_out_sites")
        self.assertGreater(result["metrics"]["auroc"], 0.9)

    def test_random_labels_do_not_score_well(self):
        """A leak in the validation would make meaningless labels look predictive."""
        rng = np.random.default_rng(1)
        pure = ExpressionMatrix(self.expression.genes, self.expression.samples, rng.normal(5, 1, self.expression.values.shape).astype(np.float32))
        result = cancer_trainer.train_tumor_vs_normal(get_cancer("BRCA"), pure, self.tumors, self.normals, self.clinical, np.arange(50), 0)
        self.assertLess(result["metrics"]["auroc"], 0.7)

    def test_folds_keep_each_site_together(self):
        groups = np.array(["A", "A", "B", "B", "C", "C", "D", "D", "E", "E", "F", "F"])
        folds = cancer_trainer._group_folds(np.array([0, 1] * 6), groups, 3, 0)
        for site in set(groups):
            self.assertEqual(len(set(folds[groups == site])), 1)

    def test_dominant_site_falls_back_to_patients(self):
        barcodes = [f"TCGA-OR-{i:04d}-01" for i in range(60)] + [f"TCGA-S{i}-0000-01" for i in range(8) for _ in range(2)]
        groups, scheme = cancer_trainer._validation_groups(barcodes, np.array([0, 1] * 38))
        self.assertEqual(scheme, "held_out_patients")

    def test_single_gene_baseline_prefers_clean_separation_over_tiny_variance(self):
        rng = np.random.default_rng(0)
        y = np.array([1] * 100 + [0] * 20)
        clean = np.r_[rng.normal(5, 1, 100), rng.normal(1, 1, 20)]
        # Almost constant, with a tiny mean difference: a t-statistic could rank this highly.
        tiny = np.r_[np.full(100, 0.002), np.zeros(20)] + np.r_[rng.normal(0, 1e-9, 100), np.zeros(20)]
        tiny[:60] = 0.0
        self.assertEqual(cancer_trainer._best_single_gene(np.c_[tiny, clean], y), 1)

    def test_few_sites_falls_back_to_patients(self):
        barcodes = [f"TCGA-AB-{i:04d}-01" for i in range(20)]
        groups, scheme = cancer_trainer._validation_groups(barcodes, np.array([0, 1] * 10))
        self.assertEqual(scheme, "held_out_patients")
        self.assertEqual(len(set(groups)), 20)


class SampleSelectionTests(unittest.TestCase):
    def test_one_tumor_per_patient_prefers_primary(self):
        samples = ["TCGA-AA-0001-06", "TCGA-AA-0001-01", "TCGA-AA-0002-06", "TCGA-AA-0003-11"]
        self.assertEqual(cancer_trainer._select_primary_tumors(get_cancer("SKCM"), samples), [1, 2])
        self.assertEqual(cancer_trainer._select_primary_tumors(get_cancer("BRCA"), samples), [1])


class OutcomeRefusalTests(unittest.TestCase):
    def test_refuses_when_events_are_too_few(self):
        expression = synthetic_cohort()
        tumors = [i for i, s in enumerate(expression.samples) if s.endswith("-01")]
        patients = [patient_of(expression.samples[i]) for i in tumors]
        outcomes = pd.DataFrame({"patient": patients, "cancer": "BRCA", "PFI": [1] * 10 + [0] * (len(patients) - 10),
                                 "PFI.time": 500.0})
        result = cancer_trainer.train_outcome_model(get_cancer("BRCA"), expression, tumors, pd.DataFrame({"age": 60.0}, index=patients),
                                                    outcomes, pd.DataFrame(), np.arange(50), 0)
        self.assertEqual(result["status"], "refused")
        self.assertEqual(result["n_events"], 10)


class GeneTableTests(unittest.TestCase):
    def build(self):
        expression = synthetic_cohort()
        tumors = [i for i, s in enumerate(expression.samples) if s.endswith("-01")]
        normals = [i for i, s in enumerate(expression.samples) if s.endswith("-11")]
        patients = [patient_of(expression.samples[i]) for i in tumors]
        samples = [expression.samples[i] for i in tumors]
        outcomes = pd.DataFrame({"patient": patients, "cancer": "BRCA", "PFI": 0, "PFI.time": 500.0})
        rows = []
        # DRIVER: frequently protein-changing with almost no silent mutations.
        rows += [(s, "DRIVER", True, float(i)) for i, s in enumerate(samples[:30])]
        # LONG: frequently mutated, in the same ratio as the background. Frequency alone would flag it.
        rows += [(s, "LONG", True, float(i)) for i, s in enumerate(samples[:30])] + [(s, "LONG", False, np.nan) for s in samples[30:60]]
        # HOT: too few mutations for the silent-ratio test, but all at one residue.
        rows += [(s, "HOT", True, 816.0) for s in samples[:4]]
        for i, s in enumerate(samples):
            rows += [(s, f"BG{i}", True, 1.0), (s, f"BG{i}", False, np.nan)]
        mutations = pd.DataFrame(rows, columns=["sample", "gene", "protein_changing", "residue"])
        copy_number = pd.DataFrame(0, index=["G0", "G1", "DRIVER"], columns=samples)
        copy_number.loc["G0", samples[:40]] = 2
        atlas = pd.DataFrame({"fda_target": [True, False], "potential_target": [False, False], "membrane": [True, False],
                              "secreted": [False, False], "ihc_reliability": ["Enhanced", None], "location": ["Plasma membrane", None],
                              "vital_tissues_with_protein": [1, 0]}, index=["G0", "G100"])
        return cancer_trainer.build_gene_table(get_cancer("BRCA"), expression, tumors, normals, outcomes, mutations, copy_number,
                                               atlas, {"DRIVER": "TSG", "LONG": "NEITHER", "G0": "ONCOGENE", "HOT": "ONCOGENE"})

    def test_selection_separates_driver_from_long_passenger(self):
        table = self.build()
        self.assertTrue(table.loc["DRIVER", "known_driver_candidate"])
        self.assertFalse(table.loc["LONG", "known_driver_candidate"])
        self.assertEqual(table.loc["DRIVER", "mutated_samples"], table.loc["LONG", "mutated_samples"])

    def test_recurrent_residue_counts_as_driver_evidence(self):
        table = self.build()
        self.assertTrue(table.loc["HOT", "known_driver_candidate"])
        self.assertIn("hotspot", table.loc["HOT", "driver_evidence"])
        self.assertEqual(table.loc["HOT", "hotspot_residue"], 816.0)
        self.assertNotIn("hotspot", table.loc["LONG", "driver_evidence"])

    def test_surface_candidate_needs_upregulation_and_annotation(self):
        table = self.build()
        self.assertTrue(table.loc["G0", "surface_target_candidate"])
        self.assertFalse(table.loc["G100", "surface_target_candidate"])

    def test_cancer_without_prognostic_column_still_builds(self):
        self.assertTrue(self.build()["atlas_tcga_prognostic"].isna().all())


def _router(genes, declared_probability_high=True):
    rng = np.random.default_rng(1)
    X = rng.normal(5, 1, (60, len(genes))).astype(np.float32)
    genome = GenomeMap.fit(X, np.arange(len(genes)), 3)
    k = genome.components.shape[0]
    favored = 0.0 if declared_probability_high else 20.0
    return {"classes": ["BRCA", "LUAD"], "genes": genes, "genome": genome, "coef": np.zeros((2, k), dtype=np.float32),
            "intercept": np.array([0.0, favored], dtype=np.float32)}


def _artifact(code="BRCA", genes=50):
    rng = np.random.default_rng(0)
    names = [f"G{i}" for i in range(genes)]
    X = rng.normal(5, 1, (60, genes)).astype(np.float32)
    reference = GenomeMap.fit(X, np.arange(genes), 5)
    return {
        "code": code, "genes": names,
        "reference": {"map": reference, "limit": 2.0},
        "tumor_vs_normal": {"status": "trained", "validation_scheme": "held_out_sites", "metrics": {"auroc": 0.99},
                            "model": {"mean": reference.mean, "std": reference.std, "weights": np.ones(genes, dtype=np.float32),
                                      "intercept": 0.0, "thresholds": {"benign_below": 0.2, "malignant_above": 0.8}}},
        "outcome": {"status": "trained", "endpoint": "PFI", "adds_to_clinical": False,
                    "metrics": {"concordance_specialist": 0.6, "concordance_by_features": {"clinical": 0.6}},
                    "model": {"feature_set": "clinical", "clinical_columns": ["age", "stage"], "clinical_median": np.array([60.0, 2.0]),
                              "clinical_std": np.array([10.0, 1.0]), "clinical_beta": np.array([0.0, 1.0])},
                    "risk_reference": np.array([-1.0, 0.0, 1.0], dtype=np.float32)},
    }


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.artifact = _artifact()
        cancer_registry._load_specialist.cache_clear()
        self.router = _router(self.artifact["genes"])
        router_file = Path(self.directory.name) / "router.joblib"
        router_file.write_text("present", encoding="utf-8")
        patches = [mock.patch.object(cancer_registry, "summary_path", lambda code: Path(self.directory.name) / f"{code}.json"),
                   mock.patch.object(cancer_registry, "_load_specialist", lambda code: self.artifact),
                   mock.patch.object(cancer_registry, "router_path", lambda: router_file),
                   mock.patch.object(cancer_registry, "_load_router", lambda: self.router),
                   mock.patch.object(cancer_registry, "_load_tissue_v2", lambda: None)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        (Path(self.directory.name) / "BRCA.json").write_text(json.dumps({
            "tumor_vs_normal": {"status": "trained"}, "outcome": {"status": "refused"},
            "targets": {"counts": {"known_driver_candidates": 2}}}), encoding="utf-8")
        cancer_registry.CancerSpecialistRegistry._errors = {}

    def profile(self, value=None):
        reference = self.artifact["reference"]["map"]
        return {g: float(reference.mean[i] if value is None else value) for i, g in enumerate(self.artifact["genes"])}

    def test_catalog_lists_all_without_starting_training(self):
        with mock.patch.object(cancer_registry.CancerSpecialistRegistry, "_ensure_training") as start:
            catalog = cancer_registry.CancerSpecialistRegistry.catalog()
        start.assert_not_called()
        self.assertEqual(len(catalog["cancers"]), 33)
        states = {c["code"]: c["status"] for c in catalog["cancers"]}
        self.assertEqual((states["BRCA"], states["LUAD"]), ("ready", "not_trained"))

    def test_missing_specialist_starts_training(self):
        with mock.patch.object(cancer_registry.CancerSpecialistRegistry, "_ensure_training", return_value={"status": "training"}) as start:
            result = cancer_registry.CancerSpecialistRegistry.score({"cancerType": "LUAD", "expression": {}})
        start.assert_called_once_with("LUAD")
        self.assertEqual(result["status"], "training")

    def test_score_returns_tissue_call_and_clinical_risk(self):
        result = cancer_registry.CancerSpecialistRegistry.score({"cancerType": "BRCA", "expression": self.profile(), "clinical": {"age": 60, "stage": 3}})
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["tumorVsNormal"]["call"], "INDETERMINATE")
        self.assertAlmostEqual(result["outcomeRisk"]["riskPercentile"], 100.0)
        self.assertEqual(result["outcomeRisk"]["featureSet"], "clinical")

    def test_wrong_cancer_type_gets_no_result(self):
        self.router = _router(self.artifact["genes"], declared_probability_high=False)
        result = cancer_registry.CancerSpecialistRegistry.score({"cancerType": "BRCA", "expression": self.profile(), "clinical": {"age": 60}})
        self.assertEqual(result["status"], "out_of_scope")
        self.assertIn("LUAD", result["reason"])
        self.assertNotIn("tumorVsNormal", result)

    def test_low_coverage_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "of the model's genes"):
            cancer_registry.CancerSpecialistRegistry.score({"cancerType": "BRCA", "expression": {"G0": 1.0}})

    def test_negative_expression_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "non-negative"):
            cancer_registry.CancerSpecialistRegistry.score({"cancerType": "BRCA", "expression": {**self.profile(), "G0": -1.0}})

    def test_unfamiliar_sample_gets_no_result(self):
        result = cancer_registry.CancerSpecialistRegistry.score({"cancerType": "BRCA", "expression": self.profile(value=500.0), "clinical": {"age": 60}})
        self.assertEqual(result["status"], "out_of_scope")
        self.assertNotIn("tumorVsNormal", result)
        self.assertNotIn("outcomeRisk", result)

    def test_risk_abstains_without_clinical_values(self):
        result = cancer_registry.CancerSpecialistRegistry.score({"cancerType": "BRCA", "expression": self.profile()})
        self.assertEqual(result["outcomeRisk"]["status"], "abstain")

    def test_refused_parts_are_reported_with_their_reason(self):
        self.artifact["tumor_vs_normal"] = {"status": "refused", "reason": "Only 2 normal tissue samples are available"}
        result = cancer_registry.CancerSpecialistRegistry.score({"cancerType": "BRCA", "expression": self.profile(), "clinical": {"age": 60}})
        self.assertEqual(result["tumorVsNormal"]["status"], "refused")
        self.assertIn("Only 2", result["tumorVsNormal"]["reason"])


if __name__ == "__main__":
    unittest.main()
