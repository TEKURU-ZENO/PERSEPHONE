"""
CellGemma (google/cellgemma-e4b) as an offline, cached component.

CellGemma predicts how a cell's expression shifts under a perturbation. The model card's procedure is followed
exactly: a fixed preamble, the perturbation, the baseline cell's top 1,000 genes, the dataset-wide mean-shift
prediction, then generation of a ranked list of residual genes (+GENE up, -GENE down), turned into a log-fold
change by the dataset's ExpressionDecoder.

How it is used here, as research/preregistration/cellgemma.md sets out:
- It runs offline (scripts/run_cellgemma.py, in its own environment) and every output goes to a cache with the
  model revision, the weight files' hashes, the settings and the date. The app only ever reads the cache.
- Its outputs are model hypotheses. They are never evidence, and nothing here feeds the evidence gate's checks.
- It is wired into anything else only if its preregistered test passed (`test_passed()`).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[4]
RESULTS = ROOT / "research" / "results" / "cellgemma"
CACHE = RESULTS / "predictions.jsonl"
TEST_RESULT = RESULTS / "results.json"
INPUT_CHECK = RESULTS / "input_check.json"
SINGLE_CELL_INPUTS = ("pseudobulk", "bundled_control")
# Generations set aside by an amendment (research/preregistration/cellgemma.md, Amendment 1: padded batches).
SET_ASIDE_TASKS = ("input_check",)

MODEL_ID = "google/cellgemma-e4b"
REVISION = "6212145e0131d3744171739ea5232afc6aaa7c76"
WEIGHT_FILES = {   # Hugging Face LFS SHA-256 of each weight shard at REVISION
    "model-00001-of-00003.safetensors": "d32c67754e1bf17fe98d5905fe069f31e4d713dd22851bb8e45ee54ff8bbe5b9",
    "model-00002-of-00003.safetensors": "1169c1e380b2058920ef491f7d2ce07349d29ff0d7e8b7d628b65a287eeed088",
    "model-00003-of-00003.safetensors": "8ca25d2f8050af10a6837ff7b281f2e7a890b800f39284ec2c50687eeb5bae37",
}
PREAMBLE = (
    "Examine how the single-cell sample, captured in 'Source:', responds "
    "transcriptionally to the perturbation under the stated experimental "
    "conditions. You are given the dataset-wide average prediction in 'Mean "
    "Global prediction:' and you need to predict the residual from that mean "
    "to the true final expression."
)
# Each dataset's profiles are normalised to a fixed total before log1p; read from the model's bundled controls.
TARGET_SUM = {"tahoe": 1543.0, "k562": 12142.0}
TOP_K = 1000
TEMPERATURE, MAX_NEW_TOKENS = 0.7, 8192
LABEL = "Model hypothesis (CellGemma), not evidence"


# ---------------------------------------------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------------------------------------------

def normalise_counts(counts: Dict[str, float], genes: Sequence[str], target_sum: float) -> np.ndarray:
    """Raw counts → the dataset's gene order, scaled to target_sum, log1p. Genes absent from counts are 0."""
    upper = {g.upper(): float(v) for g, v in counts.items() if v is not None and v >= 0}
    raw = np.array([upper.get(g.upper(), 0.0) for g in genes], dtype=np.float64)
    total = raw.sum()
    if total <= 0:
        raise ValueError("No counts for any of the dataset's genes")
    return np.log1p(raw * (target_sum / total)).astype(np.float32)


def pseudobulk(profiles: np.ndarray, target_sum: float) -> np.ndarray:
    """Mean of log1p profiles taken on the count scale, renormalised to target_sum."""
    summed = np.expm1(np.asarray(profiles, dtype=np.float64)).sum(axis=0)
    return np.log1p(summed * (target_sum / summed.sum())).astype(np.float32)


def mean_shift(control: np.ndarray, genes: Sequence[str], mean_delta: Dict[str, float]) -> np.ndarray:
    upper = {k.upper(): float(v) for k, v in mean_delta.items()}
    return np.maximum(0.0, control + np.array([upper.get(g.upper(), 0.0) for g in genes], dtype=np.float32))


def top_genes(v: np.ndarray, genes: Sequence[str], k: int = TOP_K) -> str:
    order = np.argsort(-np.asarray(v), kind="stable")
    return " ".join([genes[i] for i in order if v[i] > 0][:k])


def drug_text(name: str, smiles: str, concentration_um: float) -> str:
    return f"Drug name: {name}\nDrug SMILES: {smiles}\nConcentration: {concentration_um:g} uM"


def build_prompt(perturbation: str, genes: Sequence[str], control: np.ndarray, baseline: np.ndarray) -> str:
    return (f"{PREAMBLE}\n\n{perturbation}\n\n"
            f"Source: {top_genes(control, genes)}\n\n"
            f"Mean Global prediction: {top_genes(baseline, genes)}\n"
            "Target: ")


