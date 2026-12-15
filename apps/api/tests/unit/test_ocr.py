import numpy as np
import pytest

from app.core.errors import CorruptedFile
from app.pipeline.ingest.image import extract_image
from app.pipeline.ocr.preprocess import estimate_skew, preprocess
from app.pipeline.ocr.tesseract import TesseractEngine
from tests.factories import render_png

pytestmark = pytest.mark.ocr


@pytest.fixture(scope="module")
def engine():
    return TesseractEngine()


def test_clean_scan(engine, spec):
    page = extract_image(render_png(spec.text()), engine)[0]
    assert "INV-2024-0042" in page.text
    assert "402.50" in page.text
    assert page.ocr_confidence > 0.8


def test_skewed_noisy_scan(engine, spec):
    """Poor quality input: 3° rotation plus salt noise. Key values should still come through."""
    page = extract_image(render_png(spec.text(), skew_deg=3, noise=0.002), engine)[0]
    assert "402.50" in page.text
    assert "Globex" in page.text


def test_multi_frame_tiff(engine):
    from io import BytesIO

    from PIL import Image

    frames = [Image.open(BytesIO(render_png(f"Page number {i} of the batch"))) for i in (1, 2)]
    buf = BytesIO()
    frames[0].save(buf, format="TIFF", save_all=True, append_images=frames[1:])
    pages = extract_image(buf.getvalue(), engine)
    assert [p.page_number for p in pages] == [1, 2]
    assert "2" in pages[1].text


def test_truncated_image(engine):
    with pytest.raises(CorruptedFile):
        extract_image(render_png("hello")[:200], engine)


def test_deskew_estimate():
    img = np.full((400, 600), 0, np.uint8)
    img[190:210, 50:550] = 255  # one horizontal "line of text"
    assert abs(estimate_skew(img)) < 1
    assert preprocess(np.full((100, 100), 255, np.uint8)).dtype == np.uint8


def _two_column_page() -> np.ndarray:
    import cv2

    page = np.full((900, 1400), 255, np.uint8)
    rows = [
        ("Seller:", "Client:"),
        ("Charles Parsons", "Jacobs Patterson"),
        ("52021 Austin Pike", "95607 Sharon Walk"),
        ("Chrisfurt MN", "Wustad NC"),
    ]
    for n, (left, right) in enumerate(rows):
        for x, text in ((80, left), (800, right)):
            cv2.putText(page, text, (x, 120 + n * 90), cv2.FONT_HERSHEY_DUPLEX, 1.6, 0, 3)
    return page


def test_side_by_side_columns_are_read_column_by_column(engine):
    text = engine.recognize(_two_column_page()).text
    assert text.index("Chrisfurt") < text.index("Client")
    assert text.index("Client") < text.index("Jacobs")


def test_reading_order_keeps_label_value_rows_and_tables_in_place():
    from app.pipeline.ocr.tesseract import _Word, reading_order

    def line(*cells, y_gap=400):
        x, words = 0, []
        for text, gap in cells:
            x += gap
            words.append(_Word(text, x, x + 100, 30))
            x += 100
        return words

    label_value = line(("Date:", 0), ("06/19/2020", 900))
    plain = line(("Invoice", 0), ("no:", 20), ("123", 20))
    table_row = line(("1.", 0), ("Widget", 40), ("2,00", 400), ("5,00", 400), ("10,00", 400))
    assert reading_order([plain, label_value, table_row, table_row]) == [
        "Invoice no: 123",
        "Date: 06/19/2020",
        "1. Widget 2,00 5,00 10,00",
        "1. Widget 2,00 5,00 10,00",
    ]
    two_col = [line(("Seller:", 0), ("Client:", 900)), line(("Acme", 0), ("Globex", 900))]
    assert reading_order(two_col) == ["Seller:", "Acme", "Client:", "Globex"]


def _text_lines(angle: float = 0.0) -> np.ndarray:
    import cv2

    page = np.zeros((900, 1400), np.uint8)
    for y in range(150, 800, 90):
        page[y : y + 14, 100:1300] = 255  # a "line of text"
    m = cv2.getRotationMatrix2D((700, 450), angle, 1.0)
    return cv2.warpAffine(page, m, (1400, 900))


@pytest.mark.parametrize("angle", [-4.0, 1.5, 3.0])
def test_skew_estimate_recovers_the_rotation_even_with_speckle(angle):
    from app.pipeline.ocr.preprocess import rotate

    page = _text_lines(angle)
    rng = np.random.default_rng(0)
    page[rng.random(page.shape) < 0.02] = 255  # ink-coloured speckle everywhere
    estimate = estimate_skew(page)
    straightened = rotate(page, estimate)
    assert abs(estimate - angle) < 0.7 or abs(estimate + angle) < 0.7
    assert abs(estimate_skew(_text_lines(0.0))) < 0.3
    assert straightened.sum() > 0


def test_uneven_paper_is_flattened_but_even_paper_is_untouched():
    from app.pipeline.ocr.preprocess import flatten_background

    even = np.full((300, 600), 230, np.uint8)
    even[100:112, 50:550] = 40
    assert np.array_equal(flatten_background(even), even)

    shaded = (even * np.linspace(1.0, 0.45, 600)).astype(np.uint8)  # strong shadow gradient
    flat = flatten_background(shaded)
    assert abs(int(flat[10, 20]) - int(flat[10, 580])) < abs(
        int(shaded[10, 20]) - int(shaded[10, 580])
    )


def test_dirty_degraded_scan_still_reads_key_values(engine, spec):
    """Old, dirty copy: low resolution, skew, speckle, a shadow and a stain."""
    import cv2

    from tests.factories import render_png

    img = cv2.imdecode(
        np.frombuffer(render_png(spec.text(), dpi=300), np.uint8), cv2.IMREAD_GRAYSCALE
    )
    img = cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    h, w = img.shape
    out = img.astype(np.float32) * np.linspace(1.0, 0.7, w)
    cv2.circle(out, (w // 2, h // 3), w // 12, 120, -1)
    m = cv2.getRotationMatrix2D((w / 2, h / 2), 2.0, 1.0)
    out = cv2.warpAffine(out, m, (w, h), borderValue=200)
    out[np.random.default_rng(1).random(out.shape) < 0.005] = 0
    ok, buf = cv2.imencode(
        ".jpg", np.clip(out, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 50]
    )
    assert ok
    page = extract_image(buf.tobytes(), engine)[0]
    assert "402.50" in page.text
