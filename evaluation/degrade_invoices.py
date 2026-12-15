"""Make old, dirty, noisy copies of the public invoices (see fetch_public_invoices.py).

    python evaluation/degrade_invoices.py evaluation/public_invoices evaluation/public_invoices_noisy

Writes worn/, old/ and rough/ folders, each with the same labels. This is a simulation: low
resolution, skew, blur, yellowed uneven paper, shadows, fold lines, stains, speckle and heavy JPEG
compression. It is not a substitute for scans of real old paper.
"""

import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

# scale = fraction of the original 300 dpi width; skew in degrees; the rest are intensities.
LEVELS = {
    "worn": dict(scale=0.45, skew=1.5, blur=0.8, speckle=0.003, stains=2, jpeg=60, shade=0.10),
    "old": dict(scale=0.33, skew=3.0, blur=1.2, speckle=0.010, stains=5, jpeg=40, shade=0.20),
    "rough": dict(scale=0.25, skew=5.0, blur=1.6, speckle=0.020, stains=9, jpeg=25, shade=0.30),
}


def degrade(img: np.ndarray, rng: np.random.Generator, p: dict) -> np.ndarray:
    img = cv2.resize(img, None, fx=p["scale"], fy=p["scale"], interpolation=cv2.INTER_AREA)
    h, w = img.shape
    out = img.astype(np.float32)

    out = out * 0.84 + 12  # yellowed / greyed paper: white becomes ~226, black ~12
    yy, xx = np.mgrid[0:h, 0:w]
    angle = rng.uniform(0, 2 * np.pi)
    ramp = (xx * np.cos(angle) + yy * np.sin(angle)) / max(h, w)
    out *= 1 - p["shade"] * (ramp - ramp.min()) / (np.ptp(ramp) or 1)  # uneven lighting / shadow

    fold = int(h * rng.uniform(0.3, 0.7))
    out[fold : fold + 2] *= 0.8  # fold line
    for _ in range(p["stains"]):  # coffee-ish blotches
        cx, cy = int(rng.integers(0, w)), int(rng.integers(0, h))
        mask = np.zeros((h, w), np.float32)
        cv2.circle(mask, (cx, cy), int(rng.integers(w // 40, w // 14)), 1.0, -1)
        mask = cv2.GaussianBlur(mask, (0, 0), w / 90)
        out *= 1 - 0.35 * mask

    m = cv2.getRotationMatrix2D((w / 2, h / 2), rng.uniform(-p["skew"], p["skew"]), 1.0)
    out = cv2.warpAffine(out, m, (w, h), borderValue=215)
    out = cv2.GaussianBlur(out, (0, 0), p["blur"])
    out += rng.normal(0, 6, out.shape)  # sensor grain
    speckle = rng.random(out.shape)
    out[speckle < p["speckle"] / 2] = 0
    out[speckle > 1 - p["speckle"] / 2] = 255
    out = np.clip(out, 0, 255).astype(np.uint8)
    ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, p["jpeg"]])
    assert ok
    return cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)


def main(src: Path, dst: Path) -> None:
    for level, params in LEVELS.items():
        folder = dst / level
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy(src / "raw_labels.json", folder / "raw_labels.json")
        for n, path in enumerate(sorted(src.glob("real_*.jpg"))):
            rng = np.random.default_rng(1000 * len(level) + n)
            img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            cv2.imwrite(str(folder / path.name), degrade(img, rng, params))
    print("wrote", ", ".join(LEVELS), "to", dst)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
