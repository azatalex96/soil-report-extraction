from conftest import find_line, make_a, make_m, make_out

from soilx.ingest import Document, Page
from soilx.verify import verify


def _agri_k(agri_doc, value_text="440"):
    label = find_line(agri_doc, 1, lambda t: t.startswith("Potassio sc."))
    value = find_line(agri_doc, 1, lambda t: t == value_text)
    return label, value


def test_agri_k_aligned(agri_doc):
    label, value = _agri_k(agri_doc)
    p = verify(agri_doc, make_out([make_m(value_line_id=value.id, label_line_id=label.id)]))
    m = p.measurements[0]
    assert m.review.status == "auto_ok", m.review.reasons
    assert m.source.grounding == "verified"
    assert m.unit.normalized == "mg/kg" and m.value.number == 440


def test_agri_k_swapped_with_ca(agri_doc):
    label, value = _agri_k(agri_doc, "4584")
    m = verify(agri_doc, make_out([make_m(value_raw="4584", quote="4584", value_line_id=value.id,
                                          label_line_id=label.id)])).measurements[0]
    assert m.review.status == "needs_review"
    assert "label_misaligned" in m.review.reasons


def test_pennstate_column_alignment(penn_doc):
    header = find_line(penn_doc, 1, lambda t: t == "2K")
    value = find_line(penn_doc, 1, lambda t: t == "0.3")
    m = verify(penn_doc, make_out([make_m(analyte_label="K", value_raw="0.3", quote="0.3", unit_raw="meq/100g",
                                          value_line_id=value.id, label_line_id=header.id)], dec=".")).measurements[0]
    assert m.review.status == "auto_ok", m.review.reasons


def test_missing_line_id(agri_doc):
    m = verify(agri_doc, make_out([make_m(value_line_id="p1:L999", label_line_id="p1:L998")])).measurements[0]
    assert "citation_failed" in m.review.reasons
    assert m.source.grounding == "failed"


def test_line_on_other_page(euro_doc):
    line = euro_doc.pages[1].lines[0]  # a page-2 line
    m = verify(euro_doc, make_out([make_m(page=1, value_line_id=line.id, label_line_id=line.id)])).measurements[0]
    assert "citation_failed" in m.review.reasons


def test_wrong_number_in_line(agri_doc):
    label, value = _agri_k(agri_doc)
    m = verify(agri_doc, make_out([make_m(value_raw="441", value_line_id=value.id,
                                          label_line_id=label.id)])).measurements[0]
    assert "citation_failed" in m.review.reasons


def test_label_not_cited(agri_doc):
    _, value = _agri_k(agri_doc)
    m = verify(agri_doc, make_out([make_m(value_line_id=value.id, label_line_id=None)])).measurements[0]
    assert "label_not_cited" in m.review.reasons


def test_censored_value(euro_doc):
    value = find_line(euro_doc, 1, lambda t: t.replace(" ", "") == "<140")
    label = find_line(euro_doc, 1, lambda t: t.startswith("Zn-plant available"))
    m = verify(euro_doc, make_out([make_m(analyte="Zn", analyte_label="Zn-plant available", pool="plant_available",
                                          value_raw="< 140", unit_raw="g Zn/ha", value_line_id=value.id,
                                          label_line_id=label.id)])).measurements[0]
    assert (m.value.qualifier, m.value.number) == ("<", 140)
    assert m.review.status == "auto_ok", m.review.reasons


def test_image_only():
    doc = Document(["x.jpg"], "image", [Page(1, 100.0, 100.0, b"", [])])
    m = verify(doc, make_out([make_m(bbox=[0.1, 0.1, 0.2, 0.2])])).measurements[0]
    assert m.source.grounding == "image_only"
    assert m.review.status == "needs_review" and "image_only" in m.review.reasons
    assert m.source.bbox == [0.1, 0.1, 0.2, 0.2]


def test_unknown_unit(agri_doc):
    label, value = _agri_k(agri_doc)
    m = verify(agri_doc, make_out([make_m(unit_raw="furlongs", value_line_id=value.id,
                                          label_line_id=label.id)])).measurements[0]
    assert "unknown_unit" in m.review.reasons


