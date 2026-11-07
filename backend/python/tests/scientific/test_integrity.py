"""
backend/python/tests/scientific/test_integrity.py

Keeps published numbers and the citation registry tied to their sources. The live registry check runs
in scripts/verify_registry.py; these tests cover its logic and the files in the repository.
"""

import json
import unittest
from pathlib import Path

from scripts.sync_readme_metrics import README_PATH, SUMMARY_PATH, render_block, synced_readme
from scripts.verify_registry import audit_links, audit_pmids, audit_trials, status_words

ROOT_DIR = Path(__file__).resolve().parents[4]
MIN_FULL_COHORT_PATIENTS = 80


class ReadmeNumbersTests(unittest.TestCase):
    def setUp(self):
        self.summary = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))

    def test_readme_matches_the_latest_run(self):
        readme = README_PATH.read_text(encoding="utf-8")
        self.assertEqual(synced_readme(readme, self.summary), readme)

    def test_published_run_used_the_full_cohort(self):
        self.assertGreaterEqual(self.summary["prediction_benchmark"]["total_evaluated_patients"], MIN_FULL_COHORT_PATIENTS)
        self.assertGreaterEqual(self.summary["trial_comparison"]["total_evaluated_patients"], MIN_FULL_COHORT_PATIENTS)

    def test_superiority_wording_follows_the_p_value(self):
        comparisons = self.summary["prediction_benchmark"]["baseline_comparisons"]
        comparisons["Single Exponential"].update(p_value_two_sided=0.5, lv_wins=48, lv_losses=37)
        self.assertIn("Single Exponential", render_block(self.summary))
        self.assertIn("no significant difference, p = 0.50", render_block(self.summary))


class RegistryAuditTests(unittest.TestCase):
    ENTRY = {"title": "Right paper", "doi": "10.1/right", "matched_trial": "TRIAL"}

    def _record(self, title="Right paper.", doi="10.1/RIGHT"):
        return {"title": title, "articleids": [{"idtype": "doi", "value": doi}]}

    def test_matching_record_passes(self):
        self.assertEqual(audit_pmids({"1": self.ENTRY}, {"1": self._record()}), [])

    def test_pmid_pointing_to_another_paper_fails(self):
        problems = audit_pmids({"1": self.ENTRY}, {"1": self._record(title="A gestational diabetes study")})
        self.assertEqual(len(problems), 1)
        self.assertIn("gestational", problems[0])

    def test_wrong_doi_and_missing_record_fail(self):
        self.assertEqual(len(audit_pmids({"1": self.ENTRY}, {"1": self._record(doi="10.1/other")})), 1)
        self.assertEqual(len(audit_pmids({"1": self.ENTRY}, {"uids": []})), 1)

    def test_trial_status_is_compared_with_the_live_record(self):
        self.assertEqual(status_words("ACTIVE_NOT_RECRUITING"), "Active, not recruiting")
        self.assertEqual(audit_trials({"NCT1": {"status": "Completed"}}, {"NCT1": "COMPLETED"}), [])
        self.assertEqual(len(audit_trials({"NCT1": {"status": "Recruiting"}}, {"NCT1": "COMPLETED"})), 1)
        self.assertEqual(len(audit_trials({"NCT1": {"status": "Recruiting"}}, {})), 1)

    def test_every_cited_trial_is_in_the_trial_registry(self):
        entries = json.loads((ROOT_DIR / "datasets/knowledge/verified_pmids.json").read_text(encoding="utf-8"))["verified"]
        trials = json.loads((ROOT_DIR / "datasets/knowledge/verified_trials.json").read_text(encoding="utf-8"))["verified"]
        self.assertEqual(audit_links(entries, trials), [])

    def test_known_wrong_ids_stay_out(self):
        wrong = ["22149876", "26039078", "36827663", "24687833", "28636407", "16738538", "NCT" + "00115765"]
        for path in ("datasets/knowledge/verified_pmids.json", "backend/python/compute/clinical_evidence/evidence_agent.py", "tests/ai_eval/cache_responses.json"):
            text = (ROOT_DIR / path).read_text(encoding="utf-8")
            for identifier in wrong:
                self.assertNotIn(identifier, text, f"{identifier} in {path}")


if __name__ == "__main__":
    unittest.main()
