"""
PERSEPHONE Automated Clinical and Drug-Target Consistency Test Suite
Permanently guards against clinical misinformation, target mismatches,
and guideline hallucinations.
"""

import os
import sys
import json
import csv
import hashlib
import unittest
import re

def get_repo_root():
    current = os.path.abspath(os.path.dirname(__file__))
    while current and not os.path.exists(os.path.join(current, 'datasets')):
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return current

REPO_ROOT = get_repo_root()
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from backend.python.compute.graph.pathfinding import build_graph


class TestDrugTargetConsistency(unittest.TestCase):
    def setUp(self):
        self.root = REPO_ROOT

    def test_pathfinding_graph_drug_targets(self):
        """Knowledge graph pathfinding edges must be biochemically accurate."""
        nodes, edges = build_graph()

        # 1. Adagrasib and Sotorasib must NEVER target KRAS G12D
        for edge in edges:
            source = edge.get("source", "").lower()
            target = edge.get("target", "").lower()
            if source in ("adagrasib", "sotorasib"):
                self.assertNotEqual(
                    target, "kras-g12d",
                    f"CRITICAL BIOMEDICAL ERROR: {source} cannot inhibit KRAS G12D"
                )

        # 2. MRTX1133 targets KRAS G12D but must be marked discontinued
        mrtx_targets = [e for e in edges if e.get("source") == "mrtx1133" and e.get("target") == "kras-g12d"]
        self.assertTrue(len(mrtx_targets) > 0, "mrtx1133 must have a target edge to kras-g12d")

        # Drugbank status check for MRTX1133
        drugbank_path = os.path.join(self.root, "datasets", "knowledge", "drugbank.json")
        with open(drugbank_path, "r", encoding="utf-8") as f:
            drugbank = json.load(f)
        mrtx_entry = next((d for d in drugbank if d.get("name", "").lower() == "mrtx1133"), None)
        self.assertIsNotNone(mrtx_entry, "mrtx1133 must exist in drugbank.json")
        self.assertIn("discontinued", mrtx_entry.get("status", "").lower(), "mrtx1133 must be marked discontinued")

        # 3. Adagrasib targets KRAS G12C
        adagrasib_g12c = [e for e in edges if e.get("source") == "adagrasib" and e.get("target") == "kras-g12c"]
        self.assertTrue(len(adagrasib_g12c) > 0, "adagrasib must target kras-g12c")

        # 4. Savolitinib targets MET amplification bypass
        savo_targets = [e for e in edges if e.get("source") == "savolitinib" and e.get("target") == "met-amp"]
        self.assertTrue(len(savo_targets) > 0, "savolitinib must target met-amp")

        # 6. Patient A trial enrolls: NCT03737643 (DUO-O), NOT unverified NCT04381884
        trial_enrolls = [e.get("source") for e in edges if e.get("target") == "brca1-mut" and e.get("type") == "enrolls"]
        self.assertIn("NCT03737643", trial_enrolls, "DUO-O trial must enroll brca1-mut")
        self.assertNotIn("NCT04381884", trial_enrolls, "Unverified COVID trial NCT04381884 must not enroll brca1-mut")

    def test_frontend_graph_service_edges(self):
        """Frontend graph.service.js must not contain fabricated target edges."""
        graph_service_path = os.path.join(self.root, "frontend", "apps", "dashboard", "src", "services", "graph.service.js")
        with open(graph_service_path, "r", encoding="utf-8") as f:
            content = f.read()

        self.assertNotIn(
            "source: 'adagrasib', target: 'kras-g12d'",
            content,
            "graph.service.js must not target adagrasib to kras-g12d"
        )
        self.assertIn("source: 'adagrasib', target: 'kras-g12c'", content)
        self.assertIn("source: 'savolitinib', target: 'met-amp'", content)
        self.assertIn("source: 'mrtx1133', target: 'kras-g12d'", content)
        self.assertIn("source: 'NCT03737643', target: 'brca1-mut'", content)
        self.assertNotIn("source: 'NCT04381884'", content)

    def test_clinical_trials_json_consistency(self):
        """clinical_trials.json must strictly match actual clinical trial protocols."""
        trials_path = os.path.join(self.root, "datasets", "knowledge", "clinical_trials.json")
        with open(trials_path, "r", encoding="utf-8") as f:
            trials = json.load(f)

        trial_map = {t["trialId"]: t for t in trials}

        # DUO-O (NCT03737643)
        duo_o = trial_map.get("NCT03737643")
        self.assertIsNotNone(duo_o, "DUO-O (NCT03737643) must exist in clinical_trials.json")
        self.assertIn("BRCA1", duo_o["biomarkers"])

        # Status and recruitment_status must NOT be stored statically in clinical_trials.json
        for t in trials:
            self.assertNotIn("status", t, f"Trial {t.get('trialId')} should not have 'status' in clinical_trials.json")
            self.assertNotIn("recruitment_status", t, f"Trial {t.get('trialId')} should not have 'recruitment_status' in clinical_trials.json")

        # Hallucinated and unverified trial IDs must NOT exist
        self.assertNotIn("NCT04381884", trial_map)
        self.assertNotIn("NCT05206253", trial_map)
        self.assertNotIn("NCT04625881", trial_map, "Apple fiber trial NCT04625881 must not exist")
        self.assertNotIn("NCT04613596", trial_map, "Sickle cell trial NCT04613596 must not exist")
        self.assertNotIn("NCT03042559", trial_map, "Knee brace trial NCT03042559 must not exist")
        self.assertNotIn("NCT02844816", trial_map, "Bladder cancer trial NCT02844816 must not exist")

        # KRYSTAL-1 (NCT03785249)
        krystal1 = trial_map.get("NCT03785249")
        self.assertIsNotNone(krystal1)
        self.assertIn("KRAS G12C", krystal1["biomarkers"])
        self.assertNotIn("KRAS G12D", krystal1["biomarkers"])

        # FLAURA (NCT02296125)
        flaura = trial_map.get("NCT02296125")
        self.assertIsNotNone(flaura)
        self.assertIn("EGFR", flaura["biomarkers"])

        # SOLO-1 (NCT01844986)
        solo1 = trial_map.get("NCT01844986")
        self.assertIsNotNone(solo1)
        self.assertIn("BRCA1", solo1["biomarkers"])

        # PETRA (NCT04644068)
        petra = trial_map.get("NCT04644068")
        self.assertIsNotNone(petra)
        self.assertIn("BRCA1", petra["biomarkers"])

        # ORCHARD (NCT03944772)
        orchard = trial_map.get("NCT03944772")
        self.assertIsNotNone(orchard)
        self.assertIn("MET", orchard["biomarkers"])

        # CHRYSALIS-2 (NCT04077463)
        chrysalis = trial_map.get("NCT04077463")
        self.assertIsNotNone(chrysalis)
        self.assertIn("EGFR", chrysalis["biomarkers"])
        self.assertIn("platinum", chrysalis["enrollmentCriteria"].lower())

        # MRTX1133 must NOT be in active recruiting trials
        for t in trials:
            self.assertNotIn(
                "MRTX1133", t.get("drugs", []),
                f"Discontinued drug MRTX1133 should not be in clinical trials list: {t['trialId']}"
            )

    def test_clinical_trials_json_status_parity(self):
        """
        Enforces that status is never defined statically in clinical_trials.json,
        and that TrialRegistry loads every trial's status dynamically and accurately from verified_trials.json.
        """
        trials_path = os.path.join(self.root, "datasets", "knowledge", "clinical_trials.json")
        verified_path = os.path.join(self.root, "datasets", "knowledge", "verified_trials.json")

        with open(trials_path, "r", encoding="utf-8") as f:
            raw_trials = json.load(f)
        with open(verified_path, "r", encoding="utf-8") as f:
            verified_data = json.load(f)

        verified = verified_data.get("verified", {})

        # 1. No status in raw clinical_trials.json
        for t in raw_trials:
            nct = t.get("trialId")
            self.assertNotIn("status", t, f"{nct} in clinical_trials.json has redundant 'status'")
            self.assertNotIn("recruitment_status", t, f"{nct} in clinical_trials.json has redundant 'recruitment_status'")

        # 2. Dynamic loading parity
        from backend.python.compute.trials.trial_registry import TrialRegistry
        registry = TrialRegistry()
        loaded = registry.load_trials()
        for t in loaded:
            nct = t.get("trialId")
            if nct in verified:
                expected_status = verified[nct].get("status")
                self.assertEqual(
                    t.get("status"), expected_status,
                    f"{nct} dynamically loaded status does not match verified_trials.json status"
                )
                self.assertEqual(
                    t.get("recruitment_status"), expected_status,
                    f"{nct} dynamically loaded recruitment_status does not match verified_trials.json status"
                )

    def test_concept_registry_aliases(self):
        """concept-registry.js must not map G12D aliases to Adagrasib."""
        registry_path = os.path.join(self.root, "frontend", "apps", "dashboard", "src", "data", "concept-registry.js")
        with open(registry_path, "r", encoding="utf-8") as f:
            content = f.read()

        self.assertNotIn('"kras g12d inhibitor"', content)
        self.assertIn('"kras g12c inhibitor"', content)
        self.assertIn('"kras g12d inhibitor (discontinued)"', content)

    def test_no_demo_patients_shipped(self):
        """The dashboard must ship without patient records of its own."""
        src = os.path.join(self.root, "frontend", "apps", "dashboard", "src")
        self.assertFalse(os.path.exists(os.path.join(src, "data", "patients.js")))
        for folder, _, files in os.walk(src):
            for name in files:
                with open(os.path.join(folder, name), "r", encoding="utf-8") as f:
                    content = f.read()
                self.assertIsNone(
                    re.search(r"Elena Rostova|Arthur Pendelton|Marcus Vance|patient-[abc]", content),
                    f"{name} still names a demo patient"
                )

    def test_parameter_registry_citations(self):
        """parameter-registry.json must contain authentic PMIDs and transparent conceptual references."""
        reg_path = os.path.join(self.root, "research", "parameter-registry.json")
        with open(reg_path, "r", encoding="utf-8") as f:
            registry = json.load(f)

        # alpha1: Gatenby 2009 authentic PMID 19487300
        self.assertEqual(registry["alpha1"]["source_type"], "assumed")
        self.assertIn("19487300", registry["alpha1"]["conceptual_reference"])
        self.assertNotIn("19447936", registry["alpha1"].get("conceptual_reference", ""))

        # alpha2: assumed, Silva/Gatenby 2010 authentic PMID 20406443, no fake melanoma PMID 20959481 or Silk 26500125
        self.assertEqual(registry["alpha2"]["source_type"], "assumed")
        self.assertIn("20406443", registry["alpha2"]["conceptual_reference"])
        self.assertNotIn("20959481", registry["alpha2"].get("conceptual_reference", ""))
        self.assertNotIn("26500125", registry["alpha2"].get("conceptual_reference", ""))

        # ES: Garnett 2012 authentic PMID 22460902, marked assumed
        self.assertEqual(registry["ES"]["source_type"], "assumed")
        self.assertIn("22460902", registry["ES"]["conceptual_reference"])

        # ER: Engelman 2007 authentic PMID 17463250
        self.assertEqual(registry["ER"]["source_type"], "assumed")
        self.assertIn("17463250", registry["ER"]["conceptual_reference"])

        # K: Michor 2004 authentic PMID 14993901
        self.assertEqual(registry["K"]["source_type"], "assumed")
        self.assertIn("14993901", registry["K"]["conceptual_reference"])
        self.assertNotIn("15281884", registry["K"].get("conceptual_reference", ""))

    def test_no_fallback_trial_ids(self):
        """Core compute engines must default to None when no trial is matched, never inserting NCT03737643."""
        # 1. ResponseIntelligenceAgent with no matched trial
        from backend.python.compute.ai_runtime.agents.instances.response_intelligence_agent import ResponseIntelligenceAgent
        class MockBlackboard:
            def read(self, key):
                return None
        agent = ResponseIntelligenceAgent()
        agent.initialize(MockBlackboard())
        agent.plan(MockBlackboard())
        self.assertIsNone(
            agent.payload["trials"].get("top_trial_id"),
            "ResponseIntelligenceAgent must default top_trial_id to None when no trial is matched"
        )

        # 2. MultimodalResponseFusion with no matched trial
        from backend.python.compute.response_intelligence.fusion import MultimodalResponseFusion
        fused = MultimodalResponseFusion.fuse({"trials": {}})
        self.assertIsNone(
            fused.trial["top_trial_id"].value,
            "MultimodalResponseFusion must default top_trial_id to None when no trial is matched"
        )
        self.assertTrue(fused.trial["top_trial_id"].missingness)

        # 3. TreatmentMatrix trial_protocol regimen
        from backend.python.compute.counterfactual.treatment_matrix import TreatmentMatrix
        trial_arm = TreatmentMatrix.get_regimen("trial_protocol")
        self.assertNotIn(
            "NCT03737643", trial_arm["name"],
            "TreatmentMatrix trial_protocol must not have hardcoded NCT03737643 in name"
        )

        # 4. Verify runtime.py does not hardcode NCT03737643 as fallback
        runtime_path = os.path.join(self.root, "backend", "python", "compute", "ai_runtime", "agents", "runtime.py")
        with open(runtime_path, "r", encoding="utf-8") as f:
            runtime_code = f.read()
        self.assertNotIn(
            "top_trial.get('trialId', 'NCT03737643')",
            runtime_code,
            "runtime.py must not fallback to NCT03737643"
        )

        # 5. Verify trial_registry.py does not hardcode NCT00000000 as fallback
        trial_reg_path = os.path.join(self.root, "backend", "python", "compute", "trials", "trial_registry.py")
        with open(trial_reg_path, "r", encoding="utf-8") as f:
            trial_reg_code = f.read()
        self.assertNotIn("NCT00000000", trial_reg_code, "trial_registry.py must not fallback to NCT00000000")

        # 6. Verify ResearchIntelligencePanel.js does not contain hardcoded fallback trial IDs or fake citations
        research_panel_path = os.path.join(self.root, "frontend", "apps", "dashboard", "src", "components", "research", "ResearchIntelligencePanel.js")
        with open(research_panel_path, "r", encoding="utf-8") as f:
            panel_code = f.read()
        self.assertNotIn("item.nct_id || item.trial_id || 'NCT01844986'", panel_code, "ResearchIntelligencePanel must not fallback to NCT01844986")
        self.assertNotIn("item.pmid || '30345884'", panel_code, "ResearchIntelligencePanel must not fallback to PMID 30345884")
        self.assertNotIn("item.doi || '10.1056/NEJMoa1810858'", panel_code, "ResearchIntelligencePanel must not fallback to fake DOI")

    def test_cosmic_sbs96_reference_sanity(self):
        """COSMIC v3.4 SBS reference matrix must exhibit expected biological mutation profiles and canonical LF hash."""
        csv_path = os.path.join(self.root, "datasets", "reference", "cosmic_sbs96_reference.csv")
        self.assertTrue(os.path.exists(csv_path), "cosmic_sbs96_reference.csv must exist")

        with open(csv_path, "rb") as f:
            content = f.read()

        # Compute hash with LF line endings
        lf_content = content.replace(b"\r\n", b"\n")
        lf_hash = hashlib.sha256(lf_content).hexdigest()
        self.assertEqual(
            lf_hash,
            "aad0be68be61cb94674d8c5c01309f7ab9670cfcd610966d00b3f0883feeec72",
            "COSMIC CSV LF SHA-256 must match authentic AlexandrovLab dataset"
        )

        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        self.assertEqual(len(rows), 96, "COSMIC SBS reference must have exactly 96 trinucleotide contexts")
        self.assertIn("SBS1", rows[0])
        self.assertIn("SBS3", rows[0])
        self.assertIn("SBS7a", rows[0])

        # SBS1 CpG deamination peaks
        cpg_types = {"A[C>T]G", "C[C>T]G", "G[C>T]G", "T[C>T]G"}
        sbs1_cpg_sum = sum(float(r["SBS1"]) for r in rows if r["Type"] in cpg_types)
        sbs1_total = sum(float(r["SBS1"]) for r in rows)
        cpg_fraction = sbs1_cpg_sum / sbs1_total
        self.assertGreater(cpg_fraction, 0.70)

        # SBS7a UV dipyrimidine peaks
        uv_types = {"C[C>T]C", "C[C>T]T", "T[C>T]C", "T[C>T]T"}
        sbs7a_uv_sum = sum(float(r["SBS7a"]) for r in rows if r["Type"] in uv_types)
        sbs7a_total = sum(float(r["SBS7a"]) for r in rows)
        uv_fraction = sbs7a_uv_sum / sbs7a_total
        self.assertGreater(uv_fraction, 0.40)

    def test_verified_trials_registry_enforcement(self):
        """
        All NCT IDs across the repository must exist in verified_trials.json.
        No NCT ID in known_invalid may appear anywhere except inside verified_trials.json and this test file.
        """
        import re
        registry_path = os.path.join(self.root, "datasets", "knowledge", "verified_trials.json")
        self.assertTrue(os.path.exists(registry_path), "verified_trials.json must exist")
        with open(registry_path, "r", encoding="utf-8") as f:
            registry = json.load(f)

        verified = registry.get("verified", {})
        known_invalid = registry.get("known_invalid", {})

        self.assertGreater(len(verified), 0, "verified section must not be empty")
        self.assertGreater(len(known_invalid), 0, "known_invalid section must not be empty")

        for nct_id, info in verified.items():
            self.assertTrue(nct_id.startswith("NCT"), f"Invalid NCT ID: {nct_id}")
            self.assertIn("official_title", info, f"{nct_id} must have official_title")
            self.assertIn("url", info, f"{nct_id} must have url")
            self.assertTrue(
                info["url"].startswith("https://clinicaltrials.gov/study/"),
                f"{nct_id} URL must start with https://clinicaltrials.gov/study/"
            )

        nct_pattern = re.compile(r"NCT\d{8}")
        this_test_file = os.path.abspath(__file__)
        registry_file = os.path.abspath(registry_path)
        # Raw LLM output is untrusted evidence of what models said, including trial IDs they invented.
        llm_responses = os.path.abspath(os.path.join(self.root, "research", "results", "llm_gate_evaluation", "responses.jsonl"))

        # Trial IDs retrieved live from ClinicalTrials.gov come from the registry itself, not from anyone's memory.
        evidence_responses = {
            os.path.abspath(os.path.join(self.root, "research", "results", folder, "responses.jsonl"))
            for folder in ("evidence_dag_evaluation", "independent_benchmark_tune", "independent_benchmark_test", "independent_benchmark_v2_test", "independent_benchmark_v3_test", "model_comparison_v3", "model_comparison_v4", "head_to_head_cgi")
        }
        # This run's report and summary quote a model's own abstention reason, which names a trial from the model's memory.
        for name in ("report.md", "summary.json"):
            evidence_responses.add(os.path.abspath(os.path.join(self.root, "research", "results", "head_to_head_cgi", name)))
        # The Cancer Genome Interpreter snapshot is the source's own file, kept as published, trial IDs included.
        evidence_responses.add(os.path.abspath(os.path.join(self.root, "tests", "independent_benchmark_v5", "cgi_biomarkers_snapshot.tsv")))
        # The claim support sheet copies source text from those same runs, for a person to judge.
        evidence_responses.add(os.path.abspath(os.path.join(self.root, "research", "review", "claim_support_sheet.csv")))
        # Frozen live ClinicalTrials.gov v2 API protocol corpus for BM-13 external validation (each record carries raw API SHA-256).
        frozen_protocols_path = os.path.abspath(
            os.path.join(self.root, "research", "evidence_extensions", "bm13_trials", "frozen_protocols.json")
        )
        if os.path.isfile(frozen_protocols_path):
            with open(frozen_protocols_path, "r", encoding="utf-8") as fp_f:
                frozen_doc = json.load(fp_f)
            for f_nct, f_rec in (frozen_doc.get("protocols") or {}).items():
                self.assertNotIn(f_nct, known_invalid, f"Forbidden known_invalid trial {f_nct} in frozen_protocols.json")
                self.assertTrue(
                    str(f_rec.get("source_url", "")).startswith("https://clinicaltrials.gov/api/v2/studies/"),
                    f"{f_nct} in frozen_protocols.json must originate from ClinicalTrials.gov v2 API",
                )
                self.assertEqual(len(str(f_rec.get("raw_api_response_sha256", ""))), 64)
            evidence_responses.add(frozen_protocols_path)

        for root, dirs, files in os.walk(self.root):
            dirs[:] = [d for d in dirs if d not in ("evidence_cache", "security_store", ".git", "node_modules", "__pycache__", ".vscode", "dist", "build", "data")]
            for file in files:
                file_path = os.path.abspath(os.path.join(root, file))
                if file_path in (registry_file, this_test_file, llm_responses) or file_path in evidence_responses:
                    continue

                try:
                    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                        for line_no, line in enumerate(f, 1):
                            for nct in nct_pattern.findall(line):
                                self.assertNotIn(
                                    nct,
                                    known_invalid,
                                    f"Forbidden known_invalid trial {nct} found in {file_path}:{line_no} ({known_invalid.get(nct)})"
                                )
                                self.assertIn(
                                    nct,
                                    verified,
                                    f"Unverified NCT ID {nct} found in {file_path}:{line_no}. "
                                    f"All clinical trials must be verified on ClinicalTrials.gov "
                                    f"and documented in datasets/knowledge/verified_trials.json."
                                )
                except Exception as e:
                    self.fail(f"Failed to scan {file_path} for trial IDs: {e}")

    def test_verified_trials_js_parity(self):
        """
        Enforces 100% parity between verified_trials.json and verified-trials.js.
        Ensures zero unverified or synthetic entries (like SCREEN-RAS-G12D) exist in the JS registry,
        and ensures 'verified_by' has been removed from verified_trials.json.
        """
        registry_path = os.path.join(self.root, "datasets", "knowledge", "verified_trials.json")
        js_registry_path = os.path.join(self.root, "frontend", "apps", "dashboard", "src", "data", "verified-trials.js")

        with open(registry_path, "r", encoding="utf-8") as f:
            json_data = json.load(f)

        verified_json = json_data.get("verified", {})
        self.assertGreater(len(verified_json), 0, "JSON registry must contain verified trials")

        # Verify no 'verified_by' attribute remains
        for nct_id, record in verified_json.items():
            self.assertNotIn("verified_by", record, f"'verified_by' must be removed from {nct_id} in verified_trials.json")

        with open(js_registry_path, "r", encoding="utf-8") as f:
            js_code = f.read()

        js_keys = set(re.findall(r'["\']([A-Za-z0-9_\-]+)["\']:\s*\{', js_code))

        # Enforce exact key parity
        self.assertEqual(
            js_keys,
            set(verified_json.keys()),
            "verified-trials.js must have 100% parity with verified_trials.json verified keys"
        )

        self.assertNotIn(
            "SCREEN-RAS-G12D",
            js_keys,
            "SCREEN-RAS-G12D must not be in verified-trials.js (it belongs only in patient fixture)"
        )

        # Enforce official title and URL parity
        for nct_id, record in verified_json.items():
            self.assertIn(nct_id, js_code)
            self.assertIn(record["url"], js_code)


if __name__ == "__main__":
    unittest.main()
