"""Score the extractors on the public invoices fetched by fetch_public_invoices.py.

    cd apps/api && uv run python ../../evaluation/run_public_eval.py ../../evaluation/public_invoices

Writes evaluation/reports/public_[<tag>_]<extractor>.json and .md (optional second argument: tag). Uses the configured LLM provider, or the
rule-based extractor when none is configured.

Scoring: money within 0.01; invoice number ignoring punctuation and case; supplier/customer pass when
the extracted name is a prefix of the label (the labels are "name + address"). The dataset's labels
are US-style (MM/DD/YYYY) and USD. Four labels are wrong in the dataset itself and are skipped.
"""

import json
import re
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE.parent / "apps" / "api")]

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.pipeline.extraction.extractor import build_extractor  # noqa: E402
from app.pipeline.orchestrator import process_bytes  # noqa: E402
from app.pipeline.validation.rules import needs_review  # noqa: E402

FIELDS = [
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "subtotal",
    "tax",
    "total",
    "currency",
]
# Wrong in the dataset itself (checked against the images): a misspelt seller name, an invoice number
# labelled "Date", and a missing total.
LABEL_ERRORS = {
    ("real_0033", "invoice_number"),
    ("real_0033", "supplier_name"),
    ("real_0096", "total"),
    ("real_0422", "supplier_name"),
}


def money(text: str | None) -> Decimal | None:
    cleaned = re.sub(r"[^\d,.]", "", (text or "").replace(" ", ""))
    if "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        return Decimal(cleaned)
    except ArithmeticError:
        return None


def us_date(text: str | None) -> date | None:
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", text or "")
    return date(int(m[3]), int(m[1]), int(m[2])) if m else None


def norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def truth_for(label: dict) -> dict:
    h, s = label["header"], label["summary"]
    return {
        "invoice_number": h.get("invoice_no"),
        "invoice_date": us_date(h.get("invoice_date")),
        "supplier_name": h.get("seller"),
        "customer_name": h.get("client"),
        "subtotal": money(s.get("total_net_worth")),
        "tax": money(s.get("total_vat")),
        "total": money(s.get("total_gross_worth")),
        "currency": "USD",
    }


def correct(field: str, got, expected) -> bool:
    if field in ("supplier_name", "customer_name"):
        return bool(got) and len(norm(got)) >= 3 and norm(expected).startswith(norm(got))
    if field == "invoice_number":
        return norm(got) == norm(expected)
    if field in ("subtotal", "tax", "total"):
        return (
            got is not None
            and expected is not None
            and abs(Decimal(got) - expected) <= Decimal("0.01")
        )
    return got == expected


def main(folder: Path, tag: str = "") -> None:
    settings = get_settings()
    extractor = build_extractor(settings)
    labels = json.loads((folder / "raw_labels.json").read_text())
    hits: dict[str, list[bool]] = {f: [] for f in FIELDS}
    rows, times, failed = [], [], 0

    for name, label in sorted(labels.items()):
        truth = truth_for(label)
        started = time.perf_counter()
        try:
            result = process_bytes(
                (folder / f"{name}.jpg").read_bytes(),
                f"{name}.jpg",
                extractor=extractor,
                settings=settings,
            )
        except AppError:
            failed += 1
            continue
        times.append((time.perf_counter() - started) * 1000)
        if not result.invoices:
            rows.append(
                {"file": name, "wrong": {f: "no invoice found" for f in FIELDS}, "flagged": True}
            )
            continue
        # The dataset has one invoice per image; if more were found, score the largest.
        inv = max(result.invoices, key=lambda i: i.total or 0)
        issues = result.issues[result.invoices.index(inv)]
        wrong = {}
        for field in FIELDS:
            if (name, field) in LABEL_ERRORS:
                continue
            ok = correct(field, getattr(inv, field), truth[field])
            hits[field].append(ok)
            if not ok:
                wrong[field] = [str(getattr(inv, field)), str(truth[field])[:40]]
        rows.append(
            {
                "file": name,
                "wrong": wrong,
                "flagged": needs_review(issues),
                "codes": [i.code for i in issues],
            }
        )

    wrong_rows = [r for r in rows if r["wrong"]]
    total_hits = [h for v in hits.values() for h in v]
    summary = {
        "extractor": extractor.method,
        "ocr_engine": settings.ocr_engine,
        "documents": len(labels),
        "failed": failed,
        "field_accuracy_pct": {f: round(100 * sum(v) / len(v), 1) for f, v in hits.items() if v},
        "overall_pct": round(100 * sum(total_hits) / max(1, len(total_hits)), 1),
        "invoices_with_error": len(wrong_rows),
        "wrong_and_flagged": sum(r["flagged"] for r in wrong_rows),
        "correct_but_flagged": sum(r["flagged"] for r in rows if not r["wrong"]),
        "mean_ms": round(sum(times) / max(1, len(times))),
    }
    reports = _HERE / "reports"
    stem = "public_" + (f"{tag}_" if tag else "") + re.sub(r"[^\w.\-]", "_", extractor.method)
    (reports / f"{stem}.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
    lines = [
        f"# Public-dataset evaluation: `{extractor.method}`",
        "",
        f"{len(labels)} invoices, OCR `{settings.ocr_engine}`.",
        "",
    ]
    lines += [
        "| Metric | Value |",
        "|---|---|",
        f"| Overall field accuracy | **{summary['overall_pct']}%** |",
    ]
    lines += [f"| {f} | {v}% |" for f, v in summary["field_accuracy_pct"].items()]
    lines += [
        f"| Invoices with at least one wrong field | {summary['invoices_with_error']} |",
        f"| ...of which flagged for review | {summary['wrong_and_flagged']} |",
        f"| Correct invoices flagged anyway | {summary['correct_but_flagged']} |",
        f"| Mean time per document | {summary['mean_ms']} ms |",
        "",
    ]
    (reports / f"{stem}.md").write_text("\n".join(lines))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "")
