"use client";

import { useState } from "react";
import { PoliciesPanel } from "@/components/admin/PoliciesPanel";
import { UsersPanel } from "@/components/admin/UsersPanel";
import { Skeleton } from "@/components/ui/skeleton";
import { hasRole, useSession } from "@/lib/session";
import { cn } from "@/lib/utils";

type Tab = "policies" | "users";
const TABS: { id: Tab; label: string }[] = [
  { id: "policies", label: "산정 정책" },
  { id: "users", label: "사용자 관리" },
];

/** 시스템 설정 (SUPER_ADMIN). Hiding is cosmetic: every call is authorised by the backend. */
export function SettingsView() {
  const { user, isLoading } = useSession();
  const [tab, setTab] = useState<Tab>("policies");

  if (isLoading || !user) return <Skeleton className="h-40 w-full" />;
  if (!hasRole(user, "SUPER_ADMIN")) {
    return (
      <section aria-labelledby="settings-h" className="space-y-2">
        <h1 id="settings-h" className="text-2xl font-semibold">
          시스템 설정
        </h1>
        <p role="alert" className="rounded-md border border-border bg-surface p-4 text-sm">
          이 화면은 최고관리자만 사용할 수 있습니다.
        </p>
      </section>
    );
  }

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">시스템 설정</h1>
      <div role="tablist" aria-label="설정 항목" className="flex gap-1 border-b border-border">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            id={`stab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls={`spanel-${t.id}`}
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
      <div role="tabpanel" id={`spanel-${tab}`} aria-labelledby={`stab-${tab}`}>
        {tab === "policies" ? <PoliciesPanel /> : <UsersPanel />}
      </div>
    </div>
  );
}
