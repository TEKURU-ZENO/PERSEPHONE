"""
Tumour-size forecasts in the lung and bladder cohort (research/preregistration/tumor_size.md).

    python scripts/run_tumor_size.py --cv          # choose the baseline and the candidate on development patients
    python scripts/run_tumor_size.py --final-test  # once, after --cv; refuses to run again
"""
import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.python.compute.clinical_validation.calibration import tumor_size as T  # noqa: E402
from backend.python.compute.clinical_validation.calibration.tumor_size_loader import DATA_SHA256, load_tumor_series  # noqa: E402

DESIGN = ROOT / "research" / "preregistration" / "tumor_size.md"
OUT = ROOT / "research" / "results" / "tumor_size"
CV_RESULT = OUT / "cv.json"
CANDIDATES = ("ME", "HR", "HM", "ST")
SEEDS = (1, 2, 3, 4, 5)


def log(message):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


def load_cases():
    series, report = load_tumor_series()
    cases = [T.build_case(s) for s in series if T.eligible(s)]
    return cases, report


def fit_all(cases, prior=None):
    return [T.fit_rg(c, prior) for c in cases]


def train(fit_cases, fit_fits, stop_cases, stop_fits, seed, use_arm=True, tag=""):
    model, history = T.train_correction(T.Batch(fit_cases, fit_fits, use_arm), T.Batch(stop_cases, stop_fits, use_arm), seed=seed,
                                        use_arm=use_arm, log=lambda m: log(f"{tag}: {m}"))
    log(f"{tag} seed {seed}: {len(history)} epochs")
    return model


def pick(items, index):
    return [items[i] for i in index]


def cross_validate():
    cases, report = load_cases()
    dev = [i for i, c in enumerate(cases) if T.split_of(c.key) == "dev"]
    log(f"{len(cases)} eligible patients; development {len(dev)}")
    rg = fit_all(cases)
    log("RG fits done")
    oof = {m: {} for m in ("LV", "SE", "RG", "ME", "HR", "HM")}
    for fold in range(T.FOLDS):
        held = [i for i in dev if T.fold_of(cases[i].key) == fold]
        rest = [i for i in dev if T.fold_of(cases[i].key) != fold]
        fit_part = [i for i in rest if not T.early_stopping_patient(cases[i].key)]
        stop_part = [i for i in rest if T.early_stopping_patient(cases[i].key)]
        prior = T.population_prior(pick(rg, fit_part))
        me = {i: T.fit_rg(cases[i], prior) for i in rest + held}
        hr = train(pick(cases, fit_part), pick(rg, fit_part), pick(cases, stop_part), pick(rg, stop_part), 1, tag=f"HR-f{fold}")
        hm = train(pick(cases, fit_part), [me[i] for i in fit_part], pick(cases, stop_part), [me[i] for i in stop_part], 1, tag=f"HM-f{fold}")
        held_cases = pick(cases, held)
        hr_f = T.ensemble_forecasts([hr], T.Batch(held_cases, pick(rg, held)))
        hm_f = T.ensemble_forecasts([hm], T.Batch(held_cases, [me[i] for i in held]))
        for n, i in enumerate(held):
            c = cases[i]
            oof["LV"][i] = T.last_value_forecast(c)
            oof["SE"][i] = T.single_exponential_forecast(c)
            oof["RG"][i] = T.rg_y(c.t_fore, rg[i])
            oof["ME"][i] = T.rg_y(c.t_fore, me[i])
            oof["HR"][i], oof["HM"][i] = hr_f[n], hm_f[n]
    order = sorted(oof["LV"])
    order_cases = pick(cases, order)
    table = {m: float(np.mean([T.rmse(cases[i], oof[m][i]) for i in order])) for m in oof}
    baseline = "LV" if table["LV"] <= table["SE"] else "SE"
    stack_base = "HR" if table["HR"] <= table["HM"] else "HM"
    weight, st = T.best_stack_weight(order_cases, [oof[stack_base][i] for i in order], [oof[baseline][i] for i in order])
    table["ST"] = st
    chosen = min(CANDIDATES, key=lambda m: table[m])
    OUT.mkdir(parents=True, exist_ok=True)
    result = {"design_sha256": hashlib.sha256(DESIGN.read_bytes()).hexdigest(), "data_sha256": DATA_SHA256,
              "utc": datetime.now(timezone.utc).isoformat(), "loader_report": report, "eligible": len(cases), "development": len(dev),
              "out_of_fold_mean_rmse": {k: round(v, 4) for k, v in table.items()}, "baseline": baseline, "stack_base": stack_base,
              "stack_weight_on_model": weight, "chosen": chosen}
    CV_RESULT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    log(f"Cross-validation: {result['out_of_fold_mean_rmse']}; baseline {baseline}; chosen {chosen} (stack {stack_base}, w={weight})")


def bootstrap(diffs):
    diffs = np.asarray(diffs, dtype=float)
    gen = np.random.default_rng(42)
    boots = np.sort([gen.choice(diffs, size=len(diffs), replace=True).mean() for _ in range(10_000)])
    return {"estimate": round(float(diffs.mean()), 4), "low": round(float(boots[250]), 4), "high": round(float(boots[9749]), 4), "patients": int(len(diffs))}


