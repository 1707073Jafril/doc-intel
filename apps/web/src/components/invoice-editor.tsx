"use client";

import type { InvoiceCorrection, InvoiceOut, IssueOut } from "@docintel/api-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { useMemo, useState } from "react";

import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { keys } from "@/lib/queries";

import { Badge, Button, ErrorNote } from "./ui";

type ScalarField = Exclude<keyof InvoiceCorrection, "line_items">;
type LineDraft = { description: string; quantity: string; unit_price: string; amount: string };

const FIELDS: { key: ScalarField; label: string; type?: string }[] = [
  { key: "invoice_number", label: "Invoice number" },
  { key: "invoice_date", label: "Invoice date", type: "date" },
  { key: "supplier_name", label: "Supplier" },
  { key: "customer_name", label: "Customer" },
  { key: "currency", label: "Currency" },
  { key: "subtotal", label: "Subtotal", type: "number" },
  { key: "tax", label: "Tax", type: "number" },
  { key: "total", label: "Total", type: "number" },
];

const toDraft = (inv: InvoiceOut) =>
  Object.fromEntries(FIELDS.map(({ key }) => [key, (inv[key] as string | null) ?? ""])) as Record<
    ScalarField,
    string
  >;

const toLines = (inv: InvoiceOut): LineDraft[] =>
  inv.line_items.map((li) => ({
    description: li.description ?? "",
    quantity: li.quantity ?? "",
    unit_price: li.unit_price ?? "",
    amount: li.amount ?? "",
  }));

