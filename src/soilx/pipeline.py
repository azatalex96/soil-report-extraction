"""extract(): ingest -> model -> verify."""
from __future__ import annotations

from soilx.ingest import load_document
from soilx.llm import call_extractor
from soilx.schema import Proposal
from soilx.verify import verify


def extract(paths: list[str], model: str = "claude-opus-5-5", effort: str = "high", method: str = "vision",
            pages: list[int] | None = None, client=None) -> Proposal:
    doc = load_document(paths, pages=pages)
    out, meta, _raw = call_extractor(doc, model, effort, method, client=client)
    proposal = verify(doc, out)
    proposal.run = meta
    return proposal
