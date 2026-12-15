import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const backendDir = path.join(rootDir, "backend");

function assertLocalTestDatabase(databaseUrl) {
  if (!databaseUrl) {
    throw new Error("E2E_DATABASE_URL is required. Refusing to run without an isolated test database.");
  }
  const parsed = new URL(databaseUrl);
  const host = parsed.hostname.toLowerCase();
  const databaseName = parsed.pathname.replace(/^\//, "");
  const localHosts = new Set(["127.0.0.1", "localhost", "::1", "[::1]"]);
  if (!localHosts.has(host)) {
    throw new Error(`Refusing non-local E2E database host: ${host}`);
  }
  if (!/(test|e2e)/i.test(databaseName)) {
    throw new Error(`Refusing database "${databaseName}": name must contain test or e2e.`);
  }
}

export default async function globalSetup() {
  const databaseUrl = process.env.E2E_DATABASE_URL;
  assertLocalTestDatabase(databaseUrl);

  const backendPython =
    process.env.E2E_PYTHON ||
    (process.platform === "win32"
      ? path.join(backendDir, ".venv", "Scripts", "python.exe")
      : "python");
  if (backendPython !== "python" && !fs.existsSync(backendPython)) {
    throw new Error(`Backend Python executable not found: ${backendPython}`);
  }

  execFileSync(backendPython, ["-m", "alembic", "upgrade", "head"], {
    cwd: backendDir,
    env: { ...process.env, DATABASE_URL: databaseUrl },
    stdio: "inherit",
  });
}
