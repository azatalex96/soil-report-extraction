import io
import json
import sys

from soilx import cli
from soilx.schema import Measurement, Proposal, ReportMeta


def _proposal_with_non_ascii() -> Proposal:
    m = Measurement.model_validate({
        "id": "m1", "analyte": "Fe", "analyte_label": "Fe-plant available", "pool": "plant_available",
        "expressed_as": None, "method": {"raw": None, "code": None},
        "value": {"raw": "4570", "number": 4570.0, "qualifier": "=", "indicative": False},
        "unit": {"raw": "µg Fe/kg", "normalized": "µg/kg"}, "kind": "measured",
        "lab_reference": {"range_raw": None, "low": None, "high": None, "rating_raw": None, "rating": None},
        "source": {"page": 7, "value_line_ids": [], "label_line_ids": [], "bbox": None, "quote": "4570 ‰",
                   "grounding": "verified"},
        "review": {"status": "auto_ok", "reasons": []},
    })
    report = ReportMeta(document_type="soil_test", lab_name="Laboratório µ‰", lab_country=None, language="pt",
                        input_kind="pdf_text", decimal_separator=",", lab_sample_id=None,
                        client_sample_name=None, sampling_depth_cm=None, sampling_date=None, report_date=None)
    return Proposal(report=report, measurements=[m], advice=[], issues=[])


def test_cli_writes_utf8(monkeypatch, tmp_path):
    # Review Focus 5: non-ASCII output on a cp1252 console must not crash; file is UTF-8
    monkeypatch.setattr(cli, "extract", lambda *a, **k: _proposal_with_non_ascii())
    fake_stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", fake_stdout)
    out = tmp_path / "out.json"
    rc = cli.main(["extract", "report.pdf", "-o", str(out)])
    assert rc == 0
    text = out.read_bytes().decode("utf-8")
    assert "µg/kg" in text and "‰" in text
    assert json.loads(text)["measurements"][0]["unit"]["normalized"] == "µg/kg"


def test_cli_default_output_name(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "extract", lambda *a, **k: _proposal_with_non_ascii())
    monkeypatch.chdir(tmp_path)
    rc = cli.main(["extract", str(tmp_path / "My Report.pdf")])
    assert rc == 0
    assert (tmp_path / "My Report.proposal.json").exists()


def test_cli_parses_pages(monkeypatch, tmp_path):
    seen = {}

    def fake_extract(paths, **kw):
        seen.update(kw, paths=paths)
        return _proposal_with_non_ascii()

    monkeypatch.setattr(cli, "extract", fake_extract)
    cli.main(["extract", "a.pdf", "--pages", "1,7", "--model", "claude-haiku-5-5", "--effort", "low",
              "--method", "text", "-o", str(tmp_path / "o.json")])
    assert seen["pages"] == [1, 7] and seen["model"] == "claude-haiku-5-5"
    assert seen["effort"] == "low" and seen["method"] == "text" and seen["paths"] == ["a.pdf"]
