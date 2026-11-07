"""
backend/python/compute/tumor_intelligence/cancer_registry.py

Service layer for the per-cancer specialists. If a cancer has no trained specialist, training starts
in a background thread (fetching data as needed) and callers receive a "training" status to poll.
"""

from __future__ import annotations

import json
import threading
from bisect import bisect_right
from functools import lru_cache
from typing import Dict, List, Optional

import joblib
import numpy as np
import pandas as pd

from backend.python.compute.tumor_intelligence.cancer_catalog import CANCERS, get_cancer
from backend.python.compute.tumor_intelligence.cancer_router import (
    GATE_MIN_PROBABILITY,
    router_path,
    train_router,
    type_probabilities,
)
from backend.python.compute.tumor_intelligence.cancer_trainer import (
    gene_table_path,
    specialist_path,
    summary_path,
    train_cancer,
)
from backend.python.compute.tumor_intelligence.external_validation import clinical_risk, external_status_path
from backend.python.compute.tumor_intelligence.genomic_data import clinical_table, load_outcomes
from backend.python.compute.tumor_intelligence.malignancy_model import _call
from backend.python.compute.tumor_intelligence.star_input import (
    FORMATS,
    RSEM,
    STAR_INPUT_NOTICE,
    STAR_TPM,
    declared_probability,
    familiarity,
    load_typer,
    to_model_genes,
    type_probabilities_star,
    typer_validation,
)
from backend.python.compute.tumor_intelligence.tissue_calibration import (
    TEST_METRICS_PATH,
    TISSUE_DIR,
    score_expression,
    validation_status,
)

RESEARCH_NOTICE = "Research use only. Not a diagnosis, a prognosis for an individual or a treatment recommendation."
INPUT_NOTICE = "Expression must be log2(normalized RSEM + 1), matching TCGA. Other pipelines need harmonizing first."
GENE_NOTICE = "Gene flags are research hypotheses from one data source, not treatment targets."
MIN_GENE_COVERAGE = 0.9
MAX_GENE_MATCHES = 25
ROUTER_CODE = "ROUTER"
GENOMIC_RISK_RETIRED = ("A genomic risk model was retired for this cancer because no genomic model replicated in an outside test. "
                        "This result uses clinical variables only.")


def _clean(value):
    if isinstance(value, float) and not np.isfinite(value):
        return None
    if isinstance(value, np.generic):
        return _clean(value.item())
    return value


def external_status(code: str) -> Dict:
    """Results from cohorts outside TCGA. Models were tuned after the first run, so both runs are shown."""
    path = external_status_path()
    if not path.is_file():
        return {"tested": False}
    status = json.loads(path.read_text(encoding="utf-8"))
    if code not in status["cancers"]:
        return {"tested": False, "notice": status["notice"]}
    return {"tested": True, "notice": status["notice"], **status["cancers"][code]}


@lru_cache(maxsize=4)
def _load_specialist(code: str) -> Dict:
    return joblib.load(specialist_path(code))


@lru_cache(maxsize=1)
def _load_router() -> Dict:
    return joblib.load(router_path())


@lru_cache(maxsize=1)
def _load_tissue_v2() -> Optional[Dict]:
    """The models that passed their outside test, if they are on this machine. Without them the older models answer."""
    path = TISSUE_DIR / "tissue_models.joblib"
    return joblib.load(path) if path.is_file() else None


@lru_cache(maxsize=1)
def _tissue_test_metrics() -> Optional[Dict]:
    return json.loads(TEST_METRICS_PATH.read_text(encoding="utf-8")) if TEST_METRICS_PATH.is_file() else None


# Cancers whose tissue model failed on metastatic tumors in its outside test, with that test's cohort.
METASTATIC_FAILURES = {"BRCA": "BRCA (CMI-MBC)"}
METASTATIC_STAGE = 4


