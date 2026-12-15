"""Generate a labelled evaluation dataset of synthetic invoices.

Covers every supported format, several layouts, OCR-degraded scans, multi-invoice PDFs,
spreadsheets, missing fields, arithmetic errors and corrupted files. Each document gets a
JSON label with the ground truth the evaluation compares against.

    python scripts/generate_samples.py --out evaluation/dataset --count 60
"""

import argparse
import io
import json
import random
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import pymupdf
from PIL import Image

SUPPLIERS = [
    "Acme Supplies Ltd", "Northwind Traders", "Globex Industrial GmbH", "Initech Solutions LLC",
    "Umbrella Logistics", "Stark Components Inc", "Wayne Office Furniture", "Dhaka Paper Mills Ltd",
    "Contoso Pharmaceuticals", "Fabrikam Electronics",
]  # fmt: skip
CUSTOMERS = [
    "Globex Corporation", "Hooli Holdings", "Vandelay Industries", "Pied Piper Inc",
    "Soylent Foods", "Massive Dynamic", "Tyrell Corporation", "Cyberdyne Systems",
]  # fmt: skip
ITEMS = [
    ("A4 copy paper (box)", 25), ("Toner cartridge", 89), ("Desk chair", 240), ("Consulting hours", 120),
    ("Network switch", 310), ("USB-C cable", 12), ("Annual software licence", 990), ("Shipping", 45),
    ("Monitor 27in", 280), ("Cleaning service", 150), ("Laptop stand", 39), ("Printer service", 75),
]  # fmt: skip
CURRENCIES = [("USD", "$"), ("EUR", "€"), ("GBP", "£"), ("BDT", "Tk")]
DATE_FORMATS = ["%d/%m/%Y", "%Y-%m-%d", "%d %b %Y", "%B %d, %Y"]
CENT = Decimal("0.01")


@dataclass
class Invoice:
    invoice_number: str
    invoice_date: str  # ISO
    supplier_name: str
    customer_name: str | None
    currency: str
    subtotal: str
    tax: str
    total: str
    line_items: list[dict] = field(default_factory=list)
    printed_total: str | None = None  # differs from total when an arithmetic error is injected

    @property
    def symbol(self) -> str:
        return dict(CURRENCIES)[self.currency]


def make_invoice(
    rng: random.Random, *, broken_total: bool = False, no_customer: bool = False
) -> Invoice:
    items = []
    for desc, base in rng.sample(ITEMS, rng.randint(1, 5)):
        qty = rng.randint(1, 12)
        price = (Decimal(base) * Decimal(rng.uniform(0.8, 1.2))).quantize(CENT)
        items.append({
            "description": desc,
            "quantity": str(qty),
            "unit_price": str(price),
            "amount": str((price * qty).quantize(CENT)),
        })  # fmt: skip
    subtotal = sum(Decimal(i["amount"]) for i in items)
    tax = (subtotal * Decimal(rng.choice(["0.05", "0.075", "0.10", "0.15", "0.20"]))).quantize(
        CENT, ROUND_HALF_UP
    )
    total = subtotal + tax
    issued = date(2024, 1, 1) + timedelta(days=rng.randint(0, 600))
    inv = Invoice(
        invoice_number=f"{rng.choice(['INV', 'INV', 'SI', 'BL'])}-{rng.randint(2023, 2025)}-{rng.randint(1, 99999):05d}",
        invoice_date=issued.isoformat(),
        supplier_name=rng.choice(SUPPLIERS),
        customer_name=None if no_customer else rng.choice(CUSTOMERS),
        currency=rng.choice(CURRENCIES)[0],
        subtotal=str(subtotal),
        tax=str(tax),
        total=str(total),
        line_items=items,
    )
    inv.printed_total = (
        str(total + Decimal(rng.choice([10, 100, 1]))) if broken_total else inv.total
    )
    return inv


def money(value: str) -> str:
    return f"{Decimal(value):,.2f}"


