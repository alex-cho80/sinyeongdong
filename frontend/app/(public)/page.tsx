import type { Metadata } from "next";
import { PublicDashboard } from "@/components/public/PublicDashboard";

// private shared link: never indexed (also set globally in the root layout)
export const metadata: Metadata = {
  title: "동의현황 (주민 조회 전용)",
  robots: { index: false, follow: false },
};

export default function PublicHome() {
  return <PublicDashboard />;
}
