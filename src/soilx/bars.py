"""Measure rating bars against their category scale (DESIGN.md §3a).

Works on the page image the pipeline already renders, so raster charts (a picture of bars) and vector
charts take the same path. Category boundaries come from the chart's own vertical gridlines when it
draws them (vector lines from the PDF, else lines visible in the image), otherwise halfway between
adjacent header labels. All coordinates are page-normalized (0..1). Everything fails safe: when the
chart or a bar cannot be measured reliably the result is None (the rating stays `unmeasured`).
"""
from __future__ import annotations

import io
import re
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image

from soilx.ingest import Document, Line

BAR_DARK = 140  # luminance below this is bar ink
GRID_DARK = 170  # gridlines are thin and anti-aliased: a looser threshold
GRID_MIN_FRACTION = 0.6  # a gridline column is dark in at least this share of the chart rows
GRID_MAX_WIDTH = 0.003  # page widths; wider dark columns are not gridlines
GRID_MERGE = 0.003  # gridlines closer than this (page widths) are the same line (vector + pixel)
BAR_MIN_COLUMN_FRACTION = 0.3  # a bar column is dark in at least this share of the value row
LONG_RUN = 0.04  # runs at least this wide (page fraction) are bars, not glyphs, when finding the origin
BAR_MIN_HEIGHT = 0.0035  # page heights; thinner dark runs are rules, not bars
START_TOLERANCE = 0.006  # page widths a bar's first ink column may sit right of the chart start (axis line)
AMBIGUOUS_MARGIN = 0.05  # bar end this close to a boundary (share of the scale span) -> ambiguous
LEFT_PAD, RIGHT_PAD = 0.08, 0.03
CHART_DEPTH = 0.65  # how far below the header a chart may extend
EXTENT_MARGIN = 0.05  # page heights around the long bars searched for short bars of the same chart


@dataclass(frozen=True)
class ScaleGeometry:
    page: int
    labels: list[str]
    centers: list[float]
    boundaries: list[float]
    origin: float
    end: float
    x_lo: float
    x_hi: float
    gridlines: list[float]
    y_lo: float = 0.0  # vertical extent of the chart's bars
    y_hi: float = 1.0


@dataclass(frozen=True)
class BarMeasure:
    end: float
    position: float
    label: str
    neighbour: str | None


def _norm(token: str) -> str:
    return re.sub(r"[^\w]", "", token.lower())


@lru_cache(maxsize=32)
def _luminance(png: bytes) -> np.ndarray:
    img = np.asarray(Image.open(io.BytesIO(png)).convert("L"), dtype=np.uint8)
    img.setflags(write=False)
    return img


def _label_boxes(lines: list[Line], labels: list[str]) -> list[tuple[float, float, float, float]] | None:
    """Locate each declared label among the header words (reading order). None if a label is missing or
    a header word between the first and last label is left over (the declaration skipped a category)."""
    words = sorted((w for ln in lines for w in ln.words), key=lambda w: (round(w[1][1], 3), w[1][0]))
    if not words:  # lines without word data: treat each line as one word
        words = sorted(((ln.text, ln.bbox) for ln in lines), key=lambda w: (round(w[1][1], 3), w[1][0]))
    boxes, used, i = [], set(), 0
    for label in labels:
        tokens = [_norm(t) for t in label.split() if _norm(t)]
        matched = []
        for token in tokens:
            while i < len(words) and _norm(words[i][0]) != token:
                i += 1
            if i == len(words):
                return None
            matched.append(words[i][1])
            used.add(i)
            i += 1
        if not matched:
            return None
        boxes.append((min(b[0] for b in matched), min(b[1] for b in matched),
                      max(b[2] for b in matched), max(b[3] for b in matched)))
    span_lo, span_hi = boxes[0][0], boxes[-1][2]
    for k, (text, box) in enumerate(words):
        centre = (box[0] + box[2]) / 2
        if k not in used and _norm(text) and span_lo < centre < span_hi:
            return None
    return boxes


