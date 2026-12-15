import cv2
import numpy as np

# Tesseract is most accurate around 30px capital height; for invoices that is roughly 2000px wide.
_TARGET_MIN_WIDTH = 1800
# Paper brightness spread (5th to 95th percentile, grey levels) above which the page is flattened.
_UNEVEN_PAPER = 25
# Speck fraction above which the page gets an extra denoise first. Clean scans measure < 0.0011,
# dirty ones > 0.0019.
_SPECKLE = 0.0015


def to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image
    if image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY)
    return cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)


def upscale_if_small(gray: np.ndarray) -> np.ndarray:
    h, w = gray.shape
    if w >= _TARGET_MIN_WIDTH:
        return gray
    scale = _TARGET_MIN_WIDTH / w
    return cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)


def _speckle_level(gray: np.ndarray) -> float:
    """Fraction of pixels that a 3x3 median changes a lot: isolated salt-and-pepper specks."""
    return float(np.mean(cv2.absdiff(gray, cv2.medianBlur(gray, 3)) > 60))


def flatten_background(gray: np.ndarray) -> np.ndarray:
    """Divide out uneven paper tone (shadows, stains), keeping grey levels. Even pages pass through.

    Flattening cost accuracy on clean scans in the evaluation, so it only runs when the paper
    brightness varies visibly.
    """
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25))
    background = cv2.GaussianBlur(cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel), (0, 0), 15)
    low, high = np.percentile(background, [5, 95])
    if high - low < _UNEVEN_PAPER:
        return gray
    flat = gray.astype(np.float32) * 255.0 / np.maximum(background, 1)
    return np.clip(flat, 0, 255).astype(np.uint8)


def estimate_skew(binary_inv: np.ndarray, max_angle: float = 8.0) -> float:
    """Angle (degrees, for `rotate`) that makes text lines horizontal.

    Picks the rotation that maximises the variance of the row ink profile, which stays stable when
    speckle or page edges would fool a bounding-box estimate. Returns 0 if there is little ink.
    """
    scale = 700 / max(binary_inv.shape[1], 1)
    small = cv2.resize(binary_inv, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    small = cv2.morphologyEx(small, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    if cv2.countNonZero(small) < 200:
        return 0.0

    def score(angle: float) -> float:
        rows = rotate(small, angle).sum(axis=1, dtype=np.float64)
        return float(np.sum(np.diff(rows) ** 2))

    coarse = max(np.arange(-max_angle, max_angle + 0.01, 0.5), key=score)
    return float(max(np.arange(coarse - 0.5, coarse + 0.51, 0.1), key=score))


def rotate(gray: np.ndarray, angle: float) -> np.ndarray:
    h, w = gray.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(
        gray, matrix, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
    )


def preprocess(image: np.ndarray) -> np.ndarray:
    """Grayscale → (denoise if speckled) → upscale → denoise → flatten uneven paper tone → deskew.

    We deliberately hand Tesseract a grayscale image rather than binarising it ourselves: on the
    evaluation set our own adaptive/Otsu thresholding lost 5–15 points of field accuracy on
    noisy scans compared with letting Tesseract binarise internally.
    """
    gray = to_gray(image)
    if _speckle_level(gray) > _SPECKLE:
        gray = cv2.medianBlur(gray, 3)  # before upscaling, while a speck is still one pixel
    gray = cv2.medianBlur(upscale_if_small(gray), 3)
    gray = flatten_background(gray)

    _, binary_inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    angle = estimate_skew(binary_inv)
    if 0.3 < abs(angle) < 15:
        gray = rotate(gray, angle)
    return gray