def metastatic_refusal(code: str, clinical: Dict, payload: Dict) -> Optional[Dict]:
    """
    No tissue call for a metastatic sample of a cancer whose model called many metastatic tumors normal tissue.
    A sample counts as metastatic when stage 4 is given or the sample is marked metastatic.
    """
    cohort = METASTATIC_FAILURES.get(code)
    metrics = _tissue_test_metrics()
    if not cohort or not metrics or cohort not in metrics.get("tumor_only", {}):
        return None
    stage = clinical.get("stage") if isinstance(clinical, dict) else None
    metastatic = str(payload.get("sampleType") or "").lower() in ("metastasis", "metastatic") or (
        isinstance(stage, (int, float)) and stage >= METASTATIC_STAGE)
    if not metastatic:
        return None
    missed = metrics["tumor_only"][cohort]["new"]["tumors_called_normal"]
    return {"status": "refused", "reason": (
        f"No tissue call for metastatic {code}: in its outside test, the model called {missed * 100:.1f}% of metastatic tumors "
        f"({cohort.split('(')[-1].rstrip(')')}) normal tissue.")}


@lru_cache(maxsize=4)
def _clinical_risk_reference(code: str, endpoint: str) -> List[float]:
    """Clinical risk of this cancer's training patients, for ranking a new patient after genomic risk was retired."""
    model = _load_specialist(code)["outcome"]["clinical_model"]
    outcomes = load_outcomes()
    rows = outcomes[outcomes["cancer"] == code].drop_duplicates("patient").set_index("patient")
    usable = rows[pd.to_numeric(rows[endpoint], errors="coerce").notna() & (pd.to_numeric(rows[f"{endpoint}.time"], errors="coerce") > 0)]
    table = clinical_table(get_cancer(code), outcomes).reindex(usable.index)
    return sorted(clinical_risk(model, table).tolist())


@lru_cache(maxsize=4)
def _load_gene_table(code: str) -> pd.DataFrame:
    return pd.read_csv(gene_table_path(code), index_col=0, low_memory=False)


