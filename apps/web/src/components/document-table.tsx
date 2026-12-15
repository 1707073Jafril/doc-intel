"use client";

import type { DocumentOut } from "@docintel/api-types";
import Link from "next/link";

import { formatBytes, formatDate } from "@/lib/format";
import { useReprocess } from "@/lib/queries";

import { isInFlight, StatusBadge } from "./status-badge";
import { Button, Empty, ProgressBar, Spinner } from "./ui";

export function DocumentTable({
  documents,
  loading,
  compact = false,
}: {
  documents: DocumentOut[];
  loading?: boolean;
  compact?: boolean;
}) {
  const reprocess = useReprocess();

  if (loading) return <Empty>Loading…</Empty>;
  if (!documents.length) return <Empty>No documents yet. Upload some to get started.</Empty>;

  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b border-zinc-100 text-left text-xs text-zinc-500">
          <th className="pb-2 font-medium">File</th>
          <th className="pb-2 font-medium">Status</th>
          <th className="w-48 pb-2 font-medium">Progress</th>
          <th className="pb-2 text-right font-medium">Invoices</th>
          <th className="pb-2 text-right font-medium">Errors</th>
          {!compact && <th className="pb-2 pl-4 font-medium">Uploaded</th>}
          {!compact && <th className="pb-2" />}
        </tr>
      </thead>
      <tbody>
        {documents.map((doc) => {
          const job = doc.latest_job;
          const progress = job && job.pages_total ? job.pages_done / job.pages_total : 0;
          return (
            <tr key={doc.id} className="border-b border-zinc-50 last:border-0 hover:bg-zinc-50">
              <td className="py-2 pr-4">
                <Link href={`/documents/${doc.id}`} className="font-medium hover:underline">
                  {doc.filename}
                </Link>
                <p className="text-xs text-zinc-500">
                  {doc.kind.toUpperCase()} · {formatBytes(doc.size_bytes)}
                  {doc.page_count ? ` · ${doc.page_count} pages` : ""}
                  {doc.duplicate_of_id && " · duplicate upload"}
                </p>
              </td>
              <td className="py-2 pr-4">
                <StatusBadge status={doc.status} />
              </td>
              <td className="py-2 pr-4">
                {isInFlight(doc.status) ? (
                  <div className="space-y-1">
                    <ProgressBar value={progress} />
                    <p className="flex items-center gap-1.5 text-xs text-zinc-500">
                      <Spinner /> {job?.stage ?? "queued"}
                      {job?.pages_total ? ` · ${job.pages_done}/${job.pages_total} pages` : ""}
                    </p>
                  </div>
                ) : doc.status === "failed" ? (
                  <p className="truncate text-xs text-red-600" title={doc.error ?? ""}>
                    {doc.error}
                  </p>
                ) : (
                  <span className="text-xs text-zinc-400">done</span>
                )}
              </td>
              <td className="py-2 text-right tabular-nums">{doc.invoice_count}</td>
              <td className="py-2 text-right tabular-nums">
                {doc.issue_count ? <span className="text-red-600">{doc.issue_count}</span> : "0"}
              </td>
              {!compact && <td className="py-2 pl-4 text-xs text-zinc-500">{formatDate(doc.created_at)}</td>}
              {!compact && (
                <td className="py-2 text-right">
                  {doc.status === "failed" && (
                    <Button
                      variant="secondary"
                      disabled={reprocess.isPending}
                      onClick={() => reprocess.mutate(doc.id)}
                    >
                      Retry
                    </Button>
                  )}
                </td>
              )}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
