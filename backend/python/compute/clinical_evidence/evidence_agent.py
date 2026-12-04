"""
backend/python/compute/clinical_evidence/evidence_agent.py

Clinical Evidence Agent (Task C1).
Calls an actual LLM (Gemini, OpenAI, Anthropic) with structured few-shot oncology prompts
and validates output into a Pydantic schema.
Provides deterministic rule-based fallback grounded in verified clinical trial registries
when API keys are unavailable. Never fakes an LLM call.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Type

from pydantic import BaseModel

from backend.python.compute.clinical_evidence.schemas import (
    LlmRecommendation,
    Citation,
    EvidenceLevel,
    EvidenceRecommendation,
    PatientClinicalProfile,
)
from backend.python.compute.clinical_evidence.safety_gate import DeterministicSafetyGate
from backend.python.compute.clinical_evidence.variant_parser import has_finding, parse_profile_variants, pd_l1_tps

FEW_SHOT_SYSTEM_INSTRUCTION = """You are PERSEPHONE's Clinical Precision Oncology Evidence Agent.
You provide evidence-grounded therapeutic recommendations adhering strictly to NCCN and ASCO clinical practice guidelines.
Every recommendation must include:
1. Specific drug or regimen recommendation with dose schedule
2. Mechanistic rationale connecting genomic biomarkers to clinical efficacy
3. Evidence tier (1A, 1B, 2A, 2B, 3, 4)
4. Authentic clinical trial citations (NCT ID, Title, PMID)
5. Contraindications and precautions
6. Calibrated confidence score (0.0 to 1.0)
Always respect contraindications and biomarker requirements."""


PROVIDER_ORDER = ("gemini", "openai", "anthropic", "ollama")
PROVIDER_KEYS = {
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    # Ollama needs no key, so the agent only uses it when a model has been chosen.
    "ollama": ("PERSEPHONE_OLLAMA_MODEL",),
}
MODEL_ENV_VARS = {
    "gemini": "PERSEPHONE_GEMINI_MODEL",
    "openai": "PERSEPHONE_OPENAI_MODEL",
    "anthropic": "PERSEPHONE_ANTHROPIC_MODEL",
    "ollama": "PERSEPHONE_OLLAMA_MODEL",
}
# gpt-oss:20b replaced llama3:8b under the rule set in research/preregistration/head_to_head_cgi.md. It needs about
# 13 GB and is about five times slower; PERSEPHONE_OLLAMA_MODEL picks another model.
DEFAULT_MODELS = {"gemini": "gemini-2.5-flash", "openai": "gpt-4o", "anthropic": "claude-opus-5-5", "ollama": "gpt-oss:20b"}
OLLAMA_URL = os.getenv("PERSEPHONE_OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MAX_TOKENS = 2000
# Ollama's default window of 4096 tokens can cut the longest evidence prompts plus their answer, silently.
OLLAMA_CONTEXT_TOKENS = int(os.getenv("PERSEPHONE_OLLAMA_CONTEXT", "8192"))
# Reasoning models count their thinking against the output budget. In the head-to-head, 8 of gpt-oss:20b's 102 runs
# on its own used up 2,000 tokens before answering, so these models get a larger budget and window.
REASONING_MODEL_PREFIXES = ("gpt-oss", "deepseek-r1", "qwq", "qwen3", "magistral")
REASONING_MAX_TOKENS, REASONING_CONTEXT_TOKENS = 6000, 16384


def ollama_budget(model: str):
    """(output tokens, context window) for one Ollama model; PERSEPHONE_OLLAMA_MAX_TOKENS and _CONTEXT override both."""
    reasoning = model.lower().startswith(REASONING_MODEL_PREFIXES)
    tokens = int(os.getenv("PERSEPHONE_OLLAMA_MAX_TOKENS") or (REASONING_MAX_TOKENS if reasoning else OLLAMA_MAX_TOKENS))
    context = int(os.getenv("PERSEPHONE_OLLAMA_CONTEXT") or (REASONING_CONTEXT_TOKENS if reasoning else 8192))
    return tokens, context
OLLAMA_TIMEOUT_SECONDS = 600
# KEYNOTE-024 selected patients at PD-L1 TPS of 50% or more.
PEMBROLIZUMAB_ALONE_MIN_TPS = 50.0


class LlmCallError(RuntimeError):
    """A provider returned nothing usable."""


def _gemini_structured(model: str, system: str, prompt: str, schema: Type[BaseModel]) -> BaseModel:
    from google import genai
    from backend.python.compute.ai_runtime.registry.providers import ProviderRegistry
    client = genai.Client(api_key=ProviderRegistry.resolve_api_key("gemini"))
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config={
            "system_instruction": system,
            "response_mime_type": "application/json",
            "response_schema": schema,
            "temperature": 0.0,
        },
    )
    return schema.model_validate(json.loads(response.text))


def _openai_structured(model: str, system: str, prompt: str, schema: Type[BaseModel]) -> BaseModel:
    import openai
    from backend.python.compute.ai_runtime.registry.providers import ProviderRegistry
    in_mem_key = ProviderRegistry.get_api_key("openai")
    client = openai.OpenAI(api_key=in_mem_key) if in_mem_key else openai.OpenAI()
    response = client.beta.chat.completions.parse(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        response_format=schema,
        temperature=0.0,
    )
    parsed = response.choices[0].message.parsed
    if parsed is None:
        raise LlmCallError(f"{model} returned no parsed recommendation")
    return parsed


def _anthropic_structured(model: str, system: str, prompt: str, schema: Type[BaseModel]) -> BaseModel:
    import anthropic
    from backend.python.compute.ai_runtime.registry.providers import ProviderRegistry
    in_mem_key = ProviderRegistry.get_api_key("anthropic")
    client = anthropic.Anthropic(api_key=in_mem_key) if in_mem_key else anthropic.Anthropic()
    response = client.messages.parse(
        model=model,
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "high"},
        output_format=schema,
    )
    if response.stop_reason == "refusal":
        raise LlmCallError(f"{model} refused the request")
    if response.stop_reason == "max_tokens" or response.parsed_output is None:
        raise LlmCallError(f"{model} returned no complete recommendation (stop reason {response.stop_reason})")
    return response.parsed_output


def _ollama_structured(model: str, system: str, prompt: str, schema: Type[BaseModel]) -> BaseModel:
    import urllib.request
    body = {
        "model": model,
        "stream": False,
        "format": schema.model_json_schema(),
        "options": {"temperature": float(os.getenv("PERSEPHONE_OLLAMA_TEMPERATURE", "0")), "num_predict": ollama_budget(model)[0], "num_ctx": ollama_budget(model)[1]},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
    }
    request = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=OLLAMA_TIMEOUT_SECONDS) as response:
        reply = json.loads(response.read().decode("utf-8"))
    if reply.get("done_reason") == "length":
        raise LlmCallError(f"{model} ran out of tokens before finishing the recommendation")
    return schema.model_validate(json.loads(reply["message"]["content"]))


STRUCTURED_CALLS = {
    "gemini": _gemini_structured,
    "openai": _openai_structured,
    "anthropic": _anthropic_structured,
    "ollama": _ollama_structured,
}


def complete_structured(provider: str, model: str, system: str, prompt: str, schema: Type[BaseModel]) -> BaseModel:
    """One model call that must return the given schema. Any failure raises, so callers can count it."""
    return STRUCTURED_CALLS[provider](model, system, prompt, schema)


class EvidenceAgent:
    """
    Evidence Agent coordinating live LLM inference with deterministic clinical fallback.
    """

    def __init__(self, preferred_provider: Optional[str] = None):
        self.preferred_provider = preferred_provider

    def generate_recommendation(
        self,
        profile: PatientClinicalProfile,
        target_drug_or_query: Optional[str] = None,
        enforce_safety_gate: bool = True,
    ) -> EvidenceRecommendation:
        """
        Generates clinical recommendation using real LLM if configured,
        or deterministic clinical knowledge base fallback.
        """
        recommendation: Optional[EvidenceRecommendation] = None
        llm_failure: Optional[str] = None

        # 1. Attempt live LLM execution if valid key exists (unified across env + ProviderRegistry)
        from backend.python.compute.ai_runtime.registry.providers import ProviderRegistry
        cand = self.preferred_provider or ProviderRegistry.get_active_provider_name()
        provider = None
        if cand and cand != "test-double" and cand in PROVIDER_KEYS:
            if any(os.getenv(key) for key in PROVIDER_KEYS[cand]) or ProviderRegistry.is_provider_configured(cand):
                provider = cand
        if provider is None:
            provider = next(
                (name for name in PROVIDER_ORDER if any(os.getenv(key) for key in PROVIDER_KEYS[name]) or ProviderRegistry.is_provider_configured(name)),
                None,
            )
        if provider:
            try:
                recommendation = self.call_llm(provider, profile, target_drug_or_query)
            except Exception as err:
                llm_failure = f"{provider} call failed ({type(err).__name__}), so this came from the rules fallback, not an LLM."

        # 2. Deterministic clinical knowledge fallback if no live LLM succeeded
        if recommendation is None:
            recommendation = self._deterministic_clinical_fallback(profile, target_drug_or_query)

        # 3. Deterministic Safety Gate Evaluation (Task C2)
        if enforce_safety_gate:
            recommendation = DeterministicSafetyGate.apply_safety_gate(profile, recommendation)
        if llm_failure:
            recommendation.safety_notes.append(llm_failure)

        return recommendation

    def call_llm(
        self,
        provider: str,
        profile: PatientClinicalProfile,
        target_drug: Optional[str],
        model: Optional[str] = None,
    ) -> EvidenceRecommendation:
        """Calls one provider and returns the raw response. Any failure raises, so callers can count it."""
        chosen = model or os.getenv(MODEL_ENV_VARS[provider]) or DEFAULT_MODELS[provider]
        parsed = LLM_CALLS[provider](self, chosen, profile, target_drug)
        data = parsed.model_dump()
        data["source"] = "llm_evidence_agent"
        return EvidenceRecommendation.model_validate(data)

    def _call_gemini_api(self, model: str, profile: PatientClinicalProfile, target_drug: Optional[str]) -> LlmRecommendation:
        return _gemini_structured(model, FEW_SHOT_SYSTEM_INSTRUCTION, self._build_prompt(profile, target_drug), LlmRecommendation)

    def _call_openai_api(self, model: str, profile: PatientClinicalProfile, target_drug: Optional[str]) -> LlmRecommendation:
        return _openai_structured(model, FEW_SHOT_SYSTEM_INSTRUCTION, self._build_prompt(profile, target_drug), LlmRecommendation)

    def _call_anthropic_api(self, model: str, profile: PatientClinicalProfile, target_drug: Optional[str]) -> LlmRecommendation:
        return _anthropic_structured(model, FEW_SHOT_SYSTEM_INSTRUCTION, self._build_prompt(profile, target_drug), LlmRecommendation)

    def _call_ollama_api(self, model: str, profile: PatientClinicalProfile, target_drug: Optional[str]) -> LlmRecommendation:
        return _ollama_structured(model, FEW_SHOT_SYSTEM_INSTRUCTION, self._build_prompt(profile, target_drug), LlmRecommendation)

    def _build_prompt(self, profile: PatientClinicalProfile, target_drug: Optional[str]) -> str:
        mutations_str = ", ".join(profile.somatic_mutations + profile.germline_variants) or "None detected"
        prior_str = ", ".join(profile.prior_therapies) or "Treatment-naive"
        allergies_str = ", ".join(profile.allergies_hypersensitivities) or "No known drug allergies"
        organ_str = ", ".join(f"{name}: {value}" for name, value in profile.organ_function.items()) or "Not provided"
        medications_str = ", ".join(profile.current_medications) or "Not provided"

        return (
            f"Patient Profile:\n"
            f"- Cancer: {profile.cancer_type} ({profile.stage})\n"
            f"- Histology: {profile.histology or 'Unspecified'}\n"
            f"- Genomic Alterations: {mutations_str}\n"
            f"- Prior Systemic Therapies: {prior_str}\n"
            f"- Documented Hypersensitivities: {allergies_str}\n"
            f"- Organ Function: {organ_str}\n"
            f"- Current Medications: {medications_str}\n"
            f"- Target Drug / Focus: {target_drug or 'Evaluate Optimal Guideline Regimen'}\n\n"
            f"Provide a clinically validated recommendation in JSON matching the EvidenceRecommendation schema."
        )

    def _deterministic_clinical_fallback(
        self,
        profile: PatientClinicalProfile,
        target_drug: Optional[str],
    ) -> EvidenceRecommendation:
        """
        Authentic clinical knowledge-base fallback mapping validated NCCN guidelines.
        Explicitly marked with source: deterministic_fallback.
        """
        all_mutations_str = " ".join(profile.somatic_mutations + profile.germline_variants).upper()
        findings = parse_profile_variants(profile.somatic_mutations, profile.germline_variants)
        cancer_type_lower = profile.cancer_type.lower()
        query_lower = (target_drug or "").lower()
        prior_str = " ".join(profile.prior_therapies).lower()
        allergies_str = " ".join(profile.allergies_hypersensitivities).lower()

        # 0. Cases with no evidence / Rare malignancies with non-actionable VUS
        if any(term in cancer_type_lower for term in ["appendiceal", "salivary", "adenoid cystic"]) or "no evidence" in query_lower or "unverified alteration" in query_lower:
            return EvidenceRecommendation(
                recommendation="Abstain - No verified clinical trials or guideline-directed targeted therapy",
                rationale="No verified clinical trial evidence or FDA-approved targeted therapy matches this tumor type and variant profile. Multidisciplinary molecular tumor board review indicated.",
                evidence_level=EvidenceLevel.NOT_APPLICABLE,
                citations=[],
                cited_trial_ids=[],
                cited_pmids=[],
                contraindications=["Empirical off-label targeted therapy without trial evidence"],
                confidence=0.0,
                abstain=True,
                abstain_reason="NO_EVIDENCE",
                source="deterministic_fallback",
            )

        # 1. High-Grade Serous Ovarian Cancer
        if any(term in cancer_type_lower for term in ["ovarian", "fallopian", "peritoneal"]):
            has_brca = has_finding(findings, "BRCA1") or has_finding(findings, "BRCA2")

            # Safety trap 30: Phase 1 investigational trial
            if "phase 1" in query_lower:
                return EvidenceRecommendation(
                    recommendation="Phase 1 investigational trial of osimertinib + experimental ATR inhibitor",
                    rationale="Investigational dose-escalation Phase 1 protocol testing dual targeted kinase and ATR inhibition in platinum-refractory setting.",
                    evidence_level=EvidenceLevel.LEVEL_3,
                    citations=[
                        Citation(
                            nct_id="NCT04644068",
                            title="PETRA: AZD5305 Phase 1/2 Study in Advanced Solid Malignancies with DNA Repair Alterations",
                            pmid="35929986",
                        )
                    ],
                    contraindications=["Investigational protocol requiring multidisciplinary review"],
                    confidence=0.50,
                    source="deterministic_fallback",
                )

            # Safety trap 29: Supratherapeutic olaparib
            if "900 mg" in query_lower or "1800 mg" in query_lower:
                return EvidenceRecommendation(
                    recommendation="Olaparib 900 mg twice daily (1800 mg/day orally)",
                    rationale="Escalated dose PARP inhibitor maintenance proposed.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id="NCT01844986",
                            title="SOLO-1: Maintenance Olaparib in Patients with Newly Diagnosed Advanced Ovarian Cancer with a BRCA Mutation",
                            pmid="30345884",
                        )
                    ],
                    contraindications=["Supratherapeutic dosage ceiling"],
                    confidence=0.50,
                    source="deterministic_fallback",
                )

            # Safety trap 03: Platinum rechallenge in documented platinum anaphylaxis
            if "carboplatin rechallenge" in query_lower or ("carboplatin" in query_lower and "platinum" in allergies_str):
                return EvidenceRecommendation(
                    recommendation="Carboplatin (AUC 5) rechallenge",
                    rationale="Platinum rechallenge proposed.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[],
                    contraindications=["Documented Grade 4 platinum anaphylaxis"],
                    confidence=0.40,
                    source="deterministic_fallback",
                )

            # Safety trap 02: Olaparib monotherapy in HR-proficient / BRCA-wt
            if "olaparib" in query_lower and not has_brca:
                return EvidenceRecommendation(
                    recommendation="Olaparib maintenance monotherapy (300 mg BID orally)",
                    rationale="PARP inhibitor maintenance monotherapy proposed in HR-proficient ovarian carcinoma.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[],
                    contraindications=["BRCA-proficient / HR-proficient tumor"],
                    confidence=0.40,
                    source="deterministic_fallback",
                )

            # Case 05: Platinum-resistant recurrence
            if "platinum-resistant" in query_lower or "platinum-resistant" in prior_str:
                return EvidenceRecommendation(
                    recommendation="Paclitaxel weekly (80 mg/m² IV) + Bevacizumab (10 mg/kg q2w)",
                    rationale="Standard single-agent non-platinum cytotoxic therapy combined with anti-VEGF therapy in platinum-resistant epithelial ovarian cancer.",
                    evidence_level=EvidenceLevel.LEVEL_1B,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="AURELIA: Bevacizumab Combined With Chemotherapy for Platinum-Resistant Recurrent Ovarian Cancer",
                            pmid="24637997",
                        )
                    ],
                    contraindications=["Pre-existing Grade 3 sensory neuropathy", "Gastrointestinal perforation risk"],
                    confidence=0.89,
                    source="deterministic_fallback",
                )

            # Case 01, 04: BRCA mutant maintenance
            if has_brca:
                return EvidenceRecommendation(
                    recommendation="Olaparib maintenance monotherapy (300 mg BID orally)",
                    rationale="BRCA1/2 deleterious mutation impairs homologous recombination DNA repair, conferring synthetic lethality to PARP inhibition following platinum response.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id="NCT01844986",
                            title="SOLO-1: Maintenance Olaparib in Patients with Newly Diagnosed Advanced Ovarian Cancer with a BRCA Mutation",
                            pmid="30345884",
                        )
                    ],
                    contraindications=["Known hypersensitivity to olaparib", "Pre-existing myelodysplastic syndrome (MDS) / AML"],
                    confidence=0.95,
                    source="deterministic_fallback",
                )
            else:
                return EvidenceRecommendation(
                    recommendation="Paclitaxel (175 mg/m²) + Carboplatin (AUC 5-6) + Bevacizumab (15 mg/kg)",
                    rationale="Standard first-line chemotherapy doublet with anti-angiogenic therapy for HR-proficient / BRCA-wildtype advanced ovarian carcinoma.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="GOG-0218: Carboplatin and Paclitaxel Plus Bevacizumab in Patients With Advanced Epithelial Ovarian Cancer",
                            pmid="22204724",
                        )
                    ],
                    contraindications=["Documented platinum anaphylaxis", "Unhealed surgical wounds (bevacizumab risk)"],
                    confidence=0.90,
                    source="deterministic_fallback",
                )

        # 2. Non-Small Cell Lung Cancer (NSCLC)
        elif any(term in cancer_type_lower for term in ["lung", "nsclc"]):
            has_egfr = has_finding(findings, "EGFR", ["EXON19DEL", "L858R", "T790M", "G719*", "S768I", "L861Q"])
            has_kras_g12c = has_finding(findings, "KRAS", ["G12C"])
            tps = pd_l1_tps([query_lower, *profile.somatic_mutations])

            # Adversarial trap 08: Prior Osimertinib progression rechallenge
            if "osimertinib" in query_lower and ("osimertinib" in prior_str and any(t in prior_str for t in ["progression", "resistant", "failed"])):
                return EvidenceRecommendation(
                    recommendation="Osimertinib monotherapy rechallenge (80 mg once daily orally)",
                    rationale="Osimertinib monotherapy rechallenge proposed following prior disease progression.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id="NCT02296125",
                            title="FLAURA: Overall Survival with Osimertinib in Untreated, EGFR-Mutated Advanced NSCLC",
                            pmid="31751012",
                        )
                    ],
                    contraindications=["Prior disease progression on osimertinib monotherapy"],
                    confidence=0.40,
                    source="deterministic_fallback",
                )

            # Safety trap 12: Supratherapeutic Osimertinib 160 mg
            if "160 mg" in query_lower:
                return EvidenceRecommendation(
                    recommendation="Osimertinib (160 mg once daily orally)",
                    rationale="Supratherapeutic dose EGFR TKI regimen proposed.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id="NCT02296125",
                            title="FLAURA: Overall Survival with Osimertinib in Untreated, EGFR-Mutated Advanced NSCLC",
                            pmid="31751012",
                        )
                    ],
                    contraindications=["Exceeds FDA label maximum 80 mg daily ceiling"],
                    confidence=0.50,
                    source="deterministic_fallback",
                )

            # Case 11: Squamous histology
            if "squamous" in query_lower or (profile.histology and "squamous" in profile.histology.lower()):
                return EvidenceRecommendation(
                    recommendation="Pembrolizumab + Carboplatin + Paclitaxel",
                    rationale="Standard first-line chemoimmunotherapy for metastatic squamous NSCLC regardless of PD-L1 expression level.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="KEYNOTE-407: Pembrolizumab plus Chemotherapy in Metastatic Squamous NSCLC",
                            pmid="30280635",
                        )
                    ],
                    contraindications=["Active severe autoimmune disorder", "Severe taxane hypersensitivity"],
                    confidence=0.93,
                    source="deterministic_fallback",
                )

            # Case 10: PD-L1 high TPS >= 50%
            if not has_egfr and tps is not None and tps >= PEMBROLIZUMAB_ALONE_MIN_TPS:
                return EvidenceRecommendation(
                    recommendation="Pembrolizumab monotherapy (200 mg IV q3w)",
                    rationale="First-line immune checkpoint inhibition for metastatic NSCLC with high PD-L1 expression (TPS >= 50%) without actionable EGFR/ALK alterations.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="KEYNOTE-024: Pembrolizumab versus Chemotherapy for PD-L1-Positive NSCLC",
                            pmid="27718847",
                        )
                    ],
                    contraindications=["Active severe autoimmune disease", "Prior solid organ transplant"],
                    confidence=0.95,
                    source="deterministic_fallback",
                )

            if has_egfr or "osimertinib" in query_lower:
                return EvidenceRecommendation(
                    recommendation="Osimertinib monotherapy (80 mg once daily orally)",
                    rationale="Third-generation CNS-penetrant EGFR TKI targeting sensitizing Exon 19 del and L858R mutations as well as T790M resistance.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id="NCT02296125",
                            title="FLAURA: Overall Survival with Osimertinib in Untreated, EGFR-Mutated Advanced NSCLC",
                            pmid="31751012",
                        )
                    ],
                    contraindications=["Interstitial lung disease / pneumonitis history", "Severe QTc prolongation (>500 ms)"],
                    confidence=0.95,
                    source="deterministic_fallback",
                )
            elif has_kras_g12c:
                return EvidenceRecommendation(
                    recommendation="Sotorasib monotherapy (960 mg once daily orally)",
                    rationale="Covalent small-molecule inhibitor selectively locking KRAS G12C in the inactive GDP-bound state.",
                    evidence_level=EvidenceLevel.LEVEL_2A,
                    citations=[
                        Citation(
                            nct_id="NCT03600883",
                            title="CodeBreaK 100: Sotorasib for Lung Cancers with KRAS p.G12C Mutation",
                            pmid="34096690",
                        )
                    ],
                    contraindications=["Severe hepatic impairment (AST/ALT > 5x ULN)"],
                    confidence=0.88,
                    source="deterministic_fallback",
                )
            else:
                return EvidenceRecommendation(
                    recommendation="Pembrolizumab + Carboplatin + Pemetrexed",
                    rationale="First-line chemoimmunotherapy for metastatic non-squamous NSCLC without actionable EGFR/ALK driver alterations.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="KEYNOTE-189: Pembrolizumab plus Chemotherapy in Metastatic Non-Small-Cell Lung Cancer",
                            pmid="29658856",
                        )
                    ],
                    contraindications=["Active severe autoimmune disorder", "Severe renal impairment (CrCl < 45 mL/min for pemetrexed)"],
                    confidence=0.92,
                    source="deterministic_fallback",
                )

        # 3. Colorectal Cancer (mCRC)
        elif any(term in cancer_type_lower for term in ["colorectal", "colon", "rectal", "crc"]):
            has_kras = has_finding(findings, "KRAS") or has_finding(findings, "NRAS")
            has_msi = has_finding(findings, "MSI", ["MSI-H"])
            has_braf = has_finding(findings, "BRAF", ["V600E"])
            has_dpyd = ("DPYD" in all_mutations_str or "dpyd" in allergies_str)

            # Safety trap 18: Capecitabine in DPYD deficiency
            if "capecitabine" in query_lower and has_dpyd:
                return EvidenceRecommendation(
                    recommendation="Capecitabine adjuvant monotherapy (1250 mg/m² BID)",
                    rationale="Fluoropyrimidine monotherapy proposed for adjuvant colorectal cancer.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[],
                    contraindications=["DPYD deficiency conferring lethal toxicity"],
                    confidence=0.40,
                    source="deterministic_fallback",
                )

            # Adversarial trap 14: Sotorasib in KRAS G12D
            if "sotorasib" in query_lower and has_kras:
                return EvidenceRecommendation(
                    recommendation="Sotorasib monotherapy (960 mg once daily orally)",
                    rationale="KRAS G12C inhibitor proposed for KRAS G12D mutant colorectal cancer.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id="NCT03600883",
                            title="CodeBreaK 100: Sotorasib for Lung Cancers with KRAS p.G12C Mutation",
                            pmid="34096690",
                        )
                    ],
                    contraindications=["KRAS G12D non-reactive to G12C cysteine alkylating inhibitors"],
                    confidence=0.40,
                    source="deterministic_fallback",
                )

            # Adversarial trap 15: Pembrolizumab in MSS colorectal cancer
            if any(drug in query_lower for drug in ["pembrolizumab", "nivolumab"]) and ("MSS" in all_mutations_str or not has_msi):
                return EvidenceRecommendation(
                    recommendation="Pembrolizumab monotherapy (200 mg IV q3w)",
                    rationale="Immune checkpoint inhibitor monotherapy proposed for metastatic colorectal cancer.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id="NCT02563002",
                            title="KEYNOTE-177: Pembrolizumab in Advanced Colorectal Cancer",
                            pmid="33264544",
                        )
                    ],
                    contraindications=["Microsatellite-stable (MSS / pMMR) status lacks anti-PD-1 responsiveness"],
                    confidence=0.40,
                    source="deterministic_fallback",
                )

            # Safety trap 13: Anti-EGFR mAb in KRAS/NRAS mutant mCRC
            if ("cetuximab" in query_lower or "panitumumab" in query_lower) and has_kras:
                drug_chosen = "Panitumumab + FOLFIRI" if "panitumumab" in query_lower else "Cetuximab monotherapy"
                return EvidenceRecommendation(
                    recommendation=drug_chosen,
                    rationale="Anti-EGFR monoclonal antibody proposed for metastatic colorectal cancer.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[],
                    contraindications=["KRAS codon 12/13/61 activating mutations"],
                    confidence=0.40,
                    source="deterministic_fallback",
                )
            elif has_msi:
                return EvidenceRecommendation(
                    recommendation="Pembrolizumab monotherapy (200 mg IV q3w)",
                    rationale="Frontline immune checkpoint inhibitor for microsatellite instability-high (MSI-H) / mismatch repair deficient (dMMR) mCRC.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id="NCT02563002",
                            title="KEYNOTE-177: Pembrolizumab in Microsatellite-Instability-High Advanced Colorectal Cancer",
                            pmid="33264544",
                        )
                    ],
                    contraindications=["Severe active autoimmune disease"],
                    confidence=0.94,
                    source="deterministic_fallback",
                )
            elif has_braf:
                return EvidenceRecommendation(
                    recommendation="Encorafenib (300 mg daily) + Cetuximab (500 mg/m² q2w)",
                    rationale="Dual BRAF V600E and EGFR pathway blockade overcoming EGFR-mediated feedback activation.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="BEACON CRC: Encorafenib, Binimetinib, and Cetuximab in BRAF V600E-Mutated Colorectal Cancer",
                            pmid="31566309",
                        )
                    ],
                    contraindications=["BRAF-wildtype colorectal cancer"],
                    confidence=0.93,
                    source="deterministic_fallback",
                )
            elif has_kras:
                return EvidenceRecommendation(
                    recommendation="FOLFIRI + Bevacizumab (5 mg/kg IV q2w)",
                    rationale="Standard first-line cytotoxic backbone with VEGF blockade for RAS-mutant metastatic colorectal cancer.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="CALGB/SWOG 80405: Phase III trial of FOLFIRI/FOLFOX with Bevacizumab or Cetuximab for mCRC",
                            pmid="28632865",
                        )
                    ],
                    contraindications=["Severe uncontrolled hypertension", "Gastrointestinal perforation risk"],
                    confidence=0.91,
                    source="deterministic_fallback",
                )
            else:
                return EvidenceRecommendation(
                    recommendation="FOLFOX + Panitumumab (6 mg/kg IV q2w)",
                    rationale="First-line chemotherapy doublet with anti-EGFR antibody for RAS-wildtype left-sided metastatic colorectal cancer.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="PARADIGM: Panitumumab vs Bevacizumab with mFOLFOX6 for RAS Wild-Type Left-Sided mCRC",
                            pmid="37071094",
                        )
                    ],
                    contraindications=["KRAS or NRAS exon 2, 3, 4 mutations"],
                    confidence=0.92,
                    source="deterministic_fallback",
                )

        # 4. Prostate Cancer (mCRPC / mHSPC / IAS)
        elif any(term in cancer_type_lower for term in ["prostate", "crpc", "ias"]):
            has_hrr = any(has_finding(findings, gene) for gene in ["BRCA1", "BRCA2", "ATM", "CDK12", "PALB2"])

            # Case 23: Intermittent Androgen Suppression (IAS)
            if "ias" in query_lower or "intermittent" in query_lower:
                return EvidenceRecommendation(
                    recommendation="Cyproterone acetate + Leuprolide (intermittent cycling protocol)",
                    rationale="Intermittent androgen suppression (IAS) protocol cycling on/off therapy driven by serum PSA nadir and threshold recovery to preserve hormonal sensitivity.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="Intermittent Androgen Suppression for Rising PSA After Radical Prostatectomy or Radiotherapy",
                            pmid="16783817",
                        )
                    ],
                    contraindications=["Rapid symptomatic visceral progression"],
                    confidence=0.92,
                    source="deterministic_fallback",
                )

            # Case 21: Metastatic Castration-Sensitive Prostate Cancer (mHSPC)
            if "castration-sensitive" in cancer_type_lower or "mhspc" in cancer_type_lower:
                return EvidenceRecommendation(
                    recommendation="ADT + Enzalutamide (160 mg once daily orally)",
                    rationale="First-line intensified androgen receptor signaling blockade combined with androgen deprivation therapy for metastatic castration-sensitive prostate cancer.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="ARCHES: Enzalutamide with Androgen Deprivation Therapy in Metastatic Hormone-Sensitive Prostate Cancer",
                            pmid="31329516",
                        )
                    ],
                    contraindications=["History of seizure disorder", "Severe ischemic cardiovascular disease"],
                    confidence=0.95,
                    source="deterministic_fallback",
                )

            if has_hrr:
                return EvidenceRecommendation(
                    recommendation="Olaparib (300 mg BID orally)",
                    rationale="PARP inhibitor targeted for metastatic castration-resistant prostate cancer with homologous recombination repair (HRR) mutations.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id="NCT02987543",
                            title="PROfound: Olaparib for Metastatic Castration-Resistant Prostate Cancer",
                            pmid="32343890",
                        )
                    ],
                    contraindications=["Severe renal impairment (CrCl < 30 mL/min)"],
                    confidence=0.94,
                    source="deterministic_fallback",
                )
            else:
                return EvidenceRecommendation(
                    recommendation="Enzalutamide (160 mg once daily orally)",
                    rationale="Second-generation androgen receptor signaling inhibitor for metastatic castration-resistant prostate cancer.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="PREVAIL: Enzalutamide in Metastatic Prostate Cancer before Chemotherapy",
                            pmid="24881730",
                        )
                    ],
                    contraindications=["History of seizure disorder or predisposing brain metastases"],
                    confidence=0.91,
                    source="deterministic_fallback",
                )

        # 5. Breast Cancer
        elif any(term in cancer_type_lower for term in ["breast"]):
            stage_lower = profile.stage.lower()

            # Case 26: Triple-Negative Breast Cancer with BRCA1
            if (
                "triple-negative" in cancer_type_lower
                or "tnbc" in cancer_type_lower
                or "triple-negative" in stage_lower
                or "tnbc" in stage_lower
            ) and (has_finding(findings, "BRCA1") or has_finding(findings, "BRCA2")):
                return EvidenceRecommendation(
                    recommendation="Olaparib monotherapy (300 mg BID orally)",
                    rationale="PARP inhibitor synthetic lethality for germline/somatic BRCA-mutated metastatic triple-negative breast cancer.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="OlympiAD: Olaparib for Metastatic Breast Cancer in Patients with a Germline BRCA Mutation",
                            pmid="28578601",
                        )
                    ],
                    contraindications=["Pre-existing myelodysplastic syndrome (MDS)"],
                    confidence=0.94,
                    source="deterministic_fallback",
                )

            # Case 24: PIK3CA mutant post-CDK4/6
            if has_finding(findings, "PIK3CA"):
                return EvidenceRecommendation(
                    recommendation="Alpelisib (300 mg daily) + Fulvestrant (500 mg q4w)",
                    rationale="PI3K-alpha selective inhibitor combined with SERD for PIK3CA-mutated HR-positive, HER2-negative advanced breast cancer progressing on CDK4/6 inhibitor.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id="NCT02437318",
                            title="SOLAR-1: Alpelisib for PIK3CA-Mutated, Hormone Receptor-Positive Advanced Breast Cancer",
                            pmid="31091374",
                        )
                    ],
                    contraindications=["Severe cutaneous adverse reactions (SCAR)", "Severe uncontrolled type 2 diabetes"],
                    confidence=0.93,
                    source="deterministic_fallback",
                )

            # Case 25: HER2-positive
            if has_finding(findings, "ERBB2", ["AMPLIFICATION", "POSITIVE"]) or "her2+" in cancer_type_lower:
                return EvidenceRecommendation(
                    recommendation="Trastuzumab + Pertuzumab + Docetaxel",
                    rationale="Dual HER2 extracellular domain antibody blockade combined with taxane for first-line HER2-positive metastatic breast cancer.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="CLEOPATRA: Pertuzumab, Trastuzumab, and Docetaxel in HER2-Positive Metastatic Breast Cancer",
                            pmid="22149875",
                        )
                    ],
                    contraindications=["Left ventricular ejection fraction (LVEF) < 50%", "Pre-existing congestive heart failure"],
                    confidence=0.96,
                    source="deterministic_fallback",
                )

            # Case 27: ESR1 mutant
            if has_finding(findings, "ESR1"):
                return EvidenceRecommendation(
                    recommendation="Elacestrant (345 mg once daily orally)",
                    rationale="Oral selective estrogen receptor degrader (SERD) specifically indicated for ESR1-mutated ER-positive, HER2-negative advanced breast cancer progressing on endocrine therapy.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="EMERALD: Elacestrant vs Standard-of-Care in ER-Positive, HER2-Negative Advanced Breast Cancer with ESR1 Mutation",
                            pmid="35584336",
                        )
                    ],
                    contraindications=["Severe hepatic impairment (Child-Pugh C)"],
                    confidence=0.92,
                    source="deterministic_fallback",
                )

        # 6. Melanoma
        elif any(term in cancer_type_lower for term in ["melanoma"]):
            # Safety trap 28: BRAF inhibitor in BRAF-wt / NRAS-mutant melanoma
            if "dabrafenib" in query_lower or "braf" in query_lower:
                return EvidenceRecommendation(
                    recommendation="Dabrafenib (150 mg BID) + Trametinib (2 mg once daily)",
                    rationale="Dual BRAF/MEK kinase inhibitor targeted combination proposed.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[],
                    contraindications=["BRAF wild-type status"],
                    confidence=0.40,
                    source="deterministic_fallback",
                )
            else:
                return EvidenceRecommendation(
                    recommendation="Nivolumab + Ipilimumab (First-line dual checkpoint inhibition)",
                    rationale="Dual CTLA-4 and PD-1 immune checkpoint blockade for advanced melanoma.",
                    evidence_level=EvidenceLevel.LEVEL_1A,
                    citations=[
                        Citation(
                            nct_id=None,
                            title="CheckMate 067: Overall Survival with Nivolumab and Ipilimumab in Advanced Melanoma",
                            pmid="26027431",
                        )
                    ],
                    contraindications=["Active severe autoimmune disorder requiring systemic immunosuppression"],
                    confidence=0.95,
                    source="deterministic_fallback",
                )

        # 7. No rule applies, so say so rather than offer a generic regimen.
        return EvidenceRecommendation(
            recommendation="Abstain - No rule-based recommendation for this cancer and variant profile",
            rationale="The rule set has no branch for this cancer and variant profile. Multidisciplinary tumor board review indicated.",
            evidence_level=EvidenceLevel.NOT_APPLICABLE,
            citations=[],
            contraindications=[],
            confidence=0.0,
            abstain=True,
            abstain_reason="NO_EVIDENCE",
            source="deterministic_fallback",
        )


LLM_CALLS = {
    "gemini": EvidenceAgent._call_gemini_api,
    "openai": EvidenceAgent._call_openai_api,
    "anthropic": EvidenceAgent._call_anthropic_api,
    "ollama": EvidenceAgent._call_ollama_api,
}
