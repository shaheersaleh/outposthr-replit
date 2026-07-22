import { existsSync, copyFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const backendDir = join(repoRoot, "backend");
const dbDir = join(repoRoot, "db");
const venvDir = join(backendDir, ".venv");
const isWindows = process.platform === "win32";
const venvPython = join(
  venvDir,
  isWindows ? "Scripts\\python.exe" : "bin/python",
);

function run(command, args, options = {}) {
  const result = spawnSync(command, args, {
    cwd: options.cwd ?? repoRoot,
    env: { ...process.env, ...options.env },
    shell: false,
    stdio: "inherit",
  });

  if (result.error) {
    throw result.error;
  }
  if (result.status !== 0) {
    process.exit(result.status ?? 1);
  }
}

function canRun(command, args = ["--version"]) {
  const result = spawnSync(command, args, { shell: false, stdio: "ignore" });
  return !result.error && result.status === 0;
}

function sleep(milliseconds) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, milliseconds);
}

function findPython() {
  const candidates = process.env.PYTHON
    ? [process.env.PYTHON]
    : isWindows
      ? ["py", "python"]
      : ["python3", "python"];

  for (const candidate of candidates) {
    const args = candidate === "py" ? ["-3", "--version"] : ["--version"];
    const result = spawnSync(candidate, args, { shell: false, stdio: "ignore" });
    if (result.status === 0) {
      return {
        command: candidate,
        argsPrefix: candidate === "py" ? ["-3"] : [],
      };
    }
  }

  throw new Error("Python 3.10+ was not found. Set PYTHON to a Python executable.");
}

function ensureEnvFile(directory) {
  const envPath = join(directory, ".env");
  if (!existsSync(envPath)) {
    copyFileSync(join(directory, ".env.example"), envPath);
    console.log(`Created ${envPath}`);
  }
}

function ensureBackendVenv() {
  let shouldInstall = process.env.BACKEND_INSTALL === "1";

  if (!existsSync(venvPython)) {
    const python = findPython();
    run(python.command, [...python.argsPrefix, "-m", "venv", venvDir]);
    shouldInstall = true;
  }

  if (!shouldInstall) {
    const result = spawnSync(
      venvPython,
      ["-c", "import app, outpost_db, fastapi, psycopg, pypdfium2"],
      {
        cwd: repoRoot,
        shell: false,
        stdio: "ignore",
      },
    );
    shouldInstall = result.status !== 0;
  }

  if (shouldInstall) {
    run(venvPython, ["-m", "pip", "install", "-e", backendDir, "-e", dbDir]);
  }
}

function startPostgres() {
  if (process.env.OUTPOSTHR_USE_DATABASE !== "1") {
    console.log("Skipping Docker/Postgres because OUTPOSTHR_USE_DATABASE is not 1.");
    return;
  }

  if (!canRun("docker")) {
    throw new Error(
      "Docker was not found on PATH. Install/start Docker Desktop, or start PostgreSQL yourself and run with OUTPOST_SKIP_DOCKER=1.",
    );
  }

  const dockerArgs = ["compose", "--env-file", ".env", "up", "-d"];
  const result = spawnSync("docker", dockerArgs, {
    cwd: dbDir,
    shell: false,
    stdio: "inherit",
  });

  if (result.error) {
    throw result.error;
  }
  if (result.status !== 0) {
    process.exit(result.status ?? 1);
  }

  waitForPostgresContainer();
}

function waitForPostgresContainer() {
  const containerName = "db-postgres-1";

  for (let attempt = 1; attempt <= 30; attempt += 1) {
    const result = spawnSync(
      "docker",
      ["inspect", "--format={{.State.Health.Status}}", containerName],
      {
        cwd: dbDir,
        shell: false,
        encoding: "utf8",
      },
    );

    if (result.status === 0 && result.stdout.trim() === "healthy") {
      return;
    }

    sleep(1000);
  }

  throw new Error(`PostgreSQL container ${containerName} did not become healthy.`);
}

ensureEnvFile(backendDir);
ensureBackendVenv();
if (process.env.OUTPOSTHR_USE_DATABASE === "1") {
  ensureEnvFile(dbDir);
  startPostgres();
  run(venvPython, ["-m", "outpost_db.migrate"], { cwd: dbDir });
}
run(venvPython, ["-m", "app.run"], { cwd: backendDir });
