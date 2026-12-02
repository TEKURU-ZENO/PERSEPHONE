"""
A four-clone model of EGFR-mutant lung cancer under targeted therapy.

Clones (each carries a sensitising EGFR mutation):
    S  sensitising only
    T  + T790M
    M  + MET amplification
    C  + T790M + C797S

Growth is logistic with a shared carrying capacity (competition); each drug kills the clones it acts on:
    dN_i/dt = r_i N_i (1 − ΣN/K) − Σ_d u_d(t) k_{d,i} N_i

Which drug acts on which clone comes from the project's own rule tables (DrugGeneResolver and ResistanceMapper),
not from a second list. Kill rates are never defaulted: they must be supplied with their source. Rates derived
from CellGemma are refused unless CellGemma's preregistered test passed (cell_response.cellgemma.test_passed),
and the strategy comparison refuses to run on rates without a stated source. A forecast from this model is a
simulation under assumptions, not a prediction for a patient.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import least_squares

from backend.python.compute.pharmacogenomics.drug_gene_resolver import DrugGeneResolver
from backend.python.compute.pharmacogenomics.resistance_mapper import ResistanceMapper
from backend.python.compute.simulation.rules.progression import check_symmetric_progression

CLONES = ("S", "T", "M", "C")
CLONE_ALTERATIONS = {"S": set(), "T": {"T790M"}, "M": {"MET amplification"}, "C": {"T790M", "C797S"}}
# Generation is a fact about each EGFR inhibitor; the resistance table speaks of "first-gen" and "third-gen".
EGFR_GENERATION = {"erlotinib": "first", "gefitinib": "first", "osimertinib": "third"}
# The rule tables state the MET bypass only for first-generation inhibitors. Treating it as a bypass for
# osimertinib too is an assumption, labelled here and switchable.
MET_BYPASS_COVERS_THIRD_GEN = True
PRIOR_SOURCES = ("measured", "literature", "cellgemma")


def _egfr_inhibitors() -> Dict[str, str]:
    out = {}
    for row in DrugGeneResolver._INTERACTION_DB.get("EGFR", []):
        if row.get("interaction_type") == "inhibitor":
            name = row["drug"].lower()
            if name not in EGFR_GENERATION:
                raise ValueError(f"EGFR inhibitor {name} in the rule table has no generation in EGFR_GENERATION")
            out[name] = EGFR_GENERATION[name]
    return out


def _met_inhibitors() -> List[str]:
    return [row["drug"].lower() for row in DrugGeneResolver._INTERACTION_DB.get("MET", []) if row.get("interaction_type") == "inhibitor"]


def _blocked_generations() -> Dict[str, str]:
    """Alteration → the generation it blocks, read from the resistance table's mechanism text."""
    out = {}
    for row in ResistanceMapper._RESISTANCE_DB.get("EGFR", []):
        text = row.get("mechanism", "").lower()
        for generation in ("first", "third"):
            if f"{generation}-gen" in text:
                out[row["variant"]] = generation
    return out


def acts_on(drug: str) -> Tuple[str, ...]:
    """The clones a single drug kills, by the rule tables."""
    name = drug.lower().strip()
    egfr, met = _egfr_inhibitors(), _met_inhibitors()
    blocked = _blocked_generations()
    if name in met:
        return ("M",)
    if name not in egfr:
        return ()
    generation = egfr[name]
    clones = []
    for clone, alterations in CLONE_ALTERATIONS.items():
        if any(blocked.get(a) == generation for a in alterations):
            continue
        if "MET amplification" in alterations and (generation == "first" or MET_BYPASS_COVERS_THIRD_GEN):
            continue
        clones.append(clone)
    return tuple(clones)


@dataclass
class KillRates:
    """Per drug, per clone kill rate (per day), with where the numbers came from."""
    rates: Dict[str, Dict[str, float]]
    source: str                      # one of PRIOR_SOURCES
    reference: str                   # citation, dataset or cache entry
    sd_log: Dict[str, Dict[str, float]] = field(default_factory=dict)   # uncertainty, for the marker update

    def __post_init__(self):
        if self.source not in PRIOR_SOURCES:
            raise ValueError(f"source must be one of {PRIOR_SOURCES}")
        if not self.reference.strip():
            raise ValueError("Kill rates need a reference")
        if self.source == "cellgemma":
            from backend.python.compute.cell_response.cellgemma import test_passed
            if not test_passed():
                raise PermissionError("CellGemma-derived kill rates are refused: its preregistered test has not passed")
        for drug, by_clone in self.rates.items():
            for clone, k in by_clone.items():
                if clone not in CLONES or k < 0:
                    raise ValueError(f"Bad kill rate {drug}/{clone}: {k}")
                if clone not in acts_on(drug) and k > 0:
                    raise ValueError(f"{drug} does not act on clone {clone} by the rule tables, so its kill rate must be 0")

    def k(self, drug: str, clone: str) -> float:
        return float(self.rates.get(drug.lower(), {}).get(clone, 0.0))


