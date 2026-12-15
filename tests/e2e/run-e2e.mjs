import { spawnSync } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const playwrightCli = path.join(rootDir, "node_modules", "@playwright", "test", "cli.js");

function findPostgresBin() {
  const candidates = [
    process.env.E2E_POSTGRES_BIN,
    "C:\\Program Files\\PostgreSQL\\16\\bin",
    "C:\\Program Files\\PostgreSQL\\17\\bin",
    "/usr/lib/postgresql/16/bin",
    "/usr/lib/postgresql/17/bin",
  ].filter(Boolean);
  return candidates.find((candidate) =>
    fs.existsSync(path.join(candidate, process.platform === "win32" ? "initdb.exe" : "initdb")),
  );
}

function postgresTool(pgBin, name) {
  return path.join(pgBin, process.platform === "win32" ? `${name}.exe` : name);
}

function runQuiet(command, args, options = {}) {
  const result = spawnSync(command, args, {
    cwd: options.cwd,
    env: options.env,
    stdio: "ignore",
    windowsHide: true,
  });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(`Command failed (${result.status}): ${command} ${args.join(" ")}`);
  }
}

function findFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const port = typeof address === "object" && address ? address.port : null;
      server.close(() => {
        if (port) resolve(port);
        else reject(new Error("Could not allocate a free local port"));
      });
    });
  });
}

function cleanupCluster(pgDir, pgBin) {
  if (!pgDir) return;
  try {
    if (fs.existsSync(path.join(pgDir, "postmaster.pid"))) {
      runQuiet(postgresTool(pgBin, "pg_ctl"), ["-D", pgDir, "stop", "-m", "fast"]);
    }
  } catch {
    // The directory is still removed only after strict path validation below.
  }

  const tempRoot = `${path.resolve(os.tmpdir())}${path.sep}`;
  const resolved = path.resolve(pgDir);
  const safeName = path.basename(resolved).startsWith("textlab-e2e-pg-");
  if (!resolved.startsWith(tempRoot) || !safeName) {
    throw new Error(`Refusing to remove unverified E2E directory: ${resolved}`);
  }
  fs.rmSync(resolved, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
}

function cleanupSuccessfulOutput() {
  const outputDir = path.resolve(rootDir, "output", "playwright");
  const lastRunFile = path.join(outputDir, ".last-run.json");
  if (fs.existsSync(lastRunFile)) {
    fs.rmSync(lastRunFile, { force: true });
  }
  for (const directory of [outputDir, path.dirname(outputDir)]) {
    if (fs.existsSync(directory) && fs.readdirSync(directory).length === 0) {
      fs.rmdirSync(directory);
    }
  }
}

async function main() {
  let pgBin = null;
  let pgDir = null;
  let databaseUrl = process.env.E2E_DATABASE_URL?.trim();

  if (!databaseUrl) {
    pgBin = findPostgresBin();
    if (!pgBin) {
      throw new Error(
        "E2E_DATABASE_URL is not set and local PostgreSQL binaries were not found. Set E2E_POSTGRES_BIN or provide an isolated test database.",
      );
    }
    const port = await findFreePort();
    pgDir = fs.mkdtempSync(path.join(os.tmpdir(), "textlab-e2e-pg-"));
    runQuiet(postgresTool(pgBin, "initdb"), [
      "-D",
      pgDir,
      "-U",
      "postgres",
      "-A",
      "trust",
      "-E",
      "UTF8",
      "--no-locale",
    ]);
    runQuiet(postgresTool(pgBin, "pg_ctl"), [
      "-D",
      pgDir,
      "-o",
      `-p ${port} -h 127.0.0.1`,
      "-l",
      path.join(pgDir, "server.log"),
      "start",
    ]);
    runQuiet(postgresTool(pgBin, "createdb"), [
      "-h",
      "127.0.0.1",
      "-p",
      String(port),
      "-U",
      "postgres",
      "textlab_e2e",
    ]);
    databaseUrl = `postgresql://postgres@127.0.0.1:${port}/textlab_e2e`;
  }

  let exitCode = 1;
  try {
    const result = spawnSync(process.execPath, [playwrightCli, "test", ...process.argv.slice(2)], {
      cwd: rootDir,
      env: {
        ...process.env,
        E2E_DATABASE_URL: databaseUrl,
      },
      stdio: "inherit",
    });
    if (result.error) throw result.error;
    exitCode = result.status ?? 1;
    if (exitCode === 0) cleanupSuccessfulOutput();
  } finally {
    if (pgDir) cleanupCluster(pgDir, pgBin);
  }
  process.exit(exitCode);
}

main().catch((error) => {
  console.error(error.message || error);
  process.exit(1);
});
