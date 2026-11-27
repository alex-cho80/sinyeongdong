"use client";

import Link from "next/link";
import { useState } from "react";
import { Pager, STICKY_TD, TableFrame } from "@/components/admin/list-controls";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { SOURCE_LABELS } from "@/lib/dashboard";
import { OWNERSHIP_CLASS_LABEL } from "@/lib/assets";
import { HOUSING_LABEL, INTENT_LABEL } from "@/lib/consents";
import { errorMessage } from "@/lib/errors";
import { ASSET_TYPE_LABEL } from "@/lib/history";
import { WARNING_LABELS } from "@/lib/housing";
import { formatDateTime } from "@/lib/public";
import {
  JOINT_REASON_LABEL,
  SEVERITY_LABEL,
  SEVERITY_ORDER,
  columnsFor,
  countText,
  linkFor,
  useValidationList,
  useValidationSummary,
  type CheckSummary,
  type Severity,
} from "@/lib/validation";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 50;

const SEVERITY_STYLE: Record<Severity, string> = {
  blocker: "border-l-4 border-l-consent-disagree",
  warning: "border-l-4 border-l-consent-pending",
  info: "border-l-4 border-l-border",
};

function cell(key: string, v: unknown): string {
  if (v == null || v === "") return "—";
  if (key === "source") return SOURCE_LABELS[String(v)] ?? String(v);
  if (key === "housing_type" || key === "suggested_type") return HOUSING_LABEL[String(v)] ?? String(v);
  if (key === "asset_type") return ASSET_TYPE_LABEL[String(v)] ?? String(v);
  if (key === "kind" && (v === "PRIVATE" || v === "PUBLIC")) return v === "PUBLIC" ? "공공" : "개인";
  if (key === "created_at") return formatDateTime(String(v));
  if (key === "reason") return JOINT_REASON_LABEL[String(v)] ?? String(v);
  if (key === "population") return v === "LAND" ? "토지" : v === "BUILDING" ? "건물" : String(v);
  if (key === "result" || key === "intent") return INTENT_LABEL[String(v) as keyof typeof INTENT_LABEL] ?? String(v);
  if (key === "ownership_class") return OWNERSHIP_CLASS_LABEL[String(v)] ?? String(v);
  if (key === "warnings") return Array.isArray(v) && v.length ? v.map((w) => WARNING_LABELS[String(w)] ?? String(w)).join(", ") : "—";
  return String(v);
}

function CheckCard({ c, selected, onOpen }: { c: CheckSummary; selected: boolean; onOpen: () => void }) {
  const titleId = `chk-${c.check}`;
  return (
    <section aria-labelledby={titleId} className={cn("flex flex-col gap-2 rounded-lg border border-border bg-surface p-4 shadow-sm", SEVERITY_STYLE[c.severity], selected && "ring-2 ring-primary")}>
      <div className="flex items-start justify-between gap-2">
        <h3 id={titleId} className="text-sm font-semibold">
          {c.label_ko}
        </h3>
        <span data-testid={`count-${c.check}`} className="text-2xl font-bold tabular-nums">
          {countText(c.count)}
        </span>
      </div>
      <p className="text-xs text-muted-foreground">{c.description_ko}</p>
      {!c.available && <p className="text-xs text-muted-foreground">아직 적용할 수 없는 항목입니다 (정비구역 경계 또는 편입 필지 목록 없음).</p>}
      <div className="mt-auto">
        <Button type="button" variant="outline" size="sm" disabled={!c.available} aria-pressed={selected} aria-label={`${c.label_ko} 목록 보기`} onClick={onOpen}>
          목록 보기
        </Button>
      </div>
    </section>
  );
}

