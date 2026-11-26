#!/usr/bin/env node
// Scans a finished `next build` output (./.next) for security regressions.
//
//   node scripts/security-scan-build.mjs prod              # production build checks
//   node scripts/security-scan-build.mjs e2e-control       # build made WITH NEXT_PUBLIC_E2E=1:
//                                                          # the hook MUST be found (proves the scan works)
//
// Sentinel secrets are passed in the SENTINELS env var (comma separated); they were set as
// server-side environment variables during the build and must not reach browser-visible output.
import fs from "node:fs";
import path from "node:path";

const mode = process.argv[2] ?? "prod";
const NEXT = path.resolve(process.cwd(), ".next");
const E2E_MARKERS = ["__gisTest", "NEXT_PUBLIC_E2E"];
const sentinels = (process.env.SENTINELS ?? "").split(",").filter(Boolean);

function* walk(dir) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) {
      if (e.name === "cache") continue; // webpack/swc build cache, never served
      yield* walk(p);
    } else yield p;
  }
}

const results = [];
let failed = false;
const check = (name, ok, detail = "") => {
  results.push({ name, ok, detail });
  if (!ok) failed = true;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  -- " + detail : ""}`);
};
const info = (name, detail) => console.log(`INFO  ${name}  -- ${detail}`);

if (!fs.existsSync(NEXT)) {
  console.error("no .next directory: run `next build` first");
  process.exit(2);
}
const all = [...walk(NEXT)];
const staticFiles = all.filter((f) => f.includes(`${path.sep}.next${path.sep}static${path.sep}`));
const textOf = (f) => fs.readFileSync(f, "utf8");
const jsOf = (files) => files.filter((f) => /\.(js|mjs|cjs)$/.test(f));

if (mode === "e2e-control") {
  const hits = jsOf(staticFiles).filter((f) => E2E_MARKERS.some((m) => textOf(f).includes(m)));
  check("control: the e2e hook IS present in a build made with NEXT_PUBLIC_E2E=1", hits.length > 0,
    `${hits.length} chunk(s)`);
  process.exit(failed ? 1 : 0);
}

// (a) the e2e inspection hook must not exist in the production bundle
check("static chunks scanned", jsOf(staticFiles).length > 5, `${jsOf(staticFiles).length} js files`);
for (const m of E2E_MARKERS) {
  const hits = jsOf(all).filter((f) => textOf(f).includes(m));
  check(`no '${m}' in any built JS (client or server)`, hits.length === 0,
    hits.slice(0, 3).map((f) => path.relative(NEXT, f)).join(", "));
}

// (b) CSP baked into the production routes manifest
const manifest = JSON.parse(textOf(path.join(NEXT, "routes-manifest.json")));
const csp = (manifest.headers ?? [])
  .flatMap((h) => h.headers ?? [])
  .filter((h) => h.key.toLowerCase() === "content-security-policy")
  .map((h) => h.value);
check("routes-manifest carries a Content-Security-Policy", csp.length > 0);
for (const v of csp) {
  check("CSP has no 'unsafe-eval'", !/unsafe-eval/.test(v));
  check("CSP has no ws:/wss: sources", !/\bwss?:/.test(v));
  check("CSP has frame-ancestors 'none'", /frame-ancestors 'none'/.test(v));
  check("CSP has no wildcard or external origin", !/\*|https?:\/\//.test(v));
}

// (c) source maps must not ship
const maps = all.filter((f) => f.endsWith(".map"));
const clientMaps = maps.filter((f) => staticFiles.includes(f));
check("no browser source maps (.next/static/**/*.map)", clientMaps.length === 0, `${clientMaps.length}`);
info("server-side source maps", `${maps.length - clientMaps.length} (not browser-visible)`);
const refs = jsOf(staticFiles).filter((f) => /\/\/# sourceMappingURL=/.test(textOf(f)));
check("no sourceMappingURL comments in browser chunks", refs.length === 0, `${refs.length}`);

// (d) server env sentinels must not appear in anything the browser can fetch
check("sentinels configured for this run", sentinels.length > 0, sentinels.map((s) => s.slice(0, 12) + "...").join(" "));
const browserVisible = [
  ...staticFiles,
  ...all.filter((f) => /server[\\/]app[\\/].*\.(html|rsc|body)$/.test(f)),
  ...all.filter((f) => /server[\\/]pages[\\/].*\.html$/.test(f)),
];
for (const s of sentinels) {
  const hits = browserVisible.filter((f) => textOf(f).includes(s));
  check(`sentinel ${s.slice(0, 12)}... absent from browser-visible output`, hits.length === 0,
    hits.slice(0, 3).map((f) => path.relative(NEXT, f)).join(", "));
  const anywhere = all.filter((f) => {
    try {
      return textOf(f).includes(s);
    } catch {
      return false;
    }
  });
  info(`sentinel ${s.slice(0, 12)}... on server disk only`, anywhere.map((f) => path.relative(NEXT, f)).join(", ") || "nowhere");
}
check("browser-visible files scanned", browserVisible.length > 10, `${browserVisible.length}`);

// (e) no NEXT_PUBLIC_ value looks secret
const pub = new Set();
for (const f of jsOf(staticFiles)) for (const m of textOf(f).matchAll(/NEXT_PUBLIC_[A-Z0-9_]+/g)) pub.add(m[0]);
// NEXT_PUBLIC_SITE_TITLE is a documented public, non-secret label (runtime lookup of an unset variable);
// NEXT_PUBLIC_E2E must be fully inlined away (checked above). Any other name is new and must be reviewed.
const unexpected = [...pub].filter((n) => n !== "NEXT_PUBLIC_SITE_TITLE");
check("no unexpected NEXT_PUBLIC_* name in browser chunks", unexpected.length === 0, unexpected.join(","));

console.log(`\n${results.filter((r) => r.ok).length}/${results.length} checks passed`);
process.exit(failed ? 1 : 0);
