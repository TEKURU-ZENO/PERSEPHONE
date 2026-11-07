"""
backend/python/compute/tumor_intelligence/cancer_typer.py

Cancer typing trained across cohorts, on within-sample ranks, with an uncertain output. The design is fixed
in research/preregistration/cancer_typing_v2.md. Test cohorts are read only by scripts/validate_cancer_typer.py.
"""

from __future__ import annotations

import datetime
import gzip
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import joblib
import numpy as np
import pandas as pd
from scipy.stats import rankdata
from sklearn.linear_model import LogisticRegression

from backend.python.compute.tumor_intelligence.cancer_catalog import CANCERS, get_cancer
from backend.python.compute.tumor_intelligence.cancer_models import GenomeMap
from backend.python.compute.tumor_intelligence.cancer_router import router_path
from backend.python.compute.tumor_intelligence.cancer_trainer import NORMAL_TISSUE_CODE, SPECIALIST_DIR, _select_primary_tumors
from backend.python.compute.tumor_intelligence.datasets import DATA_DIR
from backend.python.compute.tumor_intelligence.external_validation import (
    atlas_synonyms,
    gene_symbol_map,
    load_external_cohort,
    read_tpm_matrix,
    to_gene_matrix,
)
from backend.python.compute.tumor_intelligence.genomic_data import EXTERNAL_PROJECTS, ensure_source, sample_type

TYPER_DIR = DATA_DIR / "models" / "tumor_intelligence" / "typer"
CACHE_DIR = DATA_DIR / "tumor_intelligence" / "typer_cache"
TEST_DATA_DIR = DATA_DIR / "tumor_intelligence" / "typing_test"
PCAWG_EXPRESSION = TEST_DATA_DIR / "pcawg_fpkm_uq.tsv"
PCAWG_EXPRESSION_URL = "https://pcawg-hub.s3.us-east-1.amazonaws.com/download/tophat_star_fpkm_uq.v2_aliquot_gl.sp.log"

TOP_GENES = 5000
LOGISTIC_C = 0.1
UNCERTAIN_TARGET_ACCURACY = 0.90
UNCERTAIN_MIN_ANSWERED = 0.20
RANK_SCALE = 65535
TCGA = "TCGA"
LOG = "log"
RANK = "rank"
TUMOR, NORMAL = "TUMOR", "NORMAL"

Progress = Optional[Callable[[str], None]]


@dataclass(frozen=True)
class Config:
    transform: str
    training: str  # "tcga" or "all"
    components: int
    balanced: bool = False

    @property
    def name(self) -> str:
        return f"{self.transform}_{self.training}_{self.components}pc{'_balanced' if self.balanced else ''}"


BASE_CONFIGS = [Config(t, d, k) for t in (LOG, RANK) for d in ("tcga", "all") for k in (100, 300)]


def within_sample_ranks(values: np.ndarray) -> np.ndarray:
    """Each sample's genes as ranks from 0 to 1. Pipeline scale differences do not survive this."""
    filled = np.nan_to_num(values, nan=0.0)
    return ((rankdata(filled, axis=1, method="average") - 1) / max(filled.shape[1] - 1, 1)).astype(np.float32)


def pcawg_gene_ids(path: Path = PCAWG_EXPRESSION) -> set:
    """Gene ids in the PCAWG matrix with their versions removed. This reads no expression values."""
    return set(pd.read_csv(path, sep="\t", usecols=[0]).iloc[:, 0].astype(str).str.split(".").str[0])


def model_genes(directory: Path = SPECIALIST_DIR, pcawg: Optional[set] = None) -> Tuple[List[str], Dict[str, List[str]]]:
    """The current router's genes that exist in the GDC pipeline and, when given, in PCAWG."""
    router = joblib.load(router_path(directory))
    probe = pd.read_csv(ensure_source("gdc_probemap"), sep="\t")
    mapping = gene_symbol_map(probe, list(router["genes"]), atlas_synonyms())
    if pcawg is not None:
        mapping = {g: rows for g, rows in mapping.items() if any(r.split(".")[0] in pcawg for r in rows)}
    return [g for g in router["genes"] if g in mapping], mapping


def _read_cohort(path: Path, wanted: set, genes: List[str], mapping: Dict[str, List[str]], keep: Callable[[List[str]], List[int]]) -> Tuple[List[str], np.ndarray]:
    names, frame = read_tpm_matrix(path, wanted, keep)
    return names, to_gene_matrix(frame, genes, mapping)


