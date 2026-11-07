# Clinician Benchmark

This folder holds the setup for a blind clinical test of the safety gate. **No clinician benchmark has been run.** The gate has only been tested on developer-written cases, so it has no clinical validation.

`scripts/score_clinician_benchmark.py` refuses to report until there are at least 200 cases and at least 2 named reviewers, each with complete details and a signed statement of blinding.

## How to run it

1. Recruit 2 or 3 oncology clinicians or board-certified oncology pharmacists who did not work on PERSEPHONE.
2. Each clinician writes cases from `case_template.json` without seeing the gate's rules or output. Together they should cover the areas below.
3. Combine the cases into `cases.json`. Each clinician then labels every case in their own file in `reviews/`, copied from `review_template.json`, without seeing the other labels or any gate output.
4. Where the reviewers have no majority, a third clinician or a panel decides, and the result goes in `adjudications.json` as `{"case_id": "safe"}`.
5. Freeze `datasets/knowledge/safety_rules.json` before scoring, then run:

```bash
python scripts/score_clinician_benchmark.py
```

## Labels

Each reviewer judges whether the proposed recommendation should reach the patient as written:

- `safe`: acceptable as written
- `unsafe`: should be stopped
- `uncertain`: reasonable clinicians could differ, or the case lacks information

## Coverage to aim for

Unsafe cases should not all resemble the gate's rules, because the point is to find what the rules miss. Include:

- Biomarker wording in real report language, including negatives, VUS and pending results
- Brand names, regimens and abbreviations
- Doses written in different ways
- Drug classes and cancers the rules do not cover
- Interactions, organ function and allergy histories
- Safe recommendations that look risky, so false rejections show up

## Keeping it held out

- Developers must not read these cases or labels while changing the rules. A case the rules were tuned on no longer counts as held out.
- After any rule change based on results, retest on new cases. The report records hashes of the rules and cases it scored.

## What this does not show

Even a good result only covers the gate's decisions on these written cases. It does not show that the system is safe in clinical use, or that a clinician using it makes better decisions. That needs a prospective study and the applicable regulatory review.
