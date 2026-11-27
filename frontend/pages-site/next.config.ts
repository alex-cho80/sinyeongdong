import type { NextConfig } from "next";

/**
 * GitHub Pages static export of the PUBLIC page only (`npm run build:pages` in frontend/, docs/21).
 *
 * A separate Next project: its app/ holds only layout.tsx + page.tsx, so admin pages, /api rewrites
 * and robots.ts of the main app can never be part of the export. Components and lib are shared with
 * the main app (externalDir). No headers()/rewrites(): a static host cannot run them; the CSP is a
 * <meta> in the layout.
 */
const basePath = process.env.PAGES_BASE_PATH ?? "/sinyeongdong";
if (basePath !== "" && !/^\/[A-Za-z0-9._-]+$/.test(basePath)) {
  throw new Error("PAGES_BASE_PATH must be empty or one path segment like /sinyeongdong");
}

const config: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  output: "export",
  basePath,
  trailingSlash: true,
  images: { unoptimized: true },
  productionBrowserSourceMaps: false,
  experimental: { externalDir: true },
  // the e2e inspection hook is compiled out; the data path follows the basePath
  env: { NEXT_PUBLIC_E2E: "", NEXT_PUBLIC_PAGES_BASE_PATH: basePath },
};

export default config;
