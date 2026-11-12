"""
The response module reports only what the record supports. Missing inputs stay missing, nothing is imputed,
no confidence is attached that was not measured, and outputs without an outcome-validated model come back as not
available with a reason, instead of numbers produced by hand-set rules.
"""
import json
import unittest

from backend.python.compute.response_intelligence.availability import NOT_AVAILABLE, number
from backend.python.compute.response_intelligence.biomarkers.composite import CompositeBiomarkerSynthesizer
from backend.python.compute.response_intelligence.biomarkers.digital import DigitalBiomarkerEngine
from backend.python.compute.response_intelligence.biomarkers.genomic import GenomicBiomarkerExtractor, brca_findings
from backend.python.compute.response_intelligence.biomarkers.imaging import ImagingBiomarkerExtractor
from backend.python.compute.response_intelligence.fusion import MultimodalResponseFusion, MultimodalResponseVector
from backend.python.compute.response_intelligence.registry import ResponseIntelligenceRegistry
from backend.python.compute.response_intelligence.resistance.detector import ResistanceMechanismDetector
from backend.python.compute.response_intelligence.resistance.predictor import ResistanceEscapePredictor
from backend.python.compute.response_intelligence.response.classifier import MultimodalResponseClassifier
from backend.python.compute.response_intelligence.response.kinetics import ResponseKineticsModeler
from backend.python.compute.response_intelligence.response.predictor import TreatmentResponsePredictor

# Values the old code filled in when the record had none. None may appear for a record that did not provide it.
OLD_DEFAULTS = {"BRCA1", "Olaparib", "Carboplatin", 58.0, 22.0, 1.8, 3.5, 0.45, 65.0, 72.5, 35.0}


