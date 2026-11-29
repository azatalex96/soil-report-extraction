"""Deterministic checks on the model's output. The same rules run in the backend (DESIGN.md §3)."""
from __future__ import annotations

import math
import re
from collections import defaultdict

from soilx.bars import measure_bar, scale_geometry
from soilx.ingest import Document, Line
from soilx.numbers import parse_range, parse_value
from soilx.schema import (
    Advice, AdviceSource, Amount, BarRating, Depth, Issue, LabReference, LLMMeasurement, LLMOutput, Measurement,
    MethodInfo, Proposal, ReportMeta, Review, Source, UnitInfo, ValueInfo,
)
from soilx.vocab import ALLOWED_UNITS, ANALYTES, ELEMENT_ANALYTES, METHOD_CODES, PLAUSIBLE, normalize_unit

COLUMN_GAP_MAX = 0.08  # max vertical gap (page heights) between a column header and its value
CONTEXT_ABOVE_MAX = 0.20  # how far above a value to look for advice headings
UNIT_HEADER_MAX = 0.15  # how far above a value to look for a column header carrying its unit
TEXTURE_TOLERANCE = 2.0
_NUM_TOKEN = re.compile(r"(?<![A-Za-z])(?:<=|>=|[<>≤≥])?\s*[+-]?\d[\d.,]*")  # not digits inside words (K2O)
_PURE_NUMBER = re.compile(r"\s*(?:<=|>=|[<>≤≥])?\s*[+-]?\d[\d.,]*\s*(?:ind[.)]?)?\s*")
_RANGE_LINE = re.compile(r"\s*(?:<=|>=|[<>≤≥])?\s*[+-]?\d[\d.,]*\s*[-–—]\s*[+-]?\d[\d.,]*\s*")
_WORD = re.compile(r"[^\W\d_]{3,}")
_STOP_WORDS = {"ppm", "meq", "mmol", "cmol", "the", "and", "del", "della", "per", "des", "der", "die", "van"}
_FORMULA_PART = re.compile(r"[A-Z][a-z]?\d*")
_SYMBOLS = ELEMENT_ANALYTES | {"C", "O", "Cl"}
_PERCENT = re.compile(r"%|percent|pourcent|porcent|percentual|prozent|procent", re.IGNORECASE)
_ADVICE_WORDS = re.compile(r"recommend|raccomand|consigli|advies|empfehl|dose", re.IGNORECASE)


def same_text_value(line_text: str, value_raw: str, decimal_separator: str) -> bool:
    """True if the line contains a numeric token equal (number and qualifier) to value_raw."""
    target = parse_value(value_raw, decimal_separator)
    if not target.ok:
        return False
    for token in _NUM_TOKEN.findall(line_text):
        cand = parse_value(token, decimal_separator)
        if cand.ok and math.isclose(cand.number, target.number, rel_tol=1e-9, abs_tol=1e-12) \
                and cand.qualifier == target.qualifier:
            return True
    return False


def aligned(label: Line, value: Line) -> bool:
    """Label and value sit on the same row, or the label is a column header above the value."""
    lx0, ly0, lx1, ly1 = label.bbox
    vx0, vy0, vx1, vy1 = value.bbox
    l_mid, v_mid = (ly0 + ly1) / 2, (vy0 + vy1) / 2
    same_row = vy0 <= l_mid <= vy1 or ly0 <= v_mid <= ly1
    x_overlap = min(lx1, vx1) - max(lx0, vx0) > 0
    header_above = ly1 <= vy0 + 0.002 and (vy0 - ly1) <= COLUMN_GAP_MAX
    return same_row or (x_overlap and header_above)


def _x_overlap(a: Line, b: Line) -> bool:
    return min(a.bbox[2], b.bbox[2]) - max(a.bbox[0], b.bbox[0]) > 0


