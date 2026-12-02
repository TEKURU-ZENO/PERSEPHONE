#!/usr/bin/env python3
"""
scripts/run_next_cycle.py

The test set out in research/preregistration/next_cycle.md.

    python scripts/run_next_cycle.py --cv          # development patients only: fits, cross-validation, model choice
    python scripts/run_next_cycle.py --final-test  # once, after --cv; refuses to run again
"""
import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import torch
from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.python.compute.clinical_validation.calibration import hybrid_ode as H  # noqa: E402
from backend.python.compute.clinical_validation.calibration import next_cycle as N  # noqa: E402
from backend.python.compute.clinical_validation.calibration.fit_ias import fit_ias_patient  # noqa: E402
from backend.python.compute.clinical_validation.calibration.ias_loader import load_all_ias_patients  # noqa: E402

DESIGN = ROOT / "research" / "preregistration" / "next_cycle.md"
OUT = ROOT / "research" / "results" / "next_cycle"
FITS = OUT / "fits.json"
CV_RESULT = OUT / "cv.json"
SEEDS = (1, 2, 3, 4, 5)
CANDIDATES = ("ME", "HY", "HM", "ST")


def log(message):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


# ---------------------------------------------------------------------------------------------------------------
# Fits, cached: LV for each fit cycle, then ME with the population prior
# ---------------------------------------------------------------------------------------------------------------

def _lv_job(job):
    patient, cycle = job
    fit = fit_ias_patient(patient=patient, cycle_nums=[cycle], n_restarts=H.FIT_RESTARTS, random_seed=H.FIT_SEED,
                          run_profile_likelihood=False, fixed_f_R=H.FIXED_F_R).fitted_parameters
    return f"LV:{N.patient_key(patient)}:{cycle}", fit


def _me_job(job):
    patient, cycle, prior = job
    return f"ME:{N.patient_key(patient)}:{cycle}", N.fit_mixed_effects(patient, cycle, prior)


def run_fits(jobs, worker, fits, label):
    kind = "LV" if worker is _lv_job else "ME"
    pending = [j for j in jobs if f"{kind}:{N.patient_key(j[0])}:{j[1]}" not in fits]
    if pending:
        log(f"Fitting {len(pending)} {label} model(s) in parallel")
        with get_context("spawn").Pool(5) as pool:
            for key, fit in pool.imap_unordered(worker, pending):
                fits[key] = fit
        FITS.write_text(json.dumps(fits, indent=1, sort_keys=True), encoding="utf-8")
    return fits


def build_pairs(patients, splits, fits, prior, cycles=None):
    """For each usable pair: (patient key, LV case, ME case)."""
    out = []
    for p in patients:
        if H.split_of(p) not in splits:
            continue
        for c in N.pair_cycles(p):
            if cycles and c not in cycles:
                continue
            key = N.patient_key(p)
            lv = H.build_case(p, fits[f"LV:{key}:{c}"], fit_cycle=c)
            me = H.build_case(p, fits[f"ME:{key}:{c}"], fit_cycle=c)
            out.append((key, c, lv, me))
    return out


def prepare(patients, include_test=False):
    """Fits for every development pair, and for test patients' 2->3 and 3->4 pairs when include_test is set."""
    OUT.mkdir(parents=True, exist_ok=True)
    fits = json.loads(FITS.read_text(encoding="utf-8")) if FITS.exists() else {}
    dev_patients = [p for p in patients if H.split_of(p) in ("train", "val") and N.pair_cycles(p)]
    # The population prior: development patients' cycle-1 LV fits (model inputs, never forecast targets).
    fits = run_fits([(p, 1) for p in dev_patients if 1 in N.pair_cycles(p) or len(N.valid(p, 1)) >= 4], _lv_job, fits, "cycle-1 LV")
    prior = N.population_prior([fits[f"LV:{N.patient_key(p)}:1"] for p in dev_patients if f"LV:{N.patient_key(p)}:1" in fits])
    wanted = [(p, c) for p in patients for c in N.pair_cycles(p)
              if H.split_of(p) in ("train", "val") or (include_test and H.split_of(p) == "test" and c in (2, 3))]
    fits = run_fits(wanted, _lv_job, fits, "LV")
    fits = run_fits([(p, c, prior) for p, c in wanted], _me_job, fits, "mixed-effects LV")
    return fits, prior


