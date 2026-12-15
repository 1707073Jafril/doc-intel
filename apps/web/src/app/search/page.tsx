"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { StatusBadge } from "@/components/status-badge";
import { Button, Card, Empty, ErrorNote, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { formatMoney, splitHighlights } from "@/lib/format";

type Mode = "hybrid" | "keyword" | "semantic";
const EMPTY = {
  q: "",
  mode: "hybrid" as Mode,
  supplier: "",
  customer: "",
  currency: "",
  date_from: "",
  date_to: "",
  min_total: "",
  max_total: "",
  needs_review: "",
};

export default function SearchPage() {
  const [form, setForm] = useState(EMPTY);
  const [submitted, setSubmitted] = useState<typeof EMPTY | null>(null);

  const results = useQuery({
    queryKey: ["search", submitted],
    queryFn: () => api.search(submitted!),
    enabled: submitted !== null,
  });

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted({ ...form });
  };
  const field = (key: keyof typeof EMPTY) => ({
    value: form[key],
    onChange: (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value }),
  });

  return (
    <>
      <PageHeader
        title="Search"
        description="Full-text and semantic search over extracted text, filtered by invoice fields."
      />

      <Card className="mb-4">
        <form onSubmit={onSubmit} className="space-y-3">
          <div className="flex gap-2">
            <input
              className="flex-1"
              placeholder="e.g. office supplies from Acme, or INV-2024-0042"
              {...field("q")}
            />
            <select {...field("mode")}>
              <option value="hybrid">Hybrid</option>
              <option value="keyword">Keyword</option>
              <option value="semantic">Semantic</option>
            </select>
            <Button type="submit">Search</Button>
          </div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-8">
            <Filter label="Supplier">
              <input {...field("supplier")} />
            </Filter>
            <Filter label="Customer">
              <input {...field("customer")} />
            </Filter>
            <Filter label="Currency">
              <input maxLength={3} placeholder="USD" {...field("currency")} />
            </Filter>
            <Filter label="Review">
              <select {...field("needs_review")}>
                <option value="">Any</option>
                <option value="true">Needs review</option>
                <option value="false">Clean</option>
              </select>
            </Filter>
            <Filter label="Date from">
              <input type="date" {...field("date_from")} />
            </Filter>
            <Filter label="Date to">
              <input type="date" {...field("date_to")} />
            </Filter>
            <Filter label="Min total">
              <input type="number" step="0.01" {...field("min_total")} />
            </Filter>
            <Filter label="Max total">
              <input type="number" step="0.01" {...field("max_total")} />
            </Filter>
          </div>
          <button
            type="button"
            className="text-xs text-zinc-500 hover:underline"
            onClick={() => setForm(EMPTY)}
          >
            Reset filters
          </button>
        </form>
      </Card>

      <ErrorNote error={results.error} />

      {submitted && (
        <Card title={results.data ? `${results.data.hits.length} results` : "Searching…"}>
          {results.data?.hits.length === 0 && <Empty>No matching documents.</Empty>}
          <ul className="divide-y divide-zinc-100">
            {results.data?.hits.map((hit) => {
              const invoices = hit.invoices ?? [];
              return (
                <li key={hit.document_id} className="py-3">
                  <div className="flex items-center gap-2">
                    <Link href={`/documents/${hit.document_id}`} className="font-medium hover:underline">
                      {hit.filename}
                    </Link>
                    <StatusBadge status={hit.status} />
                    {hit.page_number && <span className="text-xs text-zinc-500">page {hit.page_number}</span>}
                    <span className="ml-auto text-xs text-zinc-400 tabular-nums">{hit.score.toFixed(3)}</span>
                  </div>
                  {hit.snippet && (
                    <p className="mt-1 text-sm text-zinc-600">
                      {splitHighlights(hit.snippet).map((part, i) =>
                        part.hit ? (
                          <mark key={i} className="rounded bg-yellow-100 px-0.5">
                            {part.text}
                          </mark>
                        ) : (
                          <span key={i}>{part.text}</span>
                        ),
                      )}
                    </p>
                  )}
                  {invoices.length > 0 && (
                    <p className="mt-1 text-xs text-zinc-500">
                      {invoices
                        .slice(0, 4)
                        .map(
                          (inv) =>
                            `${inv.invoice_number ?? "?"} · ${inv.supplier_name ?? "?"} · ${formatMoney(inv.total, inv.currency)}`,
                        )
                        .join("  |  ")}
                      {invoices.length > 4 && ` +${invoices.length - 4} more`}
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        </Card>
      )}
    </>
  );
}

function Filter({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <label>{label}</label>
      {children}
    </div>
  );
}
