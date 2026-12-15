"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { Card, Empty, ErrorNote, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate, formatMoney } from "@/lib/format";
import { keys } from "@/lib/queries";

export default function ReviewPage() {
  const filters = { needs_review: true, limit: 100 };
  const queue = useQuery({ queryKey: keys.invoices(filters), queryFn: () => api.invoices(filters) });

  return (
    <>
      <PageHeader
        title="Review queue"
        description="Invoices with validation errors or low-confidence fields. Open one to correct or approve it."
      />
      <ErrorNote error={queue.error} />
      <Card>
        {queue.isLoading ? (
          <Empty>Loading…</Empty>
        ) : !queue.data?.items.length ? (
          <Empty>Nothing to review.</Empty>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-zinc-100 text-left text-xs text-zinc-500">
                <th className="pb-2 font-medium">Invoice</th>
                <th className="pb-2 font-medium">Supplier</th>
                <th className="pb-2 font-medium">Customer</th>
                <th className="pb-2 font-medium">Date</th>
                <th className="pb-2 text-right font-medium">Total</th>
              </tr>
            </thead>
            <tbody>
              {queue.data.items.map((inv) => (
                <tr key={inv.id} className="border-b border-zinc-50 hover:bg-zinc-50">
                  <td className="py-2">
                    <Link href={`/documents/${inv.document_id}`} className="font-medium hover:underline">
                      {inv.invoice_number ?? <span className="text-red-600">missing number</span>}
                    </Link>
                  </td>
                  <td className="py-2">{inv.supplier_name ?? "—"}</td>
                  <td className="py-2">{inv.customer_name ?? "—"}</td>
                  <td className="py-2">{formatDate(inv.invoice_date)}</td>
                  <td className="py-2 text-right tabular-nums">{formatMoney(inv.total, inv.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {queue.data && queue.data.total > queue.data.items.length && (
          <p className="mt-3 text-xs text-zinc-500">
            Showing {queue.data.items.length} of {queue.data.total}.
          </p>
        )}
      </Card>
    </>
  );
}
