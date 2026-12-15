"""Run the pipeline over the labelled dataset and report measured accuracy and speed.

    cd apps/api && uv run python ../../evaluation/run_eval.py --dataset ../../evaluation/dataset

Uses the configured LLM when ANTHROPIC_API_KEY is set, otherwise the heuristic extractor.
Writes evaluation/reports/<extractor>.json and .md.
"""

import argparse
import json
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "apps" / "api")]  # metrics + app package

from metrics import FIELDS, compare_invoice, match_invoices, percentile  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.pipeline.extraction.extractor import build_extractor  # noqa: E402
from app.pipeline.orchestrator import process_bytes  # noqa: E402


def evaluate(dataset: Path, limit: int | None) -> dict:
    settings = get_settings()
    extractor = build_extractor(settings)
    labels = sorted((dataset / "labels").glob("*.json"))[:limit]

    field_hits: dict[str, list[bool]] = defaultdict(list)
    null_hits: list[bool] = []  # fields absent in the document: did we correctly return null?
    per_kind: dict[str, dict] = defaultdict(lambda: {"docs": 0, "ok": 0, "ms": [], "fields": []})
    doc_ms, page_ms = [], []
    outcomes = {
        "succeeded": 0,
        "failed_expected": 0,
        "failed_unexpected": 0,
        "wrongly_succeeded": 0,
    }
    invoice_counts = {"expected": 0, "extracted": 0, "matched": 0}
    math_errors = {"injected": 0, "flagged": 0, "false_flags": 0, "clean": 0}
    failures = []

    for label_path in labels:
        label = json.loads(label_path.read_text())
        data = (dataset / "documents" / label["file"]).read_bytes()
        kind = label["kind"]
        per_kind[kind]["docs"] += 1

        start = time.perf_counter()
        try:
            result = process_bytes(data, label["file"], extractor=extractor, settings=settings)
        except AppError as exc:
            elapsed = (time.perf_counter() - start) * 1000
            key = "failed_expected" if label["expect_failure"] else "failed_unexpected"
            outcomes[key] += 1
            if key == "failed_unexpected":
                failures.append({"file": label["file"], "error": exc.message})
            else:
                per_kind[kind]["ok"] += 1  # handled gracefully, which is the expected outcome
            continue
        elapsed = (time.perf_counter() - start) * 1000

        if label["expect_failure"]:
            outcomes["wrongly_succeeded"] += 1
            continue
        outcomes["succeeded"] += 1
        per_kind[kind]["ok"] += 1
        per_kind[kind]["ms"].append(elapsed)
        doc_ms.append(elapsed)
        page_ms.append(elapsed / max(1, result.ingest.page_count))

        expected = label["invoices"]
        invoice_counts["expected"] += len(expected)
        invoice_counts["extracted"] += len(result.invoices)
        pairs = match_invoices(expected, result.invoices)
        invoice_counts["matched"] += sum(1 for _, p, _ in pairs if p is not None)

        for truth, predicted, issues in (
            (t, p, result.issues[result.invoices.index(p)] if p is not None else [])
            for t, p, _ in pairs
        ):
            scores = compare_invoice(truth, predicted)
            for name, (present, correct) in scores.items():
                if present:
                    field_hits[name].append(correct)
                    per_kind[kind]["fields"].append(correct)
                else:
                    null_hits.append(correct)

            codes = {i.code for i in issues}
            flagged = bool(codes & {"total_mismatch", "line_items_sum_mismatch"})
            if truth["expects_math_error"]:
                math_errors["injected"] += 1
                math_errors["flagged"] += flagged
            else:
                math_errors["clean"] += 1
                math_errors["false_flags"] += flagged

    all_fields = [hit for hits in field_hits.values() for hit in hits]
    processed = len(labels)
    return {
        "extractor": extractor.method,
        "ocr_engine": settings.ocr_engine,
        "documents": processed,
        "outcomes": outcomes,
        "document_success_rate": _ratio(
            outcomes["succeeded"] + outcomes["failed_expected"], processed
        ),
        "failure_rate": _ratio(
            outcomes["failed_unexpected"] + outcomes["wrongly_succeeded"], processed
        ),
        "invoice_detection": {
            **invoice_counts,
            "recall": _ratio(invoice_counts["matched"], invoice_counts["expected"]),
        },
        "field_accuracy": {
            name: _ratio(sum(field_hits[name]), len(field_hits[name])) for name in FIELDS
        },
        "overall_field_accuracy": _ratio(sum(all_fields), len(all_fields)),
        "missing_value_accuracy": _ratio(sum(null_hits), len(null_hits)),
        "math_error_detection": {
            **math_errors,
            "recall": _ratio(math_errors["flagged"], math_errors["injected"]),
            "false_positive_rate": _ratio(math_errors["false_flags"], math_errors["clean"]),
        },
        "timing_ms": {
            "per_document_mean": round(statistics.mean(doc_ms)) if doc_ms else None,
            "per_document_p50": round(percentile(doc_ms, 50)) if doc_ms else None,
            "per_document_p95": round(percentile(doc_ms, 95)) if doc_ms else None,
            "per_page_mean": round(statistics.mean(page_ms)) if page_ms else None,
        },
        "by_kind": {
            kind: {
                "documents": v["docs"],
                "success_rate": _ratio(v["ok"], v["docs"]),
                "field_accuracy": _ratio(sum(v["fields"]), len(v["fields"])),
                "mean_ms": round(statistics.mean(v["ms"])) if v["ms"] else None,
            }
            for kind, v in sorted(per_kind.items())
        },
        "unexpected_failures": failures,
    }


