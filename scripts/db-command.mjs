import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const backendDir = join(repoRoot, "backend");
const dbDir = join(repoRoot, "db");
const isWindows = process.platform === "win32";
const venvPython = join(backendDir, ".venv", isWindows ? "Scripts\\python.exe" : "bin/python");
const command = process.argv[2];

if (!["migrate", "status"].includes(command)) {
  console.error("Usage: node scripts/db-command.mjs <migrate|status>");
  process.exit(1);
}

if (!existsSync(venvPython)) {
  console.error("backend/.venv was not found. Run npm run dev:backend once to create it.");
  process.exit(1);
}

const result = spawnSync(venvPython, ["-m", `outpost_db.${command}`], {
  cwd: dbDir,
  shell: false,
  stdio: "inherit",
});

if (result.error) throw result.error;
process.exit(result.status ?? 1);
