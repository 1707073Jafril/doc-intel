import io
import zipfile
from pathlib import Path

from charset_normalizer import from_bytes

from app.core.errors import CorruptedFile, UnsupportedFile
from app.db.models.enums import FileKind
from app.pipeline.types import DetectedFile

_SIGNATURES: list[tuple[bytes, DetectedFile]] = [
    (b"%PDF", DetectedFile(FileKind.PDF, "pdf", "application/pdf")),
    (b"\x89PNG\r\n\x1a\n", DetectedFile(FileKind.IMAGE, "png", "image/png")),
    (b"\xff\xd8\xff", DetectedFile(FileKind.IMAGE, "jpeg", "image/jpeg")),
    (b"II*\x00", DetectedFile(FileKind.IMAGE, "tiff", "image/tiff")),
    (b"MM\x00*", DetectedFile(FileKind.IMAGE, "tiff", "image/tiff")),
    (
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
        DetectedFile(FileKind.SPREADSHEET, "xls", "application/vnd.ms-excel"),
    ),
]
_XLSX = DetectedFile(
    FileKind.SPREADSHEET,
    "xlsx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
)
_CSV = DetectedFile(FileKind.SPREADSHEET, "csv", "text/csv")


def detect_file(head: bytes, filename: str) -> DetectedFile:
    """Identify a file by its content, not its extension. `head` should be the first ~8 KB."""
    if not head:
        raise CorruptedFile(f"{filename} is empty")

    # PDFs are allowed some junk before the header.
    if b"%PDF" in head[:1024]:
        return _SIGNATURES[0][1]
    for magic, detected in _SIGNATURES[1:]:
        if head.startswith(magic):
            return detected
    if head.startswith(b"PK\x03\x04"):
        return _XLSX  # confirmed properly in `confirm_xlsx` once the full file is available

    suffix = Path(filename).suffix.lower()
    if suffix in {".csv", ".txt", ".tsv"} and _looks_like_text(head):
        return _CSV
    raise UnsupportedFile(f"{filename}: unsupported or unrecognised file type")


def confirm_xlsx(data: bytes, filename: str) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if not any(name.startswith("xl/") for name in zf.namelist()):
                raise UnsupportedFile(f"{filename}: zip archive is not an Excel workbook")
    except zipfile.BadZipFile as exc:
        raise CorruptedFile(f"{filename}: damaged xlsx archive") from exc


def _looks_like_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    match = from_bytes(head).best()
    return match is not None
