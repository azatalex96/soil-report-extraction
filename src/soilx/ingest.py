"""Ingest a report: page images for the model + numbered text lines with boxes for citation."""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import pymupdf
from PIL import Image, ImageOps

IMAGE_LONG_EDGE_PX = 1568
_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}
_MIN_TEXT_CHARS = 5  # fewer characters than this on a page = no usable text layer


@dataclass(frozen=True)
class Line:
    id: str
    page: int
    text: str
    bbox: tuple[float, float, float, float]  # page-normalized x0, y0, x1, y1
    words: tuple[tuple[str, tuple[float, float, float, float]], ...] = ()  # (word, normalized bbox)


@dataclass
class Page:
    number: int
    width_pt: float
    height_pt: float
    png: bytes
    lines: list[Line]
    vlines: list[tuple[float, float, float]] = field(default_factory=list)  # vector vertical lines (x, y0, y1)


@dataclass
class Document:
    source: list[str]
    input_kind: Literal["pdf_text", "pdf_scanned", "image"]
    pages: list[Page]
    _index: dict[str, Line] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._index = {ln.id: ln for p in self.pages for ln in p.lines}

    def line(self, line_id: str) -> Line | None:
        return self._index.get(line_id)

    def page(self, number: int) -> Page | None:
        return next((p for p in self.pages if p.number == number), None)


def _fit_png(img: Image.Image, exact: bool) -> bytes:
    img = img.convert("RGB")
    long_edge = max(img.size)
    if exact or long_edge > IMAGE_LONG_EDGE_PX:
        scale = IMAGE_LONG_EDGE_PX / long_edge
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _pdf_lines(page: pymupdf.Page, number: int) -> list[Line]:
    w, h = page.rect.width, page.rect.height
    texts: list[tuple[str, tuple[float, float, float, float]]] = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"]).strip()
            if text:
                x0, y0, x1, y1 = line["bbox"]
                texts.append((text, (x0 / w, y0 / h, x1 / w, y1 / h)))
    if sum(len(t) for t, _ in texts) < _MIN_TEXT_CHARS:
        return []
    words: list[list[tuple[str, tuple[float, float, float, float]]]] = [[] for _ in texts]
    for x0, y0, x1, y1, word, *_ in page.get_text("words"):
        cx, cy = (x0 + x1) / 2 / w, (y0 + y1) / 2 / h
        for i, (_, b) in enumerate(texts):
            if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]:
                words[i].append((word, (x0 / w, y0 / h, x1 / w, y1 / h)))
                break
    return [Line(f"p{number}:L{i}", number, t, b, tuple(sorted(ws, key=lambda x: (x[1][1], x[1][0]))))
            for i, ((t, b), ws) in enumerate(zip(texts, words), start=1)]


def _pdf_vlines(page: pymupdf.Page) -> list[tuple[float, float, float]]:
    """Vector vertical lines (chart gridlines), normalized."""
    w, h = page.rect.width, page.rect.height
    out = set()
    for drawing in page.get_drawings():
        for item in drawing["items"]:
            if item[0] == "l":
                a, b = item[1], item[2]
                if abs(a.x - b.x) < 0.5 and abs(a.y - b.y) > 15:
                    out.add((round(a.x / w, 5), round(min(a.y, b.y) / h, 5), round(max(a.y, b.y) / h, 5)))
            elif item[0] == "re":
                r = item[1]
                if r.width < 1.5 and r.height > 15:
                    out.add((round((r.x0 + r.x1) / 2 / w, 5), round(r.y0 / h, 5), round(r.y1 / h, 5)))
    return sorted(out)


def _load_pdf(path: str, pages: list[int] | None) -> Document:
    pdf = pymupdf.open(path)
    out: list[Page] = []
    for index, page in enumerate(pdf):
        number = index + 1
        if pages is not None and number not in pages:
            continue
        zoom = IMAGE_LONG_EDGE_PX / max(page.rect.width, page.rect.height)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        img = Image.frombytes("RGB" if pix.n == 3 else "RGBA", (pix.width, pix.height), pix.samples)
        out.append(Page(number, page.rect.width, page.rect.height, _fit_png(img, exact=True),
                        _pdf_lines(page, number), _pdf_vlines(page)))
    kind = "pdf_text" if any(p.lines for p in out) else "pdf_scanned"
    return Document([path], kind, out)


def _load_images(paths: list[str]) -> Document:
    out = []
    for number, path in enumerate(paths, start=1):
        with Image.open(path) as raw:
            img = ImageOps.exif_transpose(raw)  # phone photos store rotation in EXIF
            out.append(Page(number, float(img.width), float(img.height), _fit_png(img, exact=False), []))
    return Document(list(paths), "image", out)


def load_document(paths: list[str], pages: list[int] | None = None) -> Document:
    """Load one PDF, or one or more images (pages in argument order).

    `pages` (1-based) filters PDF pages; it is ignored for images.
    """
    if not paths:
        raise ValueError("no input files")
    exts = [Path(p).suffix.lower() for p in paths]
    if exts == [".pdf"]:
        return _load_pdf(paths[0], pages)
    if all(e in _IMAGE_EXT for e in exts):
        return _load_images(paths)
    raise ValueError(f"unsupported input: give one PDF or one or more images, got {paths}")
