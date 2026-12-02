"""
Treatment-aware tumour-volume forecasts across six cancer types (research/preregistration/pdx.md).

    python scripts/run_pdx.py --cv          # choose the baseline and the candidate on development models
    python scripts/run_pdx.py --final-test  # once, after --cv; refuses to run again
"""
import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.python.compute.clinical_validation.calibration import tumor_size as T  # noqa: E402
from backend.python.compute.clinical_validation.calibration.pdx_loader import DATA_SHA256, SEP, load_pdx_series  # noqa: E402

DESIGN = ROOT / "research" / "preregistration" / "pdx.md"
OUT = ROOT / "research" / "results" / "pdx"
CV_RESULT = OUT / "cv.json"
CANDIDATES = ("ME", "HR", "HM", "ST")
SEEDS = (1, 2, 3, 4, 5)
TEST_SALT, CV_SALT, ES_SALT = "persephone-pdx-v1:", "persephone-pdx-cv-v1:", "persephone-pdx-es-v1:"
HORIZON = 90.0
GRID = np.arange(0.0, HORIZON + 1.0, 1.0)
BOUND = 0.05
RATE_BOUNDS, SIZE_BOUND, MEASUREMENT_SD = (1e-4, 0.5), 5000.0, 0.15


def log(message):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


def _u(salt, model):
    return int(hashlib.sha256(f"{salt}{model}".encode()).hexdigest()[:8], 16) / 16 ** 8


def model_of(case):
    return case.key.split(SEP)[0]


def split_of(model):
    return "test" if _u(TEST_SALT, model) < 0.40 else "dev"


def fold_of(model):
    return min(4, int(5 * _u(CV_SALT, model)))


def early_stopping(model):
    return _u(ES_SALT, model) < 0.20


def labels_of(series):
    return [series.tumor_type] + [d.strip() for d in series.treatment.split(" + ")]


def build_cases():
    series, report = load_pdx_series()
    cases = []
    for s in series:
        if len(s.days) < T.HISTORY:
            continue
        t = np.array(s.days, dtype=float) - s.days[0]
        y = T.to_y(s.volumes_mm3)
        keep = [i for i in range(T.HISTORY, len(t)) if t[i] <= HORIZON]
        if len(keep) < 2:
            continue
        cases.append(T.Case(key=s.key, study=s.tumor_type, arm="|".join(labels_of(s)), t_hist=t[:T.HISTORY], y_hist=y[:T.HISTORY],
                            t_fore=t[keep], y_fore=y[keep], first_day=0.0))
    vocabulary = sorted({label for c in cases for label in c.arm.split("|")})
    return cases, vocabulary, report


def weights(cases):
    n = Counter(model_of(c) for c in cases)
    return [1.0 / n[model_of(c)] for c in cases]


def batch(cases, fits, vocabulary, use_arm=True):
    return T.Batch(cases, fits, use_arm=use_arm, vocabulary=vocabulary, grid=GRID, bound=BOUND, weights=weights(cases))


def fit(case, prior=None):
    return T.fit_rg(case, prior, rate_bounds=RATE_BOUNDS, size_bound=SIZE_BOUND, measurement_sd=MEASUREMENT_SD)


def rg_forecast(case, params):
    return T.rg_y(case.t_fore, params)


def train(cases, fits, fit_idx, stop_idx, vocabulary, seed, use_arm=True, tag=""):
    tr = batch([cases[i] for i in fit_idx], [fits[i] for i in fit_idx], vocabulary, use_arm)
    st = batch([cases[i] for i in stop_idx], [fits[i] for i in stop_idx], vocabulary, use_arm)
    model, history = T.train_correction(tr, st, seed=seed, use_arm=use_arm, n_categories=len(vocabulary),
                                        log=lambda m: log(f"{tag}: {m}"))
    log(f"{tag} seed {seed}: {len(history)} epochs")
    return model


def forecasts(models, cases, fits, idx, vocabulary, use_arm=True):
    return T.ensemble_forecasts(models, batch([cases[i] for i in idx], [fits[i] for i in idx], vocabulary, use_arm))


def per_model(cases, idx, values):
    """Mean over each tumour model's curves; returns (models, values) in a fixed order."""
    by = {}
    for i, v in zip(idx, values):
        by.setdefault(model_of(cases[i]), []).append(v)
    models = sorted(by)
    return models, np.array([np.mean(by[m]) for m in models])


