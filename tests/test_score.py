import pytest

from soilx.ingest import Document, Line, Page
from soilx.schema import Advice, Measurement, Proposal, ReportMeta
from soilx.score import aggregate, score_doc

GOLD = {
    "doc": "t", "decimal_separator": ",",
    "measurements": [
        {"page": 1, "label": "K", "analyte": "K", "pool": "exchangeable", "method": "bacl2", "kind": "measured",
         "value": "440", "unit": "mg/kg", "expressed_as": None, "optional": False},
        {"page": 1, "label": "Ca", "analyte": "Ca", "pool": "exchangeable", "method": "bacl2", "kind": "measured",
         "value": "4584", "unit": "mg/kg", "expressed_as": None, "optional": False},
        {"page": 1, "label": "Zn", "analyte": "Zn", "pool": "plant_available", "method": None, "kind": "derived",
         "value": "< 140", "unit": "g/ha", "expressed_as": None, "optional": False},
        {"page": 2, "label": "FC", "analyte": "field_capacity", "pool": "physical", "method": None,
         "kind": "derived", "value": "37,1", "unit": "%", "expressed_as": None, "optional": True},
    ],
    "advice": [{"page": 2, "category": "fertilizer_rate", "nutrient": "K2O", "amount": "230", "unit": "kg/ha"},
               {"page": 2, "category": "general", "nutrient": None, "amount": None, "unit": None}],
    "blanks": [{"page": 1, "analyte": "OM"}],
}


def pm(page, analyte, raw, number, unit, status="auto_ok", qualifier="=", kind="measured", pool="exchangeable",
       method="bacl2", bbox=None):
    return Measurement.model_validate({
        "id": "m", "analyte": analyte, "analyte_label": analyte, "pool": pool, "expressed_as": None,
        "method": {"raw": None, "code": method},
        "value": {"raw": raw, "number": number, "qualifier": qualifier, "indicative": False},
        "unit": {"raw": unit, "normalized": unit}, "kind": kind,
        "lab_reference": {"range_raw": None, "low": None, "high": None, "rating_raw": None, "rating": None},
        "source": {"page": page, "value_line_ids": [], "label_line_ids": [], "bbox": bbox, "quote": raw,
                   "grounding": "verified"},
        "review": {"status": status, "reasons": [] if status == "auto_ok" else ["x"]},
    })


def pa(page, category, amount=None):
    return Advice.model_validate({
        "id": "a", "category": category, "nutrient": None,
        "amount": None if amount is None else {"raw": amount, "number": float(amount), "unit": "kg/ha"},
        "crop": None, "period": None, "text": "t",
        "source": {"page": page, "line_ids": [], "bbox": None, "grounding": "verified"}})


def proposal(measurements, advice=(), kind="pdf_text"):
    report = ReportMeta(document_type="soil_test", lab_name=None, lab_country=None, language="it",
                        input_kind=kind, decimal_separator=",", lab_sample_id=None, client_sample_name=None,
                        sampling_depth_cm=None, sampling_date=None, report_date=None)
    return Proposal(report=report, measurements=list(measurements), advice=list(advice), issues=[])


PERFECT = [pm(1, "K", "440", 440, "mg/kg"), pm(1, "Ca", "4584", 4584, "mg/kg"),
           pm(1, "Zn", "< 140", 140, "g/ha", qualifier="<", kind="derived", pool="plant_available", method=None)]


def test_perfect():
    s = score_doc(proposal(PERFECT, [pa(2, "fertilizer_rate", "230"), pa(2, "general")]), GOLD)
    assert (s.correct, s.gold_required, s.extracted) == (3, 3, 3)
    agg = aggregate([s])
    assert agg["precision"]["value"] == 1 and agg["recall"]["value"] == 1
    assert agg["silent_error_rate"]["value"] == 0
    assert agg["advice_recall"]["value"] == 1
    assert agg["field_acc_method"]["value"] == 1  # Zn method is null in gold -> not counted


def test_swapped_analyte():
    swapped = [pm(1, "K", "4584", 4584, "mg/kg"), pm(1, "Ca", "440", 440, "mg/kg"), PERFECT[2]]
    s = score_doc(proposal(swapped), GOLD)
    assert s.wrong_field == 2 and s.correct == 1
    assert aggregate([s])["silent_error_rate"]["value"] == pytest.approx(2 / 3)


