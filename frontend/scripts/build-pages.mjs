#!/usr/bin/env node
// `npm run build:pages`: static export of the PUBLIC page for GitHub Pages (docs/21).
//   1. `next build` in pages-site/ (output: "export", basePath PAGES_BASE_PATH, default /sinyeongdong)
//   2. copy the self-hosted fonts (public/fonts) next to it and add .nojekyll
//   3. scripts/check-pages-export.mjs: only the public page, no admin/api, no data file, CSP meta
// Output: frontend/pages-site/out (deployed by .github/workflows/pages.yml). No network, no secrets.
import { spawnSync } from "node:child_process";
import { cpSync, existsSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const front = join(dirname(fileURLToPath(import.meta.url)), "..");
const site = join(front, "pages-site");
const out = join(site, "out");
const next = join(front, "node_modules", ".bin", "next");

function run(cmd, args, cwd) {
  const r = spawnSync(cmd, args, { cwd, stdio: "inherit", env: { ...process.env, NODE_ENV: "production", NEXT_TELEMETRY_DISABLED: "1" } });
  if (r.status !== 0) process.exit(r.status ?? 1);
}

rmSync(out, { recursive: true, force: true });
run(next, ["build"], site);
if (!existsSync(join(out, "index.html"))) {
  console.error("build:pages: pages-site/out/index.html missing");
  process.exit(1);
}
cpSync(join(front, "public", "fonts"), join(out, "fonts"), { recursive: true });
writeFileSync(join(out, ".nojekyll"), "");
run(process.execPath, [join(front, "scripts", "check-pages-export.mjs"), out], front);