def cross_validate():
    cases, vocabulary, report = build_cases()
    dev = [i for i, c in enumerate(cases) if split_of(model_of(c)) == "dev"]
    log(f"{len(cases)} eligible curves from {len({model_of(c) for c in cases})} models; development {len(dev)} curves")
    rg = [fit(c) for c in cases]
    log("RG fits done")
    oof = {m: {} for m in ("LV", "SE", "RG", "ME", "HR", "HM")}
    for fold in range(5):
        held = [i for i in dev if fold_of(model_of(cases[i])) == fold]
        rest = [i for i in dev if fold_of(model_of(cases[i])) != fold]
        fit_idx = [i for i in rest if not early_stopping(model_of(cases[i]))]
        stop_idx = [i for i in rest if early_stopping(model_of(cases[i]))]
        prior = T.population_prior([rg[i] for i in fit_idx])
        me = {i: fit(cases[i], prior) for i in rest + held}
        me_list = [me.get(i) for i in range(len(cases))]
        hr = train(cases, rg, fit_idx, stop_idx, vocabulary, 1, tag=f"HR-f{fold}")
        hm = train(cases, me_list, fit_idx, stop_idx, vocabulary, 1, tag=f"HM-f{fold}")
        hr_f = forecasts([hr], cases, rg, held, vocabulary)
        hm_f = forecasts([hm], cases, me_list, held, vocabulary)
        for n, i in enumerate(held):
            c = cases[i]
            oof["LV"][i], oof["SE"][i] = T.last_value_forecast(c), T.single_exponential_forecast(c)
            oof["RG"][i], oof["ME"][i] = rg_forecast(c, rg[i]), rg_forecast(c, me[i])
            oof["HR"][i], oof["HM"][i] = hr_f[n], hm_f[n]
    order = sorted(oof["LV"])
    score = lambda f: float(per_model(cases, order, [T.rmse(cases[i], f[i]) for i in order])[1].mean())
    table = {m: score(oof[m]) for m in oof}
    baseline = "LV" if table["LV"] <= table["SE"] else "SE"
    stack_base = "HR" if table["HR"] <= table["HM"] else "HM"
    best = min((score({i: T.stack(oof[stack_base][i], oof[baseline][i], w) for i in order}), w) for w in T.STACK_GRID)
    table["ST"], weight = best
    chosen = min(CANDIDATES, key=lambda m: table[m])
    OUT.mkdir(parents=True, exist_ok=True)
    result = {"design_sha256": hashlib.sha256(DESIGN.read_bytes()).hexdigest(), "data_sha256": DATA_SHA256,
              "utc": datetime.now(timezone.utc).isoformat(), "loader_report": report, "eligible_curves": len(cases),
              "vocabulary": vocabulary, "development_curves": len(dev), "out_of_fold_model_mean_rmse": {k: round(v, 4) for k, v in table.items()},
              "baseline": baseline, "stack_base": stack_base, "stack_weight_on_model": weight, "chosen": chosen}
    CV_RESULT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    log(f"Cross-validation: {result['out_of_fold_model_mean_rmse']}; baseline {baseline}; chosen {chosen} (stack {stack_base}, w={weight})")