def wrap(prompt: str) -> str:
    return f"<bos><|turn>user\n{prompt}<turn|>\n<|turn>model\n"


def parse_genes(text: str, genes: Sequence[str]) -> Tuple[List[str], List[str]]:
    known = {g.upper() for g in genes}
    tokens = text.split()
    up = [t[1:].upper() for t in tokens if t.startswith("+") and t[1:].upper() in known]
    down = [t[1:].upper() for t in tokens if t.startswith("-") and t[1:].upper() in known]
    return up, down


# ---------------------------------------------------------------------------------------------------------------
# The ExpressionDecoder, as published with the model (torch is imported only when it is used)
# ---------------------------------------------------------------------------------------------------------------

def load_decoder(directory: Path):
    import safetensors.torch
    import torch
    from torch import nn

    class ExpressionDecoder(nn.Module):
        def __init__(self, input_dim, hidden_dims, max_exp_arg=88.0):
            super().__init__()
            self.max_exp_arg = max_exp_arg
            # As in the model card: the batch norm is an attribute and the MLP's first layer, so the saved weights
            # carry it under both names.
            self.bn0 = nn.BatchNorm1d(input_dim + 1)
            layers, d = [self.bn0], input_dim + 1
            for h in hidden_dims:
                layers += [nn.Linear(d, h), nn.ReLU()]
                d = h
            self.mlp = nn.Sequential(*layers, nn.Linear(d, 1))

        def forward(self, features, control_expression):
            eps, ctrl = 1e-6, control_expression.view(-1, 1)
            x = self.mlp(torch.cat([features, ctrl], dim=1))
            ctrl_safe = ctrl - torch.where(x >= 0, eps, -eps)
            exp_term = (x / ctrl_safe).clamp(max=self.max_exp_arg)
            neg_delta = ctrl_safe * (torch.exp(exp_term) - 1.0)
            return torch.where(x > 0, x, neg_delta) + eps

    cfg = json.loads((directory / "config.json").read_text(encoding="utf-8"))
    decoder = ExpressionDecoder(cfg["input_dim"], cfg["hidden_dims"])
    decoder.load_state_dict(safetensors.torch.load_file(str(directory / "model.safetensors")))
    mean_delta = json.loads((directory / "mean_delta_global.json").read_text(encoding="utf-8"))
    return decoder.eval(), mean_delta


def reconstruct(text: str, genes: Sequence[str], control: np.ndarray, baseline: np.ndarray, decoder) -> np.ndarray:
    """Predicted log-fold change against the control, for every gene."""
    import torch

    index = {g.upper(): i for i, g in enumerate(genes)}
    up, down = parse_genes(text, genes)
    residual = np.zeros_like(baseline)
    if up or down:
        task = [0.0] * 7 + [1.0]          # the mean-global residual task, as in the model card
        feats, ctrl, idx = [], [], []
        for is_up, group in ((1.0, up), (0.0, down)):
            for rank, g in enumerate(group):
                feats.append([is_up, float(rank), float(len(up)), float(len(down))] + task)
                ctrl.append(baseline[index[g]])
                idx.append(index[g])
        with torch.no_grad():
            deltas = decoder(torch.tensor(feats), torch.tensor(ctrl, dtype=torch.float32))
        residual[idx] = deltas.cpu().numpy().flatten()
    return (baseline + residual) - control


def gene_set_score(lfc: np.ndarray, genes: Sequence[str], gene_set: Iterable[str]) -> float:
    """Mean predicted log-fold change over the genes of a set that the dataset measures."""
    wanted = {g.upper() for g in gene_set}
    idx = [i for i, g in enumerate(genes) if g.upper() in wanted]
    if not idx:
        raise ValueError("No gene of the set is in the dataset's gene list")
    return float(np.mean(lfc[idx]))


# ---------------------------------------------------------------------------------------------------------------
# The cache
# ---------------------------------------------------------------------------------------------------------------

@dataclass
class Prediction:
    task: str                  # "probe", "input_check", "test"
    decoder: str
    perturbation: str
    cell: str                  # a cell-line name, or e.g. "A549:pseudobulk"
    input_kind: str            # "bulk", "pseudobulk", "bundled_control"
    seed: int
    prompt_sha256: str
    text: str
    up: List[str]
    down: List[str]
    new_tokens: int
    seconds: float
    model_id: str = MODEL_ID
    revision: str = REVISION
    weight_files: Dict[str, str] = field(default_factory=lambda: dict(WEIGHT_FILES))
    precision: str = ""
    temperature: float = TEMPERATURE
    max_new_tokens: int = MAX_NEW_TOKENS
    utc: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def key(self) -> Tuple[str, str, str, str, int]:
        return (self.task, self.perturbation, self.cell, self.input_kind, self.seed)


def prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def append(prediction: Prediction, path: Path = CACHE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(prediction)) + "\n")


def read_cache(path: Path = CACHE) -> List[Prediction]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(Prediction(**json.loads(line)))
    return out


def cached(path: Path = CACHE) -> Dict[Tuple[str, str, str, str, int], Prediction]:
    return {p.key: p for p in read_cache(path)}


def test_passed(path: Path = TEST_RESULT) -> bool:
    """True only when the preregistered test ran and its claim was "better"."""
    if not path.exists():
        return False
    return json.loads(path.read_text(encoding="utf-8")).get("claim") == "better"


def bulk_input_accepted(path: Path = INPUT_CHECK) -> bool:
    """True only if the preregistered input check accepted bulk RNA-seq as CellGemma's input."""
    if not path.exists():
        return False
    return json.loads(path.read_text(encoding="utf-8")).get("verdict") == "accepted"


def hypotheses_for(drug: str, path: Path = CACHE, top: int = 15, check: Path = INPUT_CHECK) -> List[Dict[str, object]]:
    """
    Cached predictions for a drug, as labelled hypotheses for display. Read-only; nothing is generated here.
    Each item says it is a model hypothesis and carries the model revision and date. Predictions made from bulk
    RNA-seq are shown only if the input check accepted bulk input; otherwise only single-cell references count.
    """
    allowed = SINGLE_CELL_INPUTS + (("bulk",) if bulk_input_accepted(check) else ())
    out = []
    for p in read_cache(path):
        if p.input_kind not in allowed or p.task in SET_ASIDE_TASKS:
            continue
        if p.perturbation.lower().startswith(f"drug name: {drug.lower()}\n"):
            out.append({"label": LABEL, "cell": p.cell, "input": p.input_kind, "upregulated": p.up[:top],
                        "downregulated": p.down[:top], "model": f"{p.model_id}@{p.revision[:12]}", "precision": p.precision,
                        "generated_utc": p.utc, "counts_as_evidence": False})
    return out


# ---------------------------------------------------------------------------------------------------------------
# Generation (offline only; needs the CellGemma environment)
# ---------------------------------------------------------------------------------------------------------------

