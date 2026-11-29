"""Schemas: what the model returns (LLMOutput) and what the feature outputs (Proposal, DESIGN.md §2)."""
from __future__ import annotations

import copy
from typing import Any, Literal, get_origin

from pydantic import BaseModel, ValidationInfo, field_validator

from soilx.vocab import POOLS, RATINGS

Pool = Literal[POOLS]  # type: ignore[valid-type]
RatingOrEmpty = Literal[("",) + RATINGS]  # type: ignore[valid-type]
Kind = Literal["measured", "derived"]
AdviceCategory = Literal["fertilizer_rate", "lime", "organic_matter", "timing", "general"]
DecimalSep = Literal[",", "."]


# ---------------------------------------------------------------- model-facing (structured output)
# No nullable fields here: the API allows at most 16 union-typed parameters per request, so an absent
# value is "" (or [] for lists). Before-validators accept None for convenience; verify() maps "" -> None.

class _NoNulls(BaseModel):
    @field_validator("*", mode="before")
    @classmethod
    def _none_to_empty(cls, value: Any, info: ValidationInfo) -> Any:
        if value is None:
            annotation = cls.model_fields[info.field_name].annotation
            return [] if get_origin(annotation) is list else ""
        return value


class LLMReport(_NoNulls):
    document_type: Literal["soil_test", "other"]
    lab_name: str
    lab_country: str
    language: str
    decimal_separator: DecimalSep
    lab_sample_id: str
    client_sample_name: str
    depth_from_cm: str
    depth_to_cm: str
    sampling_date: str
    report_date: str


class LLMMeasurement(_NoNulls):
    # analyte and method_code are plain strings: as enums they made the grammar too large for the API.
    # verify() maps codes outside the vocabulary to "unmapped" / None.
    analyte: str
    analyte_label: str
    pool: Pool
    expressed_as: str
    method_raw: str
    method_code: str
    value_raw: str
    unit_raw: str
    kind: Kind
    range_raw: str
    rating_raw: str
    rating: RatingOrEmpty
    page: int
    value_line_id: str
    label_line_id: str
    bbox: list[float]
    quote: str
    bar_label: str = ""  # header label of the rating-bar column the bar reaches, as printed (v1.1)


class LLMRatingScale(_NoNulls):
    """A bar-chart rating scale: header labels in low -> high order and their normalized levels (v1.1)."""
    page: int
    header_line_ids: list[str]
    labels: list[str]
    levels: list[RatingOrEmpty]


class LLMAdvice(_NoNulls):
    category: AdviceCategory
    nutrient: str
    amount_raw: str
    amount_unit: str
    crop: str
    period: str
    text: str
    page: int
    line_ids: list[str]
    bbox: list[float]


class LLMOutput(BaseModel):
    report: LLMReport
    measurements: list[LLMMeasurement]
    advice: list[LLMAdvice]
    rating_scales: list[LLMRatingScale] = []


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for structured outputs: every object closed and every property required."""
    schema = copy.deepcopy(model.model_json_schema())

    def walk(node: Any, in_properties: bool = False) -> None:
        if isinstance(node, dict):
            if not in_properties:
                node.pop("title", None)
                node.pop("default", None)
                if node.get("type") == "object" and "properties" in node:
                    node["additionalProperties"] = False
                    node["required"] = list(node["properties"])
            for key, value in node.items():
                walk(value, in_properties=(key in ("properties", "$defs") and not in_properties))
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(schema)
    return schema


# ---------------------------------------------------------------- feature output (Proposal)

class Depth(BaseModel):
    from_cm: float | None
    to_cm: float | None


class ReportMeta(BaseModel):
    document_type: Literal["soil_test", "other"]
    lab_name: str | None
    lab_country: str | None
    language: str
    input_kind: Literal["pdf_text", "pdf_scanned", "image"]
    decimal_separator: DecimalSep
    lab_sample_id: str | None
    client_sample_name: str | None
    sampling_depth_cm: Depth | None
    sampling_date: str | None
    report_date: str | None


class MethodInfo(BaseModel):
    raw: str | None
    code: str | None


class ValueInfo(BaseModel):
    raw: str
    number: float | None
    qualifier: Literal["=", "<", ">", "<=", ">="]
    indicative: bool


class UnitInfo(BaseModel):
    raw: str | None
    normalized: str | None


BarStatus = Literal["verified", "ambiguous", "disagree", "measured_only", "unmeasured", "image_only"]


class BarRating(BaseModel):
    """The lab's rating read from a bar chart (DESIGN.md §3a)."""
    label: str | None  # header label as printed
    level: str | None  # normalized very_low .. very_high
    position: float | None  # bar end along the scale, 0..1 (measured)
    measured_label: str | None
    neighbour_label: str | None  # set when the bar ends near a category boundary
    status: BarStatus


class LabReference(BaseModel):
    range_raw: str | None
    low: float | None
    high: float | None
    rating_raw: str | None
    rating: str | None
    bar: BarRating | None = None


Grounding = Literal["verified", "image_only", "failed"]


class Source(BaseModel):
    page: int
    value_line_ids: list[str]
    label_line_ids: list[str]
    bbox: list[float] | None
    quote: str
    grounding: Grounding


class Review(BaseModel):
    status: Literal["auto_ok", "needs_review"]
    reasons: list[str]


class Measurement(BaseModel):
    id: str
    analyte: str
    analyte_label: str
    pool: str
    expressed_as: str | None
    method: MethodInfo
    value: ValueInfo
    unit: UnitInfo
    kind: Kind
    lab_reference: LabReference
    source: Source
    review: Review


class Amount(BaseModel):
    raw: str
    number: float | None
    unit: str | None


class AdviceSource(BaseModel):
    page: int
    line_ids: list[str]
    bbox: list[float] | None
    grounding: Grounding


class Advice(BaseModel):
    id: str
    category: AdviceCategory
    nutrient: str | None
    amount: Amount | None
    crop: str | None
    period: str | None
    text: str
    source: AdviceSource


class Issue(BaseModel):
    severity: Literal["warning", "error"]
    code: str
    message: str
    refs: list[str]


class RunMeta(BaseModel):
    model: str
    effort: str
    method: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    seconds: float
    fallback_used: bool


class Proposal(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    report: ReportMeta
    measurements: list[Measurement]
    advice: list[Advice]
    issues: list[Issue]
    run: RunMeta | None = None
