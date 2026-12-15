"use client";

import type { DocumentOut } from "@docintel/api-types";
import { useMutation } from "@tanstack/react-query";
import clsx from "clsx";
import { useState } from "react";

import { Badge, Button, Card, Empty, ErrorNote, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { useDocuments } from "@/lib/queries";

export default function ReconcilePage() {
  const documents = useDocuments({});
  const processed = (documents.data?.items ?? []).filter((d) => d.invoice_count > 0);
  const [left, setLeft] = useState<string[]>([]);
  const [right, setRight] = useState<string[]>([]);
  const run = useMutation({ mutationFn: () => api.reconcile(left, right) });
  const report = run.data;

  return (
    <>
      <PageHeader
        title="Cross-document verification"
        description="Compare invoices between two sets of documents, e.g. supplier PDFs against an accounting export."
        actions={
          <Button onClick={() => run.mutate()} disabled={!left.length || !right.length || run.isPending}>
            Compare
          </Button>
        }
      />

      <div className="mb-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Picker title="Source A" documents={processed} selected={left} onChange={setLeft} disabled={right} />
        <Picker title="Source B" documents={processed} selected={right} onChange={setRight} disabled={left} />
      </div>

      <ErrorNote error={run.error} />

      {report && (
        <Card title="Result">
          <div className="mb-4 flex flex-wrap gap-2 text-sm">
            <Badge tone="green">{report.summary.consistent} consistent</Badge>
            <Badge tone="red">{report.summary.mismatched} with differences</Badge>
            <Badge tone="amber">{report.summary.only_left} only in A</Badge>
            <Badge tone="amber">{report.summary.only_right} only in B</Badge>
          </div>
          {report.matches.length === 0 ? (
            <Empty>No invoice numbers matched between the two sources.</Empty>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-zinc-100 text-left text-xs text-zinc-500">
                  <th className="pb-2 font-medium">Invoice</th>
                  <th className="pb-2 font-medium">Field</th>
                  <th className="pb-2 font-medium">Source A</th>
                  <th className="pb-2 font-medium">Source B</th>
                </tr>
              </thead>
              <tbody>
                {report.matches.map((m) =>
                  m.consistent ? (
                    <tr key={m.left_invoice_id} className="border-b border-zinc-50">
                      <td className="py-1.5 font-medium">{m.invoice_number}</td>
                      <td colSpan={3} className="py-1.5 text-emerald-700">
                        All compared fields match
                      </td>
                    </tr>
                  ) : (
                    m.differences.map((d, i) => (
                      <tr
                        key={`${m.left_invoice_id}-${d.field}`}
                        className={clsx(i === m.differences.length - 1 && "border-b border-zinc-50")}
                      >
                        <td className="py-1.5 font-medium">{i === 0 ? m.invoice_number : ""}</td>
                        <td className="py-1.5 text-zinc-500">{d.field}</td>
                        <td className="py-1.5 text-red-700">{d.left ?? "—"}</td>
                        <td className="py-1.5 text-red-700">{d.right ?? "—"}</td>
                      </tr>
                    ))
                  ),
                )}
              </tbody>
            </table>
          )}
        </Card>
      )}
    </>
  );
}

function Picker({
  title,
  documents,
  selected,
  onChange,
  disabled,
}: {
  title: string;
  documents: DocumentOut[];
  selected: string[];
  onChange: (ids: string[]) => void;
  disabled: string[];
}) {
  const toggle = (id: string) =>
    onChange(selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id]);

  return (
    <Card title={`${title} (${selected.length} selected)`}>
      {documents.length === 0 ? (
        <Empty>No processed documents yet.</Empty>
      ) : (
        <ul className="max-h-72 space-y-0.5 overflow-y-auto text-sm">
          {documents.map((doc) => (
            <li key={doc.id}>
              <label className="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 text-sm font-normal text-zinc-800 hover:bg-zinc-50">
                <input
                  type="checkbox"
                  checked={selected.includes(doc.id)}
                  disabled={disabled.includes(doc.id)}
                  onChange={() => toggle(doc.id)}
                />
                <span className="truncate">{doc.filename}</span>
                <span className="ml-auto text-xs text-zinc-500">{doc.invoice_count} invoices</span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