def test_wrong_flagged_counts_as_caught():
    swapped = [pm(1, "K", "4584", 4584, "mg/kg", status="needs_review"), PERFECT[1], PERFECT[2]]
    s = score_doc(proposal(swapped), GOLD)
    agg = aggregate([s])
    assert agg["catch_rate"]["value"] == 1 and agg["silent_error_rate"]["value"] == 0


def test_filled_blank():
    s = score_doc(proposal(PERFECT + [pm(1, "OM", "2,6", 2.6, "%", pool="total", method=None)]), GOLD)
    assert s.filled_blanks == 1


def test_advice_leak():
    s = score_doc(proposal(PERFECT + [pm(2, "K", "230", 230, "kg/ha")]), GOLD)
    assert s.advice_leaked == 1


def test_optional_not_penalized():
    s = score_doc(proposal(PERFECT), GOLD)
    assert aggregate([s])["recall"]["value"] == 1
    s2 = score_doc(proposal(PERFECT + [pm(2, "field_capacity", "37,1", 37.1, "%", kind="derived",
                                          pool="physical", method=None)]), GOLD)
    assert aggregate([s2])["precision"]["value"] == 1


def test_censored_must_match_qualifier():
    preds = PERFECT[:2] + [pm(1, "Zn", "140", 140, "g/ha", kind="derived", pool="plant_available", method=None)]
    s = score_doc(proposal(preds), GOLD)
    assert s.correct == 2


def test_hallucinated_vs_extra_in_doc():
    doc = Document(["x.pdf"], "pdf_text", [Page(1, 1.0, 1.0, b"", [
        Line("p1:L1", 1, "440", (0.1, 0.1, 0.2, 0.12)), Line("p1:L2", 1, "4584", (0.1, 0.2, 0.2, 0.22)),
        Line("p1:L3", 1, "above 310 lbs", (0.1, 0.3, 0.5, 0.32))])])
    preds = PERFECT + [pm(1, "P", "310", 310, "lb/acre"), pm(1, "P", "999", 999, "lb/acre")]
    s = score_doc(proposal(preds), GOLD, text_doc=doc)
    assert (s.extra_in_doc, s.hallucinated) == (1, 1)


def test_provenance():
    doc = Document(["x.pdf"], "pdf_text", [Page(1, 1.0, 1.0, b"", [
        Line("p1:L1", 1, "440", (0.1, 0.1, 0.2, 0.12))])])
    preds = [pm(1, "K", "440", 440, "mg/kg", bbox=[0.09, 0.09, 0.21, 0.13]),
             pm(1, "Ca", "4584", 4584, "mg/kg", bbox=[0.5, 0.5, 0.6, 0.6])]
    s = score_doc(proposal(preds), GOLD, text_doc=doc)
    assert (s.provenance_ok, s.provenance_checked) == (1, 2)


def test_photo_page_map():
    # a photo of source page 2: proposal page 1 corresponds to gold page 2
    s = score_doc(proposal([pm(1, "field_capacity", "37,1", 37.1, "%", kind="derived", pool="physical",
                                method=None)], [pa(1, "fertilizer_rate", "230")], kind="image"),
                  GOLD, page_map={2: 1})
    assert s.gold_required == 0 and s.correct == 1 and s.advice_found == 1 and s.advice_gold == 2


def test_bootstrap_bounds():
    s1 = score_doc(proposal(PERFECT), GOLD)
    s2 = score_doc(proposal([pm(1, "K", "4584", 4584, "mg/kg")]), GOLD)
    agg = aggregate([s1, s2], n_boot=200)
    for name, m in agg.items():
        if m["value"] is not None and m["ci_low"] is not None:
            assert m["ci_low"] - 1e-9 <= m["value"] <= m["ci_high"] + 1e-9, name


def test_strict_counts_pool_and_kind_mismatch():
    wrong_pool = [pm(1, "K", "440", 440, "mg/kg", pool="extractable"), PERFECT[1], PERFECT[2]]
    s = score_doc(proposal(wrong_pool), GOLD)
    agg = aggregate([s])
    assert agg["silent_error_rate"]["value"] == 0 and agg["precision"]["value"] == 1
    assert agg["silent_error_rate_strict"]["value"] == pytest.approx(1 / 3)
    assert agg["precision_strict"]["value"] == pytest.approx(2 / 3)


