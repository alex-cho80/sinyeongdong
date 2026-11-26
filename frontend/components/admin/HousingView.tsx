"use client";

import * as SelectPrimitive from "@radix-ui/react-select";
import { useQueryClient } from "@tanstack/react-query";
import { Check, ChevronDown, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, apiFetch } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import {
  CONFIRMABLE_TYPES,
  HOUSING_KEY,
  HOUSING_TYPE_LABELS,
  UNKNOWN_WARNING,
  VILLA_HINT,
  WARNING_LABELS,
  typeLabel,
  useUnconfirmed,
  type HousingPage,
  type HousingRow,
  type HousingType,
} from "@/lib/housing";
import { formatNumber } from "@/lib/public";
import { hasRole, useSession } from "@/lib/session";

const displayName = (r: HousingRow) => r.name || `건물 ${r.pnus[0] ?? r.id.slice(0, 8)}`;

function TypeSelect({ name, disabled, onPick }: { name: string; disabled: boolean; onPick: (t: HousingType) => void }) {
  return (
    <SelectPrimitive.Root value="" onValueChange={(v) => onPick(v as HousingType)} disabled={disabled}>
      <SelectPrimitive.Trigger
        aria-label={`${name} 유형 확정`}
        className="inline-flex h-9 w-full min-w-[9rem] items-center justify-between gap-2 rounded-md border border-input bg-surface px-2.5 text-sm disabled:opacity-60"
      >
        <SelectPrimitive.Value placeholder="유형 선택" />
        <SelectPrimitive.Icon>
          <ChevronDown aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
        </SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content position="popper" sideOffset={4} className="z-50 min-w-[var(--radix-select-trigger-width)] rounded-md border border-border bg-surface p-1 shadow-md">
          <SelectPrimitive.Viewport>
            {CONFIRMABLE_TYPES.map((t) => (
              <SelectPrimitive.Item key={t} value={t} className="relative flex cursor-pointer select-none items-center rounded-sm py-2 pl-7 pr-3 text-sm outline-none data-[highlighted]:bg-muted">
                <SelectPrimitive.ItemIndicator className="absolute left-2">
                  <Check aria-hidden="true" className="h-3.5 w-3.5" />
                </SelectPrimitive.ItemIndicator>
                <SelectPrimitive.ItemText>{HOUSING_TYPE_LABELS[t]}</SelectPrimitive.ItemText>
              </SelectPrimitive.Item>
            ))}
          </SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}

/** 건물 유형 확정: buildings whose type nobody has confirmed yet. Confirming removes the row optimistically. */
export function HousingView() {
  const qc = useQueryClient();
  const { user } = useSession();
  const canConfirm = hasRole(user, "SUPER_ADMIN", "ADMIN");
  const [page, setPage] = useState(1);
  const q = useUnconfirmed(page);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [pending, setPending] = useState<Set<string>>(new Set());
  const [announce, setAnnounce] = useState("");

  async function confirm(row: HousingRow, type: HousingType) {
    const key = [...HOUSING_KEY, page] as const;
    const before = qc.getQueryData<HousingPage>(key);
    const note = (notes[row.id] ?? "").trim();
    // optimistic: the row leaves the list at once; restored if the server refuses
    qc.setQueryData<HousingPage>(key, (old) => (old ? { items: old.items.filter((r) => r.id !== row.id), total: Math.max(0, old.total - 1) } : old));
    setPending((p) => new Set(p).add(row.id));
    try {
      await apiFetch(`/api/admin/buildings/${row.id}/housing-type`, { method: "PUT", body: { housing_type: type, ...(note ? { note } : {}) } });
      setAnnounce(`${displayName(row)}: ${HOUSING_TYPE_LABELS[type]}(으)로 확정했습니다.`);
      void qc.invalidateQueries({ queryKey: HOUSING_KEY });
      void qc.invalidateQueries({ queryKey: ["admin", "dashboard"] });
      void qc.invalidateQueries({ queryKey: ["public", "summary"] });
    } catch (e) {
      if (before) qc.setQueryData(key, before);
      const msg = e instanceof ApiError && e.status === 404 ? "건축물을 찾을 수 없습니다. 목록을 새로고침했습니다." : errorMessage(e);
      toast.error(msg);
      setAnnounce(`${displayName(row)}: 확정하지 못했습니다.`);
      void qc.invalidateQueries({ queryKey: HOUSING_KEY });
    } finally {
      setPending((p) => {
        const next = new Set(p);
        next.delete(row.id);
        return next;
      });
    }
  }

  const items = q.data?.items ?? [];
  const total = q.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / 50));

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">건물 유형 확정</h1>
      <p className="text-sm text-muted-foreground">
        확정해야 주민 화면 통계에 반영됩니다. 확정 전에는 '미분류'로 집계됩니다. 제안은 건축물대장 표기를 기준으로 한 참고값이며, 건물 이름만으로 유형을 정하지 않습니다.
      </p>
      {!canConfirm && user && <p className="text-sm text-muted-foreground">확정은 관리자만 할 수 있습니다. 지금은 목록만 볼 수 있습니다.</p>}
      <p role="status" aria-live="polite" className="sr-only">
        {announce}
      </p>

      {q.isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : q.error ? (
        <p role="alert" className="text-sm text-danger">
          {errorMessage(q.error)}
        </p>
      ) : items.length === 0 ? (
        <p className="rounded-md border border-border bg-surface p-6 text-center text-sm text-muted-foreground">확정이 필요한 건축물이 없습니다.</p>
      ) : (
        <>
          <p className="text-sm">확정 대기 {formatNumber(total)}건</p>
          <div className="overflow-x-auto rounded-md border border-border bg-surface">
            <table className="w-full min-w-[60rem] text-left text-sm">
              <thead className="bg-muted text-xs">
                <tr>
                  {["건물", "필지(PNU)", "용도", "층수", "연면적(㎡)", "세대수", "제안과 근거", "유형 확정"].map((h) => (
                    <th key={h} scope="col" className="px-3 py-2 font-medium">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {items.map((r) => {
                  const name = displayName(r);
                  return (
                    <tr key={r.id} className="border-t border-border align-top">
                      <td className="px-3 py-2 font-medium">
                        {name}
                        {r.name_hint_villa && (
                          <span className="mt-1 flex items-start gap-1 rounded bg-consent-pending-soft px-2 py-1 text-xs font-normal text-consent-pending-text">
                            <TriangleAlert aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                            {VILLA_HINT}
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2 break-all text-xs">{r.pnus.length ? r.pnus.join(", ") : "—"}</td>
                      <td className="px-3 py-2">
                        <div>{r.main_use_name ?? "—"}</div>
                        {r.etc_use_text && <div className="text-xs text-muted-foreground">기타: {r.etc_use_text}</div>}
                      </td>
                      <td className="px-3 py-2 tabular-nums">{r.floors ?? "—"}</td>
                      <td className="px-3 py-2 tabular-nums">{r.total_floor_area_m2 ?? "—"}</td>
                      <td className="px-3 py-2 tabular-nums">{r.household_count ?? "—"}</td>
                      <td className="px-3 py-2">
                        <div>제안: {r.suggested_type ? typeLabel(r.suggested_type) : "없음"}</div>
                        {r.basis && <div className="text-xs text-muted-foreground">{r.basis}</div>}
                        {r.warnings.length > 0 && (
                          <ul className="mt-1 space-y-0.5 text-xs text-consent-pending-text">
                            {r.warnings.map((w) => (
                              <li key={w} className="flex items-start gap-1">
                                <TriangleAlert aria-hidden="true" className="mt-0.5 h-3 w-3 shrink-0" />
                                {WARNING_LABELS[w] ?? UNKNOWN_WARNING}
                              </li>
                            ))}
                          </ul>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        {canConfirm ? (
                          <div className="space-y-1.5">
                            <input
                              aria-label={`${name} 확정 메모`}
                              placeholder="메모(선택)"
                              maxLength={2000}
                              value={notes[r.id] ?? ""}
                              onChange={(e) => setNotes((n) => ({ ...n, [r.id]: e.target.value }))}
                              className="h-9 w-full rounded-md border border-input bg-surface px-2 text-sm"
                            />
                            <TypeSelect name={name} disabled={pending.has(r.id)} onPick={(t) => confirm(r, t)} />
                          </div>
                        ) : (
                          <span className="text-xs text-muted-foreground">읽기 전용</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {pages > 1 && (
            <div className="flex items-center justify-center gap-3 text-sm">
              <Button type="button" variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                이전
              </Button>
              <span>
                {page} / {pages}
              </span>
              <Button type="button" variant="outline" size="sm" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
                다음
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