def _dark_runs(row: np.ndarray, threshold: int) -> list[tuple[int, int]]:
    mask = np.concatenate([[False], row < threshold, [False]])
    edges = np.flatnonzero(np.diff(mask.astype(np.int8)))
    return list(zip(edges[::2], edges[1::2]))


def _bar_blobs(region: np.ndarray, long_px: float, min_rows: int) -> list[tuple[int, int, int, int]]:
    """Long dark horizontal runs grouped across consecutive rows: (start, end, first row, last row)."""
    blobs: list[list[int]] = []
    open_blobs: list[list[int]] = []
    for y in range(region.shape[0]):
        still_open = []
        for a, b in _dark_runs(region[y], BAR_DARK):
            if b - a < long_px:
                continue
            for blob in open_blobs:
                if blob[3] == y - 1 and abs(blob[0] - a) <= 2:
                    blob[1], blob[3] = max(blob[1], b), y
                    still_open.append(blob)
                    break
            else:
                blob = [a, b, y, y]
                blobs.append(blob)
                still_open.append(blob)
        open_blobs = still_open
    return [tuple(b) for b in blobs if b[3] - b[2] + 1 >= min_rows]  # thin runs are rule lines


def _merge(xs: list[float]) -> list[float]:
    merged: list[list[float]] = []
    for x in sorted(xs):
        if merged and x - merged[-1][-1] <= GRID_MERGE:
            merged[-1].append(x)
        else:
            merged.append([x])
    return [float(np.mean(group)) for group in merged]


def scale_geometry(doc: Document, page: int, header_line_ids: list[str], labels: list[str]) -> ScaleGeometry | None:
    pg = doc.page(page)
    lines = [doc.line(i) for i in header_line_ids]
    if pg is None or not pg.lines or len(labels) < 2 or any(ln is None or ln.page != page for ln in lines):
        return None
    boxes = _label_boxes(lines, labels)
    if boxes is None:
        return None
    centers = [(b[0] + b[2]) / 2 for b in boxes]
    if centers != sorted(centers):
        return None
    lum = _luminance(pg.png)
    height, width = lum.shape
    header_bottom = max(b[3] for b in boxes)
    x_lo, x_hi = max(0.0, boxes[0][0] - LEFT_PAD), min(1.0, boxes[-1][2] + RIGHT_PAD)
    px0, px1 = int(x_lo * width), int(x_hi * width)
    py0, py1 = int(header_bottom * height) + 1, min(height, int((header_bottom + CHART_DEPTH) * height))
    region = lum[py0:py1, px0:px1]

    blobs = _bar_blobs(region, LONG_RUN * width, max(3, int(BAR_MIN_HEIGHT * height)))
    if not blobs:
        return None
    # bars share one start; each bar votes once, so a big dark box (e.g. a redaction) cannot outvote them
    tol = max(4, int(START_TOLERANCE * width))
    starts = [b[0] for b in blobs]
    best = max(starts, key=lambda s0: (sum(abs(s1 - s0) <= tol for s1 in starts), -s0))
    bars = [b for b in blobs if abs(b[0] - best) <= tol]
    origin_px = float(np.median([b[0] for b in bars]))
    row_lo, row_hi = min(b[2] for b in bars), max(b[3] for b in bars)
    # short bars also belong to the chart: extend its extent to rows with ink starting at the origin
    margin = int(EXTENT_MARGIN * height)
    grown = True
    while grown:  # repeat so a chain of short bars is followed
        grown = False
        for y in range(max(0, row_lo - margin), min(region.shape[0], row_hi + margin + 1)):
            if (y < row_lo or y > row_hi) and any(origin_px - 3 <= a <= origin_px + tol and b - a >= 2
                                                  for a, b in _dark_runs(region[y], BAR_DARK)):
                row_lo, row_hi, grown = min(row_lo, y), max(row_hi, y), True
    y_lo, y_hi = (py0 + row_lo) / height, (py0 + row_hi) / height

    # gridlines must run through the bar rows (not belong to some other table on the page)
    vector = [v[0] for v in pg.vlines if x_lo <= v[0] <= x_hi
              and min(v[2], y_hi) - max(v[1], y_lo) >= 0.5 * (y_hi - y_lo)]
    rows = region[row_lo:row_hi + 1]
    grid_cols = np.flatnonzero((rows < GRID_DARK).mean(axis=0) >= GRID_MIN_FRACTION)
    pixel = []
    for group in np.split(grid_cols, np.flatnonzero(np.diff(grid_cols) > 1) + 1) if len(grid_cols) else []:
        if len(group) <= max(3, GRID_MAX_WIDTH * width):  # thin: a gridline, not a solid block of bars
            pixel.append((px0 + group.mean() + 0.5) / width)
    gridlines = _merge(vector + pixel)

    boundaries = []
    for c0, c1 in zip(centers, centers[1:]):
        between = [g for g in gridlines if c0 < g < c1]
        if len(between) > 1:
            return None  # more columns drawn than labels declared: a category was left out
        boundaries.append(between[0] if between else (c0 + c1) / 2)
    origin = (px0 + origin_px) / width
    end = max([boxes[-1][2], max((px0 + b[1]) / width for b in bars)] + [g for g in gridlines if g > centers[-1]])
    return ScaleGeometry(page, list(labels), [float(c) for c in centers], [float(b) for b in boundaries],
                         float(origin), float(end), x_lo, x_hi, gridlines, float(y_lo), float(y_hi))


