"use client";

import type { UploadResponse } from "@docintel/api-types";
import { useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import Link from "next/link";
import { useRef, useState, type DragEvent } from "react";

import { StatusBadge } from "@/components/status-badge";
import { Button, Card, ErrorNote, PageHeader, ProgressBar } from "@/components/ui";
import { uploadFiles } from "@/lib/api";
import { formatBytes } from "@/lib/format";

const ACCEPT = ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.xlsx,.xls,.csv";
const MAX_FILES = 50;

export default function UploadPage() {
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [result, setResult] = useState<UploadResponse | null>(null);
  const [error, setError] = useState<unknown>(null);

  const addFiles = (incoming: FileList | null) => {
    if (!incoming) return;
    setFiles((current) => {
      const seen = new Set(current.map((f) => `${f.name}:${f.size}`));
      const fresh = Array.from(incoming).filter((f) => !seen.has(`${f.name}:${f.size}`));
      return [...current, ...fresh].slice(0, MAX_FILES);
    });
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    addFiles(e.dataTransfer.files);
  };

  const submit = async () => {
    setError(null);
    setResult(null);
    setProgress(0);
    try {
      const response = await uploadFiles(files, setProgress);
      setResult(response);
      setFiles([]);
      queryClient.invalidateQueries({ queryKey: ["documents"] });
    } catch (err) {
      setError(err);
    } finally {
      setProgress(null);
    }
  };

  const totalSize = files.reduce((sum, f) => sum + f.size, 0);

  return (
    <>
      <PageHeader
        title="Upload documents"
        description="PDF, scanned images (JPG, PNG, TIFF), Excel and CSV. Up to 50 files at a time."
      />

      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        onClick={() => input.current?.click()}
        className={clsx(
          "mb-4 flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-14 text-center transition-colors",
          dragging ? "border-blue-400 bg-blue-50" : "border-zinc-300 bg-white hover:border-zinc-400",
        )}
      >
        <p className="text-sm font-medium">Drop files here or click to browse</p>
        <p className="mt-1 text-xs text-zinc-500">Files are checked by content, not just extension.</p>
        <input
          ref={input}
          type="file"
          multiple
          accept={ACCEPT}
          className="hidden"
          onChange={(e) => {
            addFiles(e.target.files);
            e.target.value = "";
          }}
        />
      </div>

      {files.length > 0 && (
        <Card
          title={`${files.length} file${files.length > 1 ? "s" : ""} · ${formatBytes(totalSize)}`}
          actions={
            <>
              <Button variant="ghost" onClick={() => setFiles([])} disabled={progress !== null}>
                Clear
              </Button>
              <Button onClick={submit} disabled={progress !== null}>
                {progress === null ? "Upload and process" : `Uploading ${Math.round(progress * 100)}%`}
              </Button>
            </>
          }
          className="mb-4"
        >
          {progress !== null && (
            <div className="mb-3">
              <ProgressBar value={progress} />
            </div>
          )}
          <ul className="divide-y divide-zinc-100 text-sm">
            {files.map((file) => (
              <li key={`${file.name}:${file.size}`} className="flex items-center justify-between py-1.5">
                <span className="truncate">{file.name}</span>
                <span className="flex items-center gap-3 text-xs text-zinc-500">
                  {formatBytes(file.size)}
                  <button
                    className="text-zinc-400 hover:text-zinc-700"
                    onClick={() => setFiles((fs) => fs.filter((f) => f !== file))}
                    disabled={progress !== null}
                    aria-label={`Remove ${file.name}`}
                  >
                    ✕
                  </button>
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <ErrorNote error={error} />

      {result && (
        <Card title="Upload result">
          {result.accepted.length > 0 && (
            <>
              <p className="mb-2 text-sm text-zinc-600">
                {result.accepted.length} queued for processing.{" "}
                <Link href="/documents" className="font-medium underline">
                  Track progress
                </Link>
              </p>
              <ul className="mb-3 space-y-1 text-sm">
                {result.accepted.map((doc) => (
                  <li key={doc.id} className="flex items-center gap-2">
                    <StatusBadge status={doc.status} />
                    <Link href={`/documents/${doc.id}`} className="hover:underline">
                      {doc.filename}
                    </Link>
                    {doc.duplicate_of_id && (
                      <span className="text-xs text-amber-700">same file uploaded before</span>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
          {result.rejected.length > 0 && (
            <ul className="space-y-1 text-sm text-red-700">
              {result.rejected.map((r) => (
                <li key={r.filename}>
                  <span className="font-medium">{r.filename}</span>: {r.reason}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
    </>
  );
}
