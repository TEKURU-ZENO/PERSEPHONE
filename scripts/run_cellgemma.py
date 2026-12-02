"""
CellGemma, offline (research/preregistration/cellgemma.md). Run with the CellGemma environment's Python, which has
a transformers version that knows Gemma 4; the app itself never imports the model.

    <cellgemma-python> scripts/run_cellgemma.py --probe          # timing only: the model card's example, not scored
    <cellgemma-python> scripts/run_cellgemma.py --input-check    # Step 3: bulk against pseudobulk input
    <cellgemma-python> scripts/run_cellgemma.py --generate       # fill the cache for the test's drug x cell-line pairs
    python             scripts/run_cellgemma.py --final-test     # score once from the cache; refuses to run again

Every generation is appended to research/results/cellgemma/predictions.jsonl with the model revision, weight hashes,
precision, settings and date; generation skips pairs already in the cache, so a stopped run resumes.
"""
import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.python.compute.cell_response import cellgemma as CG  # noqa: E402

DESIGN = ROOT / "research" / "preregistration" / "cellgemma.md"
OUT = CG.RESULTS
PRECISION = CG.Generator.PRECISION_NF4_PLE_CPU


def log(message):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


def hub_file(name):
    from huggingface_hub import hf_hub_download
    return Path(hf_hub_download(CG.MODEL_ID, name, revision=CG.REVISION))


def tahoe_reference():
    controls = json.loads(hub_file("controls_sample.json").read_text(encoding="utf-8"))
    decoder, mean_delta = CG.load_decoder(hub_file("decoders/tahoe/config.json").parent)
    return controls, decoder, mean_delta


def probe():
    """The model card's Panobinostat example on the first bundled A549 control, to measure time per prediction."""
    import torch

    controls, decoder, mean_delta = tahoe_reference()
    t = controls["tahoe"]
    genes = [g.upper() for g in t["genes"]]
    control = np.array(t["cells"][0]["expression"], dtype=np.float32)
    baseline = CG.mean_shift(control, genes, mean_delta)
    perturbation = CG.drug_text("Panobinostat", "Cc1[nH]c2ccccc2c1CCNCc1ccc(/C=C/C(=O)NO)cc1", 0.5)
    prompt = CG.build_prompt(perturbation, genes, control, baseline)
    started = time.time()
    gen = CG.Generator(PRECISION)
    log(f"loaded in {time.time() - started:.0f} s; GPU memory {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB")
    for seed in (1, 2):
        started = time.time()
        text, n = gen.generate(prompt, seed)
        seconds = time.time() - started
        up, down = CG.parse_genes(text, genes)
        lfc = CG.reconstruct(text, genes, control, baseline, decoder)
        CG.append(CG.Prediction(task="probe", decoder="tahoe", perturbation=perturbation, cell="A549:bundled_control_0",
                                input_kind="bundled_control", seed=seed, prompt_sha256=CG.prompt_hash(prompt), text=text, up=up,
                                down=down, new_tokens=n, seconds=round(seconds, 1), precision=PRECISION))
        log(f"seed {seed}: {n} new tokens in {seconds:.0f} s ({n / max(seconds, 1e-9):.1f} tokens/s); {len(up)} up, {len(down)} down; "
            f"max |LFC| {np.abs(lfc).max():.3f}; peak GPU {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB")


def probe_batch(size=4):
    """Throughput with several prompts at once: the same example on the first `size` bundled A549 controls."""
    import torch

    controls, decoder, mean_delta = tahoe_reference()
    t = controls["tahoe"]
    genes = [g.upper() for g in t["genes"]]
    perturbation = CG.drug_text("Panobinostat", "Cc1[nH]c2ccccc2c1CCNCc1ccc(/C=C/C(=O)NO)cc1", 0.5)
    cells = [np.array(t["cells"][i]["expression"], dtype=np.float32) for i in range(size)]
    prompts = [CG.build_prompt(perturbation, genes, c, CG.mean_shift(c, genes, mean_delta)) for c in cells]
    gen = CG.Generator(PRECISION)
    started = time.time()
    outputs = gen.generate_batch(prompts, seed=1)
    seconds = time.time() - started
    for i, ((text, n), prompt) in enumerate(zip(outputs, prompts)):
        up, down = CG.parse_genes(text, genes)
        CG.append(CG.Prediction(task="probe", decoder="tahoe", perturbation=perturbation, cell=f"A549:bundled_control_{i}",
                                input_kind="bundled_control", seed=1001, prompt_sha256=CG.prompt_hash(prompt), text=text, up=up,
                                down=down, new_tokens=n, seconds=round(seconds / size, 1), precision=f"{PRECISION}; batch {size}"))
    total = sum(n for _, n in outputs)
    log(f"batch of {size}: {total} new tokens in {seconds:.0f} s ({total / max(seconds, 1e-9):.1f} tokens/s overall, "
        f"{seconds / size:.0f} s per prediction); peak GPU {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB")


