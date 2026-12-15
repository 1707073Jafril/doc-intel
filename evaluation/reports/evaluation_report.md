# Evaluation report

All numbers below come from real runs on a 2-core cloud VM with no GPU (Python 3.12,
Tesseract 5.3.4). Reproduce them with `make samples && make eval` and
`evaluation/benchmark_large.py`.

## Read this first: what these numbers do and don't show

- **The dataset is synthetic.** `scripts/generate_samples.py` (seed 7) produces 60 labelled
  documents: 3 layouts, 4 currencies, 4 date formats, injected arithmetic errors (15%),
  missing customers (15%), scans degraded with skew, blur and noise at three quality levels,
  multi-invoice PDFs, spreadsheets, and truncated (corrupted) PDFs.
- **The run below used the rule-based extractor**, because no LLM key was available in the
  build environment. That extractor was written knowing the label vocabulary of these
  templates, so the 100% on digital PDFs is an **upper bound, not a real-world estimate**.
  Real invoices vary much more.
- **The OCR numbers are meaningful.** Scans degraded at random measure the image →
  text → fields path, and that is where the errors are.
- **The LLM path is evaluated in the update section below** (OpenAI). To run it yourself, set a provider key and run `make eval`. It writes a
  separate `llm_<model>.md` next to this one. For a submission, also run it on a few dozen
  real invoices labelled by hand (same JSON format as `evaluation/dataset/labels/`).

## Results: `heuristic` extractor, 60 documents, 112 invoices

| Metric | Value |
|---|---|
| Overall field accuracy (8 fields, present in document) | **98.3%** |
| Missing-value accuracy (returned null when the field is absent) | **100%** |
| Document success rate | **100%** (57 processed, 3 corrupted files failed cleanly as expected) |
| Failure rate (unexpected errors or corrupt files accepted) | **0%** |
| Invoice detection recall (incl. segmentation of multi-invoice PDFs) | 100% (112/112) |
| Arithmetic error detection: recall / false-positive rate | 100% / 0% |
| Time per document: mean / p50 / p95 | 322 / 15 / 1019 ms |
| Time per page (mean) | 320 ms |

### By input type

| Type | Docs | Field accuracy | Mean time |
|---|---|---|---|
| Digital PDF | 18 | 100% | 3 ms |
| Multi-invoice PDF (4–8 invoices each) | 3 | 100% | 12 ms |
| XLSX / CSV | 6 / 6 | 100% / 100% | 28 / 10 ms |
| Scanned PDF | 9 | 91.7% | 1005 ms |
| JPG (q=70) | 6 | 93.5% | 603 ms |
| PNG | 6 | 87.2% | 580 ms |
| TIFF | 3 | 100% | 620 ms |
| Corrupted PDF | 3 | failed cleanly (expected) | — |

Every remaining error is OCR noise on "poor" quality scans: a digit misread in an invoice number
or amount, or a letter dropped from a supplier name. 7 of the 112 invoices had at least one
wrong field, and **all 7 were flagged for review**, either by validation (the totals no longer
add up) or by low confidence. No wrong value went through unflagged.

## Update: LLM path, Tesseract 5.5.5 re-run, flagging

Re-run on the same 60 documents with Tesseract 5.5.5 (the numbers above were measured on 5.3.4):

| Extractor | Field accuracy | Time per document |
|---|---|---|
| Rule-based | 98.1% | see `heuristic.md` |
| OpenAI `gpt-5.6-luna` (`llm_gpt-5.6-luna.md`) | 98.1% | 3.2 s mean |

The same accuracy hides different errors: the LLM misreads supplier names on noisy scans and
swapped day/month on two digital PDFs (read dd/mm as mm/dd at confidence 0.85).

**Were wrong invoices flagged?** On the rule-based path all 7 wrong invoices were flagged
(16 of 16 on a separate 150-document set). On the LLM path 9 invoices had an error:

| Stage | Flagged | Unflagged |
|---|---|---|
| Original rules | 3 | 7 |
| + ambiguous-date rule | 5 | 4 |
| + OCR-confidence rule (threshold 0.9) | 6 | 3 |
| + missing-currency and party-name rules | 7 | 2 |

The 2 still unflagged are misread supplier names on scans (`016_jpg`, `037_pdf_scanned`); the wrong currency is now flagged. The date
rule also flagged 4 of 112 invoices, 2 of which were correct. The 0.9 OCR threshold was tuned on
synthetic noise (6 of 16 wrong scans caught, 1 of 44 correct ones flagged); the real flag rate
must be measured on real documents.

**Paddle vs Tesseract** (150 documents, 60 noisy scans): see `docs/design-decisions.md`.

## Public-dataset evaluation (data we did not generate)

The synthetic set above was produced by our own generator, so it cannot show how the system copes
with a layout it has never seen. `fetch_public_invoices.py` downloads labelled invoice scans from the
public Hugging Face dataset `mychen76/invoices-and-receipts_ocr_v1`, and `run_public_eval.py`
scores them (`public_*.md` / `.json` in this folder).

**Limits:** 40 random invoices out of 417; one template family (two-column Seller | Client, Net
worth / VAT / Gross worth summary); names and addresses are generated, so these are templated
invoices, not messy real-world ones; US-style dates and USD only; Tesseract only. Four labels were
wrong in the dataset itself (checked against the images) and are excluded: a misspelt seller name
twice, an invoice number labelled "Date", a missing total.

| Run | Rule-based | OpenAI `gpt-5.6-luna` |
|---|---|---|
| First run, before the fixes below | 45.3% | 88.1% |
| **After the fixes** | **95.9%** | **97.8%** |
| Invoices with a wrong field / flagged for review | 13 / 13 | 7 / 7 |
| Correct invoices flagged anyway | 27 of 27 | 9 of 33 |
| Time per document | 0.5 s | 4.7 s |

