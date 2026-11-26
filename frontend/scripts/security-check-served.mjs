#!/usr/bin/env node
// Black-box checks against a running `next start` (production server).
//   node scripts/security-check-served.mjs http://localhost:3999
// SENTINELS (comma separated) must not appear in any served page or asset.
const base = process.argv[2] ?? "http://localhost:3000";
const sentinels = (process.env.SENTINELS ?? "").split(",").filter(Boolean);
let failed = false;
const check = (name, ok, detail = "") => {
  if (!ok) failed = true;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  -- " + detail : ""}`);
};

const pages = ["/", "/admin/login", "/admin/consents", "/robots.txt", "/does-not-exist"];
const assets = new Set();
for (const p of pages) {
  const r = await fetch(base + p, { redirect: "manual" });
  const h = (k) => r.headers.get(k) ?? "";
  const body = await r.text();
  const csp = h("content-security-policy");
  check(`${p} (${r.status}) has CSP`, csp.length > 0);
  check(`${p} CSP: no unsafe-eval, no ws:`, !/unsafe-eval/.test(csp) && !/\bwss?:/.test(csp), csp.slice(0, 80));
  check(`${p} CSP: frame-ancestors 'none'`, /frame-ancestors 'none'/.test(csp));
  check(`${p} nosniff + X-Frame-Options DENY`, h("x-content-type-options") === "nosniff" && h("x-frame-options") === "DENY");
  check(`${p} no X-Powered-By`, !r.headers.has("x-powered-by"));
  check(`${p} no CORS headers`, ![...r.headers.keys()].some((k) => k.startsWith("access-control-")));
  for (const s of sentinels) check(`${p} body free of sentinel ${s.slice(0, 10)}...`, !body.includes(s));
  check(`${p} body has no e2e hook`, !/__gisTest|NEXT_PUBLIC_E2E/.test(body));
  for (const m of body.matchAll(/\/_next\/static\/[^"'\s)\\]+\.js/g)) assets.add(m[0]);
}
check("discovered static chunks to fetch", assets.size > 3, `${assets.size}`);
for (const a of assets) {
  const r = await fetch(base + a);
  const body = await r.text();
  for (const s of sentinels) if (body.includes(s)) check(`asset ${a} free of sentinel`, false);
  if (/__gisTest|NEXT_PUBLIC_E2E/.test(body)) check(`asset ${a} has no e2e hook`, false);
  const map = await fetch(base + a + ".map");
  if (map.status === 200) check(`asset ${a}.map must not be served`, false);
}
check("assets free of sentinels, e2e hook and source maps", !failed);
// the API proxy must not add permissive CORS either (backend is down in this check; headers still apply)
const api = await fetch(base + "/api/health", { headers: { Origin: "https://evil.example" } });
check("proxied /api/* has no Access-Control-Allow-Origin", !api.headers.has("access-control-allow-origin"));
check("proxied /api/health reached the stub backend (rewrite works)", api.status === 200);
// C3: server.mjs APPENDS the real peer to X-Forwarded-For before the rewrite proxy, so the
// backend (trusting only this server) sees the browser address; a client-supplied value stays
// on the left where uvicorn ignores it. The stub backend echoes the header it received.
const xffBody = await (await fetch(base + "/api/echo-xff", { headers: { "X-Forwarded-For": "6.6.6.6" } })).json().catch(() => ({}));
const parts = String(xffBody.xff ?? "").split(",").map((s) => s.trim());
check("proxy appends the real peer to X-Forwarded-For", parts.length === 2 && parts[0] === "6.6.6.6" && /^(127\.0\.0\.1|::1)$/.test(parts[1]), String(xffBody.xff));
const plain = await (await fetch(base + "/api/echo-xff")).json().catch(() => ({}));
check("proxy sets X-Forwarded-For to the peer when the client sent none", /^(127\.0\.0\.1|::1)$/.test(String(plain.xff)), String(plain.xff));
// Next does NOT add its header set to proxied (rewritten) API responses: the API's own security headers
// (backend SecurityHeaders middleware, covered by pytest) are what the browser sees for /api/*.
console.log(`INFO  proxied /api/* response headers added by Next: csp=${api.headers.has("content-security-policy")} nosniff=${api.headers.has("x-content-type-options")}`);
process.exit(failed ? 1 : 0);
