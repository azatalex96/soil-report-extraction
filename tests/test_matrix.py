import json

import pytest
from conftest import ROOT, make_m, make_out

from soilx import matrix
from soilx.schema import RunMeta

DATASETS = [d for d in json.loads((ROOT / "eval/datasets.json").read_text(encoding="utf-8"))
            if d["id"] in ("agri-2022-a6", "agri-2022-a6-photo")]


@pytest.fixture
def fake_llm(monkeypatch):
    calls = []

    def fake_call(doc, model, effort, method, client=None):
        calls.append((model, effort, method, doc.input_kind))
        out = make_out([make_m(analyte="K", value_raw="440", unit_raw="ppm", page=1)])
        meta = RunMeta(model=model, effort=effort, method=method, input_tokens=1000, output_tokens=500,
                       cost_usd=0.01, seconds=1.0, fallback_used=False)
        return out, meta, out.model_dump_json()

    monkeypatch.setattr(matrix, "call_extractor", fake_call)
    return calls


CONFIGS = [matrix.Config("vision", "claude-haiku-5-5", "low"), matrix.Config("text", "claude-haiku-5-5", "low")]


def test_config_name():
    assert matrix.Config("vision", "claude-opus-5-5", "high").name == "vision-opus-5-5-high"
    assert len(matrix.DEFAULT_MATRIX) == 12


def test_cache_hit_skips_call(fake_llm, tmp_path):
    matrix.run_matrix(CONFIGS[:1], DATASETS[:1], results_dir=tmp_path, workers=1)
    assert len(fake_llm) == 1
    rows = matrix.run_matrix(CONFIGS[:1], DATASETS[:1], results_dir=tmp_path, workers=1)
    assert len(fake_llm) == 1
    assert rows[0]["cached"] is True and rows[0]["score"].extracted == 1
    assert (tmp_path / "outputs" / "vision-haiku-5-5-low" / "agri-2022-a6.json").exists()


def test_force_recalls(fake_llm, tmp_path):
    matrix.run_matrix(CONFIGS[:1], DATASETS[:1], results_dir=tmp_path, workers=1)
    matrix.run_matrix(CONFIGS[:1], DATASETS[:1], results_dir=tmp_path, workers=1, force=True)
    assert len(fake_llm) == 2


def test_photo_skips_text_method(fake_llm, tmp_path):
    rows = matrix.run_matrix(CONFIGS, DATASETS, results_dir=tmp_path, workers=1)
    pairs = {(r["config"], r["doc"]) for r in rows}
    assert ("text-haiku-5-5-low", "agri-2022-a6-photo") not in pairs
    assert ("vision-haiku-5-5-low", "agri-2022-a6-photo") in pairs
    assert len(rows) == 3


def test_extraction_error_recorded(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise matrix.ExtractionError("model stopped with stop_reason=max_tokens")
    monkeypatch.setattr(matrix, "call_extractor", boom)
    rows = matrix.run_matrix(CONFIGS[:1], DATASETS[:1], results_dir=tmp_path, workers=1)
    assert rows[0]["error"].startswith("model stopped")


def test_report_written(fake_llm, tmp_path):
    rows = matrix.run_matrix(CONFIGS, DATASETS, results_dir=tmp_path, workers=1)
    matrix.write_report(rows, tmp_path)
    text = (tmp_path / "RESULTS.md").read_text(encoding="utf-8")
    assert "| config |" in text
    for c in CONFIGS:
        assert c.name in text
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["runs"] == 3


def test_estimate_cost_positive():
    est = matrix.estimate_cost(matrix.DEFAULT_MATRIX, [d for d in json.loads(
        (ROOT / "eval/datasets.json").read_text(encoding="utf-8"))])
    assert 0 < est["total_usd"] < 15
    assert est["runs"] == 54


def test_cache_key_depends_on_system_prompt(fake_llm, tmp_path, monkeypatch):
    matrix.run_matrix(CONFIGS[:1], DATASETS[:1], results_dir=tmp_path, workers=1)
    from soilx import llm
    monkeypatch.setattr(llm, "SYSTEM_PROMPT", llm.SYSTEM_PROMPT + " ")
    rows = matrix.run_matrix(CONFIGS[:1], DATASETS[:1], results_dir=tmp_path, workers=1)
    assert len(fake_llm) == 2 and rows[0]["cached"] is False


def test_cache_key_covers_everything_sent(fake_llm, tmp_path, monkeypatch):
    from soilx import prompt
    matrix.run_matrix(CONFIGS[:1], DATASETS[:1], results_dir=tmp_path, workers=1)
    monkeypatch.setattr(prompt, "_TASK", prompt._TASK + " (changed)")
    rows = matrix.run_matrix(CONFIGS[:1], DATASETS[:1], results_dir=tmp_path, workers=1)
    assert len(fake_llm) == 2 and rows[0]["cached"] is False


def test_photo_errors_carry_photo_dataset_id(fake_llm, tmp_path):
    rows = matrix.run_matrix(CONFIGS[:1], [d for d in DATASETS if d["kind"] == "photo"], results_dir=tmp_path,
                             workers=1)
    assert rows[0]["score"].doc == "agri-2022-a6-photo"


def test_stale_cache_files_found(fake_llm, tmp_path):
    matrix.run_matrix(CONFIGS[:1], DATASETS[:1], results_dir=tmp_path, workers=1)
    stale = tmp_path / "cache" / CONFIGS[0].name / f"{DATASETS[0]['id']}.0000deadbeef.raw.json"
    stale.write_text("{}", encoding="utf-8")
    found = matrix.stale_cache_files(tmp_path, CONFIGS[:1], DATASETS[:1])
    assert found == [stale]


def test_summary_has_no_spend_totals(fake_llm, tmp_path):
    rows = matrix.run_matrix(CONFIGS[:1], DATASETS[:1], results_dir=tmp_path, workers=1)
    matrix.write_report(rows, tmp_path)
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert "new_spend_usd" not in summary and "total_cost_usd_all_runs" not in summary