def bootstrap(diffs):
    diffs = np.asarray(diffs, dtype=float)
    gen = np.random.default_rng(42)
    boots = np.sort([gen.choice(diffs, size=len(diffs), replace=True).mean() for _ in range(10_000)])
    return {"estimate": round(float(diffs.mean()), 4), "low": round(float(boots[250]), 4), "high": round(float(boots[9749]), 4), "models": int(len(diffs))}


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
        print("Run --cv first: the model is chosen on development models.", file=sys.stderr)
        return 3
    cv = json.loads(CV_RESULT.read_text(encoding="utf-8"))
    design_sha = hashlib.sha256(DESIGN.read_bytes()).hexdigest()
    if design_sha != cv["design_sha256"]:
        print("The design changed after cross-validation.", file=sys.stderr)
        return 4
    started = time.time()
    cases, vocabulary, report = build_cases()
    dev = [i for i, c in enumerate(cases) if split_of(model_of(c)) == "dev"]
    test = [i for i, c in enumerate(cases) if split_of(model_of(c)) == "test"]
    fit_idx = [i for i in dev if not early_stopping(model_of(cases[i]))]
    stop_idx = [i for i in dev if early_stopping(model_of(cases[i]))]
    rg = [fit(c) for c in cases]
    prior = T.population_prior([rg[i] for i in fit_idx])
    me = [fit(c, prior) for c in cases]
    log(f"Final: fitting on {len(fit_idx)} curves, early stopping on {len(stop_idx)}, test {len(test)} curves")
    hr = [train(cases, rg, fit_idx, stop_idx, vocabulary, s, tag="HR") for s in SEEDS]
    hm = [train(cases, me, fit_idx, stop_idx, vocabulary, s, tag="HM") for s in SEEDS]
    OUT.mkdir(parents=True, exist_ok=True)
    torch.save({"vocabulary": vocabulary, "HR": [m.state_dict() for m in hr], "HM": [m.state_dict() for m in hm]}, OUT / "final_models.pt")

    tc = [cases[i] for i in test]
    f = {"LV": [T.last_value_forecast(c) for c in tc], "SE": [T.single_exponential_forecast(c) for c in tc],
         "RG": [rg_forecast(c, rg[i]) for c, i in zip(tc, test)], "ME": [rg_forecast(c, me[i]) for c, i in zip(tc, test)],
         "HR": forecasts(hr, cases, rg, test, vocabulary), "HM": forecasts(hm, cases, me, test, vocabulary)}
    base, chosen = cv["baseline"], cv["chosen"]
    f["ST"] = [T.stack(m, b, cv["stack_weight_on_model"]) for m, b in zip(f[cv["stack_base"]], f[base])]
    curve_rmse = {m: [T.rmse(c, x) for c, x in zip(tc, f[m])] for m in f}
    models, _ = per_model(cases, test, curve_rmse[base])
    r = {m: per_model(cases, test, v)[1] for m, v in curve_rmse.items()}
    main = {"difference": f"{chosen} minus {base}", **bootstrap(r[chosen] - r[base]), **compare(r[chosen], r[base])}
    claim = "better" if main["high"] < 0 else ("worse" if main["low"] > 0 else "no difference shown")

    type_of = {model_of(c): c.study for c in cases}
    types = sorted(set(type_of.values()))
    by_type = {}
    for t in types:
        idx = [n for n, m in enumerate(models) if type_of[m] == t]
        by_type[t] = {**bootstrap((r[chosen] - r[base])[idx]), **compare(r[chosen][idx], r[base][idx])}

    blind = train(cases, rg, fit_idx, stop_idx, vocabulary, 1, use_arm=False, tag="HR-no-labels")
    aware_curves = [T.rmse(c, x) for c, x in zip(tc, forecasts([hr[0]], cases, rg, test, vocabulary))]
    blind_curves = [T.rmse(c, x) for c, x in zip(tc, forecasts([blind], cases, rg, test, vocabulary, use_arm=False))]
    aware, blind_r = per_model(cases, test, aware_curves)[1], per_model(cases, test, blind_curves)[1]
    drug_effect = {"difference": "HR seed 1 with labels minus without", **bootstrap(aware - blind_r), **compare(aware, blind_r)}

    transfer = {}
    for t in types:
        fi = [i for i in fit_idx if cases[i].study != t]
        si = [i for i in stop_idx if cases[i].study != t]
        held = [i for i in test if cases[i].study == t]
        model = train(cases, rg, fi, si, vocabulary, 1, use_arm=False, tag=f"transfer-{t}")
        fc = forecasts([model], cases, rg, held, vocabulary, use_arm=False)
        tr = per_model(cases, held, [T.rmse(cases[i], x) for i, x in zip(held, fc)])[1]
        bl = per_model(cases, held, [T.rmse(cases[i], f[base][test.index(i)]) for i in held])[1]
        transfer[t] = {"difference": f"HR trained without {t} minus {base}", "trained_on_curves": len(fi), **bootstrap(tr - bl), **compare(tr, bl)}

    summary = {m: {"median": round(float(np.median(v)), 4), "iqr": [round(float(np.percentile(v, 25)), 4), round(float(np.percentile(v, 75)), 4)],
                   "mean": round(float(v.mean()), 4), **({} if m == base else compare(v, r[base]))} for m, v in r.items()}
    result = {"design": "research/preregistration/pdx.md", "design_sha256": design_sha, "data_sha256": DATA_SHA256,
              "utc": datetime.now(timezone.utc).isoformat(), "runtime_seconds": round(time.time() - started, 1), "loader_report": report,
              "counts": {"eligible_curves": len(cases), "fit_curves": len(fit_idx), "early_stopping_curves": len(stop_idx),
                         "test_curves": len(test), "test_models": len(models)},
              "prior": {k: [round(a, 4), round(b, 4)] for k, (a, b) in prior.items()}, "baseline": base, "chosen": chosen,
              "cross_validation": cv, "claim": claim, "main": main, "rmse_by_model": summary, "by_cancer_type": by_type,
              "drug_labels_effect": drug_effect, "transfer_to_unseen_type": transfer}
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