function CheckList({ c }: { c: CheckSummary }) {
  const [page, setPage] = useState(1);
  const q = useValidationList(c.check, page, PAGE_SIZE);
  const cols = columnsFor(c.check);
  const link = linkFor(c.check);
  return (
    <section aria-labelledby="chk-list-h" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="chk-list-h" className="text-lg font-semibold">
          {c.label_ko}
        </h2>
        <Link href={link.href} className="text-sm font-medium text-primary underline-offset-4 hover:underline">
          {link.label}에서 고치기
        </Link>
      </div>
      {q.isLoading ? (
        <Skeleton className="h-32 w-full" />
      ) : q.error ? (
        <p role="alert" className="text-sm font-medium text-danger">
          {errorMessage(q.error)}
        </p>
      ) : !q.data || q.data.items.length === 0 ? (
        <p className="rounded-md border border-border bg-surface p-4 text-sm text-muted-foreground">해당 항목이 없습니다.</p>
      ) : (
        <>
          <TableFrame label={`${c.label_ko} 표`}>
            <table aria-label={`${c.label_ko} 목록`} className="w-full min-w-[40rem] text-left text-sm">
              <thead className="bg-muted text-xs">
                <tr>
                  {cols.map((col, i) => (
                    <th key={col.key} scope="col" className={cn("px-3 py-2 font-medium", i === 0 && "sticky left-0 z-10 bg-muted")}>
                      {col.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {q.data.items.map((row, n) => (
                  <tr key={String(row.unit_id ?? row.parcel_id ?? row.building_id ?? row.owner_id ?? row.ownership_id ?? row.batch_id ?? row.display_name ?? n)} className="border-t border-border">
                    {cols.map((col, i) =>
                      i === 0 ? (
                        <th key={col.key} scope="row" className={cn("px-3 py-2 text-left font-medium", STICKY_TD)}>
                          {cell(col.key, row[col.key])}
                        </th>
                      ) : (
                        <td key={col.key} className="px-3 py-2">
                          {cell(col.key, row[col.key])}
                        </td>
                      ),
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </TableFrame>
          <Pager page={page} pageSize={PAGE_SIZE} total={q.data.total ?? 0} onPage={setPage} />
        </>
      )}
    </section>
  );
}

/** 데이터 검증: read-only. Counts come from the API; unknown is "—", never 0. */
export function ValidationView() {
  const q = useValidationSummary();
  const [open, setOpen] = useState<string | null>(null);
  const items = q.data?.items ?? [];
  const selected = items.find((c) => c.check === open) ?? null;
  const blockers = items.filter((c) => c.severity === "blocker");
  const blockerTotal = blockers.length && blockers.every((c) => typeof c.count === "number") ? blockers.reduce((s, c) => s + (c.count as number), 0) : null;

  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-semibold">데이터 검증</h1>
      <div role="note" className="rounded-md border border-consent-pending bg-consent-pending-soft px-4 py-3 text-sm text-consent-pending-text">
        <p className="font-semibold">소유권 미확인 항목이 있으면 동의율은 &apos;잠정&apos;으로만 표시됩니다.</p>
        <p className="mt-1">
          아래 &lsquo;잠정 사유&rsquo; 항목(검증 안 된 소유 정보, 소유자 없는 토지·건축물·전유부)이 모두 0이 되어야 공식 동의율로 볼 수 있습니다. 전유부가 있는 건축물은 전유부 기준으로 판단합니다. 이 기준은 잠정 규칙이며 행정기관 확인이 필요합니다.
        </p>
      </div>

      {q.isLoading ? (
        <Skeleton className="h-48 w-full" />
      ) : q.error ? (
        <p role="alert" className="rounded-md bg-consent-disagree-soft px-3 py-2 text-sm font-medium text-consent-disagree-text">
          검증 결과를 불러오지 못했습니다. 건수는 알 수 없음(—)으로 둡니다. {errorMessage(q.error)}
        </p>
      ) : (
        <>
          <p className="text-sm font-medium" aria-live="polite">
            잠정 사유 합계: {countText(blockerTotal)}건
          </p>
          {SEVERITY_ORDER.map((sev) => {
            const group = items.filter((c) => c.severity === sev);
            if (group.length === 0) return null;
            return (
              <section key={sev} aria-labelledby={`sev-${sev}`} className="space-y-2">
                <h2 id={`sev-${sev}`} className="text-base font-semibold">
                  {SEVERITY_LABEL[sev]}
                </h2>
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {group.map((c) => (
                    <CheckCard key={c.check} c={c} selected={open === c.check} onOpen={() => setOpen(c.check)} />
                  ))}
                </div>
              </section>
            );
          })}
        </>
      )}

      {selected && <CheckList key={selected.check} c={selected} />}
    </div>
  );
}
