"""
CellGemma's offline pieces, without the model: inputs are prepared as the model card says, outputs are parsed and
cached with provenance, the cache is read-only for the app and never counts as evidence, and the wiring gate is
closed unless the preregistered test says "better".
"""
import json

import numpy as np
import pytest

from backend.python.compute.cell_response import cellgemma as CG

GENES = ["EGFR", "MET", "AXL", "MKI67", "TOP2A", "GAPDH"]


def test_counts_are_scaled_to_the_dataset_total_then_log1p():
    x = CG.normalise_counts({"egfr": 10, "MET": 30, "GAPDH": 60, "NOTINLIST": 900}, GENES, target_sum=1543.0)
    assert np.isclose(np.expm1(x).sum(), 1543.0, rtol=1e-5)
    assert np.isclose(np.expm1(x[0]), 154.3, rtol=1e-5) and x[2] == 0.0
    with pytest.raises(ValueError):
        CG.normalise_counts({"NOTINLIST": 5}, GENES, 1543.0)


def test_pseudobulk_averages_on_the_count_scale():
    a = np.log1p(np.array([100.0, 0, 0, 0, 0, 0]))
    b = np.log1p(np.array([0.0, 100, 0, 0, 0, 0]))
    p = CG.pseudobulk(np.stack([a, b]), target_sum=200.0)
    assert np.allclose(np.expm1(p)[:2], [100.0, 100.0], rtol=1e-5)


def test_prompt_follows_the_model_card_template():
    control = np.array([3.0, 0.0, 1.0, 2.0, 0.5, 4.0], dtype=np.float32)
    baseline = CG.mean_shift(control, GENES, {"met": 1.5, "GAPDH": -10})
    assert baseline[1] == 1.5 and baseline[5] == 0.0
    prompt = CG.build_prompt(CG.drug_text("Osimertinib", "C=CC(=O)N", 0.5), GENES, control, baseline)
    assert prompt.startswith(CG.PREAMBLE + "\n\nDrug name: Osimertinib\nDrug SMILES: C=CC(=O)N\nConcentration: 0.5 uM\n\n")
    assert "\n\nSource: GAPDH EGFR MKI67 AXL TOP2A\n\n" in prompt          # zero-expression genes are left out
    assert prompt.endswith("Mean Global prediction: EGFR MKI67 MET AXL TOP2A\nTarget: ")
    assert CG.wrap("x") == "<bos><|turn>user\nx<turn|>\n<|turn>model\n"


def test_parse_keeps_order_and_drops_unknown_genes():
    up, down = CG.parse_genes("+MET +FAKE1 -MKI67 +axl -TOP2A junk", GENES)
    assert up == ["MET", "AXL"] and down == ["MKI67", "TOP2A"]


def test_gene_set_score():
    lfc = np.array([0.0, 1.0, 1.0, -1.0, -3.0, 0.0])
    assert CG.gene_set_score(lfc, GENES, ["MKI67", "TOP2A", "NOTMEASURED"]) == -2.0
    with pytest.raises(ValueError):
        CG.gene_set_score(lfc, GENES, ["NOTMEASURED"])


def _prediction(**kw):
    base = dict(task="test", decoder="tahoe", perturbation="Drug name: Osimertinib\nDrug SMILES: C\nConcentration: 0.5 uM",
                cell="PC-9", input_kind="bulk", seed=1, prompt_sha256="ab", text="+MET -MKI67", up=["MET"], down=["MKI67"],
                new_tokens=4, seconds=1.0, precision="nf4")
    base.update(kw)
    return CG.Prediction(**base)


def test_cache_round_trip_keeps_provenance(tmp_path):
    path = tmp_path / "predictions.jsonl"
    CG.append(_prediction(), path)
    CG.append(_prediction(cell="A549"), path)
    rows = CG.read_cache(path)
    assert len(rows) == 2 and rows[0].revision == CG.REVISION and rows[0].weight_files == CG.WEIGHT_FILES
    assert all(len(v) == 64 for v in rows[0].weight_files.values())
    assert set(CG.cached(path)) == {("test", rows[0].perturbation, "PC-9", "bulk", 1), ("test", rows[0].perturbation, "A549", "bulk", 1)}


def test_hypotheses_are_labelled_and_never_evidence(tmp_path):
    path = tmp_path / "predictions.jsonl"
    CG.append(_prediction(), path)
    CG.append(_prediction(perturbation="Drug name: Erlotinib\nDrug SMILES: C\nConcentration: 0.5 uM"), path)
    (tmp_path / "accepted.json").write_text(json.dumps({"verdict": "accepted"}))
    items = CG.hypotheses_for("osimertinib", path, check=tmp_path / "accepted.json")
    assert len(items) == 1
    assert items[0]["label"] == CG.LABEL and items[0]["counts_as_evidence"] is False
    assert items[0]["upregulated"] == ["MET"] and items[0]["model"].startswith("google/cellgemma-e4b@")
    assert CG.hypotheses_for("osimertinib", tmp_path / "missing.jsonl") == []


def test_wiring_gate_is_closed_unless_the_test_says_better(tmp_path):
    path = tmp_path / "results.json"
    assert CG.test_passed(path) is False
    path.write_text(json.dumps({"claim": "worse"}))
    assert CG.test_passed(path) is False
    path.write_text(json.dumps({"claim": "better"}))
    assert CG.test_passed(path) is True


def test_bulk_input_predictions_are_hidden_unless_the_input_check_accepted_bulk(tmp_path):
    path = tmp_path / "predictions.jsonl"
    CG.append(_prediction(input_kind="bulk"), path)
    CG.append(_prediction(input_kind="pseudobulk", cell="A549"), path)
    check = tmp_path / "input_check.json"
    assert [h["cell"] for h in CG.hypotheses_for("osimertinib", path, check=check)] == ["A549"]        # no check run
    check.write_text(json.dumps({"verdict": "rejected"}))
    assert [h["cell"] for h in CG.hypotheses_for("osimertinib", path, check=check)] == ["A549"]
    check.write_text(json.dumps({"verdict": "accepted"}))
    assert sorted(h["cell"] for h in CG.hypotheses_for("osimertinib", path, check=check)) == ["A549", "PC-9"]


def test_set_aside_generations_are_never_shown(tmp_path):
    path = tmp_path / "predictions.jsonl"
    CG.append(_prediction(task="input_check", input_kind="pseudobulk", cell="A549"), path)
    CG.append(_prediction(task="input_check_v2", input_kind="pseudobulk", cell="K562"), path)
    assert [h["cell"] for h in CG.hypotheses_for("osimertinib", path, check=tmp_path / "none.json")] == ["K562"]
