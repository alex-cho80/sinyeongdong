// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";

type Header = { key: string; value: string };

async function headersFor(nodeEnv: string) {
  vi.resetModules();
  vi.stubEnv("NODE_ENV", nodeEnv);
  const mod = await import("../next.config");
  const cfg = mod.default;
  const rules = await cfg.headers!();
  const all = rules.find((r) => r.source === "/:path*")!;
  const map = Object.fromEntries((all.headers as Header[]).map((h) => [h.key.toLowerCase(), h.value]));
  return { cfg, rules, map, csp: map["content-security-policy"]! };
}

afterEach(() => vi.unstubAllEnvs());

describe("production security headers (next.config.ts)", () => {
  it("CSP has no unsafe-eval and no websocket origins in production", async () => {
    const { csp } = await headersFor("production");
    expect(csp).not.toMatch(/unsafe-eval/);
    expect(csp).not.toMatch(/\bwss?:/);
    expect(csp).not.toMatch(/\*/); // no wildcard source anywhere
    expect(csp).not.toMatch(/https?:\/\//); // same-origin only: no external origin
  });

  it("CSP blocks framing, plugins, base-uri and cross-origin form posts", async () => {
    const { csp } = await headersFor("production");
    const d = Object.fromEntries(csp.split(";").map((s) => s.trim().split(/\s+/)).map(([k, ...v]) => [k, v.join(" ")]));
    expect(d["default-src"]).toBe("'self'");
    expect(d["frame-ancestors"]).toBe("'none'");
    expect(d["object-src"]).toBe("'none'");
    expect(d["base-uri"]).toBe("'self'");
    expect(d["form-action"]).toBe("'self'");
    expect(d["connect-src"]).toBe("'self'");
    expect(d["img-src"]).not.toMatch(/https?:/);
    expect(d["script-src"]).toBe("'self' 'unsafe-inline'"); // documented limitation: no nonce yet
  });

  it("dev CSP is the only one that relaxes eval/ws (and is never the production one)", async () => {
    const dev = await headersFor("development");
    const prod = await headersFor("production");
    expect(dev.csp).toMatch(/unsafe-eval/);
    expect(prod.csp).not.toBe(dev.csp);
  });

  it("other security headers are present on every path", async () => {
    const { map } = await headersFor("production");
    expect(map["x-content-type-options"]).toBe("nosniff");
    expect(map["x-frame-options"]).toBe("DENY");
    expect(map["referrer-policy"]).toBe("same-origin");
    expect(map["permissions-policy"]).toMatch(/camera=\(\)/);
    expect(map["permissions-policy"]).toMatch(/geolocation=\(\)/);
  });

  it("no CORS headers are configured and X-Powered-By is off", async () => {
    const { cfg, rules } = await headersFor("production");
    const keys = rules.flatMap((r) => (r.headers as Header[]).map((h) => h.key.toLowerCase()));
    expect(keys.filter((k) => k.startsWith("access-control-"))).toEqual([]);
    expect(cfg.poweredByHeader).toBe(false);
  });

  it("admin area is noindex", async () => {
    const { rules } = await headersFor("production");
    const admin = rules.find((r) => r.source === "/admin/:path*")!;
    expect((admin.headers as Header[]).some((h) => /noindex/.test(h.value))).toBe(true);
  });

  it("BACKEND_URL stays server-side: only used in rewrites, never exposed through `env`", async () => {
    vi.stubEnv("BACKEND_URL", "http://sentinel-backend.invalid:9");
    const { cfg } = await headersFor("production");
    // the only inlined value is the (non-secret) e2e switch; BACKEND_URL & co are never inlined
    expect(Object.keys(cfg.env ?? {})).toEqual(["NEXT_PUBLIC_E2E"]);
    expect(JSON.stringify(cfg.env)).not.toMatch(/sentinel/);
    const rewrites = (await cfg.rewrites!()) as { source: string; destination: string }[];
    expect(rewrites).toEqual([{ source: "/api/:path*", destination: "http://sentinel-backend.invalid:9/api/:path*" }]);
    expect(JSON.stringify(cfg.publicRuntimeConfig ?? {})).not.toMatch(/sentinel/);
  });
});
