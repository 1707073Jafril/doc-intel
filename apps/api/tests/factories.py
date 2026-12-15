import io
from dataclasses import dataclass, field

import cv2
import numpy as np
import pandas as pd
import pymupdf


@dataclass
class InvoiceSpec:
    number: str = "INV-2024-0042"
    date: str = "15/03/2024"
    supplier: str = "Acme Supplies Ltd"
    customer: str = "Globex Corporation"
    currency: str = "USD"
    items: list[tuple[str, int, str, str]] = field(
        default_factory=lambda: [
            ("Widget A", 2, "50.00", "100.00"),
            ("Service fee", 1, "250.00", "250.00"),
        ]
    )
    subtotal: str = "350.00"
    tax: str = "52.50"
    total: str = "402.50"

    def text(self) -> str:
        lines = [
            self.supplier,
            "123 Market Street, Springfield",
            "INVOICE",
            f"Invoice No: {self.number}",
            f"Invoice Date: {self.date}",
            f"Bill To: {self.customer}",
            "",
            "Description  Qty  Unit Price  Amount",
            *(f"{d}  {q}  {u}  {a}" for d, q, u, a in self.items),
            "",
            f"Subtotal  {self.subtotal}",
            f"VAT 15%  {self.tax}",
            f"Total  {self.currency} {self.total}",
        ]
        return "\n".join(lines)


def make_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((50, 60), text, fontsize=11)
    return doc.tobytes()


def make_scanned_pdf(pages: list[str], dpi: int = 150) -> bytes:
    """PDF whose pages are images only (no text layer)."""
    out = pymupdf.open()
    for text in pages:
        png = render_png(text, dpi=dpi)
        page = out.new_page()
        page.insert_image(page.rect, stream=png)
    return out.tobytes()


def render_png(text: str, dpi: int = 200, skew_deg: float = 0.0, noise: float = 0.0) -> bytes:
    src = make_pdf([text])
    pix = pymupdf.open(stream=src, filetype="pdf")[0].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()
    if skew_deg:
        h, w = img.shape
        m = cv2.getRotationMatrix2D((w / 2, h / 2), skew_deg, 1.0)
        img = cv2.warpAffine(img, m, (w, h), borderValue=255)
    if noise:
        rng = np.random.default_rng(0)
        speckle = rng.random(img.shape) < noise
        img[speckle] = 0
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def make_xlsx(sheets: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
    return buf.getvalue()


def invoice_rows() -> pd.DataFrame:
    return pd.DataFrame(
        [
            ["INV-100", "2024-01-05", "Northwind Traders", "Contoso", "Paper", 10, "2.50", "25.00", "25.00", "2.50", "27.50", "EUR"],
            ["INV-100", "2024-01-05", "Northwind Traders", "Contoso", "", None, None, None, "25.00", "2.50", "27.50", "EUR"],
            ["INV-101", "2024-01-06", "Northwind Traders", "Fabrikam", "Toner", 2, "40.00", "80.00", "80.00", "8.00", "88.00", "EUR"],
        ],
        columns=[
            "Invoice No", "Invoice Date", "Supplier", "Customer", "Description", "Qty",
            "Unit Price", "Amount", "Subtotal", "Tax", "Total", "Currency",
        ],
    )  # fmt: skip
