"""Bar ratings inside verify(): the model's reading compared with the measurement (DESIGN.md §3a)."""
from conftest import find_line, make_m, make_out

from soilx.ingest import Document, Page
from soilx.schema import LLMRatingScale
from soilx.verify import verify

AGRI_LABELS = ["M.BAS.", "BASSO", "NORMALE", "ALTO", "M.ALTO"]
AGRI_LEVELS = ["very_low", "low", "optimum", "high", "very_high"]


def _agri_scale(doc, labels=AGRI_LABELS, levels=AGRI_LEVELS):
    header = find_line(doc, 1, lambda t: "M.BAS." in t)
    return LLMRatingScale(page=1, header_line_ids=[header.id], labels=labels, levels=levels)


def _agri_m(doc, value, label_prefix, bar_label, analyte="K"):
    v = [ln for ln in doc.page(1).lines if ln.text == value][0]
    lab = find_line(doc, 1, lambda t: t.startswith(label_prefix))
    return make_m(analyte=analyte, analyte_label=lab.text, value_raw=value, quote=value, value_line_id=v.id,
                  label_line_id=lab.id, bar_label=bar_label)


def _bar(doc, m, scales):
    out = make_out([m])
    out.rating_scales = scales
    return verify(doc, out).measurements[0]


def test_bar_verified_agri_k(agri_doc):
    m = _bar(agri_doc, _agri_m(agri_doc, "440", "Potassio", "M.ALTO"), [_agri_scale(agri_doc)])
    bar = m.lab_reference.bar
    assert bar.status == "verified" and bar.label == "M.ALTO" and bar.level == "very_high"
    assert bar.position > 0.95


def test_bar_ambiguous_agri_mn(agri_doc):
    m = _bar(agri_doc, _agri_m(agri_doc, "2,6", "Manganese", "NORMALE", analyte="Mn"), [_agri_scale(agri_doc)])
    bar = m.lab_reference.bar
    assert bar.status == "ambiguous"
    assert bar.label == "NORMALE" and {bar.label, bar.neighbour_label} == {"BASSO", "NORMALE"}


def test_bar_disagree_when_reading_differs(agri_doc):
    m = _bar(agri_doc, _agri_m(agri_doc, "440", "Potassio", "NORMALE"), [_agri_scale(agri_doc)])
    bar = m.lab_reference.bar
    assert bar.status == "disagree" and bar.measured_label == "M.ALTO" and bar.label == "NORMALE"


def test_reversed_scale_is_not_verified(agri_doc):
    # Review Focus 3: labels declared high -> low; the reading (from the image) stays right
    rev = list(reversed(AGRI_LABELS))
    m = _bar(agri_doc, _agri_m(agri_doc, "440", "Potassio", "M.ALTO"),
             [_agri_scale(agri_doc, labels=rev, levels=list(reversed(AGRI_LEVELS)))])
    assert m.lab_reference.bar is None or m.lab_reference.bar.status != "verified"


def test_claimed_bar_on_row_without_bar_is_unmeasured(euro_doc):
    # Review Focus 4: Organic matter on Eurofins p1 has no bar
    low = find_line(euro_doc, 1, lambda t: t.strip() == "low")
    mid = (low.bbox[1] + low.bbox[3]) / 2
    ids = [ln.id for ln in euro_doc.page(1).lines
           if abs((ln.bbox[1] + ln.bbox[3]) / 2 - mid) < 0.006 and ln.bbox[0] >= low.bbox[0] - 0.001]
    scale = LLMRatingScale(page=1, header_line_ids=ids, labels=["low", "rath.low", "good", "rath.high", "high"],
                           levels=["very_low", "low", "optimum", "high", "very_high"])
    v = [ln for ln in euro_doc.page(1).lines if ln.text.strip() == "2,6"][0]
    lab = find_line(euro_doc, 1, lambda t: t.startswith("Organic matter"))
    m = make_m(analyte="OM", analyte_label="Organic matter", pool="total", value_raw="2,6", unit_raw="%",
               value_line_id=v.id, label_line_id=lab.id, bar_label="good")
    assert _bar(euro_doc, m, [scale]).lab_reference.bar.status == "unmeasured"


def test_photo_bar_is_image_only():
    # Review Focus 5
    doc = Document(["x.jpg"], "image", [Page(1, 100.0, 100.0, b"", [])])
    scale = LLMRatingScale(page=1, header_line_ids=[], labels=AGRI_LABELS, levels=AGRI_LEVELS)
    m = _bar(doc, make_m(bar_label="ALTO"), [scale])
    assert m.lab_reference.bar.status == "image_only" and m.lab_reference.bar.level == "high"


