import type {
  DocumentDetail,
  DocumentList,
  DocumentOut,
  DocumentStatus,
  InvoiceCorrection,
  InvoiceList,
  InvoiceOut,
  PageOut,
  ReconcileResponse,
  SearchResponse,
  StatsOut,
  UploadResponse,
} from "@docintel/api-types";

const BASE = "/api/backend";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

function withQuery(path: string, query?: Query): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
}

async function request<T>(path: string, init?: RequestInit & { query?: Query }): Promise<T> {
  const response = await fetch(`${BASE}${withQuery(path, init?.query)}`, init);
  if (!response.ok) throw new ApiError(response.status, await errorMessage(response));
  return (response.status === 204 ? undefined : await response.json()) as T;
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (body?.error?.message) return body.error.message;
    if (typeof body?.detail === "string") return body.detail;
    if (Array.isArray(body?.detail)) {
      return body.detail.map((d: { loc: string[]; msg: string }) => `${d.loc.at(-1)}: ${d.msg}`).join("; ");
    }
  } catch {
    // fall through to the generic message
  }
  return `Request failed (${response.status})`;
}

function json(method: string, body: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export const api = {
  stats: () => request<StatsOut>("/stats"),

  documents: (query: { status?: DocumentStatus | ""; q?: string; offset?: number; limit?: number }) =>
    request<DocumentList>("/documents", { query }),
  document: (id: string) => request<DocumentDetail>(`/documents/${id}`),
  pages: (id: string, offset = 0, limit = 20) =>
    request<PageOut[]>(`/documents/${id}/pages`, { query: { offset, limit } }),
  reprocess: (id: string) => request<DocumentOut>(`/documents/${id}/reprocess`, { method: "POST" }),
  reprocessFailed: () =>
    request<{ requeued: number; still_failed: number }>("/jobs/reprocess-failed", { method: "POST" }),
  deleteDocument: (id: string) => request<void>(`/documents/${id}`, { method: "DELETE" }),
  fileUrl: (id: string) => `${BASE}/documents/${id}/file`,

  invoices: (query: { needs_review?: boolean; supplier?: string; offset?: number; limit?: number }) =>
    request<InvoiceList>("/invoices", { query }),
  correctInvoice: (id: string, body: InvoiceCorrection) =>
    request<InvoiceOut>(`/invoices/${id}`, json("PATCH", body)),
  approveInvoice: (id: string) => request<InvoiceOut>(`/invoices/${id}/approve`, { method: "POST" }),

  search: (query: Query) => request<SearchResponse>("/search", { query }),
  reconcile: (left: string[], right: string[]) =>
    request<ReconcileResponse>(
      "/reconcile",
      json("POST", { left_document_ids: left, right_document_ids: right }),
    ),
};

/** Upload with progress events (fetch can't report upload progress yet). */
export function uploadFiles(files: File[], onProgress: (fraction: number) => void): Promise<UploadResponse> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file, file.name));

    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${BASE}/documents`);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onerror = () => reject(new ApiError(0, "Network error during upload"));
    xhr.onload = () => {
      const body = safeJson(xhr.responseText);
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as UploadResponse);
      else reject(new ApiError(xhr.status, body?.error?.message ?? `Upload failed (${xhr.status})`));
    };
    xhr.send(form);
  });
}

function safeJson(text: string) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}
