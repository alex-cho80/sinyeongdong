"use client";

import Link from "next/link";
import { useState } from "react";
import { ConsentSummaryStrip } from "@/components/admin/ConsentSummaryStrip";
import { ConsentTable } from "@/components/admin/ConsentTable";
import { SupersededPanel } from "@/components/admin/SupersededPanel";
import { capabilitiesFor, roleHint, useConsentSummary, useSetConsent, useSuperseded } from "@/lib/consents";
import { ROLE_LABELS, useSession } from "@/lib/session";
import { cn } from "@/lib/utils";

type Tab = "BUILDING" | "LAND" | "superseded";

/**
 * 동의 대상자 관리 (0012): the two rates, then the units of each population (tabs 건물 / 토지) with
 * one editable row per OWNER — a person's consent is entered once and shows in both tabs — and the
 * legacy re-entry list.
 */
export function ConsentsView() {
  const { user } = useSession();
  const caps = capabilitiesFor(user?.role);
  const summary = useConsentSummary();
  const superseded = useSuperseded();
  const editor = useSetConsent();
  const [tab, setTab] = useState<Tab>("BUILDING");
  const staleCount = superseded.data?.total ?? 0;
  const den = (k: "building" | "land") => summary.data?.[k]?.denominator;

  const tabs: { id: Tab; label: string }[] = [
    { id: "BUILDING", label: `건물 동의 대상${typeof den("building") === "number" ? ` ${den("building")}` : ""}` },
    { id: "LAND", label: `토지 동의 대상${typeof den("land") === "number" ? ` ${den("land")}` : ""}` },
    { id: "superseded", label: `재입력 필요 (이전 방식 기록)${staleCount > 0 ? ` ${staleCount}건` : ""}` },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">동의 대상자 관리</h1>
        <Link href="/admin/reports/history" className="text-sm font-medium text-primary underline-offset-4 hover:underline">
          변경 이력 보기
        </Link>
      </div>

      <ConsentSummaryStrip summary={summary.data} loading={summary.isLoading} syncing={editor.busy.size > 0} />

      <p className="text-sm text-muted-foreground">
        {user ? roleHint(ROLE_LABELS[user.role], caps) : "현재 권한을 확인하는 중입니다."} 동의는 소유자마다 한 번 입력하며, 그 소유자가 건물과
        토지를 함께 가지면 두 동의율에 모두 반영됩니다.
      </p>

      {/* the only live region of the screen: short "저장됨" / "저장 실패" announcements */}
      <div role="status" aria-live="polite" className="sr-only">
        <span key={editor.announcement.n}>{editor.announcement.text}</span>
      </div>

      <div role="tablist" aria-label="보기 선택" className="flex flex-wrap gap-1 border-b border-border">
        {tabs.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            id={`tab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls={`panel-${t.id}`}
            onClick={() => setTab(t.id)}
            className={cn(
              "-mb-px min-h-11 border-b-2 px-4 py-2 text-sm font-medium",
              tab === t.id ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "superseded" ? <SupersededPanel /> : <ConsentTable caps={caps} editor={editor} population={tab} />}
      </div>
    </div>
  );
}
