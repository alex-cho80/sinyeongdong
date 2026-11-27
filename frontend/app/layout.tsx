import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Providers } from "@/components/Providers";
import "./globals.css";
// absolute /fonts/ URLs: the GitHub Pages export (app/layout.export.tsx) declares its own, under its basePath
import "./fonts.css";

export const metadata: Metadata = {
  title: { default: "신영동 동의현황 관리", template: "%s | 신영동 동의현황 관리" },
  description: "신영동 너와나우리마을 주거환경개선지구 해제 동의현황 관리 시스템",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko">
      <body className="min-h-screen font-sans">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