def _same_row(a: Line, b: Line) -> bool:
    a_mid, b_mid = (a.bbox[1] + a.bbox[3]) / 2, (b.bbox[1] + b.bbox[3]) / 2
    return b.bbox[1] <= a_mid <= b.bbox[3] or a.bbox[1] <= b_mid <= a.bbox[3]


def _element_symbols(text: str) -> set[str]:
    """Element symbols written in a label: 'K-plant', 'Potassio sc. K ppm', '(K2O)', 'CaCO3', '2K'."""
    found: set[str] = set()
    for word in re.findall(r"[A-Za-z][A-Za-z0-9]*", text):
        parts = _FORMULA_PART.findall(word)
        symbols = [p.rstrip("0123456789") for p in parts]
        if "".join(parts) == word and all(sym in _SYMBOLS for sym in symbols):
            found.update(symbols)
    return found


def _label_supports(analyte: str, analyte_label: str, line_text: str) -> bool:
    """Does the printed label line plausibly name this analyte?"""
    symbols = _element_symbols(line_text)
    if analyte in ELEMENT_ANALYTES and symbols & ELEMENT_ANALYTES and analyte not in symbols:
        return False  # the line names a different element
    if analyte in symbols:
        return True
    words = set(_WORD.findall(analyte_label.lower())) - _STOP_WORDS
    if words & (set(_WORD.findall(line_text.lower())) - _STOP_WORDS):
        return True
    # abbreviations ("C.S.C.", "C/N", "Mg / K", "pH", "<16 µm"): the label's letters appear in sequence
    squashed_label = "".join(ch for ch in analyte_label.lower() if ch.isalpha())
    squashed_line = "".join(ch for ch in line_text.lower() if ch.isalpha())
    return len(squashed_label) >= 2 and squashed_label in squashed_line


def _code_words(code: str) -> set[str]:
    return {w for w in code.lower().split("_") if len(w) >= 4}


_WORDY_CODES = {c: _code_words(c) for c in ANALYTES if _code_words(c)}


def _code_contradicts_label(analyte: str, label_texts: list[str]) -> bool:
    """Another vocabulary code's words all appear in the label and fit it better than the chosen code
    (e.g. 'Microbial biomass' coded bacterial_biomass). English code words rarely occur in non-English
    labels, so this stays silent there."""
    tokens = {tok for t in label_texts for tok in re.findall(r"[A-Za-z0-9]+", t)}
    short_parts = [part for part in analyte.split("_") if len(part) <= 3]
    if any(part in tokens or (len(part) > 1 and part.lower() in {t.lower() for t in tokens}) for part in short_parts):
        return False  # the label names the chosen analyte ("Base saturation K", "CEC ...", "Nitrate-N")
    words = {w for t in label_texts for w in _WORD.findall(t.lower())}
    chosen = len(_code_words(analyte) & words)
    return any(code != analyte and cw <= words and len(cw) > chosen for code, cw in _WORDY_CODES.items())


def _pairing_ok(lines: list[Line], label: Line, value: Line) -> bool:
    """Geometry: same line with a real label, or same row / column header with no other value in between."""
    if label.id == value.id:
        return bool(_WORD.search(label.text))
    if not aligned(label, value):
        return False
    numbers = [ln for ln in lines if ln.id not in (label.id, value.id) and _PURE_NUMBER.fullmatch(ln.text)]
    if _same_row(label, value):
        left, right = min(label.bbox[2], value.bbox[2]), max(label.bbox[0], value.bbox[0])
        return not any(_same_row(ln, value) and ln.bbox[0] >= left - 0.002 and ln.bbox[2] <= right + 0.002
                       for ln in numbers)
    return not any(_x_overlap(ln, value) and ln.bbox[1] >= label.bbox[3] - 0.002
                   and ln.bbox[3] <= value.bbox[1] + 0.002 for ln in numbers)


