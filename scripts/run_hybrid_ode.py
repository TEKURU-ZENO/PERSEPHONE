#!/usr/bin/env python3
"""
scripts/run_hybrid_ode.py

The test set out in research/preregistration/hybrid_ode.md: Lotka–Volterra with a learned correction against
Lotka–Volterra alone, forecasting cycle-2 PSA on held-out patients of the Bruchovsky and Shaw IAS cohorts.

    python scripts/run_hybrid_ode.py --dev          # training patients only; test-set PSA is never loaded
    python scripts/run_hybrid_ode.py --final-test   # once; refuses to run again when results exist
"""
import argparse
import hashlib
import json
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.python.compute.clinical_validation.calibration import hybrid_ode as H  # noqa: E402
from backend.python.compute.clinical_validation.calibration.ias_loader import load_all_ias_patients  # noqa: E402

DESIGN = ROOT / "research" / "preregistration" / "hybrid_ode.md"
OUT = ROOT / "research" / "results" / "hybrid_ode"
FITS = OUT / "lv_fits_cycle1.json"
LEDGER = OUT / "test_run_ledger.jsonl"
SEEDS = (1, 2, 3, 4, 5)
SAMPLES, BOOT_SEED = 10_000, 42


def log(message: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


def cases_for(patients, splits):
    """Builds cases for patients in these splits only. Lotka–Volterra fits use cycle 1 and are cached."""
    fits = json.loads(FITS.read_text(encoding="utf-8")) if FITS.exists() else {}
    cases = []
    for p in patients:
        if not H.eligible(p) or H.split_of(p) not in splits:
            continue
        key = f"{p.cohort}:{p.patient_id}"
        case = H.build_case(p, fits.get(key))
        fits[key] = case.params
        cases.append(case)
    OUT.mkdir(parents=True, exist_ok=True)
    FITS.write_text(json.dumps(fits, indent=1, sort_keys=True), encoding="utf-8")
    return cases


def _train_member(job):
    """One ensemble member in its own process, single-threaded: the tensors are tiny, so threads only add overhead."""
    seed, train, val, epochs = job
    torch.set_num_threads(1)
    model, history = H.train_correction(train, val, seed=seed, max_epochs=epochs,
                                        log=lambda m: print(f"[{datetime.now().strftime('%H:%M:%S')}] {m}", flush=True))
    return seed, model.state_dict(), history


def bootstrap_mean(diffs: np.ndarray):
    gen = np.random.default_rng(BOOT_SEED)
    boots = np.sort([gen.choice(diffs, size=len(diffs), replace=True).mean() for _ in range(SAMPLES)])
    return {"estimate": round(float(diffs.mean()), 4), "low": round(float(boots[int(0.025 * SAMPLES)]), 4),
            "high": round(float(boots[int(0.975 * SAMPLES) - 1]), 4), "patients": int(len(diffs))}


def summary(values):
    values = np.asarray(values, dtype=float)
    return {"median": round(float(np.median(values)), 4), "iqr_25": round(float(np.percentile(values, 25)), 4),
            "iqr_75": round(float(np.percentile(values, 75)), 4), "mean": round(float(values.mean()), 4)}


def head_to_head(a: np.ndarray, b: np.ndarray):
    diff = a - b
    try:
        p = float(wilcoxon(a, b, alternative="two-sided").pvalue)
    except ValueError:
        p = None
    return {"wins": int((diff < 0).sum()), "losses": int((diff > 0).sum()), "ties": int((diff == 0).sum()),
            "wilcoxon_p_two_sided": None if p is None else round(p, 6)}


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dev", action="store_true")
    mode.add_argument("--final-test", action="store_true")
    parser.add_argument("--epochs", type=int, default=200)
    args = parser.parse_args()
    random.seed(0)
    np.random.seed(0)
    torch.set_num_threads(max(1, torch.get_num_threads()))
    started = time.time()

    patients = load_all_ias_patients()
    if args.dev:
        cases = cases_for(patients, {"train", "val"})
        train = [c for c in cases if c.split == "train"]
        val = [c for c in cases if c.split == "val"]
        log(f"Development: {len(train)} training and {len(val)} validation patients; test patients not loaded.")
        check = H.integrator_check(train + val)
        log(f"Integrator check: {check}")
        model, history = H.train_correction(train, val, seed=SEEDS[0], max_epochs=args.epochs, log=log)
        lv = H.Batch(val).rmse(None)
        hy = H.Batch(val).rmse(model)
        log(f"Validation mean RMSE: Lotka-Volterra {lv.mean():.4f}, hybrid {hy.mean():.4f} ({len(history)} epochs)")
        return 0

    result_path = OUT / "results.json"
    if result_path.exists():
        print(f"{result_path} exists: the test has been run. It is run once.", file=sys.stderr)
        return 2
    design_sha = hashlib.sha256(DESIGN.read_bytes()).hexdigest()
    cases = cases_for(patients, {"train", "val", "test"})
    train = [c for c in cases if c.split == "train"]
    val = [c for c in cases if c.split == "val"]
    test = [c for c in cases if c.split == "test"]
    log(f"Final test: {len(train)} train, {len(val)} validation, {len(test)} test patients. Design sha256 {design_sha[:16]}")

    check = H.integrator_check(cases)
    log(f"Integrator check: {check}")
    if not check["passed"]:
        print("The integrator check failed, so the test was not run.", file=sys.stderr)
        return 3

    from multiprocessing import get_context
    models, histories = [], {}
    with get_context("spawn").Pool(len(SEEDS)) as pool:
        for seed, state, history in pool.map(_train_member, [(seed, train, val, args.epochs) for seed in SEEDS]):
            model = H.Correction()
            model.load_state_dict(state)
            models.append(model)
            histories[seed] = history
            log(f"Seed {seed}: {len(history)} epochs, best validation mean RMSE {min(h['val_mean_rmse'] for h in history):.4f}")

    hybrid = H.ensemble_forecasts(models, test)
    per_patient = []
    for case, hy in zip(test, hybrid):
        per_patient.append({
            "patient_id": case.patient_id, "cohort": case.cohort,
            "hybrid": H.metrics(case, hy), "lotka_volterra": H.metrics(case, H.lv_forecast(case)),
            "lvcf": H.metrics(case, H.lvcf_forecast(case)), "single_exponential": H.metrics(case, H.single_exponential_forecast(case)),
        })
    rm = lambda name: np.array([p[name]["log_psa_rmse"] for p in per_patient])
    hy, lv = rm("hybrid"), rm("lotka_volterra")
    main_result = bootstrap_mean(hy - lv)
    claim = "better" if main_result["high"] < 0 else ("worse" if main_result["low"] > 0 else "no difference shown")
    results = {
        "design": str(DESIGN.relative_to(ROOT)).replace("\\", "/"), "design_sha256": design_sha,
        "utc": datetime.now(timezone.utc).isoformat(), "runtime_seconds": round(time.time() - started, 1),
        "patients": {"train": len(train), "validation": len(val), "test": len(test)},
        "k_from_cycle2_would_differ": sum(1 for c in cases if abs(c.K - c.K_leaky) > 1e-9),
        "excluded_dates_out_of_order": [f"{p.cohort}:{p.patient_id}" for p in patients if H.dates_out_of_order(p)],
        "integrator_check": check,
        "main": {"difference": "hybrid minus Lotka-Volterra, log-PSA RMSE per test patient", **main_result,
                 "wilcoxon_p_two_sided": head_to_head(hy, lv)["wilcoxon_p_two_sided"], "claim": claim},
        "rmse_by_model": {name: summary(rm(name)) for name in ("hybrid", "lotka_volterra", "lvcf", "single_exponential")},
        "hybrid_against": {name: head_to_head(hy, rm(name)) for name in ("lotka_volterra", "lvcf", "single_exponential")},
        "other_measures_median": {name: {k: float(np.median([p[name][k] for p in per_patient])) for k in ("peak_psa_mape", "time_to_nadir_error_days")}
                                  for name in ("hybrid", "lotka_volterra", "lvcf", "single_exponential")},
        "correction_size": H.correction_size(models, test),
        "epochs_by_seed": {str(s): len(h) for s, h in histories.items()},
        "per_patient": per_patient,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(results, indent=1), encoding="utf-8")
    (OUT / "training_history.json").write_text(json.dumps(histories), encoding="utf-8")
    with open(LEDGER, "a", encoding="utf-8") as ledger:
        ledger.write(json.dumps({"utc": results["utc"], "design_sha256": design_sha, "test_patients": len(test), "claim": claim}) + "\n")
    log(f"Main result: {main_result}; claim: {claim}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