# ---------------------------------------------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------------------------------------------

def _train_job(job):
    tag, seed, train, stop = job
    torch.set_num_threads(1)
    model, history = H.train_correction(train, stop, seed=seed,
                                        log=lambda m: print(f"[{datetime.now().strftime('%H:%M:%S')}] {tag}: {m}", flush=True))
    return tag, seed, model.state_dict(), len(history)


def train_parallel(jobs):
    with get_context("spawn").Pool(min(5, len(jobs))) as pool:
        results = pool.map(_train_job, jobs)
    models = {}
    for tag, seed, state, epochs in results:
        m = H.Correction()
        m.load_state_dict(state)
        models.setdefault(tag, []).append(m)
        log(f"{tag} seed {seed}: {epochs} epochs")
    return models


# ---------------------------------------------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------------------------------------------

def cross_validate(patients):
    fits, prior = prepare(patients)
    pairs = build_pairs(patients, {"train", "val"}, fits, prior, cycles={1, 2, 3})
    log(f"Development: {len(pairs)} pairs from {len({k for k, *_ in pairs})} patients")
    jobs = []
    for fold in range(N.FOLDS):
        train = [(k, lv, me) for k, c, lv, me in pairs if N.fold_of(k) != fold]
        fit_part = [t for t in train if not N.early_stopping_patient(t[0])]
        stop_part = [t for t in train if N.early_stopping_patient(t[0])]
        jobs.append((f"HY-f{fold}", 1, [lv for _, lv, _ in fit_part], [lv for _, lv, _ in stop_part]))
        jobs.append((f"HM-f{fold}", 1, [me for _, _, me in fit_part], [me for _, _, me in stop_part]))
    models = train_parallel(jobs)

    keys, se, lv, me, hy, hm, cases = [], [], [], [], [], [], []
    for fold in range(N.FOLDS):
        held = [(k, lvc, mec) for k, c, lvc, mec in pairs if N.fold_of(k) == fold]
        if not held:
            continue
        hy_f = H.ensemble_forecasts(models[f"HY-f{fold}"], [x[1] for x in held])
        hm_f = H.ensemble_forecasts(models[f"HM-f{fold}"], [x[2] for x in held])
        for (k, lvc, mec), a, b in zip(held, hy_f, hm_f):
            keys.append(k)
            cases.append(lvc)
            se.append(H.single_exponential_forecast(lvc))
            lv.append(H.lv_forecast(lvc))
            me.append(H.lv_forecast(mec))
            hy.append(a)
            hm.append(b)
    score = lambda forecasts: N.patient_mean(keys, [N.rmse(c, f) for c, f in zip(cases, forecasts)])
    table = {"SE": score(se), "LV": score(lv), "ME": score(me), "HY": score(hy), "HM": score(hm)}
    stack_base = "HY" if table["HY"] <= table["HM"] else "HM"
    weight, st_score = N.best_stack_weight(keys, hy if stack_base == "HY" else hm, se, cases)
    table["ST"] = st_score
    chosen = min(CANDIDATES, key=lambda m: table[m])
    result = {"design_sha256": hashlib.sha256(DESIGN.read_bytes()).hexdigest(), "utc": datetime.now(timezone.utc).isoformat(),
              "pairs": len(pairs), "patients": len(set(keys)), "out_of_fold_patient_mean_rmse": {k: round(v, 4) for k, v in table.items()},
              "stack_base": stack_base, "stack_weight_on_ode": weight, "chosen": chosen,
              "prior": {k: [round(a, 4), round(b, 4)] for k, (a, b) in prior.items()}}
    CV_RESULT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    log(f"Cross-validation: {result['out_of_fold_patient_mean_rmse']}; chosen {chosen}")


def bootstrap(diffs):
    gen = np.random.default_rng(42)
    boots = np.sort([gen.choice(diffs, size=len(diffs), replace=True).mean() for _ in range(10_000)])
    return {"estimate": round(float(diffs.mean()), 4), "low": round(float(boots[250]), 4), "high": round(float(boots[9749]), 4), "patients": int(len(diffs))}


def compare(a, b):
    try:
        p = round(float(wilcoxon(a, b).pvalue), 6)
    except ValueError:
        p = None
    return {"wins": int((a < b).sum()), "losses": int((a > b).sum()), "wilcoxon_p_two_sided": p}