def _advice_above(lines: list[Line], value: Line, label: Line | None) -> bool:
    for ln in lines:
        if ln.id == value.id or not _ADVICE_WORDS.search(ln.text):
            continue
        above = ln.bbox[3] <= value.bbox[1] + 0.002 and value.bbox[1] - ln.bbox[3] <= CONTEXT_ABOVE_MAX
        if above and (_x_overlap(ln, value) or (label is not None and _x_overlap(ln, label))):
            return True
    return False


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).lower().replace("µ", "u").replace("μ", "u")


def _unit_printed(lines: list[Line], unit_raw: str, value: Line, label: Line | None) -> bool:
    key = _squash(unit_raw)
    for ln in lines:
        header_above = _x_overlap(ln, value) and ln.bbox[3] <= value.bbox[1] + 0.002 \
            and value.bbox[1] - ln.bbox[3] <= UNIT_HEADER_MAX
        wrapped_below = _x_overlap(ln, value) and value.bbox[3] - 0.002 <= ln.bbox[1] <= value.bbox[3] + 0.01
        near = ln.id == value.id or (label is not None and ln.id == label.id) or _same_row(ln, value) \
            or header_above or wrapped_below
        if near and key in _squash(ln.text):
            return True
    return False


def _union(boxes: list[tuple[float, float, float, float]]) -> list[float]:
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _valid_bbox(b: list[float] | None) -> list[float] | None:
    return list(b) if b is not None and len(b) == 4 else None


def _check_measurement(doc: Document, m: LLMMeasurement, dec: str, advice_lines: set[str]):
    reasons: list[str] = []
    analyte = m.analyte if m.analyte in ANALYTES else "unmapped"
    method_code = m.method_code if m.method_code in METHOD_CODES else None
    parsed = parse_value(m.value_raw, dec)
    unit_norm = normalize_unit(m.unit_raw or None)
    page = doc.page(m.page)
    has_lines = bool(page and page.lines)
    bbox = _valid_bbox(m.bbox)
    value_ids: list[str] = []
    label_ids: list[str] = []
    label_texts = [m.analyte_label]

    if page is None:
        grounding = "failed"
        reasons.append("bad_page")
    elif not has_lines:
        grounding = "image_only"
        reasons.append("image_only")
    else:
        vline = doc.line(m.value_line_id) if m.value_line_id else None
        if vline is None or vline.page != m.page or not same_text_value(vline.text, m.value_raw, dec) \
                or _RANGE_LINE.fullmatch(vline.text):  # a bare "low - high" line is a target range, never a result
            grounding = "failed"
            reasons.append("citation_failed")
        else:
            grounding = "verified"
            value_ids = [vline.id]
            boxes = [vline.bbox]
            if not m.label_line_id:
                reasons.append("label_not_cited")
            else:
                lline = doc.line(m.label_line_id)
                if lline is None or lline.page != m.page or not _pairing_ok(page.lines, lline, vline) \
                        or not _label_supports(analyte, m.analyte_label, lline.text):
                    reasons.append("label_misaligned")
                    lline = None
                else:
                    label_ids = [lline.id]
                    boxes.append(lline.bbox)
                    label_texts.append(lline.text)
            bbox = _union(boxes)
            if _advice_above(page.lines, vline, lline if m.label_line_id else None):
                reasons.append("possible_advice")
            if m.unit_raw and not _unit_printed(page.lines, m.unit_raw, vline, lline if m.label_line_id else None):
                reasons.append("unit_not_on_page")

    if not parsed.ok:
        reasons.append("unparseable_value")
    if unit_norm is None:
        reasons.append("unknown_unit")
    elif parsed.ok:
        bounds = PLAUSIBLE.get((analyte, unit_norm)) or (PLAUSIBLE.get(("*", "%")) if unit_norm == "%" else None)
        if bounds and not bounds[0] <= parsed.number <= bounds[1]:
            reasons.append("implausible")
    if "possible_advice" not in reasons and (
            _ADVICE_WORDS.search(m.analyte_label) or _ADVICE_WORDS.search(m.quote)
            or (m.value_line_id and m.value_line_id in advice_lines)):
        reasons.append("possible_advice")
    allowed = ALLOWED_UNITS.get(analyte)
    if unit_norm is not None and allowed is not None and unit_norm not in allowed:
        reasons.append("unit_not_allowed")
    if analyte == "unmapped":
        reasons.append("unmapped_analyte")
    if _code_contradicts_label(analyte, label_texts):
        reasons.append("analyte_label_mismatch")
    if unit_norm is not None and unit_norm != "%" and any(_PERCENT.search(t) for t in label_texts):
        reasons.append("unit_label_mismatch")  # the printed label says % but the value carries another unit

    low, high = parse_range(m.range_raw, dec)
    return Measurement(
        id="", analyte=analyte, analyte_label=m.analyte_label, pool=m.pool, expressed_as=m.expressed_as or None,
        method=MethodInfo(raw=m.method_raw or None, code=method_code),
        value=ValueInfo(raw=m.value_raw, number=parsed.number, qualifier=parsed.qualifier,
                        indicative=parsed.indicative),
        unit=UnitInfo(raw=m.unit_raw or None, normalized=unit_norm), kind=m.kind,
        lab_reference=LabReference(range_raw=m.range_raw or None, low=low, high=high,
                                   rating_raw=m.rating_raw or None, rating=m.rating or None),
        source=Source(page=m.page, value_line_ids=value_ids, label_line_ids=label_ids, bbox=bbox,
                      quote=m.quote, grounding=grounding),
        review=Review(status="needs_review" if reasons else "auto_ok", reasons=reasons),
    )