# ---------------------------------------------------------------------------------------------------------------
# The design's fixed choices
# ---------------------------------------------------------------------------------------------------------------

BATCH = 4
CHECK_SALT, PICK_SALT = "persephone-cellgemma-check-v1:", "persephone-cellgemma-pick-v1:"
CHECK_DRUGS, TEST_DRUGS, LINES_PER_DRUG = 3, 16, 10
CONCENTRATION_UM = 0.5
CHECK_LINES = {"A549": "PR-Em6pVT", "K562": "PR-jYCMWD"}
CHECK_RESULT = OUT / "input_check.json"
CHECK_TASK = "input_check_v2"
RESULT = OUT / "results.json"
LEDGER = OUT / "test_run_ledger.jsonl"


def design_sha():
    return hashlib.sha256(DESIGN.read_bytes()).hexdigest()


def plan():
    """Everything the design fixes in advance, computed from the data's structure only (no outcome is used)."""
    from backend.python.compute.cell_response import gdsc_join as J
    from backend.python.compute.cell_response import sensitivity as S

    responses = J.load_responses()
    features = J.load_features()
    depmap = J.depmap_map()
    smiles = json.loads(J.SMILES_CACHE.read_text(encoding="utf-8"))
    eligible = responses[responses.COSMIC_ID.isin(set(features.index)) & responses.SANGER_MODEL_ID.isin(set(depmap.SangerModelID))]
    drugs = eligible.drop_duplicates("DRUG_NAME").set_index("DRUG_NAME")
    usable = [d for d in drugs.index if (smiles.get(d) or {}).get("smiles") and J.targets_of(drugs.loc[d, "PUTATIVE_TARGET"])]
    train = sorted(d for d in usable if S.split_of_drug(d) == "train")
    held = sorted(d for d in usable if S.split_of_drug(d) == "test")
    lines_of = {d: sorted(eligible[eligible.DRUG_NAME == d].SANGER_MODEL_ID.unique()) for d in usable}
    check = sorted(train, key=lambda d: S._u(CHECK_SALT, d))[:CHECK_DRUGS]
    candidates = [d for d in held if len(lines_of[d]) >= LINES_PER_DRUG]
    test = sorted(candidates, key=lambda d: S._u(PICK_SALT, d))[:TEST_DRUGS]
    pairs = [(d, line) for d in test for line in S.lines_for(d, lines_of[d], LINES_PER_DRUG)]
    return {"responses": eligible, "features": features, "depmap": depmap, "smiles": smiles, "train": train, "held": held,
            "check": check, "test": test, "pairs": pairs, "targets": {d: J.targets_of(drugs.loc[d, "PUTATIVE_TARGET"]) for d in usable}}


def bulk_profiles(profile_ids, genes):
    from backend.python.compute.cell_response import gdsc_join as J

    counts, _ = J.load_counts(set(profile_ids))
    return {pid: CG.normalise_counts(counts.loc[pid].to_dict(), genes, CG.TARGET_SUM["tahoe"]) for pid in profile_ids}


def pseudobulk_profile(controls, dataset, genes):
    """The bundled controls of one line, summed on the count scale and mapped onto the tahoe genes."""
    block = controls[dataset]
    summed = np.expm1(np.array([c["expression"] for c in block["cells"]], dtype=np.float64)).sum(axis=0)
    return CG.normalise_counts({g.upper(): v for g, v in zip(block["genes"], summed)}, genes, CG.TARGET_SUM["tahoe"])


