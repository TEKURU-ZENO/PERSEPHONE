"""
Unit and Architectural Invariant tests for PERSEPHONE OS v2.0 Runtime & Control Plane.

Verifies:
1. Agent Completeness & Dynamic 5-Plane DAG Topology
2. Blackboard Key Contract & Case Schema Validation
3. Run-Isolated Cryptographic Provenance (zero cross-case contamination under concurrency)
   and Subscriber Exception Recording on OSEventBus
4. Experiment Manifest Integrity & SHA-256 Seal Verification (no hardcoded ovarian sources)
5. Honest Deterministic Replay Engine (passes on identical inputs, FAILS on trajectory,
   input, seal, or governance tampering)
6. Single Shared ClinicalCaseContext, DAG Dependency Blocking, Optional Failure Containment,
   and Authoritative Post-Pipeline Governance
"""

from concurrent.futures import ThreadPoolExecutor
import copy
import unittest

from backend.python.compute.os.planes import PlaneRegistry, PlaneType, AgentSpec
from backend.python.compute.os.contracts.blackboard import BlackboardKeyContract
from backend.python.compute.os.contracts.case import CaseSchemaValidator
from backend.python.compute.os.contracts.governance import GovernanceStatus, AbstentionReasonCode
from backend.python.compute.os.context import ClinicalCaseContext, PipelineState
from backend.python.compute.os.dag_scheduler import BLOCKED_MISSING_DEPENDENCY, DAGScheduler
from backend.python.compute.os.event_bus import OSEventBus
from backend.python.compute.os.provenance import ProvenanceLedger
from backend.python.compute.os.manifest import ExperimentManifestEngine
from backend.python.compute.os.replay import CaseReplayEngine
from backend.python.compute.os.kernel import PersephoneKernel
from backend.python.compute.os.registry import OSRegistry


