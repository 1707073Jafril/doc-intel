"use client";

import Link from "next/link";

import { DocumentTable } from "@/components/document-table";
import { Card, ErrorNote, PageHeader } from "@/components/ui";
import { formatDuration } from "@/lib/format";
import { useDocuments, useStats } from "@/lib/queries";

export default function OverviewPage() {
  const stats = useStats();
  const recent = useDocuments({});
  const s = stats.data;
  const totalDocs = s ? Object.values(s.documents).reduce((a, b) => a + b, 0) : 0;

  const tiles = [
    { label: "Documents", value: totalDocs },
    { label: "Invoices extracted", value: s?.invoices ?? 0 },
    { label: "Awaiting review", value: s?.needs_review ?? 0, href: "/review" },
    { label: "Failed", value: s?.documents.failed ?? 0, href: "/documents?status=failed" },
    { label: "Avg. processing time", value: formatDuration(s?.avg_processing_ms) },
  ];

  return (
    <>
      <PageHeader title="Overview" description="Processing activity across all uploaded documents." />
      <ErrorNote error={stats.error} />

      <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-5">
        {tiles.map((tile) => {
          const body = (
            <div className="rounded-lg border border-zinc-200 bg-white px-4 py-3">
              <p className="text-xs text-zinc-500">{tile.label}</p>
              <p className="mt-1 text-2xl font-semibold tabular-nums">{tile.value}</p>
            </div>
          );
          return tile.href ? (
            <Link key={tile.label} href={tile.href} className="transition-opacity hover:opacity-80">
              {body}
            </Link>
          ) : (
            <div key={tile.label}>{body}</div>
          );
        })}
      </div>

      <Card
        title="Recent documents"
        actions={
          <Link href="/documents" className="text-sm text-zinc-500 hover:underline">
            View all
          </Link>
        }
      >
        <DocumentTable documents={recent.data?.items.slice(0, 8) ?? []} loading={recent.isLoading} compact />
      </Card>
    </>
  );
}