def render_text(inv: Invoice, layout: int, rng: random.Random) -> str:
    d = date.fromisoformat(inv.invoice_date).strftime(rng.choice(DATE_FORMATS))
    rows = [
        f"{i['description']}  {i['quantity']}  {money(i['unit_price'])}  {money(i['amount'])}"
        for i in inv.line_items
    ]
    printed = inv.printed_total or inv.total
    if layout == 0:
        lines = [
            inv.supplier_name, "45 Commerce Road, Suite 12", "INVOICE", "",
            f"Invoice No: {inv.invoice_number}", f"Invoice Date: {d}",
            *( [f"Bill To: {inv.customer_name}"] if inv.customer_name else [] ), "",
            "Description  Qty  Unit Price  Amount", *rows, "",
            f"Subtotal  {money(inv.subtotal)}", f"VAT  {money(inv.tax)}",
            f"Total  {inv.currency} {money(printed)}",
        ]  # fmt: skip
    elif layout == 1:
        lines = [
            "TAX INVOICE", f"From: {inv.supplier_name}",
            *( [f"Customer: {inv.customer_name}"] if inv.customer_name else [] ),
            f"Invoice # {inv.invoice_number}", f"Date: {d}", f"Currency: {inv.currency}", "",
            "Item  Qty  Rate  Line Total", *rows, "",
            f"Sub-total: {inv.symbol}{money(inv.subtotal)}", f"GST: {inv.symbol}{money(inv.tax)}",
            f"Amount Due: {inv.symbol}{money(printed)}",
        ]  # fmt: skip
    else:
        lines = [
            inv.supplier_name.upper(), "Registered office: 9 Harbour Street", "",
            f"Invoice Number: {inv.invoice_number}", f"Issue Date: {d}",
            *( ["Billed To:", inv.customer_name] if inv.customer_name else [] ), "",
            "Description  Quantity  Unit  Total", *rows, "",
            f"Subtotal {money(inv.subtotal)} {inv.currency}", f"Sales Tax {money(inv.tax)} {inv.currency}",
            f"Grand Total {money(printed)} {inv.currency}", "Payment due within 30 days.",
        ]  # fmt: skip
    return "\n".join(lines)


def text_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_text((50, 60), text, fontsize=10)
    return doc.tobytes()


def degrade(text: str, rng: random.Random, quality: str) -> np.ndarray:
    """Render text to a grayscale 'scan' with skew, blur and noise."""
    page = pymupdf.open(stream=text_pdf([text]), filetype="pdf")[0]
    dpi = {"good": 200, "fair": 150, "poor": 120}[quality]
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()
    h, w = img.shape
    angle = {"good": 0.5, "fair": 1.5, "poor": 3.0}[quality] * rng.choice([-1, 1])
    img = cv2.warpAffine(
        img, cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0), (w, h), borderValue=245
    )
    if quality != "good":
        img = cv2.GaussianBlur(img, (3, 3), 0)
    noise = np.random.default_rng(rng.randint(0, 10**6)).normal(
        0, {"good": 4, "fair": 10, "poor": 18}[quality], img.shape
    )
    img = np.clip(img.astype(np.int16) + noise.astype(np.int16), 0, 255).astype(np.uint8)
    return img


def encode(img: np.ndarray, fmt: str) -> bytes:
    if fmt == "tiff":
        buf = io.BytesIO()
        Image.fromarray(img).save(buf, format="TIFF", compression="tiff_lzw")
        return buf.getvalue()
    params = [cv2.IMWRITE_JPEG_QUALITY, 70] if fmt == "jpg" else []
    ok, buf = cv2.imencode(f".{fmt}", img, params)
    assert ok
    return buf.tobytes()


def scanned_pdf(images: list[np.ndarray]) -> bytes:
    doc = pymupdf.open()
    for img in images:
        page = doc.new_page()
        page.insert_image(page.rect, stream=encode(img, "png"))
    return doc.tobytes()


