"""Synthetic phone-photo variants of report pages (perspective, rotation, shadow, blur, JPEG).

Deterministic (fixed seed). Real phone photos would be better; these exercise the
image-only path (no text layer) reproducibly.

Usage: python scripts/make_photo_variants.py
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pymupdf

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = [
    ("reports/agri-italia/AGRI-2022-A6-redacted.pdf", 0, "reports/photos/agri-2022-a6.jpg"),
    ("reports/eurofins/Eurofins-2024-A6-redacted.pdf", 0, "reports/photos/eurofins-2024-a6-p1.jpg"),
    ("reports/penn-state/PennState-Sample-Soil-Test-Report-Tree-Fruits.pdf", 0, "reports/photos/pennstate-sample-p1.jpg"),
]


def photo_like(img: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    h, w = img.shape[:2]
    pad = int(0.06 * w)
    canvas = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(70, 80, 90))
    H, W = canvas.shape[:2]
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    jitter = rng.uniform(-0.04, 0.04, size=(4, 2)) * W
    dst = np.float32(src + jitter)
    warped = cv2.warpPerspective(canvas, cv2.getPerspectiveTransform(src, dst), (W, H),
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=(70, 80, 90))
    rot = cv2.getRotationMatrix2D((W / 2, H / 2), 3.0, 1.0)
    warped = cv2.warpAffine(warped, rot, (W, H), borderMode=cv2.BORDER_CONSTANT, borderValue=(70, 80, 90))
    shadow = np.linspace(0.65, 1.0, W, dtype=np.float32)[None, :, None]
    shaded = np.clip(warped.astype(np.float32) * shadow, 0, 255).astype(np.uint8)
    return cv2.GaussianBlur(shaded, (0, 0), sigmaX=0.8)


def main() -> None:
    rng = np.random.default_rng(7)
    for pdf, page_index, out in VARIANTS:
        pix = pymupdf.open(ROOT / pdf)[page_index].get_pixmap(dpi=200)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR if pix.n == 3 else cv2.COLOR_RGBA2BGR)
        result = photo_like(img, rng)
        (ROOT / out).parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(ROOT / out), result, [cv2.IMWRITE_JPEG_QUALITY, 70])
        print(out, result.shape)


if __name__ == "__main__":
    main()
