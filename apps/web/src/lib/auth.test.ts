import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { clearFailures, isLocked, recordFailure } from "./login-throttle";
import { hashPassword, verifyPassword } from "./password";
import { authEnabled, createSession, SESSION_TTL_S, verifySession } from "./session";

const SECRET = "s".repeat(40);

describe("session", () => {
  beforeEach(() => {
    process.env.SESSION_SECRET = SECRET;
  });
  afterEach(() => {
    delete process.env.SESSION_SECRET;
  });

  it("accepts a fresh token", async () => {
    expect(await verifySession((await createSession("admin"))!)).toBe(true);
  });

  it("rejects a tampered token", async () => {
    const token = (await createSession("admin"))!;
    expect(await verifySession(token.replace("admin", "root"))).toBe(false);
    expect(await verifySession(token.slice(0, -1) + "0")).toBe(false);
  });

  it("rejects an expired token", async () => {
    const token = (await createSession("admin", 0))!;
    expect(await verifySession(token, (SESSION_TTL_S + 1) * 1000)).toBe(false);
  });

  it("rejects missing token and tokens signed with another secret", async () => {
    const token = (await createSession("admin"))!;
    process.env.SESSION_SECRET = "x".repeat(40);
    expect(await verifySession(token)).toBe(false);
    expect(await verifySession(undefined)).toBe(false);
  });

  it("fails closed when the secret is too short", async () => {
    process.env.SESSION_SECRET = "short";
    expect(await createSession("admin")).toBeNull();
    expect(await verifySession("a.9999999999.00")).toBe(false);
  });
});

describe("password", () => {
  it("verifies the right password only", () => {
    const stored = hashPassword("correct horse");
    expect(verifyPassword("correct horse", stored)).toBe(true);
    expect(verifyPassword("wrong", stored)).toBe(false);
  });

  it("rejects malformed hashes", () => {
    expect(verifyPassword("x", "")).toBe(false);
    expect(verifyPassword("x", "plain$a$b")).toBe(false);
  });
});

describe("login throttle", () => {
  it("locks after repeated failures and unlocks after the window", () => {
    for (let i = 0; i < 5; i++) recordFailure("ip", 0);
    expect(isLocked("ip", 1000)).toBe(true);
    expect(isLocked("ip", 16 * 60 * 1000)).toBe(false);
    clearFailures("ip");
  });
});

it("auth is off unless a password hash is configured", () => {
  delete process.env.WEB_PASSWORD_HASH;
  expect(authEnabled()).toBe(false);
});