def test_no_interval_from_a_single_document():
    agg = aggregate([score_doc(proposal(PERFECT), GOLD)])
    assert agg["precision"]["ci_low"] is None and agg["precision"]["ci_high"] is None


def test_errors_carry_dataset_id():
    s = score_doc(proposal([pm(1, "K", "4584", 4584, "mg/kg")]), GOLD, doc_id="t-photo")
    assert s.doc == "t-photo" and all(e["doc"] == "t-photo" for e in s.errors)


def _with_bar(m, label, status, neighbour=None):
    from soilx.schema import BarRating
    m = m.model_copy(deep=True)
    m.lab_reference.bar = BarRating(label=label, level=None, position=0.5, measured_label=label,
                                    neighbour_label=neighbour, status=status)
    return m


GOLD_BARS = {**GOLD, "measurements": [dict(g, bar=["M.ALTO"]) if g["analyte"] == "K" else
                                      dict(g, bar=["BASSO", "NORMALE"]) if g["analyte"] == "Ca" else g
                                      for g in GOLD["measurements"]]}


def test_rating_verified_correct():
    preds = [_with_bar(PERFECT[0], "M.ALTO", "verified"), PERFECT[1], PERFECT[2]]
    s = score_doc(proposal(preds), GOLD_BARS)
    agg = aggregate([s])
    assert (s.bar_gold, s.bar_rated, s.bar_verified, s.bar_verified_correct) == (2, 1, 1, 1)
    assert agg["rating_coverage"]["value"] == 0.5 and agg["rating_accuracy"]["value"] == 1
    assert agg["rating_silent_errors"]["value"] == 0


def test_rating_verified_wrong_counts_silent():
    preds = [_with_bar(PERFECT[0], "m.alto ", "verified"), _with_bar(PERFECT[1], "ALTO", "verified"), PERFECT[2]]
    agg = aggregate([score_doc(proposal(preds), GOLD_BARS)])
    assert agg["rating_silent_errors"]["value"] == 1  # Ca verified as ALTO, key says BASSO/NORMALE
    assert agg["rating_accuracy"]["value"] == 0.5  # "m.alto " matches M.ALTO after normalization


def test_rating_ambiguous_counted_ok_when_gold_in_pair():
    preds = [PERFECT[0], _with_bar(PERFECT[1], "NORMALE", "ambiguous", neighbour="ALTO"), PERFECT[2]]
    s = score_doc(proposal(preds), GOLD_BARS)
    assert (s.bar_ambiguous, s.bar_ambiguous_ok) == (1, 1)


def test_rating_pairing_prefers_matching_pool():
    gold = {**GOLD, "measurements": [
        dict(GOLD["measurements"][0], pool="plant_available", bar=["high"]),
        dict(GOLD["measurements"][0], pool="soil_stock", label="K stock", bar=["low"]),
    ]}
    soil = _with_bar(pm(1, "K", "440", 440, "mg/kg", pool="soil_stock"), "low", "verified")
    plant = _with_bar(pm(1, "K", "440", 440, "mg/kg", pool="plant_available"), "high", "verified")
    s = score_doc(proposal([soil, plant]), gold)  # listed in the "wrong" order on purpose
    assert (s.bar_verified, s.bar_verified_correct) == (2, 2)


def test_verified_bar_on_value_without_key_bar_is_silent_error():
    preds = [PERFECT[0], PERFECT[1], _with_bar(PERFECT[2], "low", "verified")]  # Zn has no bar in the key
    agg = aggregate([score_doc(proposal(preds), GOLD_BARS)])
    assert agg["rating_silent_errors"]["value"] == 1


def test_rating_pairing_prefers_bar_presence_over_kind():
    # Penn State prints pH 7.0 twice: summary row (bar, key kind=derived) and lab table (no bar, measured)
    gold = {**GOLD, "measurements": [
        dict(GOLD["measurements"][0], kind="derived", optional=True, bar=["high"], label="summary"),
        dict(GOLD["measurements"][0], kind="measured", label="table"),
    ]}
    table = pm(1, "K", "440", 440, "mg/kg")  # model calls both "measured"
    summary = _with_bar(pm(1, "K", "440", 440, "mg/kg"), "high", "verified")
    s = score_doc(proposal([summary, table]), gold)  # summary row comes first on the page
    assert (s.bar_gold, s.bar_verified_correct, s.bar_spurious_verified) == (1, 1, 0)
