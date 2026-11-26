"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ConsentSummaryStrip } from "@/components/admin/ConsentSummaryStrip";
import { ConsentTable } from "@/components/admin/ConsentTable";
import { SupersededPanel } from "@/components/admin/SupersededPanel";
import { applyDeltas, capabilitiesFor, roleHint, useConsentSummary, useSetConsent, useSuperseded } from "@/lib/consents";
import { ROLE_LABELS, useSession } from "@/lib/session";
import { cn } from "@/lib/utils";

type Tab = "list" | "superseded";

/** 동의 대상자 관리: live summary + inline-editable list + the superseded (re-review) list. */
export function ConsentsView() {
  const { user } = useSession();
  const caps = capabilitiesFor(user?.role);
  const summary = useConsentSummary();
  const superseded = useSuperseded();
  const editor = useSetConsent();
  const [tab, setTab] = useState<Tab>("list");
  const shown = useMemo(() => applyDeltas(summary.data, editor.pendingDeltas), [summary.data, editor.pendingDeltas]);
  const staleCount = (superseded.data?.total ?? 0) + (superseded.data?.reactivated?.length ?? 0);

  const tabs: { id: Tab; label: string }[] = [
    { id: "list", label: "동의 대상자 목록" },
    { id: "superseded", label: `재검토 필요 (대체된 대상)${staleCount > 0 ? ` ${staleCount}건` : ""}` },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">동의 대상자 관리</h1>
        <Link href="/admin/reports/history" className="text-sm font-medium text-primary underline-offset-4 hover:underline">
          변경 이력 보기
        </Link>
      </div>

      <ConsentSummaryStrip summary={shown} loading={summary.isLoading} syncing={editor.busy.size > 0} />

      <p className="text-sm text-muted-foreground">
        {user ? roleHint(ROLE_LABELS[user.role], caps) : "현재 권한을 확인하는 중입니다."}
      </p>

      {/* the only live region of the screen: short "저장됨" / "저장 실패" announcements */}
      <div role="status" aria-live="polite" className="sr-only">
        <span key={editor.announcement.n}>{editor.announcement.text}</span>
      </div>

      <div role="tablist" aria-label="보기 선택" className="flex gap-1 border-b border-border">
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
              "-mb-px border-b-2 px-4 py-2 text-sm font-medium",
              tab === t.id ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "list" ? <ConsentTable caps={caps} editor={editor} /> : <SupersededPanel />}
      </div>
    </div>
  );
}
