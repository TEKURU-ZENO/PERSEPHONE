"""
Unit and Integration Verification Suite for PERSEPHONE's Live ClinicalTrials.gov
Operational Connector, Hybrid Retrieval, Tri-State Criterion Matcher, and Safety Gate.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.python.compute.trials.hybrid_retriever import TrialSearchService
from backend.python.compute.trials.live_connector import (
    ClinicalTrialsGovClient,
    FROZEN_BM13_PROTOCOLS_PATH,
    ProtocolNormalizer,
    ProtocolVersionStore,
    TrialSyncService,
)
from backend.python.compute.trials.live_intelligence import (
    EligibilitySafetyGate,
    LiveClinicalTrialsIntelligence,
    TrialEligibilityService,
)

SAMPLE_STUDY_JSON = {
    "protocolSection": {
        "identificationModule": {
            "nctId": "NCT03785249",
            "briefTitle": "MRTX849 (Adagrasib) in Patients With Cancer Having a KRAS G12C Mutation",
            "officialTitle": "Phase 1/2 Study of MRTX849 in Advanced Solid Tumors With KRAS G12C Mutation",
            "acronym": "KRYSTAL-1",
        },
        "statusModule": {
            "overallStatus": "RECRUITING",
            "lastUpdatePostDateStruct": {"date": "2026-11-15"},
        },
        "designModule": {
            "studyType": "INTERVENTIONAL",
            "phases": ["PHASE1", "PHASE2"],
        },
        "conditionsModule": {
            "conditions": ["Non-Small Cell Lung Cancer", "Colorectal Cancer"],
        },
        "armsInterventionsModule": {
            "interventions": [{"type": "DRUG", "name": "Adagrasib", "description": "KRAS G12C inhibitor"}],
        },
        "eligibilityModule": {
            "sex": "ALL",
            "minimumAge": "18 Years",
            "maximumAge": "100 Years",
            "healthyVolunteers": False,
            "eligibilityCriteria": (
                "Inclusion Criteria:\n"
                "* Histologically confirmed Non-Small Cell Lung Cancer (NSCLC)\n"
                "* Documented KRAS G12C mutation\n"
                "* ECOG performance status <= 1\n"
                "* Absolute neutrophil count >= 1500/uL and eGFR >= 45 mL/min\n\n"
                "Exclusion Criteria:\n"
                "* Active untreated brain metastases\n"
                "* Total bilirubin > 2.0x ULN\n"
            ),
        },
        "contactsLocationsModule": {
            "locations": [
                {"facility": "Memorial Sloan Kettering", "status": "RECRUITING", "city": "New York", "state": "NY", "country": "United States"},
                {"facility": "Royal Marsden", "status": "RECRUITING", "city": "London", "country": "United Kingdom"},
            ]
        },
    }
}


def test_normalizer_and_version_store_preserve_history_and_bm13_isolation(tmp_path):
    before_bm13 = FROZEN_BM13_PROTOCOLS_PATH.read_bytes() if FROZEN_BM13_PROTOCOLS_PATH.is_file() else b""
    db_path = tmp_path / "live_trials_test.db"
    store = ProtocolVersionStore(db_path=db_path)

    norm_v1 = ProtocolNormalizer.normalize_study(
        SAMPLE_STUDY_JSON,
        source_data_timestamp="2026-12-04T10:00:05",
        raw_response_sha256="a" * 64,
    )
    assert norm_v1["protocol_version"] == "2026-11-15"
    assert len(norm_v1["eligibility"]["inclusion_criteria"]) == 4
    assert len(norm_v1["eligibility"]["exclusion_criteria"]) == 2
    assert store.upsert_protocol(norm_v1) == "inserted"
    # Identical content must NOT spawn duplicate version history
    assert store.upsert_protocol(norm_v1) == "unchanged"
    assert len(store.get_protocol_history("NCT03785249")) == 1

    # Simulated upstream protocol amendment changes content_hash and creates version_seq=2
    amended = json.loads(json.dumps(SAMPLE_STUDY_JSON))
    amended["protocolSection"]["statusModule"]["overallStatus"] = "ACTIVE_NOT_RECRUITING"
    norm_v2 = ProtocolNormalizer.normalize_study(
        amended,
        source_data_timestamp="2026-12-05T10:00:05",
        raw_response_sha256="b" * 64,
    )
    assert store.upsert_protocol(norm_v2) == "updated"
    hist = store.get_protocol_history("NCT03785249")
    assert len(hist) == 2
    assert hist[0]["overall_status"] == "ACTIVE_NOT_RECRUITING"
    assert hist[1]["overall_status"] == "RECRUITING"
    assert len(store.get_criteria("NCT03785249")) == 6

    # Frozen BM-13 research snapshot must remain completely untouched
    if before_bm13:
        assert FROZEN_BM13_PROTOCOLS_PATH.read_bytes() == before_bm13


def test_sync_service_skips_when_data_timestamp_unchanged(tmp_path):
    store = ProtocolVersionStore(db_path=tmp_path / "sync_test.db")
    client = ClinicalTrialsGovClient()

    with patch.object(client, "get_version", return_value={"apiVersion": "2.0.5", "dataTimestamp": "2026-12-04T10:00:05", "raw_sha256": "c" * 64, "checked_at": "2026-12-06T00:00:00Z"}), \
         patch.object(client, "search_studies", return_value={"studies": [SAMPLE_STUDY_JSON], "totalCount": 1, "nextPageToken": None, "raw_page_hashes": ["d" * 64]}):
        svc = TrialSyncService(client=client, store=store)
        r1 = svc.sync(condition="Lung Cancer", force=False)
        assert r1["sync_performed"] is True
        assert r1["counts"]["inserted"] == 1

        # Second call with same timestamp & empty query skips refetch cleanly
        r2 = svc.sync(force=False)
        assert r2["sync_performed"] is False
        assert r2["reason"] == "DATA_TIMESTAMP_UNCHANGED"


def test_tristate_criterion_safety_gate_keeps_missing_ecog_unknown(tmp_path):
    store = ProtocolVersionStore(db_path=tmp_path / "gate_test.db")
    norm = ProtocolNormalizer.normalize_study(SAMPLE_STUDY_JSON, source_data_timestamp="2026-12-04T10:00:05")
    store.upsert_protocol(norm)

    # Second study for NSCLC EGFR L858R to verify hybrid retrieval + allele discrimination
    egfr_study = json.loads(json.dumps(SAMPLE_STUDY_JSON))
    egfr_study["protocolSection"]["identificationModule"].update({
        "nctId": "NCT02296125",
        "briefTitle": "Osimertinib in EGFR L858R Non-Small Cell Lung Cancer",
        "officialTitle": "FLAURA Study of Osimertinib in EGFR-mutated NSCLC",
    })
    egfr_study["protocolSection"]["armsInterventionsModule"]["interventions"] = [{"type": "DRUG", "name": "Osimertinib"}]
    egfr_study["protocolSection"]["eligibilityModule"]["eligibilityCriteria"] = (
        "Inclusion Criteria:\n"
        "* Non-Small Cell Lung Cancer\n"
        "* Documented EGFR L858R mutation\n"
        "* ECOG performance status <= 1\n"
    )
    store.upsert_protocol(ProtocolNormalizer.normalize_study(egfr_study, source_data_timestamp="2026-12-04T10:00:05"))

    # 1. Patient with KRAS G12C, NSCLC, age 62, MISSING ECOG & MISSING labs -> MUST be INDETERMINATE, NOT ELIGIBLE!
    pat_missing_ecog = {
        "cancerType": "nsclc",
        "diagnosis": "Non-Small Cell Lung Cancer",
        "stage": "Stage IV",
        "age": 62,
        "sex": "female",
        "variants": [{"gene": "KRAS", "alteration": "p.Gly12Cys"}],
        "ecog": None,
        "labs": {},
    }
    res_ind = LiveClinicalTrialsIntelligence(store=store).match_patient_live(pat_missing_ecog)
    krystal = next(x for x in res_ind["shortlist"] if x["nct_id"] == "NCT03785249")
    assert krystal["eligibility"] == "INDETERMINATE"
    assert any("ECOG performance status" in u for u in krystal["unknown_criteria"])
    assert krystal["human_review_required"] is True

    # 2. Patient with KRAS G12D -> MUST be INELIGIBLE for KRAS G12C trial
    pat_g12d = dict(pat_missing_ecog, variants=[{"gene": "KRAS", "alteration": "p.Gly12Asp"}], ecog=1,
                    labs={"eGFR": 80.0, "ANC": 2200.0, "bilinear": 0.5, "bilirubin_xULN": 0.6},
                    has_active_cns_metastases=False)
    res_inel = LiveClinicalTrialsIntelligence(store=store).match_patient_live(pat_g12d)
    krystal_inel = next(x for x in res_inel["shortlist"] if x["nct_id"] == "NCT03785249")
    assert krystal_inel["eligibility"] == "INELIGIBLE"
    assert any("allele mismatch" in u.lower() for u in krystal_inel["unmet_criteria"])

    # 3. Complete KRAS G12C patient with ECOG 1 & adequate labs -> ELIGIBLE with RECRUITING status
    pat_full = dict(pat_g12d, variants=[{"gene": "KRAS", "alteration": "p.Gly12Cys"}])
    res_ok = LiveClinicalTrialsIntelligence(store=store).match_patient_live(pat_full)
    krystal_ok = next(x for x in res_ok["shortlist"] if x["nct_id"] == "NCT03785249")
    assert krystal_ok["eligibility"] == "ELIGIBLE"
    assert krystal_ok["recruitment_eligible"] is True
    assert krystal_ok["source_url"] == "https://clinicaltrials.gov/study/NCT03785249"

    # 4. Geographic filtering separates local vs national
    res_uk = TrialSearchService.search(
        store.list_protocols(), pat_full, filters={"country": "United Kingdom"}, use_dense_model=False, use_cross_encoder=False
    )
    assert any(c["nct_id"] == "NCT03785249" for c in res_uk["candidates"])