After the fixes, no wrong invoice went through unflagged on either extractor. What was wrong and
what fixed it:

| Problem found | Fix |
|---|---|
| Tesseract read the Seller and Client blocks straight across, interleaving them. The LLM then returned merged names ("Charles-Parsons Jacobs, Patterson and Church") and addresses as customer names. Supplier 62.5%, customer 70% | OCR reads side-by-side blocks column by column |
| Rule-based extractor missed subtotal and tax (0%) on the "Total net VAT gross" summary row | Parse that row under Net worth / Gross worth headings |
| Merged names or an address in a name field passed silently | New `suspect_party_name` review rule |
| Currency left empty for a bare `$` and not forced to review | A missing currency now forces review (no guessing USD) |

**Remaining weaknesses:**
- **Currency:** the LLM leaves it empty for a bare `$` on 12.5% of invoices (87.5% accuracy). Each
  one is flagged for review.
- **Dates:** the dataset uses MM/DD/YYYY. The rule-based extractor reads day-first and is wrong on
  13 of 40 (67.5%); the LLM on 2 of 40. All of them are flagged by the ambiguous-date rule, which
  is also why 27 correct rule-based invoices are flagged. A `DATE_ORDER` setting would remove
  this for US-style data and is not implemented.
- The review load is high on this dataset (27 of 40 rule-based, 16 of 40 with the LLM including
  the wrong ones). The rules favour not missing errors over fewer flags.
- The synthetic set is unchanged by the fixes (same per-type accuracy, 7 of 7 wrong invoices still
  flagged).

## Worn, dirty invoices (simulated)

The same 40 public invoices, degraded by `degrade_invoices.py` at the "worn" level. This is a
simulation (a script, not scans of real old paper): resolution cut to roughly 135 dpi, skew up to
1.5°, blur, a yellowed uneven page, a shadow gradient, a fold line, stains, speckle (0.3% of
pixels), grain and JPEG quality 60.

| Level | Rule-based | OpenAI |
|---|---|---|
| Worn: before OCR fixes | 22.5% | not run |
| **Worn** | **94.3%** | **92.7%** |

**Safety result: no wrong invoice went through unflagged, with either extractor.** On worn scans
16 of 16 (rule-based) and 21 of 21 (OpenAI) wrong invoices were flagged.

**What the first run found, and the fixes** (all in `ocr/preprocess.py`):

| Problem | Fix |
|---|---|
| Skew was estimated from a bounding box of all dark pixels, so speckle and page edges gave wrong angles and the page was rotated the wrong way | Projection-profile search for the angle that makes text rows sharpest |
| Shadows and stains broke Tesseract's own thresholding | Divide out the paper tone, but only when brightness varies visibly (always doing it cost accuracy on clean scans) |
| Specks became multi-pixel blobs after upscaling | Extra denoise before upscaling, but only when the page is measurably speckled (clean scans measure under 0.0011, dirty over 0.0019) |

Things that did not help and were dropped: an unsharp mask and upscaling to 2480 px (marginal). The clean synthetic scans improved too (rule-based, 60 documents): 98.1% to
**99.0%**; PNG 87.2% to 100%, scanned PDF 88.9% to 90.3%, JPG 93.5% to 95.7%, TIFF 100%; wrong
invoices 7 to 6, all flagged. Note that `heuristic.md` in this folder still holds the original
run on the older Tesseract.

**Remaining weaknesses:**
- On worn scans the OpenAI run leaves the currency empty on 45% of invoices (accuracy 55%); each is
  flagged. The rule-based extractor does not have this problem.
- The simulation may be harsher or easier than real old paper in ways not measured here, so treat
  it as a stress test, not a forecast.

## Large documents

`benchmark_large.py`, in-process, single worker process:

| Input | Pages | Time | Throughput | Invoices found |
|---|---|---|---|---|
| Digital PDF, 1000 invoices back to back | 1000 | 1.8 s | 565 pages/s | 1000 / 1000 |
| Scanned PDF ("fair" quality) | 40 | 40.9 s | 1.0 page/s | 40 / 40 |

A 1000-page scanned PDF therefore needs about 17 CPU-minutes of OCR. In the deployed system it
is split into 40 tasks of 25 pages each, so wall time divides by the number of worker
processes: about 2 minutes with 8. LLM extraction adds roughly 2–5 s per invoice, 4 calls at a
time per document. This could not be measured here without an API key.

End-to-end through the real stack (API → Redis → Celery chord → Postgres), an 8-page,
8-invoice digital PDF took **154 ms** from job start to finish. A 2-page scanned PDF finished
in under 2 s.

## Improvements the evaluation led to

| Change | Before | After |
|---|---|---|
| Hand Tesseract deskewed grayscale instead of our adaptive-threshold binarisation; psm 6 | 76.5% field accuracy on OCR docs | 92.0% |
| Decode scanned PDF pages at native resolution instead of re-rendering at 300 dpi | 4.2 s / scanned doc | 0.75 s |
| Treat "same supplier/date/total, different number" as a warning, not an error | Batches of similar invoices all flagged | Only true number collisions are errors |
| Ground amounts by parsed value, not substring | Hallucinated "1000.00" passed as grounded | Correctly capped (caught by a unit test) |

## Test results

`evaluation/reports/test_results.txt`: **146 passed, 0 skipped**, 92% line coverage (run with
Postgres + pgvector and Tesseract available). The frontend has 13 passing vitest tests, plus a
clean typecheck, lint and production build. Not covered by automated tests: the Docker stack,
real Redis workers (Celery ran eagerly in these runs) and a browser click-through of the UI.
