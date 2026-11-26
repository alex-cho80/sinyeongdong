import Link from "next/link";
import { PlaceholderPage } from "@/components/PlaceholderPage";

export const metadata = { title: "건축물 관리" };

export default function Page() {
  return (
    <div className="space-y-6">
      <PlaceholderPage title="건축물 관리" />
      <Link
        href="/admin/buildings/housing"
        className="block max-w-xl rounded-lg border border-border bg-surface p-4 shadow-sm hover:bg-muted"
      >
        <span className="font-semibold text-primary">건물 유형 확정</span>
        <span className="mt-1 block text-sm text-muted-foreground">
          유형이 확정되지 않은 건축물을 확인하고 유형을 정합니다. 확정해야 주민 화면 통계에 반영됩니다.
        </span>
      </Link>
    </div>
  );
}
