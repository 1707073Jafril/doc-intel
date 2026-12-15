"use client";

import type { DocumentStatus } from "@docintel/api-types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { DocumentTable } from "@/components/document-table";
import { Button, Card, ErrorNote, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { useDocuments } from "@/lib/queries";

const STATUSES: { value: DocumentStatus | ""; label: string }[] = [
  { value: "", label: "All statuses" },
  { value: "queued", label: "Queued" },
  { value: "processing", label: "Processing" },
  { value: "completed", label: "Completed" },
  { value: "needs_review", label: "Needs review" },
  { value: "failed", label: "Failed" },
];
const PAGE_SIZE = 50;

function DocumentsView() {
  const router = useRouter();
  const params = useSearchParams();
  const status = (params.get("status") ?? "") as DocumentStatus | "";
  const [q, setQ] = useState(params.get("q") ?? "");
  const [offset, setOffset] = useState(0);

  const documents = useDocuments({ status, q: params.get("q") ?? "", offset });
  const qc = useQueryClient();
  const retryFailed = useMutation({
    mutationFn: api.reprocessFailed,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["documents"] }),
  });

  const setParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setOffset(0);
    router.replace(`/documents?${next}`);
  };

  const total = documents.data?.total ?? 0;

  return (
    <>
      <PageHeader
        title="Documents"
        description={`${total} document${total === 1 ? "" : "s"}`}
        actions={
          <Button variant="secondary" onClick={() => retryFailed.mutate()} disabled={retryFailed.isPending}>
            Retry all failed
          </Button>
        }
      />
      {retryFailed.data && (
        <p className="mb-3 text-sm text-zinc-600">Requeued {retryFailed.data.requeued} failed documents.</p>
      )}
      <ErrorNote error={documents.error ?? retryFailed.error} />

      <Card>
        <form
          className="mb-4 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            setParam("q", q.trim());
          }}
        >
          <input
            placeholder="Filter by filename"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="w-64"
          />
          <select value={status} onChange={(e) => setParam("status", e.target.value)}>
            {STATUSES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
          <Button type="submit" variant="secondary">
            Apply
          </Button>
        </form>

        <DocumentTable documents={documents.data?.items ?? []} loading={documents.isLoading} />

        {total > PAGE_SIZE && (
          <div className="mt-4 flex items-center justify-end gap-2 text-sm">
            <Button variant="secondary" disabled={offset === 0} onClick={() => setOffset(offset - PAGE_SIZE)}>
              Previous
            </Button>
            <span className="text-zinc-500">
              {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
            </span>
            <Button
              variant="secondary"
              disabled={offset + PAGE_SIZE >= total}
              onClick={() => setOffset(offset + PAGE_SIZE)}
            >
              Next
            </Button>
          </div>
        )}
      </Card>
    </>
  );
}

export default function DocumentsPage() {
  return (
    <Suspense>
      <DocumentsView />
    </Suspense>
  );
}
