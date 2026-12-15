// Usage: node scripts/hash-password.mjs '<password>'  -> value for WEB_PASSWORD_HASH
import { randomBytes, scryptSync } from "node:crypto";

const password = process.argv[2];
if (!password) {
  console.error("usage: node scripts/hash-password.mjs '<password>'");
  process.exit(1);
}
const salt = randomBytes(16);
console.log(`scrypt$${salt.toString("hex")}$${scryptSync(password, salt, 64).toString("hex")}`);
