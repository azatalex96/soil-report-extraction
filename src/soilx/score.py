"""Score a Proposal against a hand-made answer key (DESIGN.md §5)."""
from __future__ import annotations

import math
import random
import re
from collections import defaultdict
from dataclasses import dataclass, field

from soilx.ingest import Document
from soilx.numbers import parse_value
from soilx.schema import Measurement, Proposal
from soilx.verify import same_text_value

FIELDS = ("pool", "method", "kind", "expressed_as")


@dataclass
class DocScore:
    doc: str = ""
    gold_required: int = 0
    extracted: int = 0
    correct: int = 0
    correct_strict: int = 0  # also pool and kind agree with the answer key
    auto_ok_strict_wrong: int = 0  # auto_ok values that are wrong OR disagree on pool/kind
    correct_required: int = 0
    wrong_field: int = 0
    advice_leaked: int = 0
    filled_blanks: int = 0
    extra_in_doc: int = 0
    hallucinated: int = 0
    advice_gold: int = 0
    advice_found: int = 0
    auto_ok: int = 0
    auto_ok_wrong: int = 0
    needs_review: int = 0
    wrong_flagged: int = 0
    provenance_ok: int = 0
    provenance_checked: int = 0
    bar_gold: int = 0  # correctly extracted values whose answer key has a bar rating
    bar_rated: int = 0
    bar_verified: int = 0
    bar_verified_correct: int = 0
    bar_ambiguous: int = 0
    bar_ambiguous_ok: int = 0  # the answer key's label is one of the two reported
    bar_spurious_verified: int = 0  # a `verified` bar on a value whose answer key has no bar
    field_correct: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    field_total: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    errors: list[dict] = field(default_factory=list)

    @property
    def wrong(self) -> int:
        return self.wrong_field + self.advice_leaked + self.filled_blanks + self.extra_in_doc + self.hallucinated


