"""Throughput benchmark for large batches (the brief mentions ~1000-page PDFs).

Builds a digital PDF and a scanned PDF of back-to-back invoices, runs the in-process pipeline
on each, and reports pages/second. Scanned throughput is single-process; in production the
pages are split across Celery workers (PAGE_BATCH_SIZE per task), so wall time divides by
the number of worker processes.

    cd apps/api && uv run python ../../evaluation/benchmark_large.py --pages 1000 --scanned-pages 50
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE.parent / "scripts"), str(_HERE.parent / "apps" / "api")]

from generate_samples import degrade, make_invoice, render_text, scanned_pdf, text_pdf  # noqa: E402

from app.pipeline.extraction.extractor import InvoiceExtractor  # noqa: E402
from app.pipeline.orchestrator import process_bytes  # noqa: E402


def run(name: str, data: bytes, pages: int, expected_invoices: int) -> dict:
    start = time.perf_counter()
    result = process_bytes(data, f"{name}.pdf", extractor=InvoiceExtractor(None))
    seconds = time.perf_counter() - start
    found = sum(1 for inv in result.invoices if inv.invoice_number)
    return {
        "name": name,
        "pages": pages,
        "size_mb": round(len(data) / 1e6, 2),
        "seconds": round(seconds, 2),
        "pages_per_second": round(pages / seconds, 1),
        "invoices_expected": expected_invoices,
        "invoices_found": found,
        "stage_ms": result.timings_ms,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=int, default=1000)
    parser.add_argument("--scanned-pages", type=int, default=50)
    parser.add_argument("--out", type=Path, default=_HERE / "reports" / "benchmark_large.json")
    args = parser.parse_args()
    rng = random.Random(1)

    invoices = [make_invoice(rng) for _ in range(args.pages)]
    digital = text_pdf([render_text(inv, i % 3, rng) for i, inv in enumerate(invoices)])
    scans = scanned_pdf(
        [degrade(render_text(inv, 0, rng), rng, "fair") for inv in invoices[: args.scanned_pages]]
    )

    results = [
        run("digital", digital, args.pages, args.pages),
        run("scanned", scans, args.scanned_pages, args.scanned_pages),
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
