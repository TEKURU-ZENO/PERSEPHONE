"""
backend/python/compute/evidence_rag/entailment.py

Checks whether a cited source supports a claim, with a small entailment model
(MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli, MIT license). The quote check shows the words are in the source.
This adds a check that the source says what the claim says. It reads the whole cited passage, up to 512 tokens,
because a quote is often only a fragment such as "hazard ratio for death, 0.63" and the support is elsewhere.

The model runs locally and is never downloaded here: it must already be in the Hugging Face cache. Without it,
the check reports that it could not run rather than passing a claim.
"""

from __future__ import annotations

import os
import threading
from functools import lru_cache
from typing import List, Sequence, Tuple

MODEL_NAME = "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli"
MODEL_REVISION = "6f5cf0a2b59cabb106aca4c287eed12e357e90eb"
MAX_TOKENS = 512
_lock = threading.Lock()


class EntailmentUnavailable(RuntimeError):
    pass


def enabled() -> bool:
    """Off only when PERSEPHONE_ENTAILMENT is 0, as in tests that check other things."""
    return os.getenv("PERSEPHONE_ENTAILMENT", "1") != "0"


@lru_cache(maxsize=1)
def _model():
    try:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
    except ImportError as err:
        raise EntailmentUnavailable(f"transformers is not installed ({err})")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    try:
        tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME, revision=MODEL_REVISION, local_files_only=True)
        model = AutoModelForSequenceClassification.from_pretrained(
            MODEL_NAME, revision=MODEL_REVISION, local_files_only=True, use_safetensors=True).eval()
    except (OSError, ValueError) as err:
        raise EntailmentUnavailable(f"the entailment model is not in the local cache ({type(err).__name__})")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)
    labels = {label.lower(): index for index, label in model.config.id2label.items()}
    return tokenizer, model, device, labels["entailment"], labels["contradiction"]


def available() -> bool:
    try:
        _model()
        return True
    except EntailmentUnavailable:
        return False


def scores(pairs: Sequence[Tuple[str, str]]) -> List[Tuple[float, float]]:
    """(probability the premise entails the hypothesis, probability it contradicts it) for each (premise, hypothesis)."""
    if not pairs:
        return []
    import torch

    tokenizer, model, device, entail, contradict = _model()
    with _lock, torch.no_grad():
        batch = tokenizer([p for p, _ in pairs], [h for _, h in pairs], return_tensors="pt", padding=True,
                          truncation="only_first", max_length=MAX_TOKENS).to(device)
        probabilities = torch.softmax(model(**batch).logits.float(), dim=-1).cpu()
    return [(float(row[entail]), float(row[contradict])) for row in probabilities]

