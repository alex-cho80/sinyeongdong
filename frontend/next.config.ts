import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV !== "production";

/**
 * Content-Security-Policy.
 * - script-src needs 'unsafe-inline' because Next.js emits inline hydration
 *   scripts; a nonce-based policy needs middleware + dynamic rendering and is
 *   a later hardening step.
 * - DEV ONLY relaxations: 'unsafe-eval' (React dev tooling / HMR source maps)
 *   and ws:/wss: in connect-src (HMR websocket). Production omits both.
 * - worker-src blob: is for MapLibre's web worker (the map loads no remote tiles/fonts/sprites).
 * - Same-origin only for everything else; the SPA never talks to the backend
 *   directly (it goes through the /api rewrite below), so no external origins.
 */
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  // MapLibre runs its tile/geojson workers from a blob: URL; still no remote origin anywhere
  "worker-src 'self' blob:",
  `connect-src 'self'${isDev ? " ws: wss:" : ""}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "same-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()" },
  { key: "Content-Security-Policy", value: csp },
];

// The /api/* rewrite proxy aborts upstream requests after 30 s by default, but a district sync may
// legitimately run up to 1800 s (backend deadline). Server-side setting, not secret.
const proxyTimeoutMs = Number(process.env.NEXT_PROXY_TIMEOUT_MS ?? 1_800_000);

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  experimental: { proxyTimeout: Number.isFinite(proxyTimeoutMs) && proxyTimeoutMs > 0 ? proxyTimeoutMs : 1_800_000 },
  // Inline the e2e switch at build time. Without this Next leaves `process.env.NEXT_PUBLIC_E2E`
  // as a runtime lookup when the variable is unset, which keeps the e2e inspection hook
  // (window.__gisTest) as dead-but-shipped code in the production bundle. With a constant the
  // minifier removes the hook entirely (verified by scripts/security-scan-build.mjs).
  env: { NEXT_PUBLIC_E2E: process.env.NEXT_PUBLIC_E2E ?? "" },
  async headers() {
    return [
      { source: "/:path*", headers: securityHeaders },
      // belt and braces next to robots.txt: the admin area is never indexed
      { source: "/admin/:path*", headers: [{ key: "X-Robots-Tag", value: "noindex, nofollow" }] },
    ];
  },
  async rewrites() {
    // Server-side only (never NEXT_PUBLIC_): the browser only ever sees :3000.
    const backend = process.env.BACKEND_URL ?? "http://backend:8000";
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