def compare(a, b):
    a, b = np.asarray(a), np.asarray(b)
    try:
        p = round(float(wilcoxon(a, b).pvalue), 6)
    except ValueError:
        p = None
    return {"wins": int((a < b).sum()), "losses": int((a > b).sum()), "wilcoxon_p_two_sided": p}


def final_test():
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
    cases, report = load_cases()
    dev = [i for i, c in enumerate(cases) if T.split_of(c.key) == "dev"]
    test = [i for i, c in enumerate(cases) if T.split_of(c.key) == "test"]
    fit_part = [i for i in dev if not T.early_stopping_patient(cases[i].key)]
    stop_part = [i for i in dev if T.early_stopping_patient(cases[i].key)]
    rg = fit_all(cases)
    prior = T.population_prior(pick(rg, fit_part))
    me = fit_all(cases, prior)
    log(f"Final: fitting on {len(fit_part)}, early stopping on {len(stop_part)}, test {len(test)}")
    hr = [train(pick(cases, fit_part), pick(rg, fit_part), pick(cases, stop_part), pick(rg, stop_part), s, tag="HR") for s in SEEDS]
    hm = [train(pick(cases, fit_part), pick(me, fit_part), pick(cases, stop_part), pick(me, stop_part), s, tag="HM") for s in SEEDS]
    OUT.mkdir(parents=True, exist_ok=True)
    torch.save({"HR": [m.state_dict() for m in hr], "HM": [m.state_dict() for m in hm]}, OUT / "final_models.pt")

    tc = pick(cases, test)
    f = {"LV": [T.last_value_forecast(c) for c in tc], "SE": [T.single_exponential_forecast(c) for c in tc],
         "RG": [T.rg_y(c.t_fore, rg[i]) for c, i in zip(tc, test)], "ME": [T.rg_y(c.t_fore, me[i]) for c, i in zip(tc, test)],
         "HR": T.ensemble_forecasts(hr, T.Batch(tc, pick(rg, test))), "HM": T.ensemble_forecasts(hm, T.Batch(tc, pick(me, test)))}
    base, chosen = cv["baseline"], cv["chosen"]
    f["ST"] = [T.stack(m, b, cv["stack_weight_on_model"]) for m, b in zip(f[cv["stack_base"]], f[base])]
    r = {m: np.array([T.rmse(c, x) for c, x in zip(tc, f[m])]) for m in f}
    mm = {m: np.array([T.mae_mm(c, x) for c, x in zip(tc, f[m])]) for m in f}
    main = {"difference": f"{chosen} minus {base}", **bootstrap(r[chosen] - r[base]), **compare(r[chosen], r[base])}
    claim = "better" if main["high"] < 0 else ("worse" if main["low"] > 0 else "no difference shown")

    studies = sorted({c.study for c in tc})
    by_study = {}
    for s in studies:
        idx = [n for n, c in enumerate(tc) if c.study == s]
        by_study[s] = {**bootstrap((r[chosen] - r[base])[idx]), **compare(r[chosen][idx], r[base][idx])}

    transfer = {}
    for s in studies:
        fp = [i for i in fit_part if cases[i].study != s]
        sp = [i for i in stop_part if cases[i].study != s]
        model = train(pick(cases, fp), pick(rg, fp), pick(cases, sp), pick(rg, sp), 1, use_arm=False, tag=f"transfer-{s}")
        idx = [n for n, c in enumerate(tc) if c.study == s]
        sc = [tc[n] for n in idx]
        fc = T.ensemble_forecasts([model], T.Batch(sc, [rg[test[n]] for n in idx], use_arm=False))
        tr = np.array([T.rmse(c, x) for c, x in zip(sc, fc)])
        transfer[s] = {"difference": f"HR trained without {s} minus {base}", "trained_on": len(fp),
                       **bootstrap(tr - r[base][idx]), **compare(tr, r[base][idx])}

    summary = {m: {"median": round(float(np.median(v)), 4), "iqr": [round(float(np.percentile(v, 25)), 4), round(float(np.percentile(v, 75)), 4)],
                   "mean": round(float(v.mean()), 4), "mean_abs_error_mm": round(float(mm[m].mean()), 2),
                   **({} if m == base else compare(v, r[base]))} for m, v in r.items()}
    result = {"design": "research/preregistration/tumor_size.md", "design_sha256": design_sha, "data_sha256": DATA_SHA256,
              "utc": datetime.now(timezone.utc).isoformat(), "runtime_seconds": round(time.time() - started, 1),
              "loader_report": report, "patients": {"eligible": len(cases), "fit": len(fit_part), "early_stopping": len(stop_part), "test": len(test)},
              "prior": {k: [round(a, 4), round(b, 4)] for k, (a, b) in prior.items()}, "baseline": base, "chosen": chosen,
              "cross_validation": cv, "claim": claim, "main": main, "rmse_by_model": summary, "by_study": by_study, "transfer": transfer}
    (OUT / "results.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    with open(OUT / "test_run_ledger.jsonl", "a", encoding="utf-8") as ledger:
        ledger.write(json.dumps({"utc": result["utc"], "design_sha256": design_sha, "chosen": chosen, "baseline": base, "claim": claim}) + "\n")
    log(f"Main result ({chosen} minus {base}): {main}; claim: {claim}")
    return 0


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cv", action="store_true")
    mode.add_argument("--final-test", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(4)
    if args.cv:
        cross_validate()
        return 0
    return final_test()


if __name__ == "__main__":
    sys.exit(main())