def run_batches(gen, jobs, seed_base, task):
    """jobs: (perturbation, cell, input_kind, prompt). Batches already fully cached are skipped (resume)."""
    done = CG.cached()
    for b in range(0, len(jobs), BATCH):
        batch = jobs[b:b + BATCH]
        seed = seed_base + b // BATCH
        if all((task, p, c, k, seed) in done for p, c, k, _ in batch):
            continue
        started = time.time()
        outputs = gen.generate_batch([prompt for *_, prompt in batch], seed)
        seconds = time.time() - started
        for (perturbation, cell, kind, prompt), (text, n) in zip(batch, outputs):
            up, down = CG.parse_genes(text, GENES)
            CG.append(CG.Prediction(task=task, decoder="tahoe", perturbation=perturbation, cell=cell, input_kind=kind, seed=seed,
                                    prompt_sha256=CG.prompt_hash(prompt), text=text, up=up, down=down, new_tokens=n,
                                    seconds=round(seconds / len(batch), 1), precision=f"{PRECISION}; batch {BATCH}"))
        log(f"{task} batch {b // BATCH + 1}/{(len(jobs) + BATCH - 1) // BATCH} (seed {seed}) in {seconds:.0f} s")


def run_singly(gen, jobs, seeds, task):
    """Each job alone (no padding), with its own seed. Jobs already cached are skipped (resume)."""
    done = CG.cached()
    for i, ((perturbation, cell, kind, prompt), seed) in enumerate(zip(jobs, seeds)):
        if (task, perturbation, cell, kind, seed) in done:
            continue
        started = time.time()
        text, n = gen.generate(prompt, seed)
        up, down = CG.parse_genes(text, GENES)
        CG.append(CG.Prediction(task=task, decoder="tahoe", perturbation=perturbation, cell=cell, input_kind=kind, seed=seed,
                                prompt_sha256=CG.prompt_hash(prompt), text=text, up=up, down=down, new_tokens=n,
                                seconds=round(time.time() - started, 1), precision=f"{PRECISION}; unbatched"))
        log(f"{task} {i + 1}/{len(jobs)} (seed {seed}): {n} tokens in {time.time() - started:.0f} s")


def equal_length_batches(gen, jobs, size=BATCH):
    """Amendment 1: consecutive jobs of the same drug and the same token length, up to `size`; anything else alone."""
    lengths = [len(gen.tokenizer(CG.wrap(prompt), add_special_tokens=False).input_ids) for *_, prompt in jobs]
    batches, current = [], []
    for job, n in zip(jobs, lengths):
        if current and (len(current) == size or job[0] != current[0][0][0] or n != current[0][1]):
            batches.append([j for j, _ in current])
            current = []
        current.append((job, n))
    if current:
        batches.append([j for j, _ in current])
    return batches


def run_equal_length(gen, jobs, seed_base, task):
    done = CG.cached()
    batches = equal_length_batches(gen, jobs)
    for b, batch in enumerate(batches):
        seed = seed_base + b
        if all((task, p, c, k, seed) in done for p, c, k, _ in batch):
            continue
        started = time.time()
        outputs = [gen.generate(batch[0][3], seed)] if len(batch) == 1 else gen.generate_batch([j[3] for j in batch], seed)
        seconds = time.time() - started
        for (perturbation, cell, kind, prompt), (text, n) in zip(batch, outputs):
            up, down = CG.parse_genes(text, GENES)
            CG.append(CG.Prediction(task=task, decoder="tahoe", perturbation=perturbation, cell=cell, input_kind=kind, seed=seed,
                                    prompt_sha256=CG.prompt_hash(prompt), text=text, up=up, down=down, new_tokens=n,
                                    seconds=round(seconds / len(batch), 1), precision=f"{PRECISION}; equal-length batch {len(batch)}"))
        log(f"{task} batch {b + 1}/{len(batches)} ({len(batch)} prompts, seed {seed}) in {seconds:.0f} s")


GENES = []


def residual(text, control, mean_delta, decoder):
    baseline = CG.mean_shift(control, GENES, mean_delta)
    return CG.reconstruct(text, GENES, control, baseline, decoder) - (baseline - control)


