"""
backend/python/tests/scientific/test_benchmark_record.py

Keeps the benchmark record honest: built from result files, with every published number traceable to a source.
"""

import json

import pytest

from scripts import build_benchmark_comparison as record

ENTRIES = json.loads(record.PUBLISHED_PATH.read_text(encoding="utf-8"))["entries"]


def test_record_matches_the_result_files():
    assert record.OUTPUT_PATH.read_text(encoding="utf-8") == record.render()


@pytest.mark.parametrize("entry", ENTRIES, ids=[e["id"] for e in ENTRIES])
def test_published_entries_are_traceable(entry):
    assert entry.get("pmid") or entry.get("url")
    assert entry["must_contain"] and entry["metrics"] and entry["why"]
    assert entry["comparability"] in record.COMPARABILITY
    assert entry["area"] in {area for area, _ in record.SECTIONS}


def test_only_the_shared_dataset_is_labelled_same_data():
    assert [e["id"] for e in ENTRIES if e["comparability"] == "same_data"] == ["uci_wdbc"]


def test_record_leads_with_the_comparison_limits():
    text = record.OUTPUT_PATH.read_text(encoding="utf-8")
    assert text.index("do not rank systems") < text.index("## 1.")
    assert "no clinician validation" in text


def test_first_untouched_external_result_is_reported():
    text = record.OUTPUT_PATH.read_text(encoding="utf-8")
    assert "First untouched external test | 3467 | 69.9%" in text
