import pytest

from app.core.errors import CorruptedFile, UnsupportedFile
from app.db.models.enums import FileKind
from app.pipeline.detect import detect_file
from app.pipeline.orchestrator import detect
from tests.factories import invoice_rows, make_pdf, make_xlsx, render_png


def test_detects_by_content_not_extension(spec):
    assert detect_file(make_pdf([spec.text()])[:8192], "invoice.png").fmt == "pdf"
    assert detect_file(render_png("hello"), "scan.pdf").fmt == "png"


@pytest.mark.parametrize(
    ("head", "fmt"),
    [
        (b"\xff\xd8\xff\xe0rest", "jpeg"),
        (b"II*\x00rest", "tiff"),
        (b"MM\x00*rest", "tiff"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "xls"),
    ],
)
def test_magic_bytes(head, fmt):
    assert detect_file(head, "file.bin").fmt == fmt


def test_csv_needs_extension_and_text():
    assert detect_file(b"a,b,c\n1,2,3\n", "data.csv").kind == FileKind.SPREADSHEET
    with pytest.raises(UnsupportedFile):
        detect_file(b"a,b,c\n1,2,3\n", "data.exe")
    with pytest.raises(UnsupportedFile):
        detect_file(b"\x00\x01\x02binary", "data.csv")


def test_xlsx_is_confirmed_by_archive_contents():
    assert detect(make_xlsx({"S": invoice_rows()}), "x.xlsx").fmt == "xlsx"

    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("readme.txt", "not excel")
    with pytest.raises(UnsupportedFile):
        detect(buf.getvalue(), "fake.xlsx")


def test_empty_file():
    with pytest.raises(CorruptedFile):
        detect_file(b"", "empty.pdf")