def walk(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k, v
            yield from walk(v)
    elif isinstance(value, list):
        for v in value:
            yield None, v
            yield from walk(v)


class TestFusion(unittest.TestCase):
    def test_provided_values_are_kept(self):
        vec = MultimodalResponseFusion.fuse({
            "genomics": {"primary_variant": "BRCA1 c.68_69delAG pathogenic", "hrd_score": 45.0, "tmb": 8.5},
            "imaging": {"til_density": 0.70},
            "pharmacogenomics": {"candidate_drug": "Olaparib"},
            "monitoring": {"volume_velocity": -0.05, "ctdna_vaf_pct": 0.8},
        })
        self.assertIsInstance(vec, MultimodalResponseVector)
        self.assertEqual(vec.get_feature("genomic", "hrd_score"), 45.0)
        self.assertEqual(vec.get_feature("imaging", "til_density"), 0.70)
        self.assertEqual(vec.get_feature("pharmacologic", "candidate_drug"), "Olaparib")
        self.assertFalse(vec.genomic["hrd_score"].missingness)
        self.assertTrue(vec.imaging["tumor_purity"].missingness)

    def test_an_empty_record_stays_empty(self):
        vec = MultimodalResponseFusion.fuse({})
        for stream in ("imaging", "genomic", "pharmacologic", "trial", "longitudinal"):
            for name, feature in getattr(vec, stream).items():
                self.assertIsNone(feature.value, f"{stream}.{name} was filled in")
                self.assertTrue(feature.missingness)
                self.assertIsNone(feature.confidence)
        self.assertEqual(vec.provenance["imputed_features"], 0)
        self.assertEqual(vec.provenance["missingness_ratio"], 1.0)

    def test_a_partial_modality_does_not_fill_its_other_fields(self):
        # The old code reported a purity of 72.5 "from WSI segmentation" whenever any imaging value was sent.
        vec = MultimodalResponseFusion.fuse({"imaging": {"til_density": 0.3}})
        self.assertIsNone(vec.get_feature("imaging", "tumor_purity"))
        self.assertIsNone(vec.get_feature("imaging", "necrosis_ratio"))

    def test_blank_or_unreadable_numbers_count_as_missing(self):
        for raw in (None, "", "  ", "n/a", float("nan")):
            self.assertIsNone(number(raw), repr(raw))
        self.assertEqual(number("55"), 55.0)
        vec = MultimodalResponseFusion.fuse({"genomic": {"primary_variant": "EGFR L858R", "hrd_score": None}})
        self.assertIsNone(vec.get_feature("genomic", "hrd_score"))


class TestGenomicStatus(unittest.TestCase):
    def status(self, genomics):
        return GenomicBiomarkerExtractor.extract_genomic_biomarkers(MultimodalResponseFusion.fuse({"genomics": genomics}))["metrics"]

    def test_hrd_from_score_uses_the_42_cut_off(self):
        self.assertEqual(self.status({"hrd_score": 42})["hrd_status"], "positive")
        self.assertEqual(self.status({"hrd_score": 41.9})["hrd_status"], "negative")

    def test_hrd_from_a_pathogenic_brca_variant(self):
        self.assertEqual(self.status({"variants": ["BRCA2 pathogenic frameshift"]})["hrd_status"], "positive")

    def test_uncertain_or_unclassified_brca_does_not_decide_hrd(self):
        for variant in ("BRCA2 VUS", "BRCA1 benign", "BRCA1", "BRCA1 wild-type"):
            self.assertEqual(self.status({"variants": [variant]})["hrd_status"], "not assessed", variant)
        self.assertEqual(brca_findings(["BRCA1"])[0]["classification"], "classification not stated")

    def test_tmb_and_msi(self):
        metrics = self.status({"tmb": 10, "msi_status": "MSI-H"})
        self.assertEqual(metrics["tmb_status"], "high")
        self.assertTrue(metrics["is_msi_high"])
        self.assertEqual(self.status({"tmb": 9.9})["tmb_status"], "not high")

    def test_nothing_recorded_is_not_assessed(self):
        result = GenomicBiomarkerExtractor.extract_genomic_biomarkers(MultimodalResponseFusion.fuse({}))
        self.assertEqual(result["metrics"]["hrd_status"], "not assessed")
        self.assertEqual(result["metrics"]["tmb_status"], "not assessed")
        self.assertEqual(result["metrics"]["msi_status"], "not assessed")
        self.assertEqual(sorted(result["missing_inputs"]), ["hrd_score", "msi_status", "tmb_mut_per_mb"])
        self.assertIsNone(result["confidence"])


class TestNoUnvalidatedEstimates(unittest.TestCase):
    """Every output that would need an outcome model is not available, whatever the inputs."""

    FULL = {
        "genomics": {"primary_variant": "BRCA1 pathogenic", "hrd_score": 60, "tmb": 12},
        "imaging": {"tumor_purity": 80, "necrosis_ratio": 4, "til_density": 0.65, "heterogeneity_index": 0.2},
        "pharmacogenomics": {"candidate_drug": "Olaparib", "synergy_score": 0.78, "predicted_ic50_um": 1.6},
        "monitoring": {"current_volume_cm3": 30, "volume_velocity": -0.1, "ctdna_vaf_pct": 0.5},
    }

    def check(self, result):
        self.assertEqual(result["status"], NOT_AVAILABLE)
        self.assertIsNone(result["value"])
        self.assertIsNone(result["confidence"])
        self.assertIsNone(result["uncertainty"])
        self.assertTrue(result["reason"])

    def test_each_estimate_is_not_available_even_with_full_inputs(self):
        for payload in ({}, self.FULL):
            vec = MultimodalResponseFusion.fuse(payload)
            pred = TreatmentResponsePredictor.predict_response(vec, proposed_drug="Olaparib")
            for key in ("predicted_orr", "predicted_dcr", "predicted_pfs_days", "predicted_depth_of_response"):
                self.check(pred[key])
            self.check(DigitalBiomarkerEngine.compute_digital_biomarker(vec))
            self.check(CompositeBiomarkerSynthesizer.synthesize_composite(vec))
            self.check(MultimodalResponseClassifier.classify_response(vec))
            kinetics = ResponseKineticsModeler.model_kinetics(vec)
            self.check(kinetics)
            self.assertEqual(kinetics["projected_trajectory"], [])
            escape = ResistanceEscapePredictor.predict_escape(vec)
            self.check(escape["resistance_risk"])
            self.check(escape["time_to_acquired_resistance_days"])
            self.assertEqual(escape["predicted_escape_pathways"], [])

    def test_resistance_is_not_guessed_from_ctdna_levels(self):
        # The old code "detected" a BRCA reversion from VAF >= 3% and an EGFR gatekeeper from VAF >= 2%.
        for variant in ("BRCA1 pathogenic", "EGFR L858R"):
            vec = MultimodalResponseFusion.fuse({"genomics": {"primary_variant": variant}, "monitoring": {"ctdna_vaf_pct": 9.0, "volume_velocity": 0.3}})
            result = ResistanceMechanismDetector.detect_mechanisms(vec)
            self.assertEqual(result["mechanisms"], [])
            self.assertIsNone(result["has_active_resistance"])

    def test_imaging_values_are_reported_as_given(self):
        result = ImagingBiomarkerExtractor.extract_imaging_biomarkers(MultimodalResponseFusion.fuse({"imaging": {"til_density": 0.3}}))
        self.assertEqual(result["metrics"]["til_density"], 0.3)
        self.assertIsNone(result["metrics"]["tumor_purity"])
        self.assertIsNone(result["value"])


class TestRegistry(unittest.TestCase):
    def test_an_empty_request_gets_no_drug_and_no_invented_values(self):
        result = ResponseIntelligenceRegistry.run_full_response_intelligence({})
        self.assertIsNone(result["response"]["prediction"]["drug_evaluated"])
        for key, value in walk(result):
            if key in ("extraction_timestamp", "timestamp", "processingTimeMs", "total_features"):
                continue
            if isinstance(value, (str, float, int)) and not isinstance(value, bool):
                self.assertNotIn(value, OLD_DEFAULTS, f"{key} = {value!r} looks like an old default")

    def test_blank_hrd_from_the_dashboard_does_not_crash(self):
        result = ResponseIntelligenceRegistry.predict_response(
            {"patientId": "x", "proposed_drug": "Osimertinib", "genomic": {"primary_variant": "EGFR L858R", "hrd_score": None}},
            proposed_drug="Osimertinib")
        self.assertEqual(result["prediction"]["drug_evaluated"], "Osimertinib")
        self.assertEqual(result["prediction"]["predicted_orr"]["status"], NOT_AVAILABLE)

    def test_results_are_json(self):
        for call in (ResponseIntelligenceRegistry.extract_biomarkers, ResponseIntelligenceRegistry.analyze_resistance,
                     ResponseIntelligenceRegistry.run_full_response_intelligence):
            json.dumps(call(TestNoUnvalidatedEstimates.FULL))

    def test_agent_publishes_statuses_not_numbers(self):
        from backend.python.compute.ai_runtime.agents.instances.response_intelligence_agent import ResponseIntelligenceAgent

        class Board:
            def __init__(self):
                self.data = {"patient_twin": {"id": "p", "variants": ["BRCA1 pathogenic"], "hrd_score": None},
                             "DRUG_SENSITIVITY_SCORES": [{"drug": "Olaparib"}]}
                self.contributions = {}

            def read(self, key):
                return self.data.get(key)

            def write(self, key, value):
                self.data[key] = value

            def add_contribution(self, name, value):
                self.contributions[name] = value

        board = Board()
        agent = ResponseIntelligenceAgent()
        agent.initialize(board)
        agent.plan(board)
        agent.execute(board)
        agent.reflect(board)
        agent.publish(board)
        contribution = board.contributions[agent.name]
        self.assertIsNone(contribution["predicted_orr"])
        self.assertIsNone(contribution["resistance_risk"])
        self.assertEqual(contribution["hrd_status"], "positive")
        self.assertIsNone(board.data["PREDICTED_ORR"]["value"])
        self.assertEqual(board.data["PREDICTED_ESCAPE_PATHWAYS"], [])


if __name__ == "__main__":
    unittest.main()
