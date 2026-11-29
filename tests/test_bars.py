"""Bar-chart rating measurement on the real (redacted) reports."""
import pytest
from conftest import find_line

from soilx.bars import measure_bar, scale_geometry

AGRI_LABELS = ["M.BAS.", "BASSO", "NORMALE", "ALTO", "M.ALTO"]
EURO_LABELS = ["low", "rath.low", "good", "rath.high", "high"]
PENN_LABELS = ["Deficient", "Optimum", "Exceeds Crop Needs"]


def _header_ids(doc, page, y_lo, y_hi, x_lo):
    """Ids of lines inside a header band (normalized y range, x >= x_lo)."""
    return [ln.id for ln in doc.page(page).lines
            if y_lo <= (ln.bbox[1] + ln.bbox[3]) / 2 <= y_hi and ln.bbox[0] >= x_lo]


def _pt(doc, page, x):
    return x * doc.page(page).width_pt


@pytest.fixture(scope="module")
def agri_geom(agri_doc):
    header = find_line(agri_doc, 1, lambda t: "M.BAS." in t)
    return scale_geometry(agri_doc, 1, [header.id], AGRI_LABELS)


@pytest.fixture(scope="module")
def euro_geom(euro_doc):
    low = find_line(euro_doc, 1, lambda t: t.strip() == "low")
    mid = (low.bbox[1] + low.bbox[3]) / 2
    ids = _header_ids(euro_doc, 1, mid - 0.006, mid + 0.006, low.bbox[0] - 0.001)
    return scale_geometry(euro_doc, 1, ids, EURO_LABELS)


@pytest.fixture(scope="module")
def penn_geom(penn_doc):
    ids = [find_line(penn_doc, 1, lambda t, w=w: t.strip() == w).id for w in PENN_LABELS]
    return scale_geometry(penn_doc, 1, ids, PENN_LABELS)


def _value_line(doc, page, text, y_max=1.0):
    return [ln for ln in doc.page(page).lines if ln.text.strip() == text and ln.bbox[1] < y_max][0]


# ---- AGRI: raster bars, no gridlines -----------------------------------------------------

def test_agri_scale_labels_and_bands(agri_doc, agri_geom):
    assert agri_geom.labels == AGRI_LABELS
    assert len(agri_geom.boundaries) == 4
    # no gridlines: boundaries are midpoints between label centres
    mids = [(a + b) / 2 for a, b in zip(agri_geom.centers, agri_geom.centers[1:])]
    assert agri_geom.boundaries == pytest.approx(mids, abs=1e-6)


def test_agri_k_is_m_alto(agri_doc, agri_geom):
    m = measure_bar(agri_doc, agri_geom, _value_line(agri_doc, 1, "440"))
    assert m.label == "M.ALTO" and m.position > 0.95 and m.neighbour is None


def test_agri_om_is_m_bas(agri_doc, agri_geom):
    m = measure_bar(agri_doc, agri_geom, _value_line(agri_doc, 1, "0,83"))
    assert m.label == "M.BAS."


def test_agri_mn_is_ambiguous(agri_doc, agri_geom):
    m = measure_bar(agri_doc, agri_geom, _value_line(agri_doc, 1, "2,6"))
    assert m.neighbour is not None
    assert {m.label, m.neighbour} == {"BASSO", "NORMALE"}


# ---- Eurofins: vector bars and vector gridlines -------------------------------------------

def test_eurofins_boundaries_from_vector_lines(euro_doc, euro_geom):
    pts = [_pt(euro_doc, 1, b) for b in euro_geom.boundaries]
    assert pts == pytest.approx([462, 492, 522, 552], abs=1.0)


def test_eurofins_total_n_stock_is_good(euro_doc, euro_geom):
    m = measure_bar(euro_doc, euro_geom, _value_line(euro_doc, 1, "1320"))
    assert m.label == "good"


def test_eurofins_tiny_bar_not_misread(euro_doc, euro_geom):
    # Review Focus 1: the Zn bar is a sliver at the origin gridline
    m = measure_bar(euro_doc, euro_geom, find_line(euro_doc, 1, lambda t: t.replace(" ", "") == "<140"))
    assert m is None or m.label == "low"


def test_row_without_bar_returns_none(euro_doc, euro_geom):
    om = [ln for ln in euro_doc.page(1).lines if ln.text.strip() == "2,6"][0]  # Organic matter, no bar
    assert measure_bar(euro_doc, euro_geom, om) is None


def test_eurofins_p2_very_good_label_located(euro_doc):
    # Review Focus 2: "very good" wraps onto two lines
    low = [ln for ln in euro_doc.page(2).lines if ln.text.strip() == "low"][0]
    ids = _header_ids(euro_doc, 2, low.bbox[1] - 0.003, low.bbox[3] + 0.015, low.bbox[0] - 0.001)
    geom = scale_geometry(euro_doc, 2, ids, ["low", "rath.low", "good", "very good"])
    assert geom is not None
    assert 526 <= _pt(euro_doc, 2, geom.centers[3]) <= 543


# ---- Penn State: vector bars, gridlines only visible in the image -------------------------

def test_penn_bands_from_pixel_gridlines(penn_doc, penn_geom):
    pts = [_pt(penn_doc, 1, b) for b in penn_geom.boundaries]
    assert pts == pytest.approx([290, 370], abs=2.0)