def _flag(m: Measurement, reason: str) -> None:
    if reason not in m.review.reasons:
        m.review.reasons.append(reason)
    m.review.status = "needs_review"


def _cross_checks(measurements: list[Measurement]) -> list[Issue]:
    issues: list[Issue] = []
    groups: dict[tuple, list[Measurement]] = defaultdict(list)
    for m in measurements:
        if m.value.number is not None:
            groups[(m.analyte, m.pool, m.method.code, m.kind, m.unit.normalized, m.expressed_as,
                    m.source.page)].append(m)
    for ms in groups.values():
        if len({(m.value.number, m.value.qualifier) for m in ms}) > 1:
            for m in ms:
                _flag(m, "duplicate_conflict")

    by_page: dict[int, dict[str, Measurement]] = defaultdict(dict)
    for m in measurements:
        if m.analyte in ("sand", "silt", "clay") and m.unit.normalized == "%" and m.value.number is not None:
            by_page[m.source.page].setdefault(m.analyte, m)
    for page, tex in sorted(by_page.items()):
        if len(tex) == 3:
            total = sum(t.value.number for t in tex.values())
            if abs(total - 100.0) > TEXTURE_TOLERANCE:
                issues.append(Issue(severity="warning", code="texture_sum",
                                    message=f"sand+silt+clay = {total:g} % on page {page}",
                                    refs=[t.id for t in tex.values()]))
    return issues


_COMMA_DECIMAL = re.compile(r"(?<![\d.,])\d+,\d{1,2}(?![\d.,])")
_DOT_DECIMAL = re.compile(r"(?<![\d.,])\d+\.\d{1,2}(?![\d.,])")


def _text_decimal_separator(doc: Document, min_evidence: int = 3) -> str | None:
    """Decimal mark the text layer clearly uses (1-2 digit fractions only, so thousands groups don't count)."""
    text = "\n".join(ln.text for p in doc.pages for ln in p.lines)
    commas, dots = len(_COMMA_DECIMAL.findall(text)), len(_DOT_DECIMAL.findall(text))
    if max(commas, dots) < min_evidence or commas == dots:
        return None
    return "," if commas > dots else "."


