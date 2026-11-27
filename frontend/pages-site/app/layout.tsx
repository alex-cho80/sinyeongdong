import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Providers } from "@/components/Providers";
import "../../app/globals.css";

/**
 * Root layout of the GitHub Pages static export ONLY (`npm run build:pages`, docs/21).
 *
 * `pages-site/` is its own Next project whose app/ holds just this layout and page.tsx, so no
 * admin route, /api route or robots.ts can ever be exported; it reuses ../components and ../lib.
 *
 * GitHub Pages cannot send response headers, so the CSP is a <meta> (frame-ancestors cannot be
 * set this way). Same-origin only: the page fetches nothing but its own summary.json.
 */
const BASE = process.env.NEXT_PUBLIC_PAGES_BASE_PATH ?? "";

const CSP = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "font-src 'self'",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'none'",
].join("; ");

// fonts under the basePath (app/fonts.css uses absolute /fonts/ URLs for the app itself). A plain
// text child with no quote, '<' or '&' (nothing for React to escape; no innerHTML sink).
const FONTS = [
  [400, "Regular"],
  [600, "SemiBold"],
  [700, "Bold"],
]
  .map(
    ([w, n]) =>
      `@font-face{font-family:Pretendard;font-weight:${w};font-style:normal;font-display:swap;` +
      `src:url(${BASE}/fonts/pretendard/Pretendard-${n}.subset.woff2)}`,
  )
  .join("");

export const metadata: Metadata = {
  title: "동의현황 (주민 조회 전용)",
  description: "신영동 너와나우리마을 주거환경개선지구 해제 동의현황 (집계만 공개)",
  robots: { index: false, follow: false },
  referrer: "same-origin",
};

export default function PagesRootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko">
      <head>
        <meta httpEquiv="Content-Security-Policy" content={CSP} />
        <style>{FONTS}</style>
      </head>
      <body className="min-h-screen font-sans">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