class TestPersephoneOS(unittest.TestCase):

    def setUp(self):
        self.patient_normal = {
            "id": "CASE-OV-NORMAL-01",
            "name": "Subject OV-01",
            "cancer_type": "High-Grade Serous Ovarian Carcinoma",
            "stage": "Stage IIIC",
            "variants": ["BRCA1 c.1961delA"],
            "labs": {
                "eGFR": 75.0,
                "AST_ALT_xULN": 1.0,
                "bilirubin_xULN": 0.8,
                "ANC": 2400,
                "platelets": 210000,
                "QTc": 420,
            },
        }
        self.patient_impaired = {
            "id": "CASE-OV-IMPAIRED-02",
            "name": "Subject OV-02",
            "cancer_type": "Ovarian Carcinoma",
            "stage": "Stage IV",
            "variants": ["BRCA1 c.1961delA"],
            "labs": {
                "eGFR": 22.0,
                "AST_ALT_xULN": 6.5,
                "bilirubin_xULN": 3.2,
                "ANC": 650,
                "platelets": 42000,
                "QTc": 490,
            },
        }

    def test_invariant_1_agent_completeness_and_plane_mapping(self):
        """All 20 agents must be registered across the 5 planes and dynamically scheduled in DAG waves."""
        all_specs = PlaneRegistry.get_all_agent_specs()
        self.assertEqual(len(all_specs), 20)

        plane_counts = {
            PlaneType.PATIENT: 0,
            PlaneType.SCIENTIFIC: 0,
            PlaneType.CLINICAL: 0,
            PlaneType.EVIDENCE: 0,
            PlaneType.GOVERNANCE: 0,
        }
        for name, spec in all_specs.items():
            self.assertIn(spec.plane, plane_counts)
            plane_counts[spec.plane] += 1

        self.assertEqual(plane_counts[PlaneType.PATIENT], 4)
        self.assertEqual(plane_counts[PlaneType.SCIENTIFIC], 1)
        self.assertEqual(plane_counts[PlaneType.CLINICAL], 4)
        self.assertEqual(plane_counts[PlaneType.EVIDENCE], 5)
        self.assertEqual(plane_counts[PlaneType.GOVERNANCE], 6)

        waves = PlaneRegistry.resolve_dependency_waves()
        self.assertGreaterEqual(len(waves), 4, "Multi-stage DAG must resolve into multiple dependency waves")
        topo_order = PlaneRegistry.get_execution_topology()
        self.assertEqual(len(topo_order), 20)

        executed = set()
        for agent_name in topo_order:
            spec = all_specs[agent_name]
            for req in spec.requires:
                publishers = [n for n, s in all_specs.items() if req in s.publishes]
                for pub in publishers:
                    if pub != agent_name:
                        self.assertIn(pub, executed)
            executed.add(agent_name)

        # Cycle detection check
        cyclic = [
            AgentSpec(agent_id="a", name="A", plane=PlaneType.PATIENT, requires=["OUT_B"], publishes=["OUT_A"]),
            AgentSpec(agent_id="b", name="B", plane=PlaneType.PATIENT, requires=["OUT_A"], publishes=["OUT_B"]),
        ]
        with self.assertRaises(ValueError):
            PlaneRegistry.resolve_dependency_waves(cyclic)

    def test_invariant_2_blackboard_contract_enforcement(self):
        valid_twin = {"id": "CASE-1", "tumor_burden": 1.2}
        self.assertTrue(BlackboardKeyContract.validate_write("patient_twin", valid_twin))
        with self.assertRaises(TypeError):
            BlackboardKeyContract.validate_write("patient_twin", 12345)
        with self.assertRaises(KeyError):
            BlackboardKeyContract.validate_write("unregistered_rogue_key", {"foo": "bar"})

        val_res = CaseSchemaValidator.validate_patient_case(self.patient_normal)
        self.assertTrue(val_res["valid"])
        val_bad = CaseSchemaValidator.validate_patient_case({"id": "bad-case"})
        self.assertFalse(val_bad["valid"])

    def test_invariant_3_run_isolated_provenance_and_subscriber_error_capture(self):
        """Concurrent executions must never contaminate each other's provenance chains, and subscriber errors are recorded."""
        event_bus = OSEventBus()
        event_bus.clear()
        ledger = ProvenanceLedger()
        ledger.clear()

        def broken_subscriber(_event):
            raise RuntimeError("subscriber_failure_test")

        event_bus.subscribe(broken_subscriber)
        try:
            e1 = event_bus.emit(
                event_type="PATIENT_INGESTION",
                plane=PlaneType.PATIENT,
                agent_name="patient_twin",
                payload={"patient_id": "CASE-1"},
                run_id="RUN-TEST-SUB",
            )
            self.assertIsNotNone(e1.event_id)
            sub_errs = event_bus.get_subscriber_errors(run_id="RUN-TEST-SUB")
            self.assertEqual(len(sub_errs), 1)
            self.assertIn("subscriber_failure_test", sub_errs[0]["message"])
        finally:
            event_bus.unsubscribe(broken_subscriber)

        # Concurrent 8-thread case execution test: verify zero cross-run provenance contamination
        kernel = PersephoneKernel()

        def run_one(idx: int):
            p = copy.deepcopy(self.patient_normal)
            p["id"] = f"CONCURRENT-CASE-{idx:02d}"
            p["cancer_type"] = "Non-Small Cell Lung Cancer" if idx % 2 == 0 else "Colorectal Adenocarcinoma"
            p["variants"] = ["EGFR L858R"] if idx % 2 == 0 else ["KRAS G12C"]
            return kernel.execute_case(case_data=p, seed=100 + idx)

        with ThreadPoolExecutor(max_workers=8) as pool:
            contexts = list(pool.map(run_one, range(8)))

        for ctx in contexts:
            integrity = ledger.verify_chain_integrity(run_id=ctx.run_id)
            self.assertTrue(integrity["valid"], f"Run {ctx.run_id} failed integrity: {integrity}")
            chain = ledger.get_chain(run_id=ctx.run_id)
            self.assertGreater(len(chain), 5)
            self.assertIsNone(chain[0]["parent_hash"])
            for i in range(1, len(chain)):
                self.assertEqual(chain[i]["parent_hash"], chain[i - 1]["provenance_hash"])
                self.assertEqual(chain[i]["run_id"], ctx.run_id)

        # Tamper test: mutating an entry must fail verification
        target_run = contexts[0].run_id
        for e in ledger._entries:
            if e.run_id == target_run:
                e.action = "tampered_action"
                break
        self.assertFalse(ledger.verify_chain_integrity(run_id=target_run)["valid"])

    def test_invariant_4_manifest_integrity_and_dynamic_evidence_sources(self):
        """Manifests must dynamically record environment/sources (no hardcoded ovarian PMIDs on NSCLC) and detect tampering."""
        nsclc_case = {
            **self.patient_normal,
            "id": "CASE-NSCLC-01",
            "cancer_type": "Non-Small Cell Lung Cancer",
            "variants": ["EGFR L858R"],
        }
        ctx = PersephoneKernel().execute_case(nsclc_case, seed=42)
        manifest = ExperimentManifestEngine.create_manifest(ctx, seed=42)

        self.assertEqual(manifest["manifest_schema_version"], "1.0")
        self.assertNotIn("NCCN-OV-v1.2026", manifest["evidence"]["source_versions"])
        self.assertNotEqual(manifest["environment"]["git_commit"], "HEAD")
        self.assertTrue(ExperimentManifestEngine.verify_manifest_seal(manifest))

        tampered = copy.deepcopy(manifest)
        tampered["random_seeds"]["numpy_seed"] = 999999
        self.assertFalse(ExperimentManifestEngine.verify_manifest_seal(tampered))

    def test_invariant_5_honest_replay_passes_and_detects_all_divergences(self):
        """Replay must verify clean runs (RMSE < 1e-4) AND fail when trajectories, inputs, decisions, or seals diverge."""
        kernel = PersephoneKernel()
        ctx = kernel.execute_case(case_data=self.patient_normal, case_id="CASE-REPLAY-01", seed=42)
        orig_manifest = ExperimentManifestEngine.create_manifest(ctx, seed=42)

        # 1. Clean replay succeeds with measured RMSE < 1e-4
        clean_replay = CaseReplayEngine.replay(orig_manifest)
        self.assertTrue(clean_replay["reproducible"])
        self.assertEqual(clean_replay["status"], "REPLAY_VERIFIED")
        self.assertLess(clean_replay["scientific_divergence"]["trajectory_rmse"], 1e-4)
        self.assertTrue(clean_replay["decision_agreement"])
        self.assertTrue(clean_replay["provenance_equivalence"])

        # 2. Deliberate trajectory output tampering MUST fail replay (even if re-sealed!)
        tampered_traj = copy.deepcopy(orig_manifest)
        tampered_traj["baseline_outputs"]["trajectory_volumes"][10] += 25.0
        # Recompute seal to test pure scientific trajectory divergence detection
        tampered_traj.pop("seal_sha256", None)
        tampered_traj.pop("integrity", None)
        import hashlib, json
        new_seal = hashlib.sha256(json.dumps(tampered_traj, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        tampered_traj["seal_sha256"] = new_seal
        tampered_traj["integrity"] = {"sha256_seal": new_seal, "verification_status": "SEALED_VALID"}

        div_replay = CaseReplayEngine.replay(tampered_traj)
        self.assertFalse(div_replay["reproducible"], "Modified baseline trajectory MUST fail replay")
        self.assertTrue(div_replay["scientific_divergence"]["divergence_detected"])
        self.assertGreater(div_replay["scientific_divergence"]["trajectory_rmse"], 1.0)
        self.assertEqual(div_replay["status"], "REPLAY_DIVERGENCE_DETECTED")

        # 3. Deliberate governance verdict tampering MUST fail decision_agreement
        tampered_gov = copy.deepcopy(orig_manifest)
        tampered_gov["governance"]["decision_status"] = "ABSTAIN"
        gov_replay = CaseReplayEngine.replay(tampered_gov)
        self.assertFalse(gov_replay["reproducible"])
        self.assertFalse(gov_replay["decision_agreement"])

        # 4. Modified raw patient input at replay time MUST fail input hash check
        altered_patient = copy.deepcopy(self.patient_normal)
        altered_patient["labs"]["eGFR"] = 18.0
        input_replay = CaseReplayEngine.replay(orig_manifest, raw_inputs={"patient": altered_patient})
        self.assertFalse(input_replay["reproducible"])
        self.assertFalse(input_replay["provenance_parity"]["input_hash_matched"])

    def test_invariant_6_dag_blocking_optional_containment_and_final_governance(self):
        """
        1. Single shared context across planes.
        2. Mandatory upstream failure blocks downstream dependents and triggers governance ABSTAIN.
        3. Optional (`critical=False`) failure is contained and does NOT change SUPPORTED governance.
        """
        kernel = PersephoneKernel()

        # Normal complete patient -> SUPPORTED (all 5 planes wrote to the SAME context.blackboard)
        ctx_normal = kernel.execute_case(case_data=self.patient_normal, seed=123)
        self.assertEqual(ctx_normal.pipeline_state, PipelineState.COMPLETED)
        self.assertEqual(ctx_normal.governance_state["status"], GovernanceStatus.SUPPORTED.value)
        self.assertIsNotNone(ctx_normal.blackboard.read("DRUG_SENSITIVITY_SCORES"))
        self.assertIsNotNone(ctx_normal.blackboard.read("safety_audits"))
        self.assertEqual(
            ctx_normal.final_report["authoritative_governance_status"],
            ctx_normal.governance_state["status"],
        )

        # Severe organ impairment -> ABSTAIN with SAFETY_CONTRAINDICATION
        ctx_impaired = kernel.execute_case(case_data=self.patient_impaired, seed=456)
        self.assertEqual(ctx_impaired.governance_state["status"], GovernanceStatus.ABSTAIN.value)
        self.assertEqual(
            ctx_impaired.governance_state["abstention_reason"],
            AbstentionReasonCode.SAFETY_CONTRAINDICATION.value,
        )

        # Optional agent failure containment test (`optimization` is critical=False)
        class BrokenOptionalAgent:
            name, classification, confidence, execution_time_ms = "BrokenOpt", "Clinical", None, 0.0
            def run_lifecycle(self, _bb):
                raise RuntimeError("optional_rl_crash")

        from backend.python.compute.ai_runtime.agents.registry import AgentRegistry
        opt_kernel = PersephoneKernel()
        opt_kernel.scheduler = DAGScheduler(
            agent_factory=lambda aid: BrokenOptionalAgent if aid == "optimization" else AgentRegistry.get_agent_class(aid)
        )
        ctx_opt_fail = opt_kernel.execute_case(case_data=self.patient_normal, seed=77)
        self.assertEqual(ctx_opt_fail.agent_states["optimization"]["status"], "FAILED")
        # Optional failure adds a warning -> CAUTION or SUPPORTED, NEVER SAFETY_CONTRAINDICATION or GOVERNANCE_POLICY block
        self.assertIn(ctx_opt_fail.governance_state["status"], [GovernanceStatus.SUPPORTED.value, GovernanceStatus.CAUTION.value])

        # Mandatory upstream agent failure test (`simulation` fails -> `optimization`, `counterfactual`, `validation`, `governance` blocked!)
        class BrokenSimulationAgent:
            name, classification, confidence, execution_time_ms = "BrokenSim", "Scientific", None, 0.0
            def run_lifecycle(self, _bb):
                raise RuntimeError("solver_explosion")

        crit_kernel = PersephoneKernel()
        crit_kernel.scheduler = DAGScheduler(
            agent_factory=lambda aid: BrokenSimulationAgent if aid == "simulation" else AgentRegistry.get_agent_class(aid)
        )
        ctx_crit_fail = crit_kernel.execute_case(case_data=self.patient_normal, seed=88)
        self.assertEqual(ctx_crit_fail.agent_states["simulation"]["status"], "FAILED")
        self.assertEqual(ctx_crit_fail.agent_states["optimization"]["status"], BLOCKED_MISSING_DEPENDENCY)
        self.assertEqual(ctx_crit_fail.agent_states["validation"]["status"], BLOCKED_MISSING_DEPENDENCY)
        self.assertEqual(ctx_crit_fail.governance_state["status"], GovernanceStatus.ABSTAIN.value)
        self.assertEqual(ctx_crit_fail.governance_state["abstention_reason"], AbstentionReasonCode.GOVERNANCE_POLICY.value)

    def test_registry_wrappers(self):
        health = OSRegistry.get_health()
        self.assertIn(health["status"], ("HEALTHY", "DEGRADED"))
        self.assertEqual(health["council_agents"], 20)
        self.assertEqual(health["planes"], 5)

        planes = OSRegistry.get_planes()
        self.assertEqual(len(planes["planes"]["PATIENT"]["agents"]), 4)

        pipeline_res = OSRegistry.run_pipeline({"case": self.patient_normal, "seed": 42})
        self.assertEqual(pipeline_res["status"], "COMPLETED")
        self.assertIn("governance", pipeline_res)
        self.assertIn("manifest_id", pipeline_res)


if __name__ == "__main__":
    unittest.main()