def input_check():
    from backend.python.compute.cell_response import sensitivity as S

    controls, decoder, mean_delta = tahoe_reference()
    GENES[:] = [g.upper() for g in controls["tahoe"]["genes"]]
    p = plan()
    bulk = bulk_profiles(CHECK_LINES.values(), GENES)
    inputs = {("A549", "bulk"): bulk[CHECK_LINES["A549"]], ("K562", "bulk"): bulk[CHECK_LINES["K562"]],
              ("A549", "pseudobulk"): pseudobulk_profile(controls, "tahoe", GENES),
              ("K562", "pseudobulk"): pseudobulk_profile(controls, "k562", GENES)}
    perturbations = {d: CG.drug_text(d, p["smiles"][d]["smiles"], CONCENTRATION_UM) for d in p["check"]}

    def job(drug, line, kind):
        control = inputs[(line, kind)]
        return (perturbations[drug], line, kind, CG.build_prompt(perturbations[drug], GENES, control, CG.mean_shift(control, GENES, mean_delta)))

    first = [job(d, line, kind) for d in p["check"] for line in CHECK_LINES for kind in ("bulk", "pseudobulk")]
    second = [job(d, line, "pseudobulk") for d in p["check"] for line in CHECK_LINES]
    log(f"input check: drugs {p['check']}; {len(first) + len(second)} predictions")
    gen = CG.Generator(PRECISION)
    # Amendment 1: every prompt alone, with the seed its position had in the first run.
    run_singly(gen, first, [1000 + i // BATCH for i in range(len(first))], CHECK_TASK)
    run_singly(gen, second, [1500 + i // BATCH for i in range(len(second))], CHECK_TASK)

    rows = [x for x in CG.read_cache() if x.task == CHECK_TASK]
    get = lambda pert, line, kind, base: next(x for x in rows if x.perturbation == pert and x.cell == line and x.input_kind == kind and x.seed // 500 == base // 500)
    r_bp, r_pp, detail = [], [], []
    for d in p["check"]:
        for line in CHECK_LINES:
            pert = perturbations[d]
            b = residual(get(pert, line, "bulk", 1000).text, inputs[(line, "bulk")], mean_delta, decoder)
            a1 = residual(get(pert, line, "pseudobulk", 1000).text, inputs[(line, "pseudobulk")], mean_delta, decoder)
            a2 = residual(get(pert, line, "pseudobulk", 1500).text, inputs[(line, "pseudobulk")], mean_delta, decoder)
            r_bp.append(S.residual_agreement(b, a1))
            r_pp.append(S.residual_agreement(a1, a2))
            detail.append({"drug": d, "line": line, "r_bulk_vs_pseudobulk": round(r_bp[-1], 4), "r_pseudobulk_vs_pseudobulk": round(r_pp[-1], 4)})
    med_bp, med_pp = float(np.median(r_bp)), float(np.median(r_pp))
    verdict = "accepted" if med_bp >= 0.8 * med_pp else "rejected"
    out = {"design_sha256": design_sha(), "utc": datetime.now(timezone.utc).isoformat(), "drugs": p["check"],
           "median_r_bulk_vs_pseudobulk": round(med_bp, 4), "median_r_pseudobulk_vs_pseudobulk": round(med_pp, 4),
           "threshold": round(0.8 * med_pp, 4), "verdict": verdict, "pairs": detail, "task": CHECK_TASK,
           "generation": "each prompt alone (Amendment 1)"}
    CHECK_RESULT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    log(f"input check: median r bulk/pseudobulk {med_bp:.3f}, pseudobulk/pseudobulk {med_pp:.3f}; bulk input {verdict}")
    return verdict


def diagnose():
    """
    Regenerates two input-check prompts one at a time (no padding) to tell a batching artifact from the model's own
    behaviour. Same prompt text (checked by hash), same seed; recorded as task "diagnostic", never scored.
    """
    controls, decoder, mean_delta = tahoe_reference()
    GENES[:] = [g.upper() for g in controls["tahoe"]["genes"]]
    p = plan()
    bulk = bulk_profiles(CHECK_LINES.values(), GENES)
    inputs = {("A549", "pseudobulk"): pseudobulk_profile(controls, "tahoe", GENES), ("K562", "bulk"): bulk[CHECK_LINES["K562"]]}
    batched = {(x.perturbation, x.cell, x.input_kind, x.seed): x for x in CG.read_cache() if x.task == "input_check"}
    gen = CG.Generator(PRECISION)
    done = {(x.perturbation, x.cell, x.input_kind, x.seed) for x in CG.read_cache() if x.task == "diagnostic"}
    for drug, line, kind, seed in (("PD0325901", "A549", "pseudobulk", 1000), ("Mirin", "K562", "bulk", 1001)):
        pert = CG.drug_text(drug, p["smiles"][drug]["smiles"], CONCENTRATION_UM)
        control = inputs[(line, kind)]
        prompt = CG.build_prompt(pert, GENES, control, CG.mean_shift(control, GENES, mean_delta))
        if (pert, line, kind, seed) in done:
            continue
        old = batched[(pert, line, kind, seed)]
        assert old.prompt_sha256 == CG.prompt_hash(prompt), "prompt differs from the batched run"
        started = time.time()
        text, n = gen.generate(prompt, seed)
        up, down = CG.parse_genes(text, GENES)
        CG.append(CG.Prediction(task="diagnostic", decoder="tahoe", perturbation=pert, cell=line, input_kind=kind, seed=seed,
                                prompt_sha256=old.prompt_sha256, text=text, up=up, down=down, new_tokens=n,
                                seconds=round(time.time() - started, 1), precision=f"{PRECISION}; unbatched"))
        log(f"{drug}/{line}/{kind}: unbatched {n} tokens ({len(up)} up, {len(down)} down); batched had {old.new_tokens} ({len(old.up)} up, {len(old.down)} down)")


def generate():
    if not CHECK_RESULT.exists():
        print("Run --input-check first.", file=sys.stderr)
        return 3
    check = json.loads(CHECK_RESULT.read_text(encoding="utf-8"))
    if check["design_sha256"] != design_sha():
        print("The design changed after the input check.", file=sys.stderr)
        return 4
    if check["verdict"] != "accepted":
        print("Bulk input was rejected by the input check; by the design, the main test is not run.", file=sys.stderr)
        return 5
    controls, decoder, mean_delta = tahoe_reference()
    GENES[:] = [g.upper() for g in controls["tahoe"]["genes"]]
    p = plan()
    profile_of = dict(zip(p["depmap"].SangerModelID, p["depmap"].ProfileID))
    bulk = bulk_profiles({profile_of[line] for _, line in p["pairs"]}, GENES)
    jobs = []
    for drug, line in p["pairs"]:
        pert = CG.drug_text(drug, p["smiles"][drug]["smiles"], CONCENTRATION_UM)
        control = bulk[profile_of[line]]
        jobs.append((pert, line, "bulk", CG.build_prompt(pert, GENES, control, CG.mean_shift(control, GENES, mean_delta))))
    log(f"test: {len(p['test'])} drugs, {len(jobs)} predictions: {p['test']}")
    gen = CG.Generator(PRECISION)
    run_equal_length(gen, jobs, 2000, "test")
    return 0


def final_test():
    from backend.python.compute.cell_response import gdsc_join as J
    from backend.python.compute.cell_response import sensitivity as S
    from scipy.stats import wilcoxon

    if RESULT.exists():
        print("results.json exists: the test has been run. It is run once.", file=sys.stderr)
        return 2
    check = json.loads(CHECK_RESULT.read_text(encoding="utf-8")) if CHECK_RESULT.exists() else None
    if not check or check["design_sha256"] != design_sha() or check["verdict"] != "accepted":
        print("No accepted input check under this design.", file=sys.stderr)
        return 3
    controls, decoder, mean_delta = tahoe_reference()
    GENES[:] = [g.upper() for g in controls["tahoe"]["genes"]]
    p = plan()
    cache = {(x.perturbation, x.cell): x for x in CG.read_cache() if x.task == "test"}
    profile_of = dict(zip(p["depmap"].SangerModelID, p["depmap"].ProfileID))
    missing = [(d, l) for d, l in p["pairs"] if (CG.drug_text(d, p["smiles"][d]["smiles"], CONCENTRATION_UM), l) not in cache]
    if missing:
        print(f"{len(missing)} predictions are not in the cache yet; run --generate.", file=sys.stderr)
        return 4
    bulk = bulk_profiles({profile_of[line] for _, line in p["pairs"]}, GENES)
    prolif = J.proliferation_genes()

    # Baseline: ridge on target alterations and mutations, trained on the training drugs.
    feats = p["features"]
    mutation_columns = sorted(c for c in feats.columns if c.endswith("_mut"))
    cna_columns = [(c, *J.cna_genes(c)) for c in feats.columns if c.startswith(("gain", "loss"))]
    resp = p["responses"]

    def design_rows(drug, lines):
        sub = resp[(resp.DRUG_NAME == drug) & resp.SANGER_MODEL_ID.isin(lines)].drop_duplicates("SANGER_MODEL_ID").set_index("SANGER_MODEL_ID").loc[lines]
        x = np.vstack([S.baseline_features(p["targets"][drug], feats.loc[c].to_dict(), mutation_columns, cna_columns) for c in sub.COSMIC_ID])
        return x, -sub.LN_IC50.to_numpy(dtype=float)

    rows = {}
    for d in p["train"]:
        lines = sorted(resp[resp.DRUG_NAME == d].SANGER_MODEL_ID.unique())
        x, y = design_rows(d, lines)
        rows[d] = (x, S.within_drug_z(y))
    alpha, cv_scores = S.choose_alpha(rows)
    coef = S.fit_ridge(np.vstack([r[0] for r in rows.values()]), np.concatenate([r[1] for r in rows.values()]), alpha)

    per_drug = []
    for d in p["test"]:
        lines = [l for dd, l in p["pairs"] if dd == d]
        x, sensitivity = design_rows(d, lines)
        pert = CG.drug_text(d, p["smiles"][d]["smiles"], CONCENTRATION_UM)
        cg = []
        for line in lines:
            control = bulk[profile_of[line]]
            lfc = CG.reconstruct(cache[(pert, line)].text, GENES, control, CG.mean_shift(control, GENES, mean_delta), decoder)
            cg.append(-CG.gene_set_score(lfc, GENES, prolif))
        base = S.predict_ridge(coef, x)
        combo = S.within_drug_z(np.array(cg)) + S.within_drug_z(base)
        per_drug.append({"drug": d, "in_tahoe": J.normalise_name(d) in set(J.tahoe_drugs().key), "lines": len(lines),
                         "rho_cellgemma": S.drug_spearman(cg, sensitivity), "rho_baseline": S.drug_spearman(base, sensitivity),
                         "rho_combined": S.drug_spearman(combo, sensitivity)})
    cgr = np.array([r["rho_cellgemma"] for r in per_drug])
    bar = np.array([r["rho_baseline"] for r in per_drug])
    diff = cgr - bar
    main = S.bootstrap_mean(diff)
    try:
        main["wilcoxon_p_two_sided"] = round(float(wilcoxon(cgr, bar).pvalue), 6)
    except ValueError:
        main["wilcoxon_p_two_sided"] = None
    main["cellgemma_better_drugs"], main["cellgemma_worse_drugs"] = int((diff > 0).sum()), int((diff < 0).sum())
    unseen = [i for i, r in enumerate(per_drug) if not r["in_tahoe"]]
    result = {"design": "research/preregistration/cellgemma.md", "design_sha256": design_sha(), "utc": datetime.now(timezone.utc).isoformat(),
              "model": f"{CG.MODEL_ID}@{CG.REVISION}", "precision": f"{PRECISION}; batch {BATCH}", "input_check": check,
              "baseline": {"alpha": alpha, "cv_mean_rho": {str(k): round(v, 4) for k, v in cv_scores.items()}, "training_drugs": len(rows)},
              "main": {"difference": "rho CellGemma minus rho baseline", **main}, "claim": S.claim(main),
              "cellgemma_alone": S.bootstrap_mean(cgr), "baseline_alone": S.bootstrap_mean(bar),
              "combined_minus_baseline": S.bootstrap_mean(np.array([r["rho_combined"] for r in per_drug]) - bar),
              "unseen_in_tahoe": S.bootstrap_mean(diff[unseen]) if len(unseen) >= 2 else {"drugs": len(unseen)},
              "per_drug": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in per_drug]}
    RESULT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps({"utc": result["utc"], "design_sha256": result["design_sha256"], "claim": result["claim"]}) + "\n")
    log(f"main: {result['main']}; claim: {result['claim']}")
    return 0


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--probe", action="store_true")
    mode.add_argument("--probe-batch", type=int)
    mode.add_argument("--plan", action="store_true", help="print the fixed drugs and lines (no generation, no scoring)")
    mode.add_argument("--input-check", action="store_true")
    mode.add_argument("--generate", action="store_true")
    mode.add_argument("--diagnose", action="store_true")
    mode.add_argument("--check-then-generate", action="store_true")
    mode.add_argument("--final-test", action="store_true")
    args = parser.parse_args()
    if args.probe:
        probe()
    elif args.probe_batch:
        probe_batch(args.probe_batch)
    elif args.plan:
        p = plan()
        print(json.dumps({"check_drugs": p["check"], "test_drugs": p["test"], "pairs": len(p["pairs"]), "training_drugs": len(p["train"]),
                          "held_out_usable": len(p["held"])}, indent=1))
    elif args.input_check:
        input_check()
    elif args.generate:
        return generate()
    elif args.diagnose:
        diagnose()
    elif args.check_then_generate:
        if input_check() == "accepted":
            return generate()
        return 5
    elif args.final_test:
        return final_test()
    return 0


if __name__ == "__main__":
    sys.exit(main())
