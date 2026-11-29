"""Parse printed numbers: locale decimals, censoring qualifiers, lab flags."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Qualifier = Literal["=", "<", ">", "<=", ">="]
_QUAL = {"<=": "<=", ">=": ">=", "≤": "<=", "≥": ">=", "<": "<", ">": ">"}
_INDICATIVE = re.compile(r"\s*ind[.)]?\s*$", re.IGNORECASE)
_NUMERIC = re.compile(r"^[+-]?[\d.,]+$")


@dataclass(frozen=True)
class ParsedValue:
    number: float | None
    qualifier: Qualifier
    indicative: bool
    ok: bool


def _to_float(s: str, decimal_separator: str) -> float | None:
    s = s.replace(" ", "").replace("\u00a0", "").replace("\u202f", "")
    if not s or not _NUMERIC.match(s) or not any(c.isdigit() for c in s):
        return None
    thousands = "." if decimal_separator == "," else ","
    if thousands in s:
        groups = s.split(thousands)[1:]
        # A real thousands separator is always followed by exactly 3 digits.
        if len(groups) == 1 and len(groups[0]) != 3 and decimal_separator not in s:
            s = s.replace(thousands, decimal_separator)
        else:
            s = s.replace(thousands, "")
    s = s.replace(decimal_separator, ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_value(raw: str, decimal_separator: Literal[",", "."]) -> ParsedValue:
    s = raw.strip()
    indicative = bool(_INDICATIVE.search(s))
    if indicative:
        s = _INDICATIVE.sub("", s)
    qualifier: Qualifier = "="
    for token in ("<=", ">=", "≤", "≥", "<", ">"):
        if s.startswith(token):
            qualifier = _QUAL[token]  # type: ignore[assignment]
            s = s[len(token):].strip()
            break
    number = _to_float(s, decimal_separator)
    return ParsedValue(number, qualifier, indicative, number is not None)


_RANGE = re.compile(r"^\s*([+-]?[\d.,]+)\s*[-–—]\s*([+-]?[\d.,]+)\s*$")


def parse_range(raw: str | None, decimal_separator: Literal[",", "."]) -> tuple[float | None, float | None]:
    if not raw or not raw.strip():
        return (None, None)
    s = raw.strip()
    m = _RANGE.match(s)
    if m:
        return (_to_float(m.group(1), decimal_separator), _to_float(m.group(2), decimal_separator))
    v = parse_value(s, decimal_separator)
    if not v.ok:
        return (None, None)
    if v.qualifier in (">", ">="):
        return (v.number, None)
    if v.qualifier in ("<", "<="):
        return (None, v.number)
    return (v.number, v.number)
