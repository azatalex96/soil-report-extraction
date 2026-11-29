"""Make redacted copies of report PDFs for the public repo.

Removes grower/client names, addresses, phone numbers, client numbers and signatures.
Lab names, lab addresses and lab sample IDs are kept (needed metadata).
Text under each redaction is removed from the PDF text layer, not just covered.

The strings to redact are personal data, so they are NOT in the repo: they are read from
scripts/redactions.local.json (gitignored). See scripts/redactions.example.json for the format:
a list of {"src": original PDF (project root), "dst": output path, "strings": [...],
"rects": {page index: [[x0, y0, x1, y1], ...]}} in PDF points.

Usage: python scripts/redact_reports.py
"""
from __future__ import annotations

import json
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "scripts" / "redactions.local.json"


def redact(job: dict) -> list[str]:
    doc = pymupdf.open(ROOT / job["src"])
    for i, page in enumerate(doc):
        for s in job["strings"]:
            for r in page.search_for(s):
                page.add_redact_annot(r, fill=(0, 0, 0))
        for rect in job["rects"].get(str(i), []):
            page.add_redact_annot(pymupdf.Rect(rect), fill=(0, 0, 0))
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS)
    doc.set_metadata({})
    doc.del_xml_metadata()
    dst = ROOT / job["dst"]
    dst.parent.mkdir(parents=True, exist_ok=True)
    doc.save(dst, garbage=4, deflate=True, clean=True)
    text = "\n".join(p.get_text() for p in pymupdf.open(dst))  # verify nothing survived
    return [s for s in job["strings"] if s in text]


if __name__ == "__main__":
    for job in json.loads(CONFIG.read_text(encoding="utf-8")):
        leftover = redact(job)
        print(f"{job['dst']}: {'OK' if not leftover else f'LEFTOVER {len(leftover)} strings'}")
