"use client";

import clsx from "clsx";
import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Overview" },
  { href: "/upload", label: "Upload" },
  { href: "/documents", label: "Documents" },
  { href: "/review", label: "Review queue" },
  { href: "/search", label: "Search" },
  { href: "/reconcile", label: "Cross-check" },
];

export function Nav() {
  const pathname = usePathname();
  if (pathname === "/login") return null;
  const active = (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href));

  return (
    <nav className="flex w-52 shrink-0 flex-col gap-0.5 border-r border-zinc-200 bg-white px-3 py-5">
      <div className="mb-6 px-2">
        <p className="text-sm font-semibold">DocIntel</p>
        <p className="text-xs text-zinc-500">Invoice processing</p>
      </div>
      {LINKS.map(({ href, label }) => (
        <Link
          key={href}
          href={href}
          className={clsx(
            "rounded-md px-2 py-1.5 text-sm",
            active(href) ? "bg-zinc-100 font-medium text-zinc-900" : "text-zinc-600 hover:bg-zinc-50",
          )}
        >
          {label}
        </Link>
      ))}
      <button
        onClick={async () => {
          await fetch("/api/auth/logout", { method: "POST" });
          window.location.assign("/login");
        }}
        className="mt-auto rounded-md px-2 py-1.5 text-left text-sm text-zinc-500 hover:bg-zinc-50"
      >
        Sign out
      </button>
    </nav>
  );
}
