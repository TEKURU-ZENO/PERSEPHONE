"""
The four-clone EGFR model on synthetic numbers (no patient data and no claimed kill rates): the drug-to-clone map
follows the rule tables, rates need a source, CellGemma-derived rates are refused until its test passes, the
marker update recovers a known rate, and strategies are scored on the symmetric endpoints.
"""
import json

import numpy as np
import pytest

from backend.python.compute.cell_response import cellgemma as CG
from backend.python.compute.simulation import egfr_clones as E

SYNTHETIC = "synthetic test numbers, not a claim"


def _rates(osi_s=0.05, osi_t=0.04, savo_m=0.03, erl_s=0.04):
    return E.KillRates({"osimertinib": {"S": osi_s, "T": osi_t}, "savolitinib": {"M": savo_m}, "erlotinib": {"S": erl_s}},
                       source="literature", reference=SYNTHETIC)


def _model(rates=None):
    return E.CloneModel(growth={"S": 0.02, "T": 0.015, "M": 0.012, "C": 0.01}, capacity=1e4, kill=rates or _rates())


def test_drug_to_clone_map_follows_the_rule_tables():
    assert E.acts_on("Erlotinib") == ("S",) and E.acts_on("gefitinib") == ("S",)
    assert E.acts_on("osimertinib") == ("S", "T")          # T790M is covered; C797S blocks third generation
    assert E.acts_on("savolitinib") == ("M",) and E.acts_on("amivantamab") == ("M",)
    assert E.acts_on("pembrolizumab") == ()


def test_rates_need_a_source_and_must_respect_the_map():
    with pytest.raises(ValueError):
        E.KillRates({"osimertinib": {"S": 0.05}}, source="guess", reference=SYNTHETIC)
    with pytest.raises(ValueError):
        E.KillRates({"osimertinib": {"S": 0.05}}, source="literature", reference=" ")
    with pytest.raises(ValueError):
        E.KillRates({"osimertinib": {"C": 0.05}}, source="literature", reference=SYNTHETIC)   # C797S blocks it
    with pytest.raises(ValueError):
        E.KillRates({"erlotinib": {"T": 0.05}}, source="literature", reference=SYNTHETIC)     # T790M blocks it


def test_cellgemma_rates_are_refused_until_its_test_passes(tmp_path, monkeypatch):
    monkeypatch.setattr(CG, "TEST_RESULT", tmp_path / "results.json")
    monkeypatch.setattr(CG.test_passed, "__defaults__", (tmp_path / "results.json",))
    with pytest.raises(PermissionError):
        E.KillRates({"osimertinib": {"S": 0.05}}, source="cellgemma", reference="cache")
    (tmp_path / "results.json").write_text(json.dumps({"claim": "no difference shown"}))
    with pytest.raises(PermissionError):
        E.KillRates({"osimertinib": {"S": 0.05}}, source="cellgemma", reference="cache")
    (tmp_path / "results.json").write_text(json.dumps({"claim": "better"}))
    assert E.KillRates({"osimertinib": {"S": 0.05}}, source="cellgemma", reference="cache").k("osimertinib", "S") == 0.05


def test_osimertinib_selects_for_the_clones_it_cannot_kill():
    t, n = _model().simulate({"S": 1000.0, "T": 50.0, "M": 5.0, "C": 1.0}, lambda t: ["osimertinib"], 600.0)
    first, last = n[:, 0] / n[:, 0].sum(), n[:, -1] / n[:, -1].sum()
    idx = {c: i for i, c in enumerate(E.CLONES)}
    assert last[idx["S"]] < first[idx["S"]]
    assert last[idx["M"]] + last[idx["C"]] > first[idx["M"]] + first[idx["C"]]


def test_marker_update_recovers_a_known_rate():
    truth = _model(_rates(osi_s=0.06))
    n0 = {"S": 900.0, "T": 80.0, "M": 15.0, "C": 5.0}
    schedule = lambda t: ["osimertinib"]
    t_obs = np.array([0.0, 30.0, 60.0, 90.0, 120.0, 180.0])
    _, n = truth.simulate(n0, schedule, 180.0, t_eval=t_obs)
    fractions = {c: n[i] / n.sum(axis=0) for i, c in enumerate(E.CLONES)}
    prior = _model(_rates(osi_s=0.03))
    prior.kill.sd_log = {"osimertinib": {"S": 2.0, "T": 0.01}, "savolitinib": {"M": 0.01}, "erlotinib": {"S": 0.01}}
    updated = E.update_with_markers(prior, n0, schedule, t_obs, fractions, total=n.sum(axis=0), marker_sd=0.01)
    assert abs(updated.k("osimertinib", "S") - 0.06) < 0.006
    assert "updated with marker data" in updated.reference and updated.source == "literature"


def test_strategies_are_scored_on_the_symmetric_endpoints():
    n0 = {"S": 900.0, "T": 80.0, "M": 15.0, "C": 5.0}
    result = E.compare_strategies(_model(), n0, {"none": lambda t: [], "osimertinib": lambda t: ["osimertinib"],
                                                  "osimertinib+savolitinib": lambda t: ["osimertinib", "savolitinib"]}, days=720.0)
    assert set(result["none"]) == {"time_to_1.25x_days", "time_to_1.50x_days"}
    untreated = result["none"]["time_to_1.25x_days"]
    treated = result["osimertinib"]["time_to_1.25x_days"]
    assert untreated is not None and (treated is None or treated > untreated)
    assert result["none"]["time_to_1.50x_days"] >= untreated