def measure_bar(doc: Document, geom: ScaleGeometry, row: Line) -> BarMeasure | None:
    pg = doc.page(geom.page)
    if pg is None or row.page != geom.page:
        return None
    row_mid = (row.bbox[1] + row.bbox[3]) / 2
    tolerance = row.bbox[3] - row.bbox[1]  # one text line
    if not geom.y_lo - tolerance <= row_mid <= geom.y_hi + tolerance:
        return None  # the row is outside the chart (e.g. another table below it)
    lum = _luminance(pg.png)
    height, width = lum.shape
    y0, y1 = int(row.bbox[1] * height), max(int(row.bbox[1] * height) + 1, int(np.ceil(row.bbox[3] * height)))
    px0, px1 = int(geom.x_lo * width), int(geom.x_hi * width)
    k = max(2, (y1 - y0) // 4)
    band = lum[y0:y1, px0:px1]
    above = lum[max(0, y0 - k - 1):max(0, y0 - 1), px0:px1]
    below = lum[min(height, y1 + 1):min(height, y1 + k + 1), px0:px1]
    ink = (band < BAR_DARK).mean(axis=0) >= BAR_MIN_COLUMN_FRACTION
    if above.size and below.size:
        # columns dark just above AND below the row are gridlines or axes, never bar ink by themselves
        background = ((above < GRID_DARK).mean(axis=0) >= 0.5) & ((below < GRID_DARK).mean(axis=0) >= 0.5)
    else:
        background = np.zeros_like(ink)
    bar_ink = ink & ~background
    origin_col = int(round(geom.origin * width)) - px0
    tol = max(4, int(START_TOLERANCE * width))
    # a bar = ink columns from near the chart start, allowed to cross gridlines (dark background columns)
    best = None
    for a, b in _dark_runs(np.where(ink, 0, 255).astype(np.uint8), 128):
        cols = np.flatnonzero(bar_ink[a:b])
        if len(cols) < 2:
            continue
        first, last = a + cols[0], a + cols[-1] + 1
        if origin_col - 3 <= first <= origin_col + tol and (best is None or last - first > best[1] - best[0]):
            best = (first, last)
    if best is None:
        return None
    bar_end = (px0 + best[1]) / width
    span = max(geom.end - geom.origin, 1e-9)
    position = float(min(1.0, max(0.0, (bar_end - geom.origin) / span)))
    index = bisect_right(geom.boundaries, bar_end)
    label = geom.labels[index]
    neighbour = None
    nearest = min(range(len(geom.boundaries)), key=lambda j: abs(geom.boundaries[j] - bar_end))
    if abs(geom.boundaries[nearest] - bar_end) < AMBIGUOUS_MARGIN * span:
        other = nearest if index == nearest + 1 else nearest + 1
        neighbour = geom.labels[other] if other != index else None
    return BarMeasure(float(bar_end), position, label, neighbour)
