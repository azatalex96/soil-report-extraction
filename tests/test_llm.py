import json
from types import SimpleNamespace

import pytest
from conftest import make_m, make_out

from soilx import llm
from soilx.prompt import build_user_content


def fake_message(stop_reason="end_turn", text=None, input_tokens=1000, output_tokens=500, iterations=None):
    if text is None:
        text = make_out([make_m(value_line_id="p1:L49", label_line_id="p1:L75")]).model_dump_json()
    return SimpleNamespace(
        stop_reason=stop_reason, model="claude-opus-5-5",
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens, iterations=iterations),
    )


@pytest.fixture
def captured(monkeypatch):
    holder = SimpleNamespace(calls=[], message=fake_message())

    def fake_request(client, **kwargs):
        holder.calls.append(kwargs)
        return holder.message

    monkeypatch.setattr(llm, "_request", fake_request)
    return holder


def test_parses_json_text_block(captured, agri_doc):
    out, meta, raw = llm.call_extractor(agri_doc, "claude-opus-5-5", "high", "vision", client=object())
    assert out.measurements[0].value_raw == "440"
    assert meta.cost_usd == pytest.approx(1000 * 4 / 1e6 + 500 * 20 / 1e6)
    assert meta.model == "claude-opus-5-5" and meta.method == "vision" and not meta.fallback_used
    assert json.loads(raw)["measurements"]


def test_max_tokens_raises(captured, agri_doc):
    captured.message = fake_message(stop_reason="max_tokens")
    with pytest.raises(llm.ExtractionError, match="max_tokens"):
        llm.call_extractor(agri_doc, "claude-opus-5-5", "high", "vision", client=object())


def test_refusal_raises(captured, agri_doc):
    captured.message = fake_message(stop_reason="refusal")
    with pytest.raises(llm.ExtractionError, match="refusal"):
        llm.call_extractor(agri_doc, "claude-opus-5-5", "high", "vision", client=object())


def test_invalid_json_raises(captured, agri_doc):
    captured.message = fake_message(text='{"report": ')
    with pytest.raises(llm.ExtractionError, match="schema"):
        llm.call_extractor(agri_doc, "claude-opus-5-5", "high", "vision", client=object())


def test_fallback_params(captured, agri_doc):
    llm.call_extractor(agri_doc, "claude-opus-5-5", "high", "vision", client=object())
    llm.call_extractor(agri_doc, "claude-haiku-5-5", "low", "vision", client=object())
    opus, haiku = captured.calls
    assert opus["fallbacks"] == "default" and opus["betas"] == ["server-side-fallback-2026-07-01"]
    assert "fallbacks" not in haiku and "betas" not in haiku
    assert opus["output_config"]["effort"] == "high"
    assert opus["output_config"]["format"]["type"] == "json_schema"
    assert opus["max_tokens"] == 128000 and "thinking" not in opus


def test_fallback_used_detected(captured, agri_doc):
    captured.message = fake_message(iterations=[SimpleNamespace(type="message"),
                                                SimpleNamespace(type="fallback_message")])
    _, meta, _ = llm.call_extractor(agri_doc, "claude-opus-5-5", "high", "vision", client=object())
    assert meta.fallback_used


def test_text_method_has_no_images(agri_doc):
    blocks = build_user_content(agri_doc, "text")
    assert not any(b["type"] == "image" for b in blocks)
    joined = "\n".join(b["text"] for b in blocks)
    assert "p1:L1 " in joined and "[0." not in joined  # ids, no coordinates


def test_vision_method_has_images_and_coords(agri_doc):
    blocks = build_user_content(agri_doc, "vision")
    assert sum(b["type"] == "image" for b in blocks) == 1
    joined = "\n".join(b["text"] for b in blocks if b["type"] == "text")
    assert "p1:L1 [0." in joined


def test_image_page_instructs_bbox():
    from soilx.ingest import Document, Page
    doc = Document(["x.jpg"], "image", [Page(1, 10.0, 10.0, b"\x89PNG", [])])
    blocks = build_user_content(doc, "vision")
    joined = "\n".join(b["text"] for b in blocks if b["type"] == "text")
    assert "no text layer" in joined.lower()


def test_prompt_demands_completeness():
    from soilx.prompt import SYSTEM_PROMPT
    assert "every value" in SYSTEM_PROMPT.lower() and "never stop early" in SYSTEM_PROMPT.lower()


def test_max_tokens_is_128k(captured, agri_doc):
    llm.call_extractor(agri_doc, "claude-opus-5-5", "high", "vision", client=object())
    assert captured.calls[0]["max_tokens"] == 128000


def test_uses_text_after_fallback_block(captured, agri_doc):
    good = make_out([make_m(value_line_id="p1:L49", label_line_id="p1:L75")]).model_dump_json()
    captured.message = fake_message()
    captured.message.content = [SimpleNamespace(type="text", text='{"report": {"docu'),
                                SimpleNamespace(type="fallback"), SimpleNamespace(type="text", text=good)]
    out, _, _ = llm.call_extractor(agri_doc, "claude-opus-5-5", "high", "vision", client=object())
    assert out.measurements[0].value_raw == "440"


def test_api_errors_become_extraction_errors(monkeypatch, agri_doc):
    import anthropic
    import httpx2 as httpx

    def boom(client, **kw):
        req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        raise anthropic.InternalServerError("overloaded", response=httpx.Response(529, request=req), body=None)

    monkeypatch.setattr(llm, "_request", boom)
    with pytest.raises(llm.ExtractionError, match="API error"):
        llm.call_extractor(agri_doc, "claude-opus-5-5", "high", "vision", client=object())


def test_image_page_instruction_says_empty_string():
    from soilx.ingest import Document, Page
    doc = Document(["x.jpg"], "image", [Page(1, 10.0, 10.0, b"\x89PNG", [])])
    text = "\n".join(b["text"] for b in build_user_content(doc, "vision") if b["type"] == "text")
    assert 'line ids "".' in text


def test_prompt_explains_rating_scales():
    from soilx.prompt import SYSTEM_PROMPT
    low = SYSTEM_PROMPT.lower()
    assert "rating_scales" in SYSTEM_PROMPT and "bar_label" in SYSTEM_PROMPT and "low to high" in low