def _advice(doc: Document, out: LLMOutput, dec: str) -> list[Advice]:
    result = []
    for i, a in enumerate(out.advice, start=1):
        page = doc.page(a.page)
        lines = [doc.line(lid) for lid in a.line_ids if lid]
        if page is None:
            grounding = "failed"
        elif not page.lines:
            grounding = "image_only"
        elif not lines or any(ln is None or ln.page != a.page for ln in lines):
            grounding = "failed"
        elif a.amount_raw and not any(same_text_value(ln.text, a.amount_raw, dec) for ln in lines):
            grounding = "failed"
        else:
            grounding = "verified"
        bbox = _union([ln.bbox for ln in lines]) if grounding == "verified" else _valid_bbox(a.bbox)
        amount = None
        if a.amount_raw:
            amount = Amount(raw=a.amount_raw, number=parse_value(a.amount_raw, dec).number,
                            unit=a.amount_unit or None)
        result.append(Advice(id=f"a{i}", category=a.category, nutrient=a.nutrient or None, amount=amount,
                             crop=a.crop or None, period=a.period or None, text=a.text,
                             source=AdviceSource(page=a.page, line_ids=[x for x in a.line_ids if x], bbox=bbox,
                                                 grounding=grounding)))
    return result


def _norm_label(text: str) -> str:
    return re.sub(r"[^\w]", "", text.lower())


_LEVEL_RANK = {"very_low": 0, "low": 1, "optimum": 2, "high": 3, "very_high": 4}


def _levels_ordered(levels: list[str]) -> bool:
    ranks = [_LEVEL_RANK[lv] for lv in levels if lv in _LEVEL_RANK]
    return ranks == sorted(ranks)


def _scale_label(scale, text: str) -> tuple[str, str | None] | None:
    """(label as declared, its normalized level) for a label text, or None if the scale doesn't have it.
    A level mapping that does not run low -> high is ignored (level None): `verified` certifies the label."""
    levels = list(scale.levels) if _levels_ordered(list(scale.levels)) else []
    for label, level in zip(scale.labels, levels + [""] * len(scale.labels)):
        if text and _norm_label(label) == _norm_label(text):
            return label, (level or None)
    return None


def _bar_rating(doc: Document, m: LLMMeasurement, scales: list, value_verified: bool = True) -> BarRating | None:
    """Combine the model's bar reading with the code's measurement (DESIGN.md §3a).
    A bar is measured only on the row of a value whose citation was verified."""
    page = doc.page(m.page)
    read_any = next((hit for sc, _, _ in scales if (hit := _scale_label(sc, m.bar_label))), None)
    if page is not None and not page.lines:
        if not m.bar_label:
            return None
        label, level = read_any if read_any else (m.bar_label, None)
        return BarRating(label=label, level=level, position=None, measured_label=None, neighbour_label=None,
                         status="image_only")
    vline = doc.line(m.value_line_id) if m.value_line_id and value_verified else None
    if vline is not None and vline.page == m.page:
        # the row belongs to the chart whose header is the nearest one above it and which starts to the right of
        # the value; side-by-side charts share a header height, so the nearest chart to the right wins
        above = [(top, sc, geom) for sc, geom, top in scales if geom is not None and top <= vline.bbox[1] + 0.002
                 and geom.origin >= vline.bbox[0]]
        if above:
            _, sc, geom = min(above, key=lambda t: (-round(t[0], 2), t[2].origin - vline.bbox[2]))
            measured = measure_bar(doc, geom, vline)
            if measured is not None:
                read = _scale_label(sc, m.bar_label)
                read_label = read[0] if read else None
                if measured.neighbour is not None:
                    status = "ambiguous"
                    label = read_label if read_label in (measured.label, measured.neighbour) else measured.label
                elif read_label == measured.label:
                    status, label = "verified", measured.label
                elif not m.bar_label:
                    status, label = "measured_only", measured.label  # code found a bar the model didn't read
                else:
                    status, label = "disagree", read_label or measured.label
                level = _scale_label(sc, label)[1]
                return BarRating(label=label, level=level, position=round(measured.position, 3),
                                 measured_label=measured.label, neighbour_label=measured.neighbour, status=status)
    if not m.bar_label:
        return None
    label, level = read_any if read_any else (m.bar_label, None)
    return BarRating(label=label, level=level, position=None, measured_label=None, neighbour_label=None,
                     status="unmeasured")