class CancerSpecialistRegistry:
    _lock = threading.Lock()
    _thread: Optional[threading.Thread] = None
    _training_code: Optional[str] = None
    _progress = "idle"
    _errors: Dict[str, str] = {}

    @classmethod
    def _train(cls, code: str) -> None:
        def report(message: str) -> None:
            cls._progress = message

        try:
            if code == ROUTER_CODE:
                train_router(progress=report)
                _load_router.cache_clear()
            else:
                train_cancer(code, progress=report)
            _load_specialist.cache_clear()
            _load_gene_table.cache_clear()
            cls._progress = "idle"
        except Exception as err:
            cls._errors[code] = str(err)
            cls._progress = "failed"

    @classmethod
    def _is_training(cls) -> bool:
        return cls._thread is not None and cls._thread.is_alive()

    @classmethod
    def _ensure_training(cls, code: str) -> Dict:
        """Trains one cancer at a time. A request for another cancer reports what is running and can poll."""
        with cls._lock:
            if code in cls._errors:
                return {"status": "failed", "code": code, "error": cls._errors[code]}
            if not cls._is_training():
                cls._training_code = code
                cls._progress = f"{code}: starting"
                cls._thread = threading.Thread(target=cls._train, args=(code,), daemon=True)
                cls._thread.start()
            return {"status": "training", "code": code, "trainingNow": cls._training_code, "progress": cls._progress}

    @classmethod
    def _ready(cls, code: str) -> bool:
        return summary_path(code).is_file() and not (cls._is_training() and cls._training_code == code)

    @classmethod
    def catalog(cls) -> Dict:
        """Lists all cancers and which of their parts exist. Does not start any training."""
        cancers = []
        for code, cancer in CANCERS.items():
            entry = {"code": code, "name": cancer.name, "status": "ready" if cls._ready(code) else "not_trained"}
            if entry["status"] == "ready":
                summary = json.loads(summary_path(code).read_text(encoding="utf-8"))
                entry["tumorVsNormal"] = summary["tumor_vs_normal"]["status"]
                entry["outcome"] = summary["outcome"]["status"]
                entry["addsToClinical"] = summary["outcome"].get("adds_to_clinical")
                entry["knownDriverCandidates"] = summary["targets"]["counts"]["known_driver_candidates"]
            cancers.append(entry)
        return {"status": "success", "notice": RESEARCH_NOTICE, "cancers": cancers}

    @classmethod
    def detail(cls, code: str) -> Dict:
        cancer = get_cancer(code)
        if not cls._ready(cancer.code):
            return cls._ensure_training(cancer.code)
        summary = json.loads(summary_path(cancer.code).read_text(encoding="utf-8"))
        return {"status": "success", "notice": RESEARCH_NOTICE, "inputNotice": INPUT_NOTICE, "geneNotice": GENE_NOTICE,
                "inputFormats": {RSEM: INPUT_NOTICE, STAR_TPM: STAR_INPUT_NOTICE},
                "externalValidation": external_status(cancer.code), **summary, "tissueModel": cls._tissue_model_note(cancer.code)}

    @staticmethod
    def _tissue_model_note(code: str) -> Dict:
        """Which tissue model answers for this cancer, so the older model's numbers are not read as the current one's."""
        artifact = _load_tissue_v2()
        if artifact and code in artifact["models"]:
            entry = artifact["models"][code]
            return {"version": "v2", "thresholdSource": entry["threshold_source"], "targetRate": artifact["rate"],
                    "validation": validation_status(code, _tissue_test_metrics())}
        return {"version": "v1"}

    @classmethod
    def genes(cls, code: str, query: str) -> Dict:
        """Looks up any gene in this cancer's genome-wide table, exact match first and then by prefix."""
        cancer = get_cancer(code)
        if not cls._ready(cancer.code):
            return cls._ensure_training(cancer.code)
        needle = str(query or "").strip().upper()
        if not needle:
            raise ValueError("A gene name is required.")
        table = _load_gene_table(cancer.code)
        names = table.index.astype(str)
        if needle in table.index:
            matches = [needle]
        else:
            matches = names[names.str.upper().str.startswith(needle)][:MAX_GENE_MATCHES].tolist()
        rows: List[Dict] = []
        for name in matches:
            rows.append({"gene": name, **{k: _clean(v) for k, v in table.loc[name].to_dict().items()}})
        return {"status": "success", "notice": GENE_NOTICE, "code": cancer.code, "genes": rows}

    @staticmethod
    def _expression_vector(artifact: Dict, expression: Dict) -> np.ndarray:
        if not isinstance(expression, dict) or not expression:
            raise ValueError("expression must be an object of gene names and values.")
        reference = artifact["reference"]["map"]
        vector = reference.mean.astype(float).copy()
        known = 0
        for index, gene in enumerate(artifact["genes"]):
            if gene in expression:
                value = float(expression[gene])
                if not np.isfinite(value) or value < 0:
                    raise ValueError(f"Expression for {gene} must be finite and non-negative.")
                vector[index] = value
                known += 1
        coverage = known / len(artifact["genes"])
        if coverage < MIN_GENE_COVERAGE:
            raise ValueError(f"Only {coverage * 100:.1f}% of the model's genes were supplied; at least "
                             f"{MIN_GENE_COVERAGE * 100:.0f}% are required.")
        return vector

    @staticmethod
    def _tissue_call_v2(code: str, expression: Dict) -> Optional[Dict]:
        """The GDC-trained, rank-based model for this cancer, or None if it has none."""
        artifact = _load_tissue_v2()
        if not artifact or code not in artifact["models"]:
            return None
        probability, call, coverage = score_expression(artifact, code, expression)
        if coverage < MIN_GENE_COVERAGE:
            return {"status": "refused", "modelVersion": "v2",
                    "reason": f"Only {coverage * 100:.1f}% of this model's genes were supplied; at least {MIN_GENE_COVERAGE * 100:.0f}% are required."}
        labels = {"BENIGN": "NORMAL_TISSUE", "MALIGNANT": "TUMOR", "INDETERMINATE": "INDETERMINATE"}
        entry = artifact["models"][code]
        return {"status": "success", "modelVersion": "v2", "call": labels[call], "tumorProbability": probability,
                "thresholds": entry["thresholds"], "thresholdSource": entry["threshold_source"], "targetRate": artifact["rate"],
                "validation": validation_status(code, _tissue_test_metrics())}

    @staticmethod
    def _tissue_call(section: Dict, vector: np.ndarray) -> Dict:
        if section["status"] != "trained":
            return {"status": "refused", "reason": section["reason"]}
        model = section["model"]
        logit = model["intercept"] + float(((vector - model["mean"]) / model["std"]) @ model["weights"])
        probability = float(1.0 / (1.0 + np.exp(-logit)))
        call = str(_call(np.array([probability]), model["thresholds"])[0])
        labels = {"BENIGN": "NORMAL_TISSUE", "MALIGNANT": "TUMOR", "INDETERMINATE": "INDETERMINATE"}
        return {"status": "success", "modelVersion": "v1", "call": labels[call], "tumorProbability": probability,
                "metrics": section["metrics"], "validationScheme": section["validation_scheme"],
                "validation": {"status": "older_model", "summary": "This cancer has too few TCGA normals for a new model, so the older model answers.",
                               "warning": "This older model's thresholds did not carry over well in outside tests. See the external results above."}}

    @staticmethod
    def _risk(section: Dict, vector: Optional[np.ndarray], clinical: Dict, mutated: List[str], code: str) -> Dict:
        if section["status"] != "trained":
            return {"status": "refused", "reason": section["reason"]}
        # Where training had chosen genomic features, the clinical model now answers. See outcome_v2.md.
        retired = bool(section["adds_to_clinical"])
        model = section["clinical_model"] if retired else section["model"]
        if vector is None and "gene_weights" in model:
            return {"status": "refused", "reason": "This risk model uses gene expression on the RSEM scale, so it does not run on STAR TPM input."}
        columns = model["clinical_columns"]
        supplied = [c for c in columns if clinical.get(c) is not None]
        if not supplied:
            return {"status": "abstain", "reason": f"At least one of these is required: {', '.join(columns)}."}
        values = np.array([float(clinical[c]) if clinical.get(c) is not None else model["clinical_median"][i]
                           for i, c in enumerate(columns)])
        risk = float(((values - model["clinical_median"]) / model["clinical_std"]) @ model["clinical_beta"])
        if "gene_weights" in model:
            selected = vector[model["gene_index"]]
            risk += float(((selected - model["gene_mean"]) / model["gene_std"]) @ model["gene_weights"])
        if "mutation_genes" in model:
            state = np.array([1.0 if gene in set(mutated) else 0.0 for gene in model["mutation_genes"]])
            risk += float(((state - model["mutation_mean"]) / model["mutation_std"]) @ model["mutation_beta"])
        reference = _clinical_risk_reference(code, section["endpoint"]) if retired else section["risk_reference"].tolist()
        return {
            **({"genomicRetired": True, "notice": GENOMIC_RISK_RETIRED} if retired else {}),
            "status": "success", "endpoint": section["endpoint"],
            "riskPercentile": 100.0 * bisect_right(reference, risk) / len(reference),
            "featureSet": model["feature_set"], "addsToClinical": False,
            "missingClinical": [c for c in columns if c not in supplied],
            "concordance": section["metrics"]["concordance_by_features"]["clinical"] if retired else section["metrics"]["concordance_specialist"],
            "concordanceClinical": section["metrics"]["concordance_by_features"]["clinical"],
            "definition": "Percentile among this cancer's held-out training patients. It ranks patients and is not an absolute probability.",
        }

    @classmethod
    def score(cls, payload: Dict) -> Dict:
        cancer = get_cancer(payload.get("cancerType"))
        form = payload.get("expressionFormat") or RSEM
        if form not in FORMATS:
            raise ValueError(f"expressionFormat must be one of: {', '.join(FORMATS)}.")
        if not cls._ready(cancer.code):
            return cls._ensure_training(cancer.code)
        if form == STAR_TPM:
            return cls._score_star(cancer, payload)
        if not router_path().is_file() or (cls._is_training() and cls._training_code == ROUTER_CODE):
            return cls._ensure_training(ROUTER_CODE)
        artifact = _load_specialist(cancer.code)
        vector = cls._expression_vector(artifact, payload.get("expression"))
        residual = float(artifact["reference"]["map"].residual(vector[None, :].astype(np.float32))[0])
        limit = float(artifact["reference"]["limit"])
        base = {"notice": RESEARCH_NOTICE, "inputNotice": INPUT_NOTICE, "code": cancer.code, "name": cancer.name,
                "familiarity": {"residual": residual, "limit": limit}, "externalValidation": external_status(cancer.code)}
        probabilities = type_probabilities(_load_router(), payload["expression"])
        likely = sorted(probabilities, key=probabilities.get, reverse=True)[:3]
        base["typeCheck"] = {"declaredProbability": declared_probability(probabilities, cancer.code), "minimum": GATE_MIN_PROBABILITY,
                             "mostLikely": [{"code": c, "probability": probabilities[c]} for c in likely]}
        if declared_probability(probabilities, cancer.code) < GATE_MIN_PROBABILITY:
            return {**base, "status": "out_of_scope",
                    "reason": f"This sample does not look like {cancer.code}, so this specialist gives no result. "
                              f"Most similar: {', '.join(likely)}."}
        if residual > limit:
            return {**base, "status": "out_of_scope",
                    "reason": f"This sample is unlike the {cancer.code} training tissue, so this specialist gives no result."}
        clinical = payload.get("clinical") or {}
        mutated = payload.get("mutatedGenes") or []
        if not isinstance(clinical, dict) or not isinstance(mutated, list):
            raise ValueError("clinical must be an object and mutatedGenes must be a list.")
        return {**base, "status": "success",
                "tumorVsNormal": metastatic_refusal(cancer.code, clinical, payload)
                or cls._tissue_call_v2(cancer.code, payload["expression"]) or cls._tissue_call(artifact["tumor_vs_normal"], vector),
                "outcomeRisk": cls._risk(artifact["outcome"], vector, clinical, [str(g) for g in mutated], cancer.code)}

    @staticmethod
    def _clinical_inputs(payload: Dict):
        clinical = payload.get("clinical") or {}
        mutated = payload.get("mutatedGenes") or []
        if not isinstance(clinical, dict) or not isinstance(mutated, list):
            raise ValueError("clinical must be an object and mutatedGenes must be a list.")
        return clinical, [str(g) for g in mutated]

    @classmethod
    def _score_star(cls, cancer, payload: Dict) -> Dict:
        """
        GDC STAR input. The newer type model checks the declared cancer and the newer tissue model makes the call.
        A sample unlike the type model's training tumors gets no result. The older tissue models and any gene-based
        risk were built on RSEM, so they do not run.
        """
        typer = load_typer()
        if typer is None:
            return {"status": "unavailable", "code": cancer.code,
                    "reason": "The cancer type model for STAR TPM input is not on this machine. Run scripts/train_cancer_typer.py, or use RSEM input."}
        values = to_model_genes(payload.get("expression"), typer["genes"])
        probabilities, coverage = type_probabilities_star(typer, values)
        if coverage < MIN_GENE_COVERAGE:
            raise ValueError(f"Only {coverage * 100:.1f}% of the model's genes were supplied; at least "
                             f"{MIN_GENE_COVERAGE * 100:.0f}% are required.")
        likely = sorted(probabilities, key=probabilities.get, reverse=True)[:3]
        base = {"notice": RESEARCH_NOTICE, "inputNotice": STAR_INPUT_NOTICE, "expressionFormat": STAR_TPM,
                "code": cancer.code, "name": cancer.name, "externalValidation": external_status(cancer.code),
                "familiarity": familiarity(typer, values),
                "typeCheck": {"model": "newer type model", "declaredProbability": declared_probability(probabilities, cancer.code), "minimum": GATE_MIN_PROBABILITY,
                              "mostLikely": [{"code": c, "probability": probabilities[c]} for c in likely],
                              "validation": typer_validation(cancer.code)}}
        if declared_probability(probabilities, cancer.code) < GATE_MIN_PROBABILITY:
            return {**base, "status": "out_of_scope",
                    "reason": f"This sample does not look like {cancer.code}, so this specialist gives no result. "
                              f"Most similar: {', '.join(likely)}."}
        if base["familiarity"]["status"] == "unfamiliar":
            return {**base, "status": "out_of_scope",
                    "reason": "This sample is unlike the tumors the type model learned from, so this specialist gives no result. "
                              + base["familiarity"]["evidence"]}
        clinical, mutated = cls._clinical_inputs(payload)
        tissue = metastatic_refusal(cancer.code, clinical, payload) or cls._tissue_call_v2(cancer.code, values) or {
            "status": "refused", "reason": f"{cancer.code} has no tissue model for STAR TPM input. Its older model was trained on RSEM values, so it does not run."}
        return {**base, "status": "success", "tumorVsNormal": tissue,
                "outcomeRisk": cls._risk(_load_specialist(cancer.code)["outcome"], None, clinical, mutated, cancer.code)}
