import io
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from soilx.ingest import IMAGE_LONG_EDGE_PX, load_document

ROOT = Path(__file__).resolve().parents[1]
AGRI = str(ROOT / "reports/agri-italia/AGRI-2022-A6-redacted.pdf")
EURO = str(ROOT / "reports/eurofins/Eurofins-2024-A6-redacted.pdf")
PHOTO = str(ROOT / "reports/photos/agri-2022-a6.jpg")


@pytest.fixture(scope="module")
def agri():
    return load_document([AGRI])


def test_agri_value_line(agri):
    lines = [ln for ln in agri.pages[0].lines if ln.text == "440"]
    assert len(lines) == 1
    ln = lines[0]
    assert ln.id.startswith("p1:L") and ln.page == 1
    y_center = (ln.bbox[1] + ln.bbox[3]) / 2
    assert abs(y_center - 0.51) < 0.02
    assert agri.line(ln.id) is ln


def test_agri_label_line(agri):
    assert any(ln.text.startswith("Potassio sc.") for ln in agri.pages[0].lines)


def test_line_ids_sequential(agri):
    ids = [ln.id for ln in agri.pages[0].lines]
    assert ids[:3] == ["p1:L1", "p1:L2", "p1:L3"]
    assert len(ids) == len(set(ids))


def test_pdf_kind(agri):
    assert agri.input_kind == "pdf_text"


def test_png_long_edge(agri):
    img = Image.open(io.BytesIO(agri.pages[0].png))
    assert max(img.size) == IMAGE_LONG_EDGE_PX == 1568


def test_image_input():
    doc = load_document([PHOTO])
    assert doc.input_kind == "image"
    assert len(doc.pages) == 1 and doc.pages[0].number == 1
    assert doc.pages[0].lines == []
    assert max(Image.open(io.BytesIO(doc.pages[0].png)).size) <= IMAGE_LONG_EDGE_PX


def test_multiple_images_keep_argument_order():
    doc = load_document([PHOTO, str(ROOT / "reports/photos/pennstate-sample-p1.jpg")])
    assert [p.number for p in doc.pages] == [1, 2]
    assert doc.source[1].endswith("pennstate-sample-p1.jpg")


def test_scanned_pdf(tmp_path):
    # Review Focus 4: a PDF that is only an image of a page (no text layer)
    png = pymupdf.open(AGRI)[0].get_pixmap(dpi=100).tobytes("png")
    scan = pymupdf.open()
    page = scan.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=png)
    path = tmp_path / "scan.pdf"
    scan.save(path)
    doc = load_document([str(path)])
    assert doc.input_kind == "pdf_scanned"
    assert doc.pages[0].lines == []


def test_pages_filter():
    doc = load_document([EURO], pages=[1, 7])
    assert [p.number for p in doc.pages] == [1, 7]
    assert all(ln.id.startswith("p7:") for ln in doc.pages[1].lines)


def test_unsupported_file(tmp_path):
    p = tmp_path / "notes.txt"
    p.write_text("hello", encoding="utf-8")
    with pytest.raises(ValueError):
        load_document([str(p)])


def test_exif_orientation_applied(tmp_path):
    # a phone photo stored landscape with EXIF "rotate 90" must reach the model upright (portrait)
    img = Image.new("RGB", (400, 200), "white")
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 CW
    path = tmp_path / "phone.jpg"
    img.save(path, exif=exif)
    doc = load_document([str(path)])
    w, h = Image.open(io.BytesIO(doc.pages[0].png)).size
    assert h > w


def test_line_words_agri_header():
    doc = load_document([AGRI])
    header = [ln for ln in doc.pages[0].lines if "M.BAS." in ln.text][0]
    texts = [w[0] for w in header.words]
    assert texts == ["M.BAS.", "BASSO", "NORMALE", "ALTO", "M.ALTO"]
    xs = [w[1][0] for w in header.words]
    assert xs == sorted(xs)


def test_vlines_eurofins_p1():
    doc = load_document([EURO], pages=[1])
    page = doc.pages[0]
    xs = sorted({round(v[0] * page.width_pt) for v in page.vlines})
    for expected in (432, 462, 492, 522, 552):
        assert any(abs(x - expected) <= 1 for x in xs), (expected, xs)
