"""One structured-output Claude call per document."""
from __future__ import annotations

import time

import anthropic
from pydantic import ValidationError

from soilx.ingest import Document
from soilx.prompt import SYSTEM_PROMPT, build_user_content
from soilx.schema import LLMOutput, RunMeta, strict_json_schema

MAX_TOKENS = 128000  # a 7-page report already used up to ~52k output tokens; streaming allows 128k
PRICES: dict[str, tuple[float, float]] = {  # $ per million tokens (input, output)
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}  # Haiku 5.5 has no server-side fallback


class ExtractionError(Exception):
    """The model call did not produce a usable, schema-valid result."""


def _request(client, **kwargs):
    with client.beta.messages.stream(**kwargs) as stream:
        return stream.get_final_message()


def _request_kwargs(doc: Document, model: str, effort: str, method: str) -> dict:
    kwargs = dict(
        model=model,
        max_tokens=MAX_TOKENS,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": build_user_content(doc, method)}],
        output_config={"effort": effort,
                       "format": {"type": "json_schema", "schema": strict_json_schema(LLMOutput)}},
    )
    if model in _FALLBACK_MODELS:
        kwargs["betas"] = ["server-side-fallback-2026-07-01"]
        kwargs["fallbacks"] = "default"
    return kwargs


def call_extractor(doc: Document, model: str, effort: str, method: str, client=None
                   ) -> tuple[LLMOutput, RunMeta, str]:
    client = client or anthropic.Anthropic()
    start = time.monotonic()
    try:
        message = _request(client, **_request_kwargs(doc, model, effort, method))
    except anthropic.AuthenticationError as e:
        raise ExtractionError("authentication failed: check ANTHROPIC_API_KEY in .env") from e
    except anthropic.BadRequestError as e:
        raise ExtractionError(f"request rejected by the API: {e.message}") from e
    except anthropic.APIStatusError as e:  # 429 / 5xx after the SDK's own retries
        raise ExtractionError(f"API error {e.status_code} after retries: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise ExtractionError(f"API error: could not reach the API ({e})") from e
    except TypeError as e:  # the SDK raises this when no credentials are configured
        raise ExtractionError(f"API error: call failed ({e}); is ANTHROPIC_API_KEY set in .env?") from e
    seconds = time.monotonic() - start

    if message.stop_reason in ("max_tokens", "refusal"):
        raise ExtractionError(f"model stopped with stop_reason={message.stop_reason}; no usable output")
    # After a mid-stream refusal + server-side fallback, the content holds the declined partial text, a
    # "fallback" block, then the fallback model's answer: use only the text after the last fallback block.
    blocks = list(message.content)
    last_fallback = max((i for i, b in enumerate(blocks) if getattr(b, "type", None) == "fallback"), default=-1)
    texts = [b.text for b in blocks[last_fallback + 1:] if getattr(b, "type", None) == "text"]
    text = "".join(texts) if texts else None
    if text is None:
        raise ExtractionError("no text block in the response")
    try:
        out = LLMOutput.model_validate_json(text)
    except ValidationError as e:
        raise ExtractionError(f"response does not match the schema: {e.error_count()} errors") from e

    usage = message.usage
    price_in, price_out = PRICES.get(model, (0.0, 0.0))
    iterations = getattr(usage, "iterations", None) or []
    meta = RunMeta(
        model=model, effort=effort, method=method,
        input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
        cost_usd=usage.input_tokens * price_in / 1e6 + usage.output_tokens * price_out / 1e6,
        seconds=round(seconds, 2),
        fallback_used=any(getattr(it, "type", None) == "fallback_message" for it in iterations),
    )
    return out, meta, text
