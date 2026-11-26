#!/usr/bin/env node
// Summarises `npm audit --json` (stdin): counts by severity and one line per advisory.
//   npm audit --omit=dev --json | node scripts/npm-audit-summary.mjs
let raw = "";
for await (const c of process.stdin) raw += c;
const j = JSON.parse(raw);
const v = j.metadata?.vulnerabilities ?? {};
console.log("by severity:", JSON.stringify(v));
console.log("dependencies:", JSON.stringify(j.metadata?.dependencies ?? {}));
for (const [name, e] of Object.entries(j.vulnerabilities ?? {})) {
  const via = (e.via ?? []).map((x) => (typeof x === "string" ? `via ${x}` : `${x.severity} ${x.title} (${x.url})`));
  console.log(`- ${name} [${e.severity}] range=${e.range} direct=${e.isDirect} fix=${JSON.stringify(e.fixAvailable)}`);
  for (const t of via) console.log(`    ${t}`);
}
