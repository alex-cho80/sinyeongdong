"use client";

import Link from "next/link";
import { useId, useState, type ReactNode } from "react";
import { Pager, STICKY_TD, TableFrame } from "@/components/admin/list-controls";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { PAGE_SIZES } from "@/lib/assets";
import { INTENTS, INTENT_LABEL } from "@/lib/consents";
import { errorMessage } from "@/lib/errors";
import {
  ACTION_LABEL,
  ASSET_TYPE_LABEL,
  auditDetailText,
  consentDiff,
  ownershipDiff,
  useAuditLogs,
  useConsentHistory,
  useOwnershipHistory,
  type Filters,
} from "@/lib/history";
import { formatDateTime } from "@/lib/public";
import { hasRole, useSession } from "@/lib/session";
import { cn } from "@/lib/utils";

type Tab = "consents" | "ownerships" | "audit";

const SYSTEM = "자동 (시스템)";
const SELECT = "h-10 rounded-md border border-input bg-surface px-3 text-sm";

interface FieldSpec {
  name: string;
  label: string;
  type?: "text" | "date" | "email";
  options?: { value: string; label: string }[];
  maxLength?: number;
}

/** Filter bar: values apply on 조회 (server-side filtering), 초기화 clears them. */
function FilterBar({ fields, onApply }: { fields: FieldSpec[]; onApply: (f: Filters) => void }) {
  const id = useId();
  const empty = Object.fromEntries(fields.map((f) => [f.name, ""]));
  const [draft, setDraft] = useState<Filters>(empty);
  return (
    <form
      role="search"
      aria-label="이력 검색 조건"
      className="flex flex-wrap items-end gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        onApply(draft);
      }}
    >
      {fields.map((f) => (
        <div key={f.name} className="space-y-1">
          <Label htmlFor={`${id}-${f.name}`}>{f.label}</Label>
          {f.options ? (
            <select id={`${id}-${f.name}`} className={SELECT} value={draft[f.name]} onChange={(e) => setDraft({ ...draft, [f.name]: e.target.value })}>
              <option value="">전체</option>
              {f.options.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          ) : (
            <Input
              id={`${id}-${f.name}`}
              type={f.type ?? "text"}
              value={draft[f.name]}
              maxLength={f.maxLength ?? 320}
              autoComplete="off"
              className={f.type === "date" ? "w-40" : "w-56"}
              onChange={(e) => setDraft({ ...draft, [f.name]: e.target.value })}
            />
          )}
        </div>
      ))}
      <Button type="submit">조회</Button>
      <Button
        type="button"
        variant="outline"
        onClick={() => {
          setDraft(empty);
          onApply(empty);
        }}
      >
        초기화
      </Button>
    </form>
  );
}

const DATE_FIELDS: FieldSpec[] = [
  { name: "date_from", label: "시작일", type: "date" },
  { name: "date_to", label: "종료일", type: "date" },
];

function usePaging() {
  const [filters, setFilters] = useState<Filters>({});
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<number>(PAGE_SIZES[0]);
  return {
    filters,
    page,
    pageSize,
    setPage,
    apply: (f: Filters) => {
      setFilters(f);
      setPage(1);
    },
    setPageSize: (n: number) => {
      setPageSize(n);
      setPage(1);
    },
  };
}

function Result({
  q,
  label,
  empty,
  children,
  paging,
}: {
  q: { isLoading: boolean; error: unknown; data?: { items: unknown[]; total: number } };
  label: string;
  empty: string;
  children: ReactNode;
  paging: ReturnType<typeof usePaging>;
}) {
  const id = useId();
  if (q.isLoading) return <Skeleton className="h-40 w-full" />;
  if (q.error)
    return (
      <p role="alert" className="text-sm font-medium text-danger">
        {errorMessage(q.error)}
      </p>
    );
  if (!q.data || q.data.items.length === 0)
    return <p className="rounded-md border border-border bg-surface p-6 text-center text-sm text-muted-foreground">{empty}</p>;
  return (
    <div className="space-y-3">
      <TableFrame label={label}>{children}</TableFrame>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-sm">
          <Label htmlFor={`${id}-ps`}>표시 개수</Label>
          <select id={`${id}-ps`} className={SELECT} value={paging.pageSize} onChange={(e) => paging.setPageSize(Number(e.target.value))}>
            {PAGE_SIZES.map((n) => (
              <option key={n} value={n}>
                {n}개씩
              </option>
            ))}
          </select>
        </div>
        <Pager page={paging.page} pageSize={paging.pageSize} total={q.data.total} onPage={paging.setPage} />
      </div>
    </div>
  );
}

