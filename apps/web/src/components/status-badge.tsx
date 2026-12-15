import type { DocumentStatus } from "@docintel/api-types";

import { Badge } from "./ui";

const LABELS: Record<DocumentStatus, { label: string; tone: "gray" | "blue" | "green" | "amber" | "red" }> = {
  queued: { label: "Queued", tone: "gray" },
  processing: { label: "Processing", tone: "blue" },
  completed: { label: "Completed", tone: "green" },
  needs_review: { label: "Needs review", tone: "amber" },
  failed: { label: "Failed", tone: "red" },
};

export function StatusBadge({ status }: { status: DocumentStatus }) {
  const { label, tone } = LABELS[status];
  return <Badge tone={tone}>{label}</Badge>;
}

export const isInFlight = (status: DocumentStatus) => status === "queued" || status === "processing";