export function InvoiceEditor({ invoice, documentId }: { invoice: InvoiceOut; documentId: string }) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState(() => toDraft(invoice));
  const [lines, setLines] = useState(() => toLines(invoice));

  const changes = useMemo(() => {
    const original = toDraft(invoice);
    const body: InvoiceCorrection = {};
    for (const { key } of FIELDS) {
      if (draft[key] !== original[key])
        (body as Record<string, string | null>)[key] = draft[key].trim() || null;
    }
    if (JSON.stringify(lines) !== JSON.stringify(toLines(invoice))) {
      body.line_items = lines.map((l) => ({
        description: l.description || null,
        quantity: l.quantity || null,
        unit_price: l.unit_price || null,
        amount: l.amount || null,
      }));
    }
    return body;
  }, [draft, lines, invoice]);
  const dirty = Object.keys(changes).length > 0;

  const onSaved = (updated: InvoiceOut) => {
    setDraft(toDraft(updated));
    setLines(toLines(updated));
    qc.invalidateQueries({ queryKey: keys.document(documentId) });
    qc.invalidateQueries({ queryKey: ["invoices"] });
    qc.invalidateQueries({ queryKey: keys.stats });
  };
  const save = useMutation({ mutationFn: () => api.correctInvoice(invoice.id, changes), onSuccess: onSaved });
  const approve = useMutation({ mutationFn: () => api.approveInvoice(invoice.id), onSuccess: onSaved });

  const issuesByField = groupIssues(invoice.issues);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-500">
        <span>
          Pages {invoice.page_start}
          {invoice.page_end !== invoice.page_start && `–${invoice.page_end}`}
        </span>
        <span>·</span>
        <span>{invoice.extraction_method}</span>
        {invoice.reviewed && <Badge tone="green">Reviewed</Badge>}
        {invoice.needs_review && <Badge tone="amber">Needs review</Badge>}
      </div>

      {invoice.issues.length > 0 && (
        <ul className="space-y-1">
          {invoice.issues.map((issue) => (
            <li
              key={issue.id}
              className={clsx(
                "rounded px-2.5 py-1.5 text-sm",
                issue.severity === "error" ? "bg-red-50 text-red-800" : "bg-amber-50 text-amber-900",
              )}
            >
              {issue.message}
            </li>
          ))}
        </ul>
      )}

      <div className="grid grid-cols-2 gap-x-4 gap-y-3">
        {FIELDS.map(({ key, label, type }) => (
          <div key={key} className="flex flex-col gap-1">
            <label htmlFor={`${invoice.id}-${key}`} className="flex items-center gap-1.5">
              <ConfidenceDot score={invoice.confidence[key]} missing={!invoice[key]} />
              {label}
            </label>
            <input
              id={`${invoice.id}-${key}`}
              type={type ?? "text"}
              step={type === "number" ? "0.01" : undefined}
              value={draft[key]}
              title={invoice.evidence[key] ? `Source: “${invoice.evidence[key]}”` : undefined}
              onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}
              className={clsx(issuesByField.has(key) && "border-red-300")}
            />
          </div>
        ))}
      </div>

      <LineItems lines={lines} onChange={setLines} hasIssue={issuesByField.has("line_items")} />

      <ErrorNote error={save.error ?? approve.error} />

      <div className="flex items-center gap-2">
        <Button onClick={() => save.mutate()} disabled={!dirty || save.isPending}>
          {save.isPending ? "Saving…" : "Save corrections"}
        </Button>
        {dirty && (
          <Button
            variant="ghost"
            onClick={() => {
              setDraft(toDraft(invoice));
              setLines(toLines(invoice));
            }}
          >
            Discard
          </Button>
        )}
        {invoice.needs_review && !dirty && (
          <Button variant="secondary" onClick={() => approve.mutate()} disabled={approve.isPending}>
            Approve as correct
          </Button>
        )}
      </div>

      {invoice.corrections.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-zinc-500">
            Correction history ({invoice.corrections.length})
          </summary>
          <ul className="mt-2 space-y-1 text-xs text-zinc-600">
            {invoice.corrections.map((c, i) => (
              <li key={i}>
                {formatDate(c.created_at)} · <span className="font-medium">{c.field}</span>:{" "}
                {c.old_value ?? "∅"} → {c.new_value ?? "∅"}{" "}
                <span className="text-zinc-400">({c.corrected_by})</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function LineItems({
  lines,
  onChange,
  hasIssue,
}: {
  lines: LineDraft[];
  onChange: (lines: LineDraft[]) => void;
  hasIssue: boolean;
}) {
  const update = (index: number, patch: Partial<LineDraft>) =>
    onChange(lines.map((line, i) => (i === index ? { ...line, ...patch } : line)));

  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between">
        <p className={clsx("text-xs font-medium", hasIssue ? "text-red-700" : "text-zinc-600")}>
          Line items ({lines.length})
        </p>
        <Button
          variant="ghost"
          className="text-xs"
          onClick={() => onChange([...lines, { description: "", quantity: "", unit_price: "", amount: "" }])}
        >
          + Add line
        </Button>
      </div>
      {lines.length > 0 && (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-zinc-500">
              <th className="pb-1 font-medium">Description</th>
              <th className="w-20 pb-1 font-medium">Qty</th>
              <th className="w-28 pb-1 font-medium">Unit price</th>
              <th className="w-28 pb-1 font-medium">Amount</th>
              <th className="w-6" />
            </tr>
          </thead>
          <tbody>
            {lines.map((line, i) => (
              <tr key={i}>
                <td className="py-0.5 pr-1">
                  <input
                    className="w-full"
                    value={line.description}
                    onChange={(e) => update(i, { description: e.target.value })}
                  />
                </td>
                {(["quantity", "unit_price", "amount"] as const).map((field) => (
                  <td key={field} className="py-0.5 pr-1">
                    <input
                      className="w-full text-right tabular-nums"
                      type="number"
                      step="0.01"
                      value={line[field]}
                      onChange={(e) => update(i, { [field]: e.target.value })}
                    />
                  </td>
                ))}
                <td>
                  <button
                    className="text-zinc-400 hover:text-red-600"
                    onClick={() => onChange(lines.filter((_, j) => j !== i))}
                    aria-label="Remove line"
                  >
                    ✕
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function ConfidenceDot({ score, missing }: { score?: number; missing: boolean }) {
  const color = missing
    ? "bg-zinc-300"
    : score === undefined
      ? "bg-zinc-300"
      : score >= 0.85
        ? "bg-emerald-500"
        : score >= 0.6
          ? "bg-amber-400"
          : "bg-red-500";
  const label = missing
    ? "Not found in document"
    : score === undefined
      ? "No score"
      : `Confidence ${Math.round(score * 100)}%`;
  return (
    <span className={clsx("inline-block size-2 rounded-full", color)} title={label} aria-label={label} />
  );
}

function groupIssues(issues: IssueOut[]) {
  return new Set(issues.filter((i) => i.severity === "error").map((i) => i.field ?? ""));
}