def test_no_bar_without_reading_or_scale(agri_doc):
    m = _bar(agri_doc, _agri_m(agri_doc, "440", "Potassio", ""), [])
    assert m.lab_reference.bar is None


def test_bar_never_changes_value_review_status(agri_doc):
    ok = _bar(agri_doc, _agri_m(agri_doc, "440", "Potassio", "NORMALE"), [_agri_scale(agri_doc)])
    assert ok.lab_reference.bar.status == "disagree"
    assert ok.review.status == "auto_ok"


def test_bar_measured_but_not_read_is_measured_only(agri_doc):
    m = _bar(agri_doc, _agri_m(agri_doc, "440", "Potassio", ""), [_agri_scale(agri_doc)])
    bar = m.lab_reference.bar
    assert bar.status == "measured_only" and bar.label == "M.ALTO" and bar.level == "very_high"


def test_no_bar_measurement_when_value_citation_failed(agri_doc):
    # review I1: K "440" citing Na's line "105" must not borrow Na's bar
    na = [ln for ln in agri_doc.page(1).lines if ln.text == "105"][0]
    lab = find_line(agri_doc, 1, lambda t: t.startswith("Potassio"))
    m = make_m(analyte="K", analyte_label=lab.text, value_raw="440", value_line_id=na.id, label_line_id=lab.id,
               bar_label="M.BAS.")
    bar = _bar(agri_doc, m, [_agri_scale(agri_doc)]).lab_reference.bar
    assert bar.status == "unmeasured"


def _side_by_side_doc():
    import io
    from PIL import Image, ImageDraw
    from soilx.ingest import Line
    W, H = 600, 400
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    for y in (100, 116):  # two rows, each with a bar in chart A (left) and chart B (right)
        d.rectangle([60, y, 80 if y == 100 else 170, y + 8], fill="black")
        d.rectangle([340, y, 470 if y == 100 else 360, y + 8], fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    n = lambda x0, y0, x1, y1: (x0 / W, y0 / H, x1 / W, y1 / H)
    hdr = lambda x: (("low", n(x, 40, x + 25, 50)), ("mid", n(x + 40, 40, x + 65, 50)), ("high", n(x + 80, 40, x + 105, 50)))
    lines = [Line("p1:L1", 1, "low mid high", n(65, 40, 170, 50), hdr(65)),
             Line("p1:L2", 1, "low mid high", n(345, 40, 450, 50), hdr(345)),
             Line("p1:L3", 1, "1", n(20, 98, 50, 110)), Line("p1:L4", 1, "2", n(300, 98, 330, 110)),
             Line("p1:L5", 1, "3", n(20, 114, 50, 126)), Line("p1:L6", 1, "4", n(300, 114, 330, 126)),
             Line("p1:L7", 1, "A", n(0, 98, 15, 110)), Line("p1:L8", 1, "B", n(260, 98, 290, 110))]
    return Document(["synthetic"], "pdf_text", [Page(1, float(W), float(H), buf.getvalue(), lines)])


def test_side_by_side_charts_use_the_chart_right_of_the_value():
    # review I7: value "2" (right table) must be measured on chart B, value "1" on chart A
    doc = _side_by_side_doc()
    scales = [LLMRatingScale(page=1, header_line_ids=[i], labels=["low", "mid", "high"],
                             levels=["low", "optimum", "high"]) for i in ("p1:L1", "p1:L2")]
    right = make_m(analyte="unmapped", analyte_label="B", value_raw="2", quote="2", unit_raw="",
                   value_line_id="p1:L4", label_line_id="p1:L8", bar_label="high")
    left = make_m(analyte="unmapped", analyte_label="A", value_raw="1", quote="1", unit_raw="",
                  value_line_id="p1:L3", label_line_id="p1:L7", bar_label="low")
    out = make_out([right, left])
    out.rating_scales = scales
    bars = [m.lab_reference.bar for m in verify(doc, out).measurements]
    assert (bars[0].measured_label, bars[0].status) == ("high", "verified")
    assert (bars[1].measured_label, bars[1].status) == ("low", "verified")


def test_non_monotone_levels_are_ignored(agri_doc):
    # review I2: levels must go low -> high; otherwise the label is kept but the level is unknown
    bad = ["very_high", "low", "optimum", "high", "very_low"]
    m = _bar(agri_doc, _agri_m(agri_doc, "440", "Potassio", "M.ALTO"), [_agri_scale(agri_doc, levels=bad)])
    bar = m.lab_reference.bar
    assert bar.status == "verified" and bar.label == "M.ALTO" and bar.level is None