def _scales(doc: Document, out: LLMOutput) -> dict[int, list]:
    """page -> [(declared scale, measured geometry or None, header bottom)]"""
    by_page: dict[int, list] = defaultdict(list)
    for sc in out.rating_scales:
        page = doc.page(sc.page)
        lines = [doc.line(i) for i in sc.header_line_ids]
        geom = scale_geometry(doc, sc.page, list(sc.header_line_ids), list(sc.labels)) \
            if page is not None and page.lines else None
        top = max((ln.bbox[3] for ln in lines if ln is not None), default=0.0)
        by_page[sc.page].append((sc, geom, top))
    return by_page


UNCITED_MIN, UNCITED_SHARE = 7, 0.3


def _uncited(doc: Document, out: LLMOutput) -> list[Issue]:
    """Warn when many bare numbers on a page are cited by nothing: the extraction probably stopped early."""
    cited = {m.value_line_id for m in out.measurements} | {i for a in out.advice for i in a.line_ids}
    issues = []
    for page in doc.pages:
        bare = [ln for ln in page.lines if _PURE_NUMBER.fullmatch(ln.text)]
        missing = [ln for ln in bare if ln.id not in cited]
        if len(missing) >= UNCITED_MIN and len(missing) >= UNCITED_SHARE * len(bare):
            issues.append(Issue(severity="warning", code="uncited_values", refs=[],
                                message=f"{len(missing)} of {len(bare)} bare numbers on page {page.number} are not "
                                        f"cited by any value or advice; the extraction may be incomplete"))
    return issues


def verify(doc: Document, out: LLMOutput) -> Proposal:
    dec = out.report.decimal_separator
    advice_lines = {lid for a in out.advice for lid in a.line_ids if lid}
    measurements = []
    scales = _scales(doc, out)
    for i, m in enumerate(out.measurements, start=1):
        checked = _check_measurement(doc, m, dec, advice_lines)
        checked.id = f"m{i}"
        checked.lab_reference.bar = _bar_rating(doc, m, scales.get(m.page, []),
                                                value_verified=checked.source.grounding == "verified")
        measurements.append(checked)
    issues = _cross_checks(measurements) + _uncited(doc, out)
    if out.report.document_type == "other":
        issues.append(Issue(severity="error", code="not_soil_report", refs=[m.id for m in measurements],
                            message="the model classified this document as not a soil test report"))
        for m in measurements:
            _flag(m, "not_soil_report")
    observed = _text_decimal_separator(doc)
    if observed is not None and observed != dec:
        issues.append(Issue(severity="error", code="decimal_separator_mismatch",
                            message=f"model declared {dec!r} but the text layer uses {observed!r} as decimal mark",
                            refs=[]))
        for m in measurements:
            if "," in m.value.raw or "." in m.value.raw:
                _flag(m, "decimal_separator_doubt")
    r = out.report
    d_from = parse_value(r.depth_from_cm, dec).number if r.depth_from_cm else None
    d_to = parse_value(r.depth_to_cm, dec).number if r.depth_to_cm else None
    depth = Depth(from_cm=d_from, to_cm=d_to) if d_from is not None or d_to is not None else None
    report = ReportMeta(document_type=r.document_type, lab_name=r.lab_name or None,
                        lab_country=r.lab_country or None, language=r.language, input_kind=doc.input_kind,
                        decimal_separator=dec, lab_sample_id=r.lab_sample_id or None,
                        client_sample_name=r.client_sample_name or None, sampling_depth_cm=depth,
                        sampling_date=r.sampling_date or None, report_date=r.report_date or None)
    return Proposal(report=report, measurements=measurements, advice=_advice(doc, out, dec), issues=issues)
