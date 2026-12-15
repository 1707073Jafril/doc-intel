"use client";

import { type FormEvent, useState } from "react";

export default function LoginPage() {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const data = new FormData(event.currentTarget);
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: data.get("username"), password: data.get("password") }),
    });
    if (res.ok) {
      window.location.assign("/");
      return;
    }
    const body = await res.json().catch(() => null);
    setError(body?.error?.message ?? "Sign in failed");
    setBusy(false);
  }

  return (
    <form onSubmit={submit} className="mx-auto mt-24 flex w-80 flex-col gap-3">
      <h1 className="text-lg font-semibold">Sign in to DocIntel</h1>
      <input
        name="username"
        autoComplete="username"
        placeholder="Username"
        required
        className="rounded-md border border-zinc-300 px-3 py-2 text-sm"
      />
      <input
        name="password"
        type="password"
        autoComplete="current-password"
        placeholder="Password"
        required
        className="rounded-md border border-zinc-300 px-3 py-2 text-sm"
      />
      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
      <button
        disabled={busy}
        className="rounded-md bg-zinc-900 px-3 py-2 text-sm text-white disabled:opacity-50"
      >
        Sign in
      </button>
    </form>
  );
}
