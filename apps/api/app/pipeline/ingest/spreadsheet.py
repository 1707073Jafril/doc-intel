import csv
import io

import pandas as pd
from charset_normalizer import from_bytes

from app.core.errors import CorruptedFile
from app.db.models.enums import PageMethod
from app.pipeline.types import PageText, Sheet

_MAX_TEXT_ROWS = 500  # rows rendered into page text (search + LLM fallback); data itself is kept


def read_sheets(data: bytes, fmt: str) -> list[Sheet]:
    try:
        if fmt == "csv":
            frames = {"csv": _read_csv(data)}
        else:
            engine = "openpyxl" if fmt == "xlsx" else "xlrd"
            frames = pd.read_excel(
                io.BytesIO(data), sheet_name=None, dtype=str, header=None, engine=engine
            )
    except CorruptedFile:
        raise
    except Exception as exc:
        raise CorruptedFile(f"Cannot read {fmt} file: {exc}") from exc

    sheets = []
    for name, raw in frames.items():
        frame = _promote_header(_drop_empty(raw))
        if not frame.empty:
            sheets.append(Sheet(str(name), frame))
    if not sheets:
        raise CorruptedFile("Spreadsheet contains no data")
    return sheets


def sheets_to_pages(sheets: list[Sheet]) -> list[PageText]:
    return [
        PageText(i, f"Sheet: {sheet.name}\n{frame_to_text(sheet.frame)}", PageMethod.SPREADSHEET)
        for i, sheet in enumerate(sheets, start=1)
    ]


def frame_to_text(frame: pd.DataFrame, max_rows: int = _MAX_TEXT_ROWS) -> str:
    head = frame.head(max_rows).fillna("")
    lines = [" | ".join(map(str, head.columns))]
    lines += [" | ".join(map(str, row)) for row in head.itertuples(index=False)]
    if len(frame) > max_rows:
        lines.append(f"... {len(frame) - max_rows} more rows")
    return "\n".join(lines)


def _read_csv(data: bytes) -> pd.DataFrame:
    match = from_bytes(data[:65536]).best()
    text = data.decode(match.encoding if match else "utf-8", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
        sep = dialect.delimiter
    except csv.Error:
        sep = ","
    return pd.read_csv(
        io.StringIO(text), sep=sep, dtype=str, header=None, skip_blank_lines=True,
        on_bad_lines="warn", engine="python",
    )  # fmt: skip


def _drop_empty(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.map(lambda v: v.strip() if isinstance(v, str) else v)
    frame = frame.replace("", pd.NA)
    return frame.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)


def _promote_header(frame: pd.DataFrame, scan_rows: int = 10) -> pd.DataFrame:
    """Use the first mostly-filled, mostly-text row as the header (reports often have a title row)."""
    if frame.empty:
        return frame
    width = frame.shape[1]
    for idx in range(min(scan_rows, len(frame))):
        row = frame.iloc[idx]
        filled = row.dropna()
        textual = [v for v in filled if not _is_number(v)]
        if len(filled) >= max(2, width * 0.6) and len(textual) >= len(filled) * 0.7:
            header = [str(v) if pd.notna(v) else f"column_{i}" for i, v in enumerate(row)]
            body = frame.iloc[idx + 1 :].reset_index(drop=True)
            body.columns = _dedupe(header)
            return body
    frame.columns = [f"column_{i}" for i in range(width)]
    return frame


def _is_number(value: object) -> bool:
    try:
        float(str(value).replace(",", ""))
        return True
    except ValueError:
        return False


def _dedupe(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for name in names:
        count = seen.get(name, 0)
        out.append(name if count == 0 else f"{name}_{count}")
        seen[name] = count + 1
    return out
