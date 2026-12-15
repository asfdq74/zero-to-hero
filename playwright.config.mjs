import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, devices } from "@playwright/test";

const rootDir = path.dirname(fileURLToPath(import.meta.url));
const backendDir = path.join(rootDir, "backend");
const backendPort = process.env.E2E_BACKEND_PORT || "8010";
const frontendPort = process.env.E2E_FRONTEND_PORT || "3010";
const backendBaseUrl = `http://127.0.0.1:${backendPort}`;
const frontendBaseUrl = `http://127.0.0.1:${frontendPort}`;
const databaseUrl =
  process.env.E2E_DATABASE_URL ||
  "postgresql://postgres:postgres@127.0.0.1:5432/textlab_e2e";
const backendPython =
  process.env.E2E_PYTHON ||
  (process.platform === "win32"
    ? path.join(backendDir, ".venv", "Scripts", "python.exe")
    : "python");
const browserChannel =
  process.env.PLAYWRIGHT_CHANNEL || (process.platform === "win32" ? "chrome" : undefined);

export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: "**/*.spec.mjs",
  fullyParallel: false,
  workers: 1,
  timeout: 45_000,
  expect: { timeout: 12_000 },
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"]],
  outputDir: "output/playwright",
  preserveOutput: "failures-only",
  globalSetup: "./tests/e2e/global-setup.mjs",
  use: {
    baseURL: frontendBaseUrl,
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        ...(browserChannel ? { channel: browserChannel } : {}),
      },
    },
  ],
  webServer: [
    {
      command: `"${backendPython}" -m alembic upgrade head && "${backendPython}" -m uvicorn main:app --host 127.0.0.1 --port ${backendPort}`,
      cwd: backendDir,
      url: `${backendBaseUrl}/api/health/ready`,
      timeout: 120_000,
      reuseExistingServer: false,
      env: {
        ...process.env,
        DATABASE_URL: databaseUrl,
        ALLOWED_ORIGINS: frontendBaseUrl,
        COOKIE_SECURE: "false",
        WORKER_INPROCESS: "true",
        WORKER_POLL_SECONDS: "0.05",
        WORKER_MAINTENANCE_SECONDS: "3600",
        WORKER_MAX_ATTEMPTS: "2",
        PYTHONIOENCODING: "utf-8",
      },
    },
    {
      command: `npm run dev -- --hostname 127.0.0.1 --port ${frontendPort}`,
      cwd: rootDir,
      url: frontendBaseUrl,
      timeout: 120_000,
      reuseExistingServer: false,
      env: {
        ...process.env,
        NEXT_PUBLIC_API_BASE_URL: backendBaseUrl,
        NEXT_TELEMETRY_DISABLED: "1",
      },
    },
  ],
});