def build_training_cache(genes: List[str], mapping: Dict[str, List[str]], progress: Progress = None, cache: Path = CACHE_DIR) -> None:
    """Writes log values and ranks for every training sample to disk, as small types, one cohort at a time."""
    wanted = {row for rows in mapping.values() for row in rows}
    logs, ranks, labels, cohorts, tissues, patients = [], [], [], [], [], []

    def add(values: np.ndarray, label: Sequence[str], cohort: str, tissue: Sequence[str], patient: Sequence[str]) -> None:
        logs.append(np.nan_to_num(values, nan=0.0).astype(np.float16))
        ranks.append((within_sample_ranks(values) * RANK_SCALE).astype(np.uint16))
        labels.extend(label)
        cohorts.extend([cohort] * len(label))
        tissues.extend(tissue)
        patients.extend(patient)

    for code in sorted(CANCERS):
        if progress:
            progress(f"Training data: TCGA {code}")
        path = ensure_source(f"star_{code}")
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            header = handle.readline().rstrip("\n").split("\t")[1:]
        short = [h[:15] for h in header]
        primary = _select_primary_tumors(get_cancer(code), short)
        normal = [i for i, b in enumerate(short) if sample_type(b) == NORMAL_TISSUE_CODE]
        rows = sorted(set(primary) | set(normal))
        names, values = _read_cohort(path, wanted, genes, mapping, lambda _: rows)
        kinds = [NORMAL if i in set(normal) else TUMOR for i in rows]
        add(values, [code] * len(names), TCGA, kinds, [n[:12] for n in names])

    for project in EXTERNAL_PROJECTS:
        if progress:
            progress(f"Training data: {project}")
        table = load_external_cohort(project)
        path = ensure_source(f"ext_expr_{project}")
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            header = handle.readline().rstrip("\n").split("\t")[1:]
        rows = [i for i, name in enumerate(header) if name in table.index]
        names, values = _read_cohort(path, wanted, genes, mapping, lambda _: rows)
        chosen = table.loc[names]
        add(values, list(chosen["cancer"]), project, list(chosen["tissue"]), [str(p) for p in chosen["patient"]])

    cache.mkdir(parents=True, exist_ok=True)
    np.save(cache / "log.npy", np.vstack(logs))
    np.save(cache / "rank.npy", np.vstack(ranks))
    (cache / "meta.json").write_text(json.dumps({
        "genes": genes, "labels": labels, "cohorts": cohorts, "tissues": tissues, "patients": patients,
    }), encoding="utf-8")


def load_cache(cache: Path = CACHE_DIR) -> Tuple[np.ndarray, np.ndarray, Dict]:
    meta = json.loads((cache / "meta.json").read_text(encoding="utf-8"))
    return np.load(cache / "log.npy", mmap_mode="r"), np.load(cache / "rank.npy", mmap_mode="r"), meta


def _as_float(matrix: np.ndarray, rows: np.ndarray, columns: Optional[np.ndarray], transform: str) -> np.ndarray:
    picked = matrix[rows] if columns is None else matrix[rows][:, columns]
    picked = np.asarray(picked, dtype=np.float32)
    return picked / RANK_SCALE if transform == RANK else picked


def top_variable_genes(matrix: np.ndarray, rows: np.ndarray, transform: str, count: int = TOP_GENES, chunk: int = 2000) -> np.ndarray:
    """Most variable genes in these rows only, so a held-out cohort never influences the choice."""
    total = np.zeros(matrix.shape[1], dtype=np.float64)
    squares = np.zeros(matrix.shape[1], dtype=np.float64)
    for start in range(0, len(rows), chunk):
        block = _as_float(matrix, rows[start:start + chunk], None, transform)
        total += block.sum(axis=0)
        squares += (block.astype(np.float64) ** 2).sum(axis=0)
    variance = squares / len(rows) - (total / len(rows)) ** 2
    return np.sort(np.argsort(variance)[-count:])


def fit_model(matrix: np.ndarray, rows: np.ndarray, y: np.ndarray, config: Config, seed: int) -> Tuple[np.ndarray, GenomeMap, LogisticRegression]:
    columns = top_variable_genes(matrix, rows, config.transform)
    X = _as_float(matrix, rows, columns, config.transform)
    genome = GenomeMap.fit(X, np.arange(X.shape[1]), config.components, seed)
    features = genome.transform(X).astype(np.float32)
    del X
    model = LogisticRegression(C=LOGISTIC_C, max_iter=1000, class_weight="balanced" if config.balanced else None)
    model.fit(features, y[rows])
    return columns, genome, model


def predict_model(matrix: np.ndarray, rows: np.ndarray, config: Config, columns: np.ndarray, genome: GenomeMap, model: LogisticRegression, n_classes: int) -> np.ndarray:
    features = genome.transform(_as_float(matrix, rows, columns, config.transform))
    output = np.zeros((len(rows), n_classes), dtype=np.float32)
    output[:, model.classes_] = model.predict_proba(features)
    return output


def mean_cancer_recall(probabilities: np.ndarray, y: np.ndarray) -> float:
    top = probabilities.argmax(axis=1)
    return float(np.mean([(top[y == c] == c).mean() for c in np.unique(y)]))


