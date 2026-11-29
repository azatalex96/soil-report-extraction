from pathlib import Path

import pytest

from soilx.ingest import Document, Line, load_document
from soilx.schema import LLMAdvice, LLMMeasurement, LLMOutput, LLMReport

ROOT = Path(__file__).resolve().parents[1]
AGRI_PDF = str(ROOT / "reports/agri-italia/AGRI-2022-A6-redacted.pdf")
EURO_PDF = str(ROOT / "reports/eurofins/Eurofins-2024-A6-redacted.pdf")
PENN_PDF = str(ROOT / "reports/penn-state/PennState-Sample-Soil-Test-Report-Tree-Fruits.pdf")


@pytest.fixture(scope="session")
def agri_doc() -> Document:
    return load_document([AGRI_PDF])


@pytest.fixture(scope="session")
def euro_doc() -> Document:
    return load_document([EURO_PDF])


@pytest.fixture(scope="session")
def penn_doc() -> Document:
    return load_document([PENN_PDF])


def find_line(doc: Document, page: int, pred) -> Line:
    matches = [ln for ln in doc.page(page).lines if pred(ln.text)]
    assert matches, f"no line on page {page} matches"
    return matches[0]


def make_m(**kw) -> LLMMeasurement:
    base = dict(analyte="K", analyte_label="Potassio sc. K", pool="exchangeable", expressed_as=None,
                method_raw=None, method_code=None, value_raw="440", unit_raw="ppm", kind="measured",
                range_raw=None, rating_raw=None, rating=None, page=1, value_line_id=None,
                label_line_id=None, bbox=None, quote="440")
    base.update(kw)
    return LLMMeasurement(**base)


def make_a(**kw) -> LLMAdvice:
    base = dict(category="fertilizer_rate", nutrient=None, amount_raw=None, amount_unit=None, crop=None,
                period=None, text="advice", page=1, line_ids=[], bbox=None)
    base.update(kw)
    return LLMAdvice(**base)


def make_out(measurements, advice=(), dec=",") -> LLMOutput:
    report = LLMReport(document_type="soil_test", lab_name="Lab", lab_country=None, language="en",
                       decimal_separator=dec, lab_sample_id=None, client_sample_name=None,
                       depth_from_cm=None, depth_to_cm=None, sampling_date=None, report_date=None)
    return LLMOutput(report=report, measurements=list(measurements), advice=list(advice))
