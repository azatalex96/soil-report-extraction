"""Holes found by the final review: each case built a wrong value that came out auto_ok."""
from conftest import find_line, make_m, make_out

from soilx.verify import verify


def _line(doc, page, text):
    return find_line(doc, page, lambda t: t == text)


def _reasons(doc, m, dec=",", **out_kw):
    return verify(doc, make_out([m], dec=dec, **out_kw)).measurements[0].review.reasons


# ---- I1: label-value pairing -------------------------------------------------------------

def test_self_cite_on_number_only_line_flagged(agri_doc):
    v = _line(agri_doc, 1, "4584")
    assert "label_misaligned" in _reasons(agri_doc, make_m(value_raw="4584", quote="4584",
                                                           value_line_id=v.id, label_line_id=v.id))


def test_label_of_another_element_flagged(agri_doc):
    v = _line(agri_doc, 1, "4584")
    ca_label = find_line(agri_doc, 1, lambda t: t.startswith("Calcio"))
    assert "label_misaligned" in _reasons(agri_doc, make_m(value_raw="4584", value_line_id=v.id,
                                                           label_line_id=ca_label.id))


def test_generic_column_header_with_values_between_flagged(euro_doc):
    v = _line(euro_doc, 1, "1020")
    header = _line(euro_doc, 1, "Result")
    m = make_m(analyte_label="K-plant available", pool="plant_available", value_raw="1020", unit_raw="kg K/ha",
               value_line_id=v.id, label_line_id=header.id)
    assert "label_misaligned" in _reasons(euro_doc, m)


def test_same_row_label_from_other_column_flagged(agri_doc):
    sabbia = find_line(agri_doc, 1, lambda t: t.startswith("Sabbia"))
    other_value = [ln for ln in agri_doc.page(1).lines if ln.text == "4,0" and ln.bbox[1] < 0.4][0]
    m = make_m(analyte="sand", analyte_label="Sabbia", pool="physical", value_raw="4,0", unit_raw="%",
               value_line_id=other_value.id, label_line_id=sabbia.id)
    assert "label_misaligned" in _reasons(agri_doc, m)


def test_range_bound_cited_as_value_flagged(euro_doc):
    rng = _line(euro_doc, 1, "1200 - 1800")
    label = find_line(euro_doc, 1, lambda t: t.startswith("Total N stock"))
    m = make_m(analyte="N", analyte_label="Total N stock", pool="soil_stock", value_raw="1200", unit_raw="kg N/ha",
               value_line_id=rng.id, label_line_id=label.id)
    assert "citation_failed" in _reasons(euro_doc, m)


def test_digit_inside_word_is_not_a_value(euro_doc):
    label = find_line(euro_doc, 2, lambda t: t.startswith("Potassium (K2O)"))
    m = make_m(analyte_label="Potassium (K2O)", value_raw="2", unit_raw="", page=2,
               value_line_id=label.id, label_line_id=label.id)
    assert "citation_failed" in _reasons(euro_doc, m)


def test_correct_pairs_still_pass(euro_doc):
    v = _line(euro_doc, 1, "1020")
    label = find_line(euro_doc, 1, lambda t: t.startswith("Total S stock"))
    m = make_m(analyte="S", analyte_label="Total S stock", pool="soil_stock", value_raw="1020", unit_raw="kg S/ha",
               value_line_id=v.id, label_line_id=label.id)
    assert _reasons(euro_doc, m) == []


# ---- I2: advice context -------------------------------------------------------------------

def test_unlabelled_recommendation_flagged(euro_doc):
    v = [ln for ln in euro_doc.page(2).lines if ln.text == "230"][0]
    label = find_line(euro_doc, 2, lambda t: t.startswith("Potassium (K2O)"))
    m = make_m(analyte_label="Potassium (K2O)", pool="other", expressed_as="K2O", value_raw="230",
               unit_raw="kg/ha", page=2, value_line_id=v.id, label_line_id=label.id)
    assert "possible_advice" in _reasons(euro_doc, m)


def test_summary_oxide_values_are_not_advice(penn_doc):
    v = _line(penn_doc, 1, "160")
    label = [ln for ln in penn_doc.page(1).lines if ln.text.startswith("Phosphate") and ln.bbox[1] < 0.33][0]
    m = make_m(analyte="P", analyte_label="Phosphate (P2O5)", pool="extractable", expressed_as="P2O5",
               kind="derived", value_raw="160", unit_raw="lb/A", value_line_id=v.id, label_line_id=label.id)
    assert "possible_advice" not in _reasons(penn_doc, m, dec=".")


# ---- I3: units ----------------------------------------------------------------------------

def test_unit_not_allowed_for_analyte(agri_doc):
    v = _line(agri_doc, 1, "8,24")
    label = find_line(agri_doc, 1, lambda t: t.startswith("pH"))
    m = make_m(analyte="pH", analyte_label="pH (Acqua)", pool="other", value_raw="8,24", unit_raw="mg/kg",
               value_line_id=v.id, label_line_id=label.id)
    assert "unit_not_allowed" in _reasons(agri_doc, m)


def test_unit_not_printed_near_value(agri_doc):
    v = _line(agri_doc, 1, "440")
    label = find_line(agri_doc, 1, lambda t: t.startswith("Potassio sc."))
    m = make_m(unit_raw="g/kg", value_line_id=v.id, label_line_id=label.id)
    assert "unit_not_on_page" in _reasons(agri_doc, m)