def final_test(patients):
    if (OUT / "results.json").exists():
        print("results.json exists: the test has been run. It is run once.", file=sys.stderr)
        return 2
    if not CV_RESULT.exists():
        print("Run --cv first: the model is chosen on development patients.", file=sys.stderr)
        return 3
    cv = json.loads(CV_RESULT.read_text(encoding="utf-8"))
    design_sha = hashlib.sha256(DESIGN.read_bytes()).hexdigest()
    if design_sha != cv["design_sha256"]:
        print("The design changed after cross-validation.", file=sys.stderr)
        return 4
    started = time.time()
    fits, prior = prepare(patients, include_test=True)
    dev = build_pairs(patients, {"train", "val"}, fits, prior, cycles={1, 2, 3})
    test = build_pairs(patients, {"test"}, fits, prior, cycles={2, 3})
    val_keys = {N.patient_key(p) for p in patients if H.split_of(p) == "val"}
    fit_part = [x for x in dev if x[0] not in val_keys]
    stop_part = [x for x in dev if x[0] in val_keys]
    jobs = [(f"HY", s, [x[2] for x in fit_part], [x[2] for x in stop_part]) for s in SEEDS] + \
           [(f"HM", s, [x[3] for x in fit_part], [x[3] for x in stop_part]) for s in SEEDS]
    log(f"Final: training HY and HM ensembles on {len(fit_part)} pairs; test pairs {len(test)}")
    models = train_parallel(jobs)
    torch.save({tag: [m.state_dict() for m in ms] for tag, ms in models.items()}, OUT / "final_models.pt")

    report = {}
    for cycle in (2, 3):
        rows = [x for x in test if x[1] == cycle]
        if not rows:
            continue
        lvc = [x[2] for x in rows]
        mec = [x[3] for x in rows]
        f = {"SE": [H.single_exponential_forecast(c) for c in lvc], "LV": [H.lv_forecast(c) for c in lvc],
             "ME": [H.lv_forecast(c) for c in mec], "HY": H.ensemble_forecasts(models["HY"], lvc),
             "HM": H.ensemble_forecasts(models["HM"], mec)}
        f["ST"] = [N.stack(o, s, cv["stack_weight_on_ode"]) for o, s in zip(f[cv["stack_base"]], f["SE"])]
        r = {m: np.array([N.rmse(c, x) for c, x in zip(lvc, f[m])]) for m in f}
        chosen = cv["chosen"]
        report[f"{cycle}->{cycle + 1}"] = {
            "patients": len(rows),
            "main": {"difference": f"{chosen} minus SE", **bootstrap(r[chosen] - r["SE"]), **compare(r[chosen], r["SE"])},
            "chosen_vs_LV": {**bootstrap(r[chosen] - r["LV"]), **compare(r[chosen], r["LV"])},
            "rmse_by_model": {m: {"median": round(float(np.median(v)), 4), "iqr": [round(float(np.percentile(v, 25)), 4), round(float(np.percentile(v, 75)), 4)],
                                  "mean": round(float(v.mean()), 4), **({} if m == "SE" else compare(v, r["SE"]))} for m, v in r.items()},
        }
    main = report["2->3"]["main"]
    claim = "better" if main["high"] < 0 else ("worse" if main["low"] > 0 else "no difference shown")
    result = {"design": "research/preregistration/next_cycle.md", "design_sha256": design_sha, "utc": datetime.now(timezone.utc).isoformat(),
              "runtime_seconds": round(time.time() - started, 1), "chosen": cv["chosen"], "cross_validation": cv,
              "claim": claim, "results": report}
    (OUT / "results.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    with open(OUT / "test_run_ledger.jsonl", "a", encoding="utf-8") as ledger:
        ledger.write(json.dumps({"utc": result["utc"], "design_sha256": design_sha, "chosen": cv["chosen"], "claim": claim}) + "\n")
    log(f"Main result ({cv['chosen']} minus SE, 2->3): {main}; claim: {claim}")
    return 0


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cv", action="store_true")
    mode.add_argument("--final-test", action="store_true")
    args = parser.parse_args()
    patients = load_all_ias_patients()
    if args.cv:
        cross_validate(patients)
        return 0
    return final_test(patients)


if __name__ == "__main__":
    sys.exit(main())
