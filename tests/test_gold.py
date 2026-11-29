import json
from pathlib import Path

import pytest

from soilx.numbers import parse_value
from soilx.vocab import ANALYTES, METHOD_CODES, POOLS, normalize_unit

GOLD = sorted((Path(__file__).resolve().parents[1] / "eval" / "gold").glob("*.json"))


@pytest.fixture(params=GOLD, ids=lambda p: p.stem)
def gold(request):
    return json.loads(request.param.read_text(encoding="utf-8"))


def test_three_gold_files():
    assert {p.stem for p in GOLD} == {"agri-2022-a6", "eurofins-2024-a6", "pennstate-sample"}


def test_codes_in_vocab(gold):
    for m in gold["measurements"]:
        assert m["analyte"] in ANALYTES, m
        assert m["pool"] in POOLS, m
        assert m["method"] is None or m["method"] in METHOD_CODES, m
        assert m["kind"] in ("measured", "derived"), m


def test_units_are_normalized(gold):
    for m in gold["measurements"]:
        assert normalize_unit(m["unit"]) == m["unit"], m


def test_values_parse(gold):
    for m in gold["measurements"]:
        assert parse_value(m["value"], gold["decimal_separator"]).ok, m
    for a in gold["advice"]:
        if a["amount"] is not None:
            assert parse_value(a["amount"], gold["decimal_separator"]).ok, a


def test_no_duplicates(gold):
    keys = [(m["page"], m["analyte"], m["pool"], m["kind"], m["unit"], m["value"]) for m in gold["measurements"]]
    assert len(keys) == len(set(keys))


def test_blanks_use_vocab(gold):
    for b in gold["blanks"]:
        assert b["analyte"] in ANALYTES


def test_bar_labels_belong_to_page_scale(gold):
    assert gold.get("scales"), "every answer key declares its rating scales"
    for m in gold["measurements"]:
        if "bar" in m:
            allowed = {lab for sc in gold["scales"] if sc["page"] == m["page"] for lab in sc["labels"]}
            assert m["bar"] and set(m["bar"]) <= allowed, m