def test_unit_in_column_header_above_is_found(penn_doc):
    header = _line(penn_doc, 1, "2K")
    v = _line(penn_doc, 1, "0.3")
    m = make_m(analyte_label="K", value_raw="0.3", unit_raw="meq/100g", value_line_id=v.id, label_line_id=header.id)
    assert _reasons(penn_doc, m, dec=".") == []


# ---- I4: non-soil documents ---------------------------------------------------------------

def test_non_soil_document_flagged(agri_doc):
    v = _line(agri_doc, 1, "440")
    label = find_line(agri_doc, 1, lambda t: t.startswith("Potassio sc."))
    out = make_out([make_m(value_line_id=v.id, label_line_id=label.id)])
    out.report.document_type = "other"
    p = verify(agri_doc, out)
    assert "not_soil_report" in p.measurements[0].review.reasons
    assert any(i.code == "not_soil_report" for i in p.issues)


# ---- I7: declared decimal separator -------------------------------------------------------

def test_declared_separator_contradicted_by_text_layer(agri_doc):
    v = _line(agri_doc, 1, "8,24")
    label = find_line(agri_doc, 1, lambda t: t.startswith("pH"))
    out = make_out([make_m(analyte="pH", analyte_label="pH (Acqua)", pool="other", value_raw="8,24", unit_raw="",
                           value_line_id=v.id, label_line_id=label.id)], dec=".")
    p = verify(agri_doc, out)
    assert any(i.code == "decimal_separator_mismatch" for i in p.issues)
    assert "decimal_separator_doubt" in p.measurements[0].review.reasons


# ---- false positives seen when re-scoring the cached runs ---------------------------------

def test_abbreviated_label_supported(agri_doc):
    v = _line(agri_doc, 1, "11,00")
    label = find_line(agri_doc, 1, lambda t: t.startswith("C.S.C."))
    m = make_m(analyte="CEC", analyte_label="C.S.C.", pool="other", value_raw="11,00", unit_raw="meq /100 g",
               value_line_id=v.id, label_line_id=label.id)
    assert _reasons(agri_doc, m) == []


def test_short_column_header_supported(penn_doc):
    v = [ln for ln in penn_doc.page(1).lines if ln.text == "7.0" and ln.bbox[1] > 0.8][0]
    header = _line(penn_doc, 1, "1pH")
    m = make_m(analyte="pH", analyte_label="pH", pool="other", value_raw="7.0", unit_raw="",
               value_line_id=v.id, label_line_id=header.id)
    assert _reasons(penn_doc, m, dec=".") == []


def test_unit_on_wrapped_next_line_found(euro_doc):
    v = find_line(euro_doc, 6, lambda t: t.startswith("The amount of plant available water"))
    m = make_m(analyte="plant_available_water", analyte_label="plant available water in the sampled layer",
               pool="physical", kind="derived", value_raw="17", unit_raw="mm", page=6,
               value_line_id=v.id, label_line_id=v.id)
    assert "unit_not_on_page" not in _reasons(euro_doc, m)


def test_many_uncited_numbers_raise_an_issue(euro_doc):
    v = _line(euro_doc, 1, "1020")
    label = find_line(euro_doc, 1, lambda t: t.startswith("Total S stock"))
    m = make_m(analyte="S", analyte_label="Total S stock", pool="soil_stock", value_raw="1020", unit_raw="kg S/ha",
               value_line_id=v.id, label_line_id=label.id)
    p = verify(euro_doc, make_out([m]))
    issue = [i for i in p.issues if i.code == "uncited_values"]
    assert issue and "page 1" in issue[0].message


def test_empty_extraction_flags_uncited_values(agri_doc):
    p = verify(agri_doc, make_out([]))
    assert any(i.code == "uncited_values" for i in p.issues)  # nothing extracted: AGRI's numbers uncited


def test_analyte_code_contradicting_label_flagged(euro_doc):
    v = [ln for ln in euro_doc.page(2).lines if ln.text.strip() == "586"][0]
    label = find_line(euro_doc, 2, lambda t: t.startswith("Microbial biomass"))
    m = make_m(analyte="bacterial_biomass", analyte_label="Microbial biomass", pool="biological", page=2,
               value_raw="586", unit_raw="mg C/kg", value_line_id=v.id, label_line_id=label.id)
    assert "analyte_label_mismatch" in _reasons(euro_doc, m)


def test_matching_analyte_code_not_flagged(euro_doc):
    v = [ln for ln in euro_doc.page(2).lines if ln.text.strip() == "586"][0]
    label = find_line(euro_doc, 2, lambda t: t.startswith("Microbial biomass"))
    m = make_m(analyte="microbial_biomass", analyte_label="Microbial biomass", pool="biological", page=2,
               value_raw="586", unit_raw="mg C/kg", value_line_id=v.id, label_line_id=label.id)
    assert "analyte_label_mismatch" not in _reasons(euro_doc, m)


def test_figure_numbers_alone_do_not_warn(euro_doc):
    # page 5 holds 6 figure-annotation numbers that are correctly not extracted
    p = verify(euro_doc, make_out([]))
    assert not any(i.code == "uncited_values" and "page 5" in i.message for i in p.issues)


def test_label_naming_the_chosen_element_not_flagged():
    from soilx.verify import _code_contradicts_label
    assert not _code_contradicts_label("K", ["Base saturation K"])
    assert not _code_contradicts_label("CEC", ["CEC (clay-humus complex)"])
    assert not _code_contradicts_label("pH", ["pH of the sand fraction"])
    assert not _code_contradicts_label("NO3_N", ["Nitrate-N (sand soils)"])
    assert _code_contradicts_label("bacterial_biomass", ["Microbial biomass"])
