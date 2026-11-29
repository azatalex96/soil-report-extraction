"""Live smoke test against the Anthropic API. Run with: pytest -m live"""
import pytest
from conftest import AGRI_PDF
from dotenv import load_dotenv

from soilx.pipeline import extract


@pytest.mark.live
def test_agri_haiku():
    load_dotenv()
    p = extract([AGRI_PDF], model="claude-haiku-5-5", effort="low", method="vision")
    assert p.report.document_type == "soil_test"
    assert len(p.measurements) >= 15
    assert sum(m.source.grounding == "verified" for m in p.measurements) >= 1
    assert p.run.cost_usd < 0.05