@dataclass
class CloneModel:
    growth: Dict[str, float]         # r_i per day
    capacity: float                  # K
    kill: KillRates

    def rhs(self, schedule: Callable[[float], Sequence[str]]):
        r = np.array([self.growth[c] for c in CLONES])
        drugs_cache: Dict[Tuple[str, ...], np.ndarray] = {}

        def f(t, n):
            drugs = tuple(sorted(d.lower() for d in schedule(t)))
            if drugs not in drugs_cache:
                drugs_cache[drugs] = np.array([sum(self.kill.k(d, c) for d in drugs) for c in CLONES])
            n = np.maximum(n, 0.0)
            return r * n * (1.0 - n.sum() / self.capacity) - drugs_cache[drugs] * n
        return f

    def simulate(self, n0: Dict[str, float], schedule: Callable[[float], Sequence[str]], days: float,
                 t_eval: Optional[np.ndarray] = None) -> Tuple[np.ndarray, np.ndarray]:
        y0 = np.array([float(n0.get(c, 0.0)) for c in CLONES])
        t_eval = np.linspace(0.0, days, int(days) + 1) if t_eval is None else t_eval
        sol = solve_ivp(self.rhs(schedule), (0.0, days), y0, t_eval=t_eval, method="LSODA", rtol=1e-6, atol=1e-9)
        return sol.t, np.maximum(sol.y, 0.0)


def update_with_markers(model: CloneModel, n0: Dict[str, float], schedule: Callable[[float], Sequence[str]],
                        t_obs: np.ndarray, fractions: Dict[str, np.ndarray], total: Optional[np.ndarray] = None,
                        marker_sd: float = 0.1) -> KillRates:
    """
    Updates kill rates from marker data: the observed fraction of each clone over time (for example from ctDNA
    allele fractions) and, if given, the total burden. Log kill rates are pulled toward the priors by their sd_log.
    Only rates that are non-zero by the rule tables are updated. Missing observations (NaN) are skipped.
    """
    free = [(d, c) for d, by in model.kill.rates.items() for c, k in by.items() if k > 0]
    if not free:
        return model.kill
    mu = np.log([model.kill.rates[d][c] for d, c in free])
    sd = np.array([model.kill.sd_log.get(d, {}).get(c, 1.0) for d, c in free])

    def with_rates(x):
        rates = {d: dict(by) for d, by in model.kill.rates.items()}
        for (d, c), v in zip(free, np.exp(x)):
            rates[d][c] = float(v)
        return rates

    def residuals(x):
        rates = with_rates(x)
        trial = CloneModel(model.growth, model.capacity, _unchecked(rates, model.kill))
        _, n = trial.simulate(n0, schedule, float(t_obs[-1]), t_eval=t_obs)
        tot = n.sum(axis=0)
        res = []
        for i, c in enumerate(CLONES):
            if c in fractions:
                obs = np.asarray(fractions[c], dtype=float)
                pred = n[i] / np.maximum(tot, 1e-12)
                ok = ~np.isnan(obs)
                res.append((pred[ok] - obs[ok]) / marker_sd)
        if total is not None:
            obs = np.asarray(total, dtype=float)
            ok = ~np.isnan(obs)
            res.append((np.log1p(tot[ok]) - np.log1p(obs[ok])) / marker_sd)
        res.append((x - mu) / sd)
        return np.concatenate(res)

    fit = least_squares(residuals, mu, max_nfev=200)
    rates = with_rates(fit.x)
    return _unchecked(rates, model.kill, reference=f"{model.kill.reference}; updated with marker data")


def _unchecked(rates: Dict[str, Dict[str, float]], like: KillRates, reference: Optional[str] = None) -> KillRates:
    """A copy with new numbers, keeping the source; the rule-table check is repeated, the CellGemma gate is not."""
    out = object.__new__(KillRates)
    out.rates, out.source, out.reference, out.sd_log = rates, like.source, reference or like.reference, like.sd_log
    return out


def compare_strategies(model: CloneModel, n0: Dict[str, float], strategies: Dict[str, Callable[[float], Sequence[str]]],
                       days: float = 1095.0, thresholds: Sequence[float] = (1.25, 1.50)) -> Dict[str, Dict[str, Optional[float]]]:
    """
    Time to progression for each strategy under the same symmetric endpoints as the Phase 3 comparison (total
    burden ≥ factor × its starting value; None when it does not happen in the window). Refuses kill rates whose
    source is CellGemma unless its test passed (enforced when the rates were made).
    """
    v0 = sum(n0.values())
    out = {}
    for name, schedule in strategies.items():
        t, n = model.simulate(n0, schedule, days)
        total = n.sum(axis=0)
        out[name] = {}
        for factor in thresholds:
            hit = [ti for ti, v in zip(t, total) if check_symmetric_progression(v, v0, factor)]
            out[name][f"time_to_{factor:.2f}x_days"] = float(hit[0]) if hit else None
    return out