def test_implausible_ph():
    doc = Document(["x.jpg"], "image", [Page(1, 100.0, 100.0, b"", [])])
    m = verify(doc, make_out([make_m(analyte="pH", value_raw="17", unit_raw=None)])).measurements[0]
    assert "implausible" in m.review.reasons


def test_texture_issue():
    doc = Document(["x.jpg"], "image", [Page(1, 100.0, 100.0, b"", [])])
    ms = [make_m(analyte=a, value_raw=v, unit_raw="%", pool="physical") for a, v in
          [("sand", "30"), ("silt", "53"), ("clay", "11")]]
    p = verify(doc, make_out(ms))
    assert [i.code for i in p.issues] == ["texture_sum"]
    assert all("texture_sum" not in m.review.reasons for m in p.measurements)


def test_duplicate_conflict():
    doc = Document(["x.jpg"], "image", [Page(1, 100.0, 100.0, b"", [])])
    p = verify(doc, make_out([make_m(value_raw="440"), make_m(value_raw="450")]))
    assert all("duplicate_conflict" in m.review.reasons for m in p.measurements)


def test_unmapped():
    doc = Document(["x.jpg"], "image", [Page(1, 100.0, 100.0, b"", [])])
    m = verify(doc, make_out([make_m(analyte="unmapped")])).measurements[0]
    assert "unmapped_analyte" in m.review.reasons


def test_advice_line_reuse(penn_doc):
    value = find_line(penn_doc, 1, lambda t: t == "100 lb/A")
    label = find_line(penn_doc, 1, lambda t: t.startswith("Phosphate (P2O5):"))
    out = make_out([make_m(analyte="P", analyte_label="Phosphate (P2O5)", value_raw="100", unit_raw="lb/A",
                           value_line_id=value.id, label_line_id=label.id)],
                   advice=[make_a(nutrient="P2O5", amount_raw="100", amount_unit="lb/A", line_ids=[value.id])],
                   dec=".")
    p = verify(penn_doc, out)
    assert "possible_advice" in p.measurements[0].review.reasons
    assert p.advice[0].source.grounding == "verified"
    assert p.advice[0].amount.number == 100


def test_unknown_analyte_code_becomes_unmapped():
    doc = Document(["x.jpg"], "image", [Page(1, 100.0, 100.0, b"", [])])
    m = verify(doc, make_out([make_m(analyte="Potassium")])).measurements[0]
    assert m.analyte == "unmapped" and "unmapped_analyte" in m.review.reasons


def test_unknown_method_code_dropped():
    doc = Document(["x.jpg"], "image", [Page(1, 100.0, 100.0, b"", [])])
    m = verify(doc, make_out([make_m(method_raw="Morgan", method_code="morgan_magic")])).measurements[0]
    assert m.method.code is None and m.method.raw == "Morgan"


def test_label_percent_but_unit_missing_is_flagged():
    doc = Document(["x.jpg"], "image", [Page(1, 100.0, 100.0, b"", [])])
    m = verify(doc, make_out([make_m(analyte="OM_breakdown_rate", analyte_label="Yearly breakdown rate (%)",
                                     value_raw="3,1", unit_raw="")])).measurements[0]
    assert "unit_label_mismatch" in m.review.reasons


def test_label_percent_and_unit_percent_ok(agri_doc):
    label = find_line(agri_doc, 1, lambda t: t.startswith("Sostanza Organica"))
    value = find_line(agri_doc, 1, lambda t: t == "0,83")
    m = verify(agri_doc, make_out([make_m(analyte="OM", analyte_label="Sostanza Organica %", value_raw="0,83",
                                          unit_raw="%", pool="total", value_line_id=value.id,
                                          label_line_id=label.id)])).measurements[0]
    assert m.review.status == "auto_ok", m.review.reasons


def test_percent_word_in_label_line_is_flagged(euro_doc):
    line = find_line(euro_doc, 5, lambda t: t.startswith("Yearly breakdown rate"))
    m = verify(euro_doc, make_out([make_m(analyte="OM_breakdown_rate", page=5,
                                          analyte_label="Yearly breakdown rate (percentage)", value_raw="3,1",
                                          unit_raw="", value_line_id=line.id,
                                          label_line_id=line.id)])).measurements[0]
    assert "unit_label_mismatch" in m.review.reasons