def test_penn_p2o5_deficient_mgo_optimum_ph_exceeds(penn_doc, penn_geom):
    assert measure_bar(penn_doc, penn_geom, _value_line(penn_doc, 1, "160")).label == "Deficient"
    assert measure_bar(penn_doc, penn_geom, _value_line(penn_doc, 1, "332")).label == "Optimum"
    assert measure_bar(penn_doc, penn_geom, _value_line(penn_doc, 1, "7.0", y_max=0.5)).label == "Exceeds Crop Needs"


def test_unlocatable_label_returns_none(agri_doc):
    header = find_line(agri_doc, 1, lambda t: "M.BAS." in t)
    assert scale_geometry(agri_doc, 1, [header.id], ["M.BAS.", "BASSO", "MISSING"]) is None


def test_rows_below_the_chart_are_not_measured(penn_doc, penn_geom):
    # the lab-results table at the bottom of the page is not part of the bar chart
    k = _value_line(penn_doc, 1, "0.3")
    assert measure_bar(penn_doc, penn_geom, k) is None


# ---- final review: scale validation (I2), axis lines (I3), image-size robustness (I6) -------

def test_scale_missing_categories_rejected(agri_doc, euro_doc):
    header = find_line(agri_doc, 1, lambda t: "M.BAS." in t)
    assert scale_geometry(agri_doc, 1, [header.id], ["M.BAS.", "NORMALE", "M.ALTO"]) is None
    low = find_line(euro_doc, 1, lambda t: t.strip() == "low")
    mid = (low.bbox[1] + low.bbox[3]) / 2
    ids = _header_ids(euro_doc, 1, mid - 0.006, mid + 0.006, low.bbox[0] - 0.001)
    assert scale_geometry(euro_doc, 1, ids, ["low", "good", "high"]) is None


def _synthetic_axis_doc(axis_px=4):
    import io
    from PIL import Image, ImageDraw
    from soilx.ingest import Document, Line, Page
    W, H = 600, 400
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([280, 60, 280 + axis_px - 1, 300], fill="black")  # thick axis at the chart start
    d.rectangle([280, 100, 350, 108], fill="black")  # row A: short bar
    d.rectangle([280, 180, 470, 188], fill="black")  # row C: long bar
    d.rectangle([280, 220, 420, 228], fill="black")  # row D: medium bar
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    n = lambda x0, y0, x1, y1: (x0 / W, y0 / H, x1 / W, y1 / H)
    words = (("low", n(300, 40, 330, 50)), ("mid", n(380, 40, 410, 50)), ("high", n(460, 40, 490, 50)))
    lines = [Line("p1:L1", 1, "low   mid   high", n(300, 40, 490, 50), words),
             Line("p1:L2", 1, "10", n(100, 98, 130, 110)), Line("p1:L3", 1, "20", n(100, 138, 130, 150)),
             Line("p1:L4", 1, "30", n(100, 178, 130, 190)), Line("p1:L5", 1, "40", n(100, 218, 130, 230))]
    return Document(["synthetic"], "pdf_text", [Page(1, float(W), float(H), buf.getvalue(), lines)])


def test_thick_axis_is_not_a_bar():
    doc = _synthetic_axis_doc(axis_px=4)
    geom = scale_geometry(doc, 1, ["p1:L1"], ["low", "mid", "high"])
    assert geom is not None
    assert measure_bar(doc, geom, doc.line("p1:L3")) is None  # row B has no bar, only the axis
    assert measure_bar(doc, geom, doc.line("p1:L4")).label == "high"


@pytest.mark.parametrize("long_edge", [1400, 1500, 1600, 1700, 1800, 1900, 2000, 2100])
def test_measurement_stable_across_image_sizes(monkeypatch, long_edge):
    from conftest import AGRI_PDF, EURO_PDF, PENN_PDF
    from soilx import ingest
    monkeypatch.setattr(ingest, "IMAGE_LONG_EDGE_PX", long_edge)
    penn = ingest.load_document([PENN_PDF])
    ids = [find_line(penn, 1, lambda t, w=w: t.strip() == w).id for w in PENN_LABELS]
    g = scale_geometry(penn, 1, ids, PENN_LABELS)
    got = [measure_bar(penn, g, _value_line(penn, 1, v, y_max=0.5)) for v in ("7.0", "160", "240", "332", "4448")]
    assert [m.label if m else None for m in got] == ["Exceeds Crop Needs", "Deficient", "Deficient", "Optimum",
                                                     "Exceeds Crop Needs"]
    euro = ingest.load_document([EURO_PDF], pages=[1])
    low = find_line(euro, 1, lambda t: t.strip() == "low")
    mid = (low.bbox[1] + low.bbox[3]) / 2
    g = scale_geometry(euro, 1, _header_ids(euro, 1, mid - 0.006, mid + 0.006, low.bbox[0] - 0.001), EURO_LABELS)
    k_soil = [ln for ln in euro.page(1).lines if ln.text.strip() == "225"][1]
    assert measure_bar(euro, g, k_soil).label == "low"
    assert measure_bar(euro, g, _value_line(euro, 1, "1020")).label == "high"
    agri = ingest.load_document([AGRI_PDF])
    g = scale_geometry(agri, 1, [find_line(agri, 1, lambda t: "M.BAS." in t).id], AGRI_LABELS)
    assert measure_bar(agri, g, _value_line(agri, 1, "440")).label == "M.ALTO"
