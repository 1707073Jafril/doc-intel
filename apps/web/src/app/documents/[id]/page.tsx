"use client";

import { useMutation } from "@tanstack/react-query";
import clsx from "clsx";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";

import { DocumentViewer } from "@/components/document-viewer";
import { InvoiceEditor } from "@/components/invoice-editor";
import { isInFlight, StatusBadge } from "@/components/status-badge";
import { Button, Card, Empty, ErrorNote, PageHeader, ProgressBar, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate, formatDuration, formatMoney } from "@/lib/format";
import { useDocument, useInvalidateAll, useReprocess } from "@/lib/queries";

export default function DocumentPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { data: doc, error, isLoading } = useDocument(id);
  const reprocess = useReprocess();
  const invalidate = useInvalidateAll();
  const remove = useMutation({
    mutationFn: () => api.deleteDocument(id),
    onSuccess: () => {
      invalidate();
      router.push("/documents");
    },
  });
  const [selected, setSelected] = useState(0);

  if (isLoading) return <Empty>Loading…</Empty>;
  if (error || !doc) return <ErrorNote error={error ?? "Document not found"} />;

  const job = doc.latest_job;
  const invoice = doc.invoices[Math.min(selected, doc.invoices.length - 1)];

  return (
    <>
      <PageHeader
        title={doc.filename}
        description={`${doc.kind.toUpperCase()} · uploaded ${formatDate(doc.created_at)}${doc.page_count ? ` · ${doc.page_count} pages` : ""}`}
        actions={
          <>
            <StatusBadge status={doc.status} />
            <Button
              variant="secondary"
              onClick={() => reprocess.mutate(doc.id)}
              disabled={isInFlight(doc.status) || reprocess.isPending}
            >
              Reprocess
            </Button>
            <Button
              variant="danger"
              onClick={() => confirm(`Delete ${doc.filename}?`) && remove.mutate()}
              disabled={remove.isPending}
            >
              Delete
            </Button>
          </>
        }
      />
      <ErrorNote error={reprocess.error ?? remove.error} />

      {isInFlight(doc.status) && (
        <Card className="mb-4">
          <div className="flex items-center gap-3 text-sm">
            <Spinner />
            <span className="w-40">{job?.stage ?? "queued"}</span>
            <ProgressBar value={job?.pages_total ? job.pages_done / job.pages_total : 0} />
            <span className="w-24 text-right text-xs text-zinc-500">
              {job?.pages_done ?? 0}/{job?.pages_total ?? "?"} pages
            </span>
          </div>
        </Card>
      )}

      {doc.status === "failed" && (
        <p className="mb-4 rounded-md bg-red-50 px-3 py-2 text-sm text-red-800">
          Processing failed: {doc.error}
        </p>
      )}

      {doc.document_issues.map((issue) => (
        <p key={issue.id} className="mb-4 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900">
          {issue.message}
        </p>
      ))}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card>
          <DocumentViewer doc={doc} />
        </Card>

        <div className="space-y-4">
          <Card title={`Extracted invoices (${doc.invoices.length})`}>
            {doc.invoices.length === 0 ? (
              <Empty>
                {isInFlight(doc.status) ? "Still processing…" : "No invoices found in this document."}
              </Empty>
            ) : (
              <>
                {doc.invoices.length > 1 && (
                  <div className="mb-4 flex max-h-40 flex-wrap gap-1 overflow-y-auto">
                    {doc.invoices.map((inv, i) => (
                      <button
                        key={inv.id}
                        onClick={() => setSelected(i)}
                        className={clsx(
                          "rounded border px-2 py-1 text-left text-xs",
                          i === selected
                            ? "border-zinc-800 bg-zinc-800 text-white"
                            : "border-zinc-200 hover:bg-zinc-50",
                          inv.needs_review && i !== selected && "border-amber-300",
                        )}
                      >
                        {inv.invoice_number ?? "No number"} · {formatMoney(inv.total, inv.currency)}
                      </button>
                    ))}
                  </div>
                )}
                {invoice && (
                  <InvoiceEditor
                    key={`${invoice.id}:${invoice.updated_at}`}
                    invoice={invoice}
                    documentId={doc.id}
                  />
                )}
              </>
            )}
          </Card>

          <Card title="Processing history">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-zinc-500">
                  <th className="pb-1 font-medium">Attempt</th>
                  <th className="pb-1 font-medium">Status</th>
                  <th className="pb-1 font-medium">Duration</th>
                  <th className="pb-1 font-medium">Stages</th>
                </tr>
              </thead>
              <tbody>
                {doc.jobs.map((j) => (
                  <tr key={j.id} className="align-top">
                    <td className="py-1">#{j.attempt}</td>
                    <td className="py-1">
                      {j.status}
                      {j.error && <p className="text-red-600">{j.error}</p>}
                    </td>
                    <td className="py-1">{formatDuration(j.duration_ms)}</td>
                    <td className="py-1 text-zinc-500">
                      {Object.entries(j.timings_ms)
                        .map(([stage, ms]) => `${stage} ${formatDuration(ms)}`)
                        .join(" · ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </div>
      </div>
    </>
  );
}
