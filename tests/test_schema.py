import pytest
from pydantic import ValidationError

from soilx.schema import (
    LabReference, LLMMeasurement, LLMOutput, Measurement, MethodInfo, Proposal, ReportMeta,
    Review, Source, UnitInfo, ValueInfo, strict_json_schema,
)


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def test_strict_everywhere():
    schema = strict_json_schema(LLMOutput)
    objects = [n for n in _walk(schema) if n.get("type") == "object"]
    assert objects, "schema has no objects"
    for obj in objects:
        assert obj.get("additionalProperties") is False, obj
        assert set(obj.get("required", [])) == set(obj.get("properties", {})), obj


def test_strict_schema_has_no_unsupported_keywords():
    schema = strict_json_schema(LLMOutput)
    for node in _walk(schema):
        for bad in ("title", "default"):
            assert bad not in node or not isinstance(node.get(bad), (str, int, float, type(None))), node


def make_llm_measurement(**kw) -> LLMMeasurement:
    base = dict(analyte="K", analyte_label="Potassio sc. K", pool="exchangeable", expressed_as=None,
                method_raw=None, method_code=None, value_raw="440", unit_raw="ppm", kind="measured",
                range_raw=None, rating_raw=None, rating=None, page=1, value_line_id="p1:L49",
                label_line_id="p1:L75", bbox=None, quote="440")
    base.update(kw)
    return LLMMeasurement(**base)


def test_model_schema_keeps_large_vocab_out_of_grammar():
    # The API rejects grammars that are too large; big vocabularies are validated in code instead.
    schema = strict_json_schema(LLMOutput)
    for node in _walk(schema):
        assert len(node.get("enum", [])) <= 12, node


def test_model_schema_within_union_and_optional_limits():
    # Structured-output limits: <= 16 union-typed params, <= 24 optional params per request.
    schema = strict_json_schema(LLMOutput)
    unions = [n for n in _walk(schema) if "anyOf" in n or isinstance(n.get("type"), list)]
    assert unions == []


def test_none_is_accepted_and_stored_as_empty():
    m = make_llm_measurement(unit_raw=None, value_line_id=None, bbox=None, rating=None)
    assert (m.unit_raw, m.value_line_id, m.bbox, m.rating) == ("", "", [], "")


def test_kind_enum_still_enforced():
    with pytest.raises(ValidationError):
        make_llm_measurement(kind="guessed")


def test_roundtrip():
    m = Measurement(
        id="m1", analyte="K", analyte_label="Potassio sc. K", pool="exchangeable", expressed_as=None,
        method=MethodInfo(raw=None, code=None),
        value=ValueInfo(raw="440", number=440.0, qualifier="=", indicative=False),
        unit=UnitInfo(raw="ppm", normalized="mg/kg"), kind="measured",
        lab_reference=LabReference(range_raw=None, low=None, high=None, rating_raw=None, rating=None),
        source=Source(page=1, value_line_ids=["p1:L49"], label_line_ids=["p1:L75"], bbox=[0.1, 0.2, 0.3, 0.4],
                      quote="440", grounding="verified"),
        review=Review(status="auto_ok", reasons=[]),
    )
    p = Proposal(
        report=ReportMeta(document_type="soil_test", lab_name="AGRI", lab_country="IT", language="it",
                          input_kind="pdf_text", decimal_separator=",", lab_sample_id="IT30415",
                          client_sample_name=None, sampling_depth_cm=None, sampling_date="2022-02-10",
                          report_date=None),
        measurements=[m], advice=[], issues=[],
    )
    again = Proposal.model_validate_json(p.model_dump_json())
    assert again == p
    assert again.schema_version == "1.0"


def test_llm_output_minimal_parses():
    out = LLMOutput.model_validate({
        "report": {"document_type": "soil_test", "lab_name": None, "lab_country": None, "language": "en",
                   "decimal_separator": ".", "lab_sample_id": None, "client_sample_name": None,
                   "depth_from_cm": None, "depth_to_cm": None, "sampling_date": None, "report_date": None},
        "measurements": [], "advice": [],
    })
    assert out.report.decimal_separator == "."


def test_rating_scales_in_model_schema():
    schema = strict_json_schema(LLMOutput)
    assert "rating_scales" in schema["properties"]
    assert "bar_label" in schema["$defs"]["LLMMeasurement"]["properties"]


def test_bar_label_defaults_empty():
    assert make_llm_measurement(bar_label=None).bar_label == ""


def test_lab_reference_bar_optional():
    from soilx.schema import BarRating, LabReference
    lr = LabReference(range_raw=None, low=None, high=None, rating_raw=None, rating=None)
    assert lr.bar is None
    b = BarRating(label="BASSO", level="low", position=0.31, measured_label="BASSO", neighbour_label=None,
                  status="verified")
    assert LabReference(range_raw=None, low=None, high=None, rating_raw=None, rating=None, bar=b).bar.status == "verified"