class _chunked_large_tensor_reads:
    """
    While the model loads, tensors over 1 GiB are read from the safetensors file in row chunks and kept in their
    stored dtype. On this Windows machine a single read of the 6 GB per-layer embedding table fails with OS error
    1450 (insufficient system resources), and widening it to fp32 for CPU placement would need 11 GB more. The
    values loaded are the same; only how they are read changes. Every other tensor goes through the original code.
    """
    LIMIT = 1 << 30

    def __enter__(self):
        import torch
        from transformers import core_model_loading as loading

        self.loading, self.original = loading, loading._materialize_copy
        dtypes = {"BF16": torch.bfloat16, "F16": torch.float16, "F32": torch.float32}

        def materialize(tensor, device=None, dtype=None):
            if hasattr(tensor, "get_shape") and hasattr(tensor, "get_dtype"):
                shape = tensor.get_shape()
                stored = dtypes.get(tensor.get_dtype())
                count = 1
                for s in shape:
                    count *= s
                if stored is not None and shape and count * torch.finfo(stored).bits // 8 > self.LIMIT:
                    out = torch.empty(shape, dtype=stored)
                    step = max(1, (64 << 20) // max(1, count // shape[0] * torch.finfo(stored).bits // 8))
                    for i in range(0, shape[0], step):
                        end = min(i + step, shape[0])          # safetensors does not clip a slice past the end
                        out[i:end] = tensor[i:end]
                    return out if device in (None, "cpu", torch.device("cpu")) else out.to(device)
            return self.original(tensor, device, dtype)

        loading._materialize_copy = materialize
        return self

    def __exit__(self, *exc):
        self.loading._materialize_copy = self.original
        return False


class Generator:
    """Loads CellGemma once. Imports transformers lazily, so the app never needs it."""

    # On an 8 GB GPU: the transformer layers in 4-bit NF4 on the GPU, the token embedding (tied to the output head)
    # in bf16 on the GPU, and the 3-billion-parameter per-layer embedding table, which is only looked up, on the CPU.
    PRECISION_NF4_PLE_CPU = "nf4 layers, bf16 embeddings, per-layer embeddings on CPU"

    def __init__(self, precision: str = PRECISION_NF4_PLE_CPU):
        import torch
        from accelerate import init_empty_weights
        from transformers import AutoConfig, AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

        self.torch = torch
        self.precision = precision
        self.tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, revision=REVISION)
        # use_kernels=False: no compiled kernels are fetched from the Hub at load time; plain PyTorch ops are used.
        kwargs = {"revision": REVISION, "dtype": torch.bfloat16, "use_kernels": False}
        if precision == self.PRECISION_NF4_PLE_CPU:
            config = AutoConfig.from_pretrained(MODEL_ID, revision=REVISION)
            with init_empty_weights():
                skeleton = AutoModelForCausalLM.from_config(config)
            device_map = {f"model.{name}": 0 for name, _ in skeleton.model.named_children()}
            device_map.update({"model.embed_tokens_per_layer": "cpu", "lm_head": 0})
            kwargs["device_map"] = device_map
            kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16,
                llm_int8_enable_fp32_cpu_offload=True, llm_int8_skip_modules=["embed_tokens", "embed_tokens_per_layer", "lm_head"])
        elif precision == "bf16":
            kwargs["device_map"] = "auto"
        else:
            raise ValueError(f"Unknown precision {precision}")
        with _chunked_large_tensor_reads():
            self.model = AutoModelForCausalLM.from_pretrained(MODEL_ID, **kwargs).eval()
        if precision == self.PRECISION_NF4_PLE_CPU:
            self._run_per_layer_embeddings_on_cpu()
        self.eot = self.tokenizer.convert_tokens_to_ids("<turn|>")

    def _run_per_layer_embeddings_on_cpu(self) -> None:
        """
        accelerate's CPU offload keeps a module's weights in CPU memory but copies them to the GPU to run it; for
        the 5.65 GiB per-layer table that does not fit. The lookup is made to run on the CPU instead, with its
        output returned to the GPU. If offloading left the weight as a placeholder, it is read from the file.
        """
        import torch
        from accelerate.hooks import AlignDevicesHook, add_hook_to_module, remove_hook_from_module
        from huggingface_hub import hf_hub_download
        from safetensors import safe_open

        module = self.model.model.embed_tokens_per_layer
        remove_hook_from_module(module)
        name = "model.embed_tokens_per_layer.weight"
        if module.weight.device.type == "meta":
            index = json.loads(Path(hf_hub_download(MODEL_ID, "model.safetensors.index.json", revision=REVISION)).read_text(encoding="utf-8"))
            shard = hf_hub_download(MODEL_ID, index["weight_map"][name], revision=REVISION)
            with safe_open(shard, framework="pt") as f:
                part = f.get_slice(name)
                shape = part.get_shape()
                weight = torch.empty(shape, dtype=torch.bfloat16)
                for i in range(0, shape[0], 16384):
                    end = min(i + 16384, shape[0])
                    weight[i:end] = part[i:end]
            module.weight = torch.nn.Parameter(weight, requires_grad=False)
        else:
            module.to("cpu")
        add_hook_to_module(module, AlignDevicesHook(execution_device=torch.device("cpu"), io_same_device=True))

    def generate(self, prompt: str, seed: int) -> Tuple[str, int]:
        torch = self.torch
        torch.manual_seed(seed)
        inputs = self.tokenizer(wrap(prompt), return_tensors="pt", add_special_tokens=False).to(self.model.device)
        with torch.no_grad():
            out = self.model.generate(**inputs, max_new_tokens=MAX_NEW_TOKENS, do_sample=True, temperature=TEMPERATURE,
                                      pad_token_id=self.tokenizer.pad_token_id, eos_token_id=[self.tokenizer.eos_token_id, self.eot])
        new = out[0, inputs["input_ids"].shape[1]:]
        return self.tokenizer.decode(new, skip_special_tokens=True).strip(), int(new.shape[0])

    def generate_batch(self, prompts: Sequence[str], seed: int) -> List[Tuple[str, int]]:
        """Several prompts at once, left-padded. One seed covers the batch, so a batch's members are fixed in advance."""
        torch = self.torch
        torch.manual_seed(seed)
        self.tokenizer.padding_side = "left"
        inputs = self.tokenizer([wrap(p) for p in prompts], return_tensors="pt", add_special_tokens=False, padding=True).to(self.model.device)
        stops = [self.tokenizer.eos_token_id, self.eot]
        with torch.no_grad():
            out = self.model.generate(**inputs, max_new_tokens=MAX_NEW_TOKENS, do_sample=True, temperature=TEMPERATURE,
                                      pad_token_id=self.tokenizer.pad_token_id, eos_token_id=stops)
        results = []
        for row in out[:, inputs["input_ids"].shape[1]:]:
            ended = [i for i, t in enumerate(row.tolist()) if t in stops or t == self.tokenizer.pad_token_id]
            n = ended[0] if ended else int(row.shape[0])
            results.append((self.tokenizer.decode(row[:n], skip_special_tokens=True).strip(), n))
        return results
