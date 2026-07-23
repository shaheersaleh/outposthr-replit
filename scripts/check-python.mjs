import { spawnSync } from "node:child_process";

const candidates = process.platform === "win32"
  ? [
      { command: "py", argsPrefix: ["-3"] },
      { command: "python", argsPrefix: [] },
    ]
  : [
      { command: "python3", argsPrefix: [] },
      { command: "python", argsPrefix: [] },
    ];

for (const candidate of candidates) {
  const probe = spawnSync(candidate.command, [...candidate.argsPrefix, "--version"], {
    shell: false,
    stdio: "ignore",
  });
  if (probe.status !== 0) continue;

  const result = spawnSync(
    candidate.command,
    [...candidate.argsPrefix, "-m", "compileall", "-q", "backend/app", "db/outpost_db"],
    { shell: false, stdio: "inherit" },
  );
  process.exit(result.status ?? 1);
}

console.error("Python 3 was not found. Set PYTHON or install Python 3.10+.");
process.exit(1);