def _close(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def _norm_oxide(s: str | None) -> str | None:
    return s.replace(" ", "").upper() if s else None


def _norm_label(text: str) -> str:
    return re.sub(r"[^\w]", "", text.lower())


def _intersects(a: list[float], b: tuple[float, float, float, float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def score_doc(proposal: Proposal, gold: dict, text_doc: Document | None = None,
              page_map: dict[int, int] | None = None, doc_id: str | None = None) -> DocScore:
    """page_map: gold page -> proposal page (gold pages not in the map are dropped). None = identity.
    text_doc: the source document whose text is used to tell 'extra_in_doc' from 'hallucinated'
    (gold page numbering)."""
    dec = gold["decimal_separator"]
    to_prop = (lambda g: page_map.get(g)) if page_map is not None else (lambda g: g)
    to_gold = {v: k for k, v in page_map.items()} if page_map is not None else None

    golds = []
    for g in gold["measurements"]:
        page = to_prop(g["page"])
        if page is None:
            continue
        v = parse_value(g["value"], dec)
        golds.append({**g, "_page": page, "_num": v.number, "_q": v.qualifier, "_used": False})
    advice_gold = [{**a, "_page": to_prop(a["page"]),
                    "_num": parse_value(a["amount"], dec).number if a["amount"] else None}
                   for a in gold["advice"] if to_prop(a["page"]) is not None]
    blanks = {(to_prop(b["page"]), b["analyte"]) for b in gold["blanks"] if to_prop(b["page"]) is not None}

    s = DocScore(doc=doc_id or gold["doc"])
    s.gold_required = sum(not g["optional"] for g in golds)
    s.extracted = len(proposal.measurements)

    def key_match(p: Measurement, g: dict) -> bool:
        return not g["_used"] and g["_page"] == p.source.page and _close(g["_num"], p.value.number) \
            and g["_q"] == p.value.qualifier

    pairs: list[tuple[Measurement, dict]] = []
    unmatched: list[Measurement] = []
    for p in proposal.measurements:  # pass A: same key + analyte + unit (prefer same kind, then required)
        cands = [g for g in golds if key_match(p, g) and g["analyte"] == p.analyte and g["unit"] == p.unit.normalized]
        has_bar = p.lab_reference.bar is not None
        cands.sort(key=lambda g: (bool(g.get("bar")) != has_bar, g["kind"] != p.kind, g["pool"] != p.pool,
                                  g["optional"]))
        if cands:
            cands[0]["_used"] = True
            pairs.append((p, cands[0]))
        else:
            unmatched.append(p)

    wrong: list[tuple[Measurement, str, dict | None]] = []
    still: list[Measurement] = []
    for p in unmatched:  # pass B: same key only -> a value in the right place with a wrong field
        cands = [g for g in golds if key_match(p, g)]
        if cands:
            cands[0]["_used"] = True
            wrong.append((p, "wrong_field", cands[0]))
        else:
            still.append(p)

    for p in still:
        page = p.source.page
        gold_page = to_gold.get(page) if to_gold is not None else page
        text_page = text_doc.page(gold_page) if (text_doc is not None and gold_page is not None) else None
        if any(a["_page"] == page and _close(a["_num"], p.value.number) for a in advice_gold):
            category = "advice_leaked"
        elif (page, p.analyte) in blanks:
            category = "filled_blanks"
        elif text_page is not None and any(same_text_value(ln.text, p.value.raw, dec) for ln in text_page.lines):
            category = "extra_in_doc"
        else:
            category = "hallucinated"
        wrong.append((p, category, None))

    s.correct = len(pairs)
    s.correct_required = sum(not g["optional"] for _, g in pairs)
    for p, category, g in wrong:
        setattr(s, category, getattr(s, category) + 1)
        s.errors.append({"doc": s.doc, "category": category, "page": p.source.page,
                         "label": p.analyte_label, "predicted": f"{p.analyte} {p.value.raw} {p.unit.normalized}",
                         "gold": None if g is None else f"{g['analyte']} {g['value']} {g['unit']} ({g['label']})",
                         "review": p.review.status, "reasons": list(p.review.reasons)})
        if p.review.status == "auto_ok":
            s.auto_ok_wrong += 1
        else:
            s.wrong_flagged += 1
    s.auto_ok = sum(m.review.status == "auto_ok" for m in proposal.measurements)
    s.needs_review = s.extracted - s.auto_ok

    s.auto_ok_strict_wrong = s.auto_ok_wrong
    for p, g in pairs:
        if not g.get("bar") and p.lab_reference.bar is not None and p.lab_reference.bar.status == "verified":
            s.bar_spurious_verified += 1
        if g.get("bar"):
            s.bar_gold += 1
            bar = p.lab_reference.bar
            truth = {_norm_label(x) for x in g["bar"]}
            if bar is not None and bar.label:
                s.bar_rated += 1
                if bar.status == "verified":
                    s.bar_verified += 1
                    s.bar_verified_correct += int(_norm_label(bar.label) in truth)
                elif bar.status == "ambiguous":
                    s.bar_ambiguous += 1
                    s.bar_ambiguous_ok += int(bool({_norm_label(bar.label), _norm_label(bar.neighbour_label or "")}
                                                   & truth))
        strict = p.pool == g["pool"] and p.kind == g["kind"]
        s.correct_strict += int(strict)
        if not strict and p.review.status == "auto_ok":
            s.auto_ok_strict_wrong += 1
        for name in FIELDS:
            gv = g["method"] if name == "method" else g[name]
            if gv is None:
                continue
            pv = {"pool": p.pool, "method": p.method.code, "kind": p.kind, "expressed_as": p.expressed_as}[name]
            if name == "expressed_as":
                gv, pv = _norm_oxide(gv), _norm_oxide(pv)
            s.field_total[name] += 1
            s.field_correct[name] += int(gv == pv)
        if proposal.report.input_kind == "pdf_text" and text_doc is not None:
            text_page = text_doc.page(g["page"])
            if text_page is not None and text_page.lines:
                s.provenance_checked += 1
                boxes = [ln.bbox for ln in text_page.lines if same_text_value(ln.text, g["value"], dec)]
                if p.source.bbox and any(_intersects(p.source.bbox, b) for b in boxes):
                    s.provenance_ok += 1

    used_advice: set[int] = set()
    for a in advice_gold:
        s.advice_gold += 1
        for i, pa in enumerate(proposal.advice):
            if i in used_advice or pa.source.page != a["_page"]:
                continue
            if a["_num"] is not None:
                ok = pa.amount is not None and _close(pa.amount.number, a["_num"])
            else:
                ok = pa.category == a["category"]
            if ok:
                used_advice.add(i)
                s.advice_found += 1
                break
    return s


# ------------------------------------------------------------------ aggregation

_RATIOS: dict[str, tuple] = {
    "silent_error_rate": (lambda s: s.auto_ok_wrong, lambda s: s.auto_ok),
    "silent_error_rate_strict": (lambda s: s.auto_ok_strict_wrong, lambda s: s.auto_ok),
    "precision": (lambda s: s.correct, lambda s: s.extracted),
    "precision_strict": (lambda s: s.correct_strict, lambda s: s.extracted),
    "recall": (lambda s: s.correct_required, lambda s: s.gold_required),
    "review_rate": (lambda s: s.needs_review, lambda s: s.extracted),
    "catch_rate": (lambda s: s.wrong_flagged, lambda s: s.wrong),
    "advice_recall": (lambda s: s.advice_found, lambda s: s.advice_gold),
    "provenance": (lambda s: s.provenance_ok, lambda s: s.provenance_checked),
    "rating_coverage": (lambda s: s.bar_rated, lambda s: s.bar_gold),
    "rating_accuracy": (lambda s: s.bar_verified_correct, lambda s: s.bar_verified),
    "rating_ambiguous_ok": (lambda s: s.bar_ambiguous_ok, lambda s: s.bar_ambiguous),
}
_COUNTS = ("hallucinated", "filled_blanks", "advice_leaked", "extra_in_doc", "wrong_field",
           "rating_silent_errors")


def _ratio(scores: list[DocScore], num, den) -> float | None:
    d = sum(den(s) for s in scores)
    return None if d == 0 else sum(num(s) for s in scores) / d


def _metric_fns() -> dict[str, tuple]:
    fns = dict(_RATIOS)
    for name in FIELDS:
        fns[f"field_acc_{name}"] = (lambda s, n=name: s.field_correct.get(n, 0),
                                    lambda s, n=name: s.field_total.get(n, 0))
    return fns


def _count(s: DocScore, name: str) -> int:
    if name == "rating_silent_errors":
        return s.bar_verified - s.bar_verified_correct + s.bar_spurious_verified
    return getattr(s, name)


def aggregate(scores: list[DocScore], n_boot: int = 1000, seed: int = 0) -> dict[str, dict]:
    """Ratio-of-sums per metric, with a percentile bootstrap CI over documents (not values)."""
    rng = random.Random(seed)
    result: dict[str, dict] = {}
    samples = [[rng.choice(scores) for _ in scores] for _ in range(n_boot)] if scores else []
    for name, (num, den) in _metric_fns().items():
        value = _ratio(scores, num, den)
        boots = sorted(v for v in (_ratio(b, num, den) for b in samples) if v is not None)
        lo = boots[int(0.025 * (len(boots) - 1))] if boots else None
        hi = boots[int(math.ceil(0.975 * (len(boots) - 1)))] if boots else None
        if value is not None and lo is not None:
            lo, hi = min(lo, value), max(hi, value)
        if len(scores) < 2:  # a bootstrap over one document says nothing about uncertainty
            lo = hi = None
        result[name] = {"value": value, "ci_low": lo, "ci_high": hi, "n": sum(den(s) for s in scores)}
    for name in _COUNTS:
        result[name] = {"value": sum(_count(s, name) for s in scores), "ci_low": None, "ci_high": None,
                        "n": len(scores)}
    return result