def to_markdown(r: dict) -> str:
    pct = lambda v: "—" if v is None else f"{v:.1%}"  # noqa: E731
    lines = [
        f"# Evaluation — `{r['extractor']}`",
        "",
        f"Documents: **{r['documents']}** · OCR engine: `{r['ocr_engine']}`",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Overall field accuracy | **{pct(r['overall_field_accuracy'])}** |",
        f"| Missing-value accuracy (returned null when absent) | {pct(r['missing_value_accuracy'])} |",
        f"| Document success rate | {pct(r['document_success_rate'])} |",
        f"| Failure rate | {pct(r['failure_rate'])} |",
        f"| Invoice detection recall | {pct(r['invoice_detection']['recall'])} "
        f"({r['invoice_detection']['matched']}/{r['invoice_detection']['expected']}) |",
        f"| Arithmetic error detection recall | {pct(r['math_error_detection']['recall'])} |",
        f"| Arithmetic false-positive rate | {pct(r['math_error_detection']['false_positive_rate'])} |",
        f"| Time per document (mean / p50 / p95) | {r['timing_ms']['per_document_mean']} / "
        f"{r['timing_ms']['per_document_p50']} / {r['timing_ms']['per_document_p95']} ms |",
        f"| Time per page (mean) | {r['timing_ms']['per_page_mean']} ms |",
        "",
        "## Field accuracy",
        "",
        "| Field | Accuracy |",
        "|---|---|",
        *(f"| {k} | {pct(v)} |" for k, v in r["field_accuracy"].items()),
        "",
        "## By input type",
        "",
        "| Type | Docs | Success | Field accuracy | Mean time |",
        "|---|---|---|---|---|",
        *(
            f"| {k} | {v['documents']} | {pct(v['success_rate'])} | {pct(v['field_accuracy'])} | "
            f"{v['mean_ms'] if v['mean_ms'] is not None else '—'} ms |"
            for k, v in r["by_kind"].items()
        ),
        "",
    ]
    if r["unexpected_failures"]:
        lines += [
            "## Unexpected failures",
            "",
            *(f"- `{f['file']}`: {f['error']}" for f in r["unexpected_failures"]),
        ]
    return "\n".join(lines) + "\n"


def _ratio(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dataset", type=Path, default=Path(__file__).parent / "dataset")
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "reports")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    report = evaluate(args.dataset, args.limit)
    args.out.mkdir(parents=True, exist_ok=True)
    name = report["extractor"].replace(":", "_").replace("/", "_")
    (args.out / f"{name}.json").write_text(json.dumps(report, indent=2))
    (args.out / f"{name}.md").write_text(to_markdown(report))
    print(to_markdown(report))
