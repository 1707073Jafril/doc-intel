import type { DocumentStatus } from "@docintel/api-types";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { isInFlight } from "@/components/status-badge";

import { api } from "./api";

const POLL_MS = 2_000;

export const keys = {
  stats: ["stats"] as const,
  documents: (filters: object) => ["documents", filters] as const,
  document: (id: string) => ["document", id] as const,
  pages: (id: string, offset: number) => ["pages", id, offset] as const,
  invoices: (filters: object) => ["invoices", filters] as const,
};

export function useStats() {
  return useQuery({ queryKey: keys.stats, queryFn: api.stats, refetchInterval: 10_000 });
}

export function useDocuments(filters: { status?: DocumentStatus | ""; q?: string; offset?: number }) {
  return useQuery({
    queryKey: keys.documents(filters),
    queryFn: () => api.documents({ ...filters, limit: 50 }),
    // Keep polling only while something is still being processed.
    refetchInterval: (query) => (query.state.data?.items.some((d) => isInFlight(d.status)) ? POLL_MS : false),
  });
}

export function useDocument(id: string) {
  return useQuery({
    queryKey: keys.document(id),
    queryFn: () => api.document(id),
    refetchInterval: (query) => (query.state.data && isInFlight(query.state.data.status) ? POLL_MS : false),
  });
}

export function useReprocess() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.reprocess,
    onSuccess: (_, id) => {
      qc.invalidateQueries({ queryKey: ["documents"] });
      qc.invalidateQueries({ queryKey: keys.document(id) });
    },
  });
}

export function useInvalidateAll() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries();
}