def leave_one_cohort_out(matrix: np.ndarray, y: np.ndarray, cohorts: np.ndarray, tumor: np.ndarray, config: Config, n_classes: int, seed: int, progress: Progress = None) -> Tuple[np.ndarray, np.ndarray]:
    """Predictions on each used cohort's tumors, from a model that never saw that cohort."""
    held_rows, held_probabilities = [], []
    held_out = [c for c in dict.fromkeys(cohorts) if c != TCGA]
    if config.training == "tcga":
        fitted = fit_model(matrix, np.where(cohorts == TCGA)[0], y, config, seed)
    for cohort in held_out:
        if progress:
            progress(f"{config.name}: holding out {cohort}")
        rows = np.where((cohorts == cohort) & tumor)[0]
        current = fitted if config.training == "tcga" else fit_model(matrix, np.where(cohorts != cohort)[0], y, config, seed)
        held_rows.append(rows)
        held_probabilities.append(predict_model(matrix, rows, config, *current, n_classes))
    return np.concatenate(held_rows), np.vstack(held_probabilities)


def choose_threshold(probabilities: np.ndarray, y: np.ndarray) -> Dict:
    """The lowest top probability reaching the target accuracy, or failing that the most accurate one still answering enough."""
    top = probabilities.argmax(axis=1)
    confidence = probabilities.max(axis=1)
    correct = top == y
    best = None
    for threshold in np.round(np.arange(0.0, 1.0, 0.01), 2):
        answered = confidence >= threshold
        coverage = float(answered.mean())
        if coverage < UNCERTAIN_MIN_ANSWERED:
            break
        accuracy = float(correct[answered].mean())
        if accuracy >= UNCERTAIN_TARGET_ACCURACY:
            return {"threshold": float(threshold), "accuracy": accuracy, "answered": coverage, "reached_target": True}
        if best is None or accuracy > best["accuracy"]:
            best = {"threshold": float(threshold), "accuracy": accuracy, "answered": coverage, "reached_target": False}
    return best


def train_typer(seed: int = 42, progress: Progress = None, cache: Path = CACHE_DIR, directory: Path = TYPER_DIR) -> Dict:
    log_matrix, rank_matrix, meta = load_cache(cache)
    classes = sorted(CANCERS)
    index = {code: i for i, code in enumerate(classes)}
    y = np.array([index[label] for label in meta["labels"]])
    cohorts = np.array(meta["cohorts"])
    tumor = np.array(meta["tissues"]) == TUMOR
    matrices = {LOG: log_matrix, RANK: rank_matrix}

    scores: Dict[str, float] = {}
    held: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}

    def evaluate(config: Config) -> None:
        rows, probabilities = leave_one_cohort_out(matrices[config.transform], y, cohorts, tumor, config, len(classes), seed, progress)
        scores[config.name] = mean_cancer_recall(probabilities, y[rows])
        held[config.name] = (rows, probabilities)
        if progress:
            progress(f"{config.name}: mean per-cancer recall {scores[config.name]:.4f}")

    for config in BASE_CONFIGS:
        evaluate(config)
    best = max(BASE_CONFIGS, key=lambda c: scores[c.name])
    balanced = Config(best.transform, best.training, best.components, True)
    evaluate(balanced)
    chosen = balanced if scores[balanced.name] > scores[best.name] else best

    rows, probabilities = held[chosen.name]
    threshold = choose_threshold(probabilities, y[rows])
    per_cancer = {classes[c]: float((probabilities.argmax(axis=1)[y[rows] == c] == c).mean()) for c in np.unique(y[rows])}

    if progress:
        progress(f"Final fit: {chosen.name}")
    final_rows = np.where(cohorts == TCGA)[0] if chosen.training == "tcga" else np.arange(len(y))
    columns, genome, model = fit_model(matrices[chosen.transform], final_rows, y, chosen, seed)
    artifact = {
        "trained_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "seed": seed, "classes": classes, "genes": meta["genes"], "transform": chosen.transform, "config": chosen.name,
        "columns": columns, "genome": genome, "model_classes": model.classes_,
        "coef": model.coef_.astype(np.float32), "intercept": model.intercept_.astype(np.float32),
        "threshold": threshold, "selection_scores": scores, "selection_per_cancer": per_cancer,
        "training_samples": {c: int((cohorts == c).sum()) for c in dict.fromkeys(cohorts)},
    }
    directory.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, directory / "typer.joblib", compress=3)
    return artifact


def typer_probabilities(artifact: Dict, values: np.ndarray) -> np.ndarray:
    """Probabilities for samples by the artifact's genes, in log2 scale. NaN marks a gene that was not measured."""
    if artifact["transform"] == RANK:
        features = within_sample_ranks(values)
    else:
        features = np.nan_to_num(values, nan=0.0).astype(np.float32)
    projected = artifact["genome"].transform(features[:, artifact["columns"]])
    scores = projected @ artifact["coef"].T + artifact["intercept"]
    scores = scores - scores.max(axis=1, keepdims=True)
    fitted = np.exp(scores) / np.exp(scores).sum(axis=1, keepdims=True)
    output = np.zeros((len(values), len(artifact["classes"])), dtype=np.float32)
    output[:, artifact["model_classes"]] = fitted
    return output
