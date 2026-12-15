"use client";

import type { DocumentDetail } from "@docintel/api-types";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "@/lib/api";
import { keys } from "@/lib/queries";

import { Badge, Button, Empty } from "./ui";

const PAGE_SIZE = 10;

/** Original file on one tab, extracted text on the other, so reviewers can compare. */
export function DocumentViewer({ doc }: { doc: DocumentDetail }) {
  const [tab, setTab] = useState<"original" | "text">(doc.kind === "spreadsheet" ? "text" : "original");
  const url = api.fileUrl(doc.id);

  return (
    <div className="flex h-full flex-col">
      <div className="mb-2 flex gap-1">
        {doc.kind !== "spreadsheet" && (
          <Button variant={tab === "original" ? "secondary" : "ghost"} onClick={() => setTab("original")}>
            Original
          </Button>
        )}
        <Button variant={tab === "text" ? "secondary" : "ghost"} onClick={() => setTab("text")}>
          Extracted text
        </Button>
        <a
          href={url}
          target="_blank"
          rel="noreferrer"
          className="ml-auto self-center text-xs text-zinc-500 hover:underline"
        >
          Open file ↗
        </a>
      </div>

      {tab === "original" ? (
        doc.kind === "pdf" ? (
          <iframe
            src={url}
            title={doc.filename}
            className="h-[75vh] w-full rounded border border-zinc-200 bg-white"
          />
        ) : (
          // eslint-disable-next-line @next/next/no-img-element -- served by our own API, size unknown
          <img
            src={url}
            alt={doc.filename}
            className="max-h-[75vh] w-full rounded border border-zinc-200 object-contain"
          />
        )
      ) : (
        <PageText documentId={doc.id} pageCount={doc.page_count ?? 0} />
      )}
    </div>
  );
}

function PageText({ documentId, pageCount }: { documentId: string; pageCount: number }) {
  const [offset, setOffset] = useState(0);
  const pages = useQuery({
    queryKey: keys.pages(documentId, offset),
    queryFn: () => api.pages(documentId, offset, PAGE_SIZE),
  });

  if (pages.isLoading) return <Empty>Loading text…</Empty>;
  if (!pages.data?.length) return <Empty>No text extracted.</Empty>;

  return (
    <div className="h-[75vh] space-y-3 overflow-y-auto">
      {pages.data.map((page) => (
        <div key={page.page_number} className="rounded border border-zinc-200 bg-white">
          <div className="flex items-center gap-2 border-b border-zinc-100 px-3 py-1.5 text-xs text-zinc-500">
            Page {page.page_number}
            <Badge tone={page.method === "ocr" ? "blue" : "gray"}>{page.method}</Badge>
            {page.ocr_confidence !== null && (
              <span>OCR confidence {Math.round(page.ocr_confidence * 100)}%</span>
            )}
          </div>
          <pre className="p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap">
            {page.text || "(empty)"}
          </pre>
        </div>
      ))}
      {pageCount > PAGE_SIZE && (
        <div className="flex justify-center gap-2 pb-2">
          <Button variant="secondary" disabled={offset === 0} onClick={() => setOffset(offset - PAGE_SIZE)}>
            Previous
          </Button>
          <Button
            variant="secondary"
            disabled={offset + PAGE_SIZE >= pageCount}
            onClick={() => setOffset(offset + PAGE_SIZE)}
          >
            Next
          </Button>
        </div>
      )}
    </div>
  );
}
