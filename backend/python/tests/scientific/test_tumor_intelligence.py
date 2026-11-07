"""
Tests for the Tumor Intelligence layer. These use synthetic inputs and temporary folders, so they
need no network and never write to the real data or results folders.
"""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from backend.python.compute.tumor_intelligence import datasets
from backend.python.compute.tumor_intelligence.intensity_model import (
    DAYS_PER_YEAR,
    PSA_EPSILON,
    PatientSeries,
    PopulationPrior,
    calibrate_intervals,
    cumulative_on_days,
    cycle_anchors,
    fit_patient,
    fit_population,
    forecast_errors,
    rollout,
)
from backend.python.compute.tumor_intelligence.malignancy_model import classify, train_malignancy_model
from backend.python.compute.tumor_intelligence.registry import TumorIntelligenceRegistry


def synthetic_patient(pid, theta, rng, noise=0.05):
    days = np.arange(0.0, 900.0, 30.0)
    on = ((days // 300).astype(int) % 2 == 0).astype(int)
    cycle = (days // 600).astype(int) + 1
    template = PatientSeries(pid, "synthetic", days, np.full(len(days), 30.0), on, cycle)
    truth = rollout(theta, template, 0.0, anchors=cycle_anchors(template))
    psa = np.maximum(0.2, np.exp(truth + rng.normal(0.0, noise, len(days))))
    return PatientSeries(pid, "synthetic", days, psa, on, cycle)


class TestIntensityDynamics(unittest.TestCase):
    def setUp(self):
        self.theta = np.array([np.log(0.5), np.log(0.03), 0.0, np.log(0.01), 0.5])
        self.prior = PopulationPrior(self.theta.copy(), np.eye(5), 0.3, 0.0)

    def test_on_treatment_decays_toward_floor(self):
        days = np.array([0.0, 100.0, 400.0])
        series = PatientSeries("p", "c", days, np.array([30.0, np.nan, np.nan]), np.ones(3, dtype=int), np.ones(3, dtype=int))
        no_drift = self.theta.copy()
        no_drift[4] = 0.0
        pred = rollout(no_drift, series, 0.0)
        self.assertLess(pred[1], pred[0])
        self.assertLess(pred[2], pred[1])
        self.assertGreater(pred[2], no_drift[0])

    def test_off_treatment_regrows_toward_baseline(self):
        days = np.array([0.0, 200.0, 400.0])
        series = PatientSeries("p", "c", days, np.array([30.0, 1.0, np.nan]), np.array([1, 0, 0]), np.ones(3, dtype=int))
        pred = rollout(self.theta, series, 0.0, start=1)
        self.assertGreater(pred[2], pred[1])
        self.assertLess(pred[2], np.log(30.0 + PSA_EPSILON))

    def test_lag_delays_regrowth(self):
        days = np.array([0.0, 200.0, 240.0])
        series = PatientSeries("p", "c", days, np.array([30.0, 1.0, np.nan]), np.array([1, 0, 0]), np.ones(3, dtype=int))
        self.assertGreater(rollout(self.theta, series, 0.0, start=1)[2], rollout(self.theta, series, 60.0, start=1)[2])

    def test_resistance_drift_raises_floor_across_cycles(self):
        days = np.arange(0.0, 2000.0, 100.0)
        n = len(days)
        series = PatientSeries("p", "c", days, np.r_[30.0, np.full(n - 1, np.nan)], np.ones(n, dtype=int), np.ones(n, dtype=int))
        with_drift = rollout(self.theta, series, 0.0)
        no_drift_theta = self.theta.copy()
        no_drift_theta[4] = 0.0
        # The state trails the moving floor, so the gap is close to, but below, the full drift.
        gap = with_drift[-1] - rollout(no_drift_theta, series, 0.0)[-1]
        full_drift = self.theta[4] * days[-1] / DAYS_PER_YEAR
        self.assertGreater(gap, 0.8 * full_drift)
        self.assertLess(gap, full_drift)

    def test_prior_exposure_counts_before_forecast_start(self):
        days = np.array([0.0, 365.25, 730.5, 1095.75])
        series = PatientSeries("p", "c", days, np.array([30.0, 1.0, 1.0, np.nan]), np.ones(4, dtype=int), np.ones(4, dtype=int))
        late = rollout(self.theta, series, 0.0, start=2)[3]
        early_days = PatientSeries("p", "c", np.array([730.5, 1095.75]), np.array([1.0, np.nan]), np.ones(2, dtype=int), np.ones(2, dtype=int))
        self.assertGreater(late, rollout(self.theta, early_days, 0.0)[1])

    def test_cumulative_on_days(self):
        series = PatientSeries("p", "c", np.array([0.0, 10.0, 30.0]), np.array([1.0, 1.0, 1.0]), np.array([1, 0, 1]), np.ones(3, dtype=int))
        self.assertEqual(cumulative_on_days(series), 10.0)

    def test_censored_reading_not_penalized_below_floor(self):
        from backend.python.compute.tumor_intelligence.intensity_model import _data_residuals
        theta = self.theta.copy()
        theta[0] = np.log(0.01)
        theta[1] = np.log(0.5)
        days = np.array([0.0, 200.0])
        series = PatientSeries("p", "c", days, np.array([30.0, 0.05]), np.ones(2, dtype=int), np.ones(2, dtype=int))
        residual = _data_residuals(theta, series, 1.0, 0.0, cycle_anchors(series), 0)
        self.assertEqual(float(residual[0]), 0.0)

    def test_population_fit_learns_shared_parameters(self):
        rng = np.random.default_rng(0)
        cohort = [synthetic_patient(str(i), self.theta + rng.normal(0, 0.1, 5), rng) for i in range(8)]
        prior, thetas = fit_population(cohort, 0.0, n_iter=2)
        self.assertEqual(len(thetas), 8)
        self.assertLess(abs(prior.mu[1] - self.theta[1]), 1.0)
        self.assertLess(prior.sigma, 1.0)

    def test_patient_fit_improves_on_population_mean(self):
        rng = np.random.default_rng(1)
        truth = self.theta.copy()
        truth[0] = np.log(2.0)
        series = synthetic_patient("p", truth, rng)
        history = series.truncated(series.cycle == 1)
        theta, _ = fit_patient(history, self.prior)
        fitted = np.sqrt(np.mean([e ** 2 for _, e in forecast_errors(series, theta, 0.0)]))
        at_prior = np.sqrt(np.mean([e ** 2 for _, e in forecast_errors(series, self.prior.mu, 0.0)]))
        self.assertLess(fitted, at_prior)

    def test_interval_widths_never_shrink_with_horizon(self):
        table = calibrate_intervals([[0.2, 0.3, 0.4], [0.1, 0.1, 0.1], [], [1.0, 2.0, 3.0]])
        for widths in table.values():
            self.assertTrue(all(np.isfinite(widths)))
            self.assertEqual(widths, sorted(widths))


def separable_data(seed=0, n=300):
    rng = np.random.default_rng(seed)
    y = (np.arange(n) % 3 == 0).astype(int)
    X = np.exp(rng.normal(1.0, 0.2, (n, 4)) + y[:, None] * 0.6)
    return X, y


class TestMalignancyModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        X, y = separable_data()
        cls.names = ["a", "b", "c", "d"]
        cls.X = X
        cls.artifact = train_malignancy_model(X, y, cls.names, n_repeats=1)

    def _features(self, row):
        return dict(zip(self.names, row.tolist()))

    def test_locked_test_is_excluded_from_development(self):
        metrics = self.artifact.metrics
        self.assertEqual(metrics["n_development"] + metrics["n_locked_test"], len(self.X))

    def test_probability_and_call_are_consistent(self):
        result = classify(self.artifact, self._features(self.X[0]))
        self.assertIn(result["call"], ("BENIGN", "MALIGNANT", "INDETERMINATE"))
        t = self.artifact.thresholds
        self.assertLessEqual(t["benign_below"], t["malignant_above"])
        if result["call"] == "MALIGNANT":
            self.assertGreater(result["malignantProbability"], t["malignant_above"])

    def test_out_of_distribution_input_is_refused(self):
        result = classify(self.artifact, self._features(self.X[0] * 1000.0))
        self.assertEqual(result["call"], "OUT_OF_SCOPE")
        self.assertIsNone(result["malignantProbability"])

    def test_missing_or_invalid_features_rejected(self):
        with self.assertRaises(ValueError):
            classify(self.artifact, {"a": 1.0})
        bad = self._features(self.X[0])
        bad["a"] = -1.0
        with self.assertRaises(ValueError):
            classify(self.artifact, bad)


class TestDatasetFetch(unittest.TestCase):
    def _spec(self, payload):
        import hashlib
        return datasets.DatasetSpec("x", "https://example.invalid/x", hashlib.sha256(payload).hexdigest(), "sub/x.data", "", "")

    def _opener(self, payload):
        response = mock.MagicMock()
        response.read.return_value = payload
        response.__enter__.return_value = response
        return mock.patch.object(datasets.urllib.request, "urlopen", return_value=response)

    def test_fetches_once_then_uses_local_copy(self):
        with tempfile.TemporaryDirectory() as tmp, self._opener(b"abc") as opener:
            spec = self._spec(b"abc")
            path = datasets.ensure_dataset(spec, Path(tmp))
            self.assertEqual(path.read_bytes(), b"abc")
            datasets.ensure_dataset(spec, Path(tmp))
            self.assertEqual(opener.call_count, 1)

    def test_checksum_mismatch_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp, self._opener(b"tampered"):
            with self.assertRaises(ValueError):
                datasets.ensure_dataset(self._spec(b"abc"), Path(tmp))
            self.assertFalse((Path(tmp) / "sub" / "x.data").exists())

    def test_relapse_label_parser(self):
        text = ("Bruchovsky_et_al:\n\tWithout relapse:\n\t001, 002\n\tWith metastasis(without relapse):\n\t003\n"
                "\tWith relapse:\n\t004\nShaw_et_al:\n\tWe defined the relapse as an increase:\n\tWithout relapse:\n\t1003\n\tWith relapse:\n\t0619\n")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "classificationsofpatients.txt").write_text(text, encoding="utf-8")
            labels = datasets.load_ias_relapse_labels(Path(tmp))
        self.assertEqual(labels["Bruchovsky_et_al"], {"001": False, "002": False, "004": True})
        self.assertEqual(labels["Shaw_et_al"], {"1003": False, "0619": True})


class TestRegistryGuards(unittest.TestCase):
    def setUp(self):
        prior = PopulationPrior(np.array([np.log(0.5), np.log(0.03), 0.0, np.log(0.01), 0.5]), np.eye(5), 0.5, 0.0)
        self.artifact = {
            "indication": "prostate_ias",
            "prior": prior.to_dict(),
            "interval_half_widths": {"80": [0.5, 0.6, 0.7, 0.8], "95": [1.0, 1.1, 1.2, 1.3]},
            "floor_reference": [[-3.0, 0.0], [-2.0, 0.0], [-1.0, 0.0], [0.0, 0.0], [1.0, 0.0]],
            "evaluation": {"cycle2_forecast": {}, "interval_coverage": {}, "relapse_discrimination": {}},
        }
        patcher = mock.patch.object(TumorIntelligenceRegistry, "_load_intensity", return_value=self.artifact)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _visits(self, psa=(20.0, 5.0, 2.0, 1.0)):
        return [{"day": i * 30.0, "psa": v, "onTreatment": True} for i, v in enumerate(psa)]

    def test_other_indications_are_refused(self):
        result = TumorIntelligenceRegistry.simulate({"indication": "ovarian", "visits": self._visits()})
        self.assertEqual(result["status"], "out_of_scope")

    def test_too_little_history_abstains(self):
        result = TumorIntelligenceRegistry.simulate({"indication": "prostate_ias", "visits": self._visits((5.0, 4.0))})
        self.assertEqual(result["status"], "abstain")

    def test_negative_psa_rejected(self):
        with self.assertRaises(ValueError):
            TumorIntelligenceRegistry.simulate({"indication": "prostate_ias", "visits": self._visits((5.0, -1.0, 2.0))})

    def test_success_shape_and_interval_order(self):
        result = TumorIntelligenceRegistry.simulate({"indication": "prostate_ias", "visits": self._visits(),
                                                     "futureSchedule": [{"days": 100, "onTreatment": False}]})
        self.assertEqual(result["status"], "success")
        self.assertNotIn("index", result["intensity"])
        self.assertNotIn("band", result["intensity"])
        self.assertIn("not a relapse risk score", result["intensity"]["definition"])
        for point in result["forecast"]:
            self.assertLessEqual(point["low95"], point["low80"])
            self.assertLessEqual(point["low80"], point["psa"])
            self.assertLessEqual(point["psa"], point["high80"])
            self.assertLessEqual(point["high80"], point["high95"])

    def test_off_schedule_projects_higher_than_on_schedule(self):
        visits = self._visits()
        off = TumorIntelligenceRegistry.simulate({"indication": "prostate_ias", "visits": visits,
                                                  "futureSchedule": [{"days": 300, "onTreatment": False}]})
        on = TumorIntelligenceRegistry.simulate({"indication": "prostate_ias", "visits": visits,
                                                 "futureSchedule": [{"days": 300, "onTreatment": True}]})
        self.assertGreater(off["forecast"][-1]["psa"], on["forecast"][-1]["psa"])

    def test_invalid_schedule_rejected(self):
        with self.assertRaises(ValueError):
            TumorIntelligenceRegistry.simulate({"indication": "prostate_ias", "visits": self._visits(),
                                                "futureSchedule": [{"days": -5, "onTreatment": True}]})


if __name__ == "__main__":
    unittest.main()
