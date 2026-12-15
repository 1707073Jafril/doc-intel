# AI prompts and AI-assisted development

## Prompts used by the system at runtime

The only model prompt the application sends is the invoice extraction prompt in
[`apps/api/app/pipeline/extraction/prompts.py`](../apps/api/app/pipeline/extraction/prompts.py)
(version `invoice-extract/v3`):

- **System prompt**: extraction rules. Report only values present in the document, use null
  for anything missing, never calculate or infer values, copy a verbatim evidence snippet for
  every value, give a calibrated confidence, normalise amounts, dates and currency codes, and
  exclude summary rows from line items.
- **User message**: the document text wrapped in `<document>` tags, cut to 60k characters
  (the first 70% and the last 30% are kept, so the totals at the end survive).
- **Tool schema** (`record_invoice`): each scalar field is `{value, confidence, evidence}`, plus a
  `line_items` array. `tool_choice` forces the call, so the output is always structured.

Model: `OPENAI_MODEL` (default `gpt-5.6-luna`, `LLM_PROVIDER=openai`) or `LLM_MODEL` when
`LLM_PROVIDER=anthropic`, temperature 0. The same prompt and tool schema are sent to both.

## AI assistance during development

<!-- Keep this section accurate. Edit it to describe how you actually used AI tools. -->

An AI coding assistant was used to build this project. It helped with:

- Planning the architecture and the file structure of the monorepo
- Writing the first drafts of the backend, the frontend, the tests, the evaluation scripts and
  this documentation
- Running the test suite and the evaluation, then iterating on what they showed (for example,
  the OCR preprocessing change and the duplicate-detection severity split described in
  `design-decisions.md`)

All code was reviewed, run and tested locally. The evaluation numbers in
`evaluation/reports/` come from real runs of `evaluation/run_eval.py`, not from estimates.
