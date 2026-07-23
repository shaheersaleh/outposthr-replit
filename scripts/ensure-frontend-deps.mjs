import { existsSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const frontendDir = join(repoRoot, "frontend");
const isWindows = process.platform === "win32";
const npmCommand = "npm";

function installedVersion(packageName) {
  const packagePath = join(frontendDir, "node_modules", packageName, "package.json");
  if (!existsSync(packagePath)) return "";
  try {
    return JSON.parse(readFileSync(packagePath, "utf8")).version || "";
  } catch {
    return "";
  }
}

const required = {
  next: "16.2.6",
  "pdfjs-dist": "6.1.200",
  react: "19.2.6",
  "react-dom": "19.2.6",
};

const missing = Object.entries(required).filter(
  ([packageName, version]) => installedVersion(packageName) !== version,
);

if (missing.length) {
  console.log(
    `Installing frontend dependencies (${missing.map(([name]) => name).join(", ")})...`,
  );
  const result = spawnSync(npmCommand, ["install"], {
    cwd: frontendDir,
    shell: isWindows,
    stdio: "inherit",
  });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status ?? 1);
}
