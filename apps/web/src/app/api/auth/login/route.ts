import type { NextRequest } from "next/server";

import { clearFailures, isLocked, recordFailure } from "@/lib/login-throttle";
import { verifyPassword } from "@/lib/password";
import { authEnabled, createSession, SESSION_COOKIE, SESSION_TTL_S } from "@/lib/session";

export const runtime = "nodejs";

const fail = (status: number, message: string) =>
  Response.json({ error: { code: "login_failed", message } }, { status });

export async function POST(request: NextRequest) {
  if (!authEnabled()) return fail(404, "Login is not enabled");

  const client = request.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "local";
  if (isLocked(client)) return fail(429, "Too many attempts, try again later");

  let body: { username?: unknown; password?: unknown };
  try {
    body = await request.json();
  } catch {
    return fail(400, "Invalid request");
  }
  const username = typeof body.username === "string" ? body.username : "";
  const password = typeof body.password === "string" ? body.password : "";

  const userOk = username === (process.env.WEB_USERNAME ?? "admin");
  const passOk = verifyPassword(password, process.env.WEB_PASSWORD_HASH ?? "");
  if (!userOk || !passOk) {
    recordFailure(client);
    return fail(401, "Invalid username or password");
  }

  const token = await createSession(username);
  if (!token) return fail(500, "SESSION_SECRET must be set to at least 32 characters");
  clearFailures(client);

  const secure = request.nextUrl.protocol === "https:" || request.headers.get("x-forwarded-proto") === "https";
  const response = Response.json({ ok: true });
  response.headers.append(
    "Set-Cookie",
    `${SESSION_COOKIE}=${token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=${SESSION_TTL_S}${secure ? "; Secure" : ""}`,
  );
  return response;
}