def spreadsheet_frame(invoices: list[Invoice]) -> pd.DataFrame:
    rows = []
    for inv in invoices:
        for item in inv.line_items:
            rows.append({
                "Invoice No": inv.invoice_number, "Invoice Date": inv.invoice_date,
                "Supplier": inv.supplier_name, "Customer": inv.customer_name or "",
                "Description": item["description"], "Qty": item["quantity"],
                "Unit Price": item["unit_price"], "Amount": item["amount"],
                "Subtotal": inv.subtotal, "Tax": inv.tax, "Total": inv.printed_total, "Currency": inv.currency,
            })  # fmt: skip
    return pd.DataFrame(rows)


def label_for(inv: Invoice, **extra) -> dict:
    data = asdict(inv)
    data["total"] = data.pop("printed_total") or data["total"]
    data["line_item_count"] = len(data.pop("line_items"))
    data["expects_math_error"] = inv.printed_total != inv.total
    data.update(extra)
    return data


def generate(out: Path, count: int, seed: int) -> None:
    rng = random.Random(seed)
    docs_dir, labels_dir = out / "documents", out / "labels"
    docs_dir.mkdir(parents=True, exist_ok=True)
    labels_dir.mkdir(parents=True, exist_ok=True)

    plan = (
        ["pdf_digital"] * 6 + ["pdf_scanned"] * 3 + ["png"] * 2 + ["jpg"] * 2 + ["tiff"] * 1
        + ["pdf_multi"] * 1 + ["xlsx"] * 2 + ["csv"] * 2 + ["corrupt"] * 1
    )  # fmt: skip
    kinds = [plan[i % len(plan)] for i in range(count)]
    rng.shuffle(kinds)

    for n, kind in enumerate(kinds, start=1):
        broken = rng.random() < 0.15
        missing = rng.random() < 0.15
        quality = rng.choice(["good", "fair", "poor"])
        layout = rng.randrange(3)
        stem = f"{n:03d}_{kind}"
        meta = {
            "kind": kind,
            "layout": layout,
            "quality": quality if kind in {"pdf_scanned", "png", "jpg", "tiff"} else None,
        }

        if kind == "corrupt":
            data = text_pdf([render_text(make_invoice(rng), 0, rng)])
            name, label = f"{stem}.pdf", {"expect_failure": True, "invoices": []}
            data = data[: len(data) // 3]  # truncated mid-stream
        elif kind in {"xlsx", "csv"}:
            invoices = [make_invoice(rng, broken_total=broken) for _ in range(rng.randint(2, 6))]
            frame = spreadsheet_frame(invoices)
            if kind == "xlsx":
                buf = io.BytesIO()
                with pd.ExcelWriter(buf, engine="openpyxl") as xw:
                    frame.to_excel(xw, sheet_name="Invoices", index=False)
                    pd.DataFrame({"Note": ["Exported from ERP"]}).to_excel(
                        xw, sheet_name="Info", index=False
                    )
                data, name = buf.getvalue(), f"{stem}.xlsx"
            else:
                data, name = frame.to_csv(index=False).encode(), f"{stem}.csv"
            label = {"expect_failure": False, "invoices": [label_for(i) for i in invoices]}
        elif kind == "pdf_multi":
            invoices = [make_invoice(rng, broken_total=broken) for _ in range(rng.randint(4, 8))]
            data = text_pdf([render_text(i, rng.randrange(3), rng) for i in invoices])
            name = f"{stem}.pdf"
            label = {"expect_failure": False, "invoices": [label_for(i) for i in invoices]}
        else:
            inv = make_invoice(rng, broken_total=broken, no_customer=missing)
            text = render_text(inv, layout, rng)
            if kind == "pdf_digital":
                data, name = text_pdf([text]), f"{stem}.pdf"
            elif kind == "pdf_scanned":
                data, name = scanned_pdf([degrade(text, rng, quality)]), f"{stem}.pdf"
            else:
                data, name = encode(degrade(text, rng, quality), kind), f"{stem}.{kind}"
            label = {"expect_failure": False, "invoices": [label_for(inv)]}

        (docs_dir / name).write_bytes(data)
        (labels_dir / f"{name}.json").write_text(
            json.dumps({"file": name, **meta, **label}, indent=2)
        )

    print(f"Wrote {count} documents to {docs_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", type=Path, default=Path("evaluation/dataset"))
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    generate(args.out, args.count, args.seed)
