import pytest

from soilx.vocab import ANALYTES, POOLS, normalize_unit


@pytest.mark.parametrize("raw,norm", [
    ("ppm", "mg/kg"), ("mg/kg", "mg/kg"), ("meq/100g", "cmol(+)/kg"), ("meq /100 g", "cmol(+)/kg"),
    ("‰", "g/kg"), ("mmhos/cm", "dS/m"), ("dS/m", "dS/m"), ("%", "%"), ("kg N/ha", "kg/ha"),
    ("g Zn/ha", "g/ha"), ("µg Fe/kg", "µg/kg"), ("mg P2O5/100 g", "mg/100g"),
    ("mmol+/kg", "mmol(+)/kg"), ("mmol Ca/l", "mmol/l"), ("lb/A", "lb/acre"), ("mg C/kg", "mg/kg"),
    ("kg/m3", "kg/m3"), ("mm", "mm"), ("score", "1"), (None, "1"), ("meq/meq", "1"),
])
def test_normalize_unit(raw, norm):
    assert normalize_unit(raw) == norm


def test_unknown_unit():
    assert normalize_unit("furlongs") is None


def test_normalize_idempotent_on_canonical():
    for canon in ["mg/kg", "cmol(+)/kg", "g/kg", "dS/m", "%", "kg/ha", "g/ha", "µg/kg",
                  "mg/100g", "mmol(+)/kg", "mmol/l", "lb/acre", "kg/m3", "mm", "1"]:
        assert normalize_unit(canon) == canon


def test_vocab_has_unmapped_and_core():
    assert {"unmapped", "pH", "K", "CEC", "sand"} <= ANALYTES
    assert "exchangeable" in POOLS


@pytest.mark.parametrize("raw", ["% moisture", "vol%", "% vol", "% (v/v)", "% (w/w)", "% m/m"])
def test_percent_variants(raw):
    assert normalize_unit(raw) == "%"
