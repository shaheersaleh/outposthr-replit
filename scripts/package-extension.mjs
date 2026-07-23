import { cp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const repositoryRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const outputDir = resolve(repositoryRoot, "output/extension");
const apiBase = process.env.OUTPOSTHR_EXTENSION_API_BASE || "";

await rm(outputDir, { recursive: true, force: true });
await mkdir(outputDir, { recursive: true });
await cp(resolve(repositoryRoot, "extension"), outputDir, { recursive: true });

if (apiBase) {
  const backgroundPath = resolve(outputDir, "background.js");
  const source = await readFile(backgroundPath, "utf8");
  await writeFile(
    backgroundPath,
    source.replace(
      'const DEFAULT_API_BASE = "http://localhost:4000";',
      `const DEFAULT_API_BASE = ${JSON.stringify(apiBase.replace(/\/+$/, ""))};`,
    ),
  );
}

console.log(`Extension package folder created at ${outputDir}`);
if (apiBase) console.log(`Default API base: ${apiBase.replace(/\/+$/, "")}`);
