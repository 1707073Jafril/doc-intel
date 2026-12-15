/** Signed session cookie. Web Crypto only, so it runs in both middleware (edge) and routes (node). */
export const SESSION_COOKIE = "docintel_session";
export const SESSION_TTL_S = 8 * 60 * 60;
const MIN_SECRET_LENGTH = 32;

const enc = new TextEncoder();

export function authEnabled(): boolean {
  return Boolean(process.env.WEB_PASSWORD_HASH);
}

function secret(): string | null {
  const s = process.env.SESSION_SECRET ?? "";
  return s.length >= MIN_SECRET_LENGTH ? s : null;
}

async function sign(payload: string, key: string): Promise<string> {
  const k = await crypto.subtle.importKey("raw", enc.encode(key), { name: "HMAC", hash: "SHA-256" }, false, [
    "sign",
  ]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", k, enc.encode(payload)));
  return Array.from(mac, (b) => b.toString(16).padStart(2, "0")).join("");
}

function equal(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

export async function createSession(user: string, now = Date.now()): Promise<string | null> {
  const key = secret();
  if (!key) return null;
  const payload = `${encodeURIComponent(user)}.${Math.floor(now / 1000) + SESSION_TTL_S}`;
  return `${payload}.${await sign(payload, key)}`;
}

export async function verifySession(token: string | undefined, now = Date.now()): Promise<boolean> {
  const key = secret();
  if (!token || !key) return false;
  const i = token.lastIndexOf(".");
  if (i < 0) return false;
  const payload = token.slice(0, i);
  if (!equal(token.slice(i + 1), await sign(payload, key))) return false;
  const expires = Number(payload.slice(payload.lastIndexOf(".") + 1));
  return Number.isFinite(expires) && expires * 1000 > now;
}
