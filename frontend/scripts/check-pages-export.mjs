#!/usr/bin/env node
// Checks the GitHub Pages static export (`npm run build:pages`, docs/21) before it is deployed:
// - only the public page is exported (index.html + 404.html), no admin route, no robots.ts output;
// - no file references the admin / auth API or carries the e2e hook;
// - the export never contains a summary.json (the data lives only on the gh-pages branch, written by
//   the backend's "공개 화면 갱신"; a build must never ship stale or test data);
// - no source maps; the page fetches its data relative to the basePath, never from /api.
// Usage: node scripts/check-pages-export.mjs [pages-site/out]
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const root = process.argv[2] ?? "pages-site/out";
const files = [];
(function walk(d) {
  for (const name of readdirSync(d)) {
    const p = join(d, name);
    if (statSync(p).isDirectory()) walk(p);
    else files.push(relative(root, p).split("\\").join("/"));
  }
})(root);

const problems = [];
const html = files.filter((f) => f.endsWith(".html"));
const allowedHtml = new Set(["index.html", "404.html", "404/index.html", "_not-found/index.html"]);
for (const f of html) if (!allowedHtml.has(f)) problems.push(`unexpected page: ${f}`);
if (!files.includes("index.html")) problems.push("index.html missing");
for (const f of files) {
  if (/(^|\/)admin(\/|$)/.test(f)) problems.push(`admin path exported: ${f}`);
  if (/(^|\/)api(\/|$)/.test(f)) problems.push(`api path exported: ${f}`);
  if (f.endsWith(".map")) problems.push(`source map exported: ${f}`);
  if (/summary\.json$/.test(f)) problems.push(`data file in the build (must come from the gh-pages branch): ${f}`);
  if (f === "robots.txt") problems.push("robots.txt from robots.ts exported");
  if (!/^(index\.html|404\.html|404\/index\.html|_not-found\/index\.html|index\.txt|404\/index\.txt|_not-found\/index\.txt|\.nojekyll|_next\/.+|fonts\/pretendard\/(?:[A-Za-z-]+\.subset\.woff2|LICENSE\.txt|README\.md))$/.test(f))
    problems.push(`unexpected file: ${f}`);
}
const FORBIDDEN = [
  ["/api/admin", /\/api\/admin/],
  ["/api/super", /\/api\/super/],
  ["/api/auth", /\/api\/auth/],
  ["e2e hook", /__gisTest/],
];
for (const f of files.filter((x) => /\.(html|js|css|txt|json)$/.test(x))) {
  const text = readFileSync(join(root, f), "utf8");
  for (const [label, re] of FORBIDDEN) if (re.test(text)) problems.push(`${label} referenced in ${f}`);
}
const index = files.includes("index.html") ? readFileSync(join(root, "index.html"), "utf8") : "";
if (!/http-equiv="Content-Security-Policy"/i.test(index)) problems.push("CSP meta missing in index.html");
if (!/noindex/.test(index)) problems.push("robots noindex missing in index.html");
const js = files.filter((f) => f.endsWith(".js")).map((f) => readFileSync(join(root, f), "utf8")).join("\n");
if (!js.includes("/public-data/summary.json")) problems.push("the page does not read public-data/summary.json");

if (problems.length) {
  console.error(`pages export check FAILED (${problems.length}):\n- ${problems.join("\n- ")}`);
  process.exit(1);
}
console.log(`pages export check OK: ${files.length} files, pages: ${html.join(", ")}`);