const TH = "px-3 py-2 font-medium";
const TD = "px-3 py-2 align-top";

function Lines({ lines }: { lines: string[] }) {
  return (
    <ul className="space-y-0.5">
      {lines.map((l) => (
        <li key={l}>{l}</li>
      ))}
    </ul>
  );
}

function ConsentTab() {
  const paging = usePaging();
  const q = useConsentHistory(paging.filters, paging.page, paging.pageSize);
  return (
    <div className="space-y-4">
      <FilterBar
        onApply={paging.apply}
        fields={[
          { name: "voter_id", label: "동의 대상 ID", maxLength: 64 },
          { name: "intent", label: "의사", options: INTENTS.map((i) => ({ value: i, label: `${INTENT_LABEL[i]} (변경 후)` })) },
          { name: "changed_by", label: "변경자 이메일", type: "email" },
          ...DATE_FIELDS,
        ]}
      />
      <Result q={q} label="동의 변경 이력 표" empty="조건에 맞는 변경 이력이 없습니다." paging={paging}>
        <table aria-label="동의 변경 이력" className="w-full min-w-[48rem] text-left text-sm">
          <thead className="bg-muted text-xs">
            <tr>
              <th scope="col" className={cn(TH, "sticky left-0 z-10 bg-muted")}>
                변경 시각
              </th>
              <th scope="col" className={TH}>
                동의 대상
              </th>
              <th scope="col" className={TH}>
                변경 내용
              </th>
              <th scope="col" className={TH}>
                변경자
              </th>
            </tr>
          </thead>
          <tbody>
            {q.data?.items.map((r) => (
              <tr key={r.id} className="border-t border-border">
                <th scope="row" className={cn(TD, "whitespace-nowrap text-left font-normal", STICKY_TD)}>
                  {formatDateTime(r.changed_at)}
                </th>
                <td className={cn(TD, "font-mono text-xs")}>{r.owner_id ? `소유자 ${r.owner_id.slice(0, 8)}…` : r.voter_id}</td>
                <td className={TD}>
                  <Lines lines={consentDiff(r)} />
                </td>
                <td className={TD}>{r.changed_by ?? SYSTEM}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Result>
    </div>
  );
}

function OwnershipTab() {
  const paging = usePaging();
  const q = useOwnershipHistory(paging.filters, paging.page, paging.pageSize);
  return (
    <div className="space-y-4">
      <FilterBar
        onApply={paging.apply}
        fields={[
          { name: "asset_type", label: "자산 구분", options: Object.entries(ASSET_TYPE_LABEL).map(([value, label]) => ({ value, label })) },
          { name: "owner_id", label: "소유자 ID", maxLength: 36 },
          ...DATE_FIELDS,
        ]}
      />
      <Result q={q} label="소유권 변경 이력 표" empty="조건에 맞는 변경 이력이 없습니다." paging={paging}>
        <table aria-label="소유권 변경 이력" className="w-full min-w-[48rem] text-left text-sm">
          <thead className="bg-muted text-xs">
            <tr>
              <th scope="col" className={cn(TH, "sticky left-0 z-10 bg-muted")}>
                변경 시각
              </th>
              <th scope="col" className={TH}>
                구분
              </th>
              <th scope="col" className={TH}>
                소유자
              </th>
              <th scope="col" className={TH}>
                변경 내용
              </th>
              <th scope="col" className={TH}>
                변경자
              </th>
            </tr>
          </thead>
          <tbody>
            {q.data?.items.map((r) => (
              <tr key={r.id} className="border-t border-border">
                <th scope="row" className={cn(TD, "whitespace-nowrap text-left font-normal", STICKY_TD)}>
                  {formatDateTime(r.changed_at)}
                </th>
                <td className={TD}>{ACTION_LABEL[r.action]}</td>
                <td className={TD}>{r.owner_display_name ?? "—"}</td>
                <td className={TD}>
                  <Lines lines={ownershipDiff(r)} />
                </td>
                <td className={TD}>{r.changed_by ?? SYSTEM}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Result>
    </div>
  );
}

function AuditTab() {
  const paging = usePaging();
  const q = useAuditLogs(paging.filters, paging.page, paging.pageSize, true);
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">로그인, 사용자·정책 변경, 내려받기 등 시스템 작업 기록입니다. 비밀번호·인증 코드·키 같은 민감한 값은 기록되지 않고, 긴 값은 200자까지만 표시합니다.</p>
      <FilterBar
        onApply={paging.apply}
        fields={[
          { name: "action", label: "작업(앞부분 일치)", maxLength: 100 },
          { name: "actor", label: "작업자 이메일", type: "email" },
          { name: "target", label: "대상(앞부분 일치)", maxLength: 200 },
          ...DATE_FIELDS,
        ]}
      />
      <Result q={q} label="감사 로그 표" empty="조건에 맞는 기록이 없습니다." paging={paging}>
        <table aria-label="감사 로그" className="w-full min-w-[56rem] text-left text-sm">
          <thead className="bg-muted text-xs">
            <tr>
              <th scope="col" className={cn(TH, "sticky left-0 z-10 bg-muted")}>
                시각
              </th>
              <th scope="col" className={TH}>
                작업자
              </th>
              <th scope="col" className={TH}>
                작업
              </th>
              <th scope="col" className={TH}>
                대상
              </th>
              <th scope="col" className={TH}>
                내용
              </th>
            </tr>
          </thead>
          <tbody>
            {q.data?.items.map((r) => (
              <tr key={r.id} className="border-t border-border">
                <th scope="row" className={cn(TD, "whitespace-nowrap text-left font-normal", STICKY_TD)}>
                  {formatDateTime(r.at)}
                </th>
                <td className={TD}>{r.actor ?? SYSTEM}</td>
                <td className={cn(TD, "font-mono text-xs")}>{r.action}</td>
                <td className={cn(TD, "break-all font-mono text-xs")}>{r.target ?? "—"}</td>
                <td className={cn(TD, "break-all text-xs")}>{auditDetailText(r.detail)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Result>
    </div>
  );
}

/** 변경 이력 (under 통계 및 보고서): consent / ownership changes; audit log for SUPER_ADMIN. */
export function HistoryView() {
  const { user } = useSession();
  const isSuper = hasRole(user, "SUPER_ADMIN");
  const [tab, setTab] = useState<Tab>("consents");
  const tabs: { id: Tab; label: string }[] = [
    { id: "consents", label: "동의 변경" },
    { id: "ownerships", label: "소유권 변경" },
    ...(isSuper ? [{ id: "audit" as const, label: "감사 로그" }] : []),
  ];
  const current = tab === "audit" && !isSuper ? "consents" : tab;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">변경 이력</h1>
        <Link href="/admin/reports" className="text-sm font-medium text-primary underline-offset-4 hover:underline">
          통계 및 보고서로 돌아가기
        </Link>
      </div>
      <p className="text-sm text-muted-foreground">누가 언제 무엇을 바꿨는지 보여 줍니다. 시각은 한국 시간 기준이며, 소유자 연락처는 표시하지 않습니다.</p>

      <div role="tablist" aria-label="이력 종류" className="flex gap-1 border-b border-border">
        {tabs.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            id={`htab-${t.id}`}
            aria-selected={current === t.id}
            aria-controls={`hpanel-${t.id}`}
            onClick={() => setTab(t.id)}
            className={cn(
              "-mb-px border-b-2 px-4 py-2 text-sm font-medium",
              current === t.id ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`hpanel-${current}`} aria-labelledby={`htab-${current}`}>
        {current === "consents" ? <ConsentTab /> : current === "ownerships" ? <OwnershipTab /> : <AuditTab />}
      </div>
    </div>
  );
}
