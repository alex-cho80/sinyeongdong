"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { AssetPicker } from "@/components/admin/AssetPicker";
import { FormError, SaveStatus, TextField } from "@/components/admin/form-bits";
import { ListToolbar } from "@/components/admin/list-controls";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { apiFetch } from "@/lib/api";
import {
  adminErrorMessage,
  canWriteAssets,
  fieldErrors,
  invalidateAssets,
  useBuilding,
  useListParams,
  useUnitList,
  type AssetOption,
  type Building,
  type IntentFilter,
  type OwnerState,
  type Unit,
} from "@/lib/assets";
import { useSession } from "@/lib/session";
import { UnitsTable } from "@/components/admin/UnitsTable";

/** "주용도 단독주택 · 지상 1층 · 연면적 47.13㎡" (only the stored values; nothing invented). */
export function buildingSummary(b: Pick<Building, "main_use_name" | "floors" | "total_floor_area_m2">): string {
  const parts = [
    b.main_use_name ? `주용도 ${b.main_use_name}` : null,
    b.floors != null ? `지상 ${b.floors}층` : null,
    b.total_floor_area_m2 != null && b.total_floor_area_m2 !== "" ? `연면적 ${Number(b.total_floor_area_m2).toLocaleString("ko-KR", { maximumFractionDigits: 2 })}㎡` : null,
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : "주용도·층수·연면적 정보 없음";
}

export const HOUSEHOLD_NOTE = "건축물대장상의 세대·가구 수는 법적 동의 대상자 수가 아닙니다";

function UnitDialog({ buildingId, unit, onClose, onSaved }: { buildingId: string; unit: Unit | null; onClose: () => void; onSaved: (msg: string) => void }) {
  const qc = useQueryClient();
  const editing = unit !== null;
  const [dong, setDong] = useState(unit?.dong ?? "");
  const [ho, setHo] = useState(unit?.ho ?? "");
  const [regId, setRegId] = useState(unit?.register_unit_id ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () => {
      // dong / ho are identifiers (text): "0101" must stay "0101"
      const body = { dong: dong.trim() || null, ho: ho.trim() || null, register_unit_id: regId.trim() || null };
      return editing
        ? apiFetch<Unit>(`/api/admin/assets/buildings/${buildingId}/units/${unit.id}`, { method: "PUT", body })
        : apiFetch<Unit>(`/api/admin/assets/buildings/${buildingId}/units`, { method: "POST", body });
    },
    onSuccess: () => {
      invalidateAssets(qc);
      onSaved(editing ? "전유부를 수정했습니다." : "전유부를 등록했습니다.");
    },
    onError: (e) => {
      setFormError(adminErrorMessage(e));
      setErrors(fieldErrors(e));
    },
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);
    if (!dong.trim() && !ho.trim() && !regId.trim()) {
      setFormError("동, 호, 전유부 대장 번호 중 하나 이상을 입력하세요.");
      return;
    }
    setErrors({});
    save.mutate();
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{editing ? "전유부 수정" : "전유부 추가"}</DialogTitle>
          <DialogDescription>동·호는 숫자처럼 보여도 문자로 저장됩니다(앞자리 0 유지).</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-3" noValidate>
          <TextField label="동" value={dong} onChange={setDong} error={errors.dong} maxLength={50} autoComplete="off" />
          <TextField label="호" value={ho} onChange={setHo} error={errors.ho} maxLength={50} autoComplete="off" />
          <TextField label="전유부 대장 번호" value={regId} onChange={setRegId} error={errors.register_unit_id} maxLength={64} autoComplete="off" />
          {formError && <FormError>{formError}</FormError>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>
              취소
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {save.isPending ? "저장 중…" : "저장"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

const OWNER_OPTIONS: [OwnerState, string][] = [
  ["all", "전체"],
  ["none", "소유자 미지정"],
  ["assigned", "소유자 지정됨"],
];
const INTENT_OPTIONS: [IntentFilter, string][] = [
  ["", "전체"],
  ["AGREE", "동의"],
  ["DISAGREE", "비동의"],
  ["PENDING", "보류"],
  ["UNKNOWN", "미회신"],
  ["NONE", "입력 불가(소유자 없음)"],
];

/**
 * 세대 및 전유부 관리. By default every 호 across buildings (owner state, consent, filters, counts);
 * picking a building narrows to that building's units with 대장 세대·가구 수 shown apart.
 */
export function UnitsView({ embedded = false }: { embedded?: boolean } = {}) {
  const { user } = useSession();
  const canWrite = canWriteAssets(user);
  const [building, setBuilding] = useState<AssetOption | null>(null);
  const list = useListParams();
  const b = useBuilding(building?.id ?? null);
  const units = useUnitList(building?.id ?? null, list.params);
  const [editor, setEditor] = useState<{ unit: Unit | null } | null>(null);
  const [status, setStatus] = useState("");
  const [owner, setOwner] = useState<OwnerState>("all");
  const [intent, setIntent] = useState<IntentFilter>("");

  return (
    <div className="space-y-4">
      {!embedded && <h1 className="text-2xl font-semibold">세대 및 전유부 관리</h1>}
      <p className="text-sm text-muted-foreground">
        호마다 소유자를 지정하면 그 자리에서 동의 상태를 입력할 수 있습니다. 소유자는 직접 지정해야 하며 자동으로 만들지 않습니다. 미회신은 비동의가 아닙니다.
      </p>
      <div className="max-w-xl">
        <AssetPicker
          kind="buildings"
          label="건축물 선택"
          value={building}
          onChange={(v) => {
            setBuilding(v);
            list.setQ("");
          }}
        />
        <p className="mt-1 text-xs text-muted-foreground">건축물을 고르지 않으면 모든 건축물의 호를 보여 줍니다. 고르면 그 건축물만 봅니다.</p>
      </div>

      {!building ? (
        <section aria-label="전체 호" className="space-y-3">
          <div className="flex flex-wrap items-end gap-3">
            <label className="space-y-1 text-sm">
              <span className="block font-medium">소유자 상태</span>
              <select
                aria-label="소유자 상태"
                value={owner}
                onChange={(e) => {
                  setOwner(e.target.value as OwnerState);
                  list.setPage(1);
                }}
                className="h-10 rounded-md border border-input bg-surface px-3"
              >
                {OWNER_OPTIONS.map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1 text-sm">
              <span className="block font-medium">동의 상태</span>
              <select
                aria-label="동의 상태 필터"
                value={intent}
                onChange={(e) => {
                  setIntent(e.target.value as IntentFilter);
                  list.setPage(1);
                }}
                className="h-10 rounded-md border border-input bg-surface px-3"
              >
                {INTENT_OPTIONS.map(([v, l]) => (
                  <option key={v || "all"} value={v}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
            <ListToolbar label="호 검색" placeholder="지번, 건물명, 동·호 검색" onSearch={list.setQ} pageSize={list.params.pageSize} onPageSize={list.setPageSize} />
          </div>
          <UnitsTable buildingId={null} params={list.params} filters={{ owner, intent }} onSort={list.toggleSort} onPage={list.setPage} />
        </section>
      ) : (
        <>
          {b.data && (
            <p data-testid="building-summary" className="text-sm text-muted-foreground">
              {buildingSummary(b.data)}
            </p>
          )}
          <section aria-label="세대·가구 수와 전유부 수" className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-border bg-surface p-3">
              <p className="text-xs text-muted-foreground">건축물대장 기준 세대수</p>
              <p data-testid="household-count" className="text-2xl font-bold tabular-nums">
                {b.data ? (b.data.household_count ?? "—") : "…"}
              </p>
            </div>
            <div className="rounded-lg border border-border bg-surface p-3">
              <p className="text-xs text-muted-foreground">건축물대장 기준 가구수</p>
              <p data-testid="dwelling-count" className="text-2xl font-bold tabular-nums">
                {b.data ? (b.data.dwelling_count ?? "—") : "…"}
              </p>
            </div>
            <div className="rounded-lg border border-border bg-surface p-3">
              <p className="text-xs text-muted-foreground">전유부(호) 수</p>
              <p data-testid="unit-count" className="text-2xl font-bold tabular-nums">
                {units.data ? units.data.total : "…"}
              </p>
            </div>
          </section>
          {b.data && units.data && (
            <ul data-testid="building-info" className="space-y-1 text-sm text-muted-foreground">
              {!b.data.household_count && (b.data.dwelling_count ?? 0) >= 1 && (
                <li>대장에 세대수가 기재되지 않은 단독주택입니다(가구수 {b.data.dwelling_count}).</li>
              )}
              {units.data.total === 0 && <li>단독주택 등은 호 목록이 없습니다.</li>}
            </ul>
          )}
          <p className="rounded-md bg-consent-pending-soft px-3 py-2 text-sm text-consent-pending-text">{HOUSEHOLD_NOTE}</p>

          <SaveStatus message={status} />
          <div className="flex flex-wrap items-end justify-between gap-3">
            <ListToolbar label="전유부 검색" placeholder="동 또는 호" onSearch={list.setQ} pageSize={list.params.pageSize} onPageSize={list.setPageSize} />
            <Button type="button" disabled={!canWrite} onClick={() => setEditor({ unit: null })}>
              전유부 추가
            </Button>
          </div>
          {user && !canWrite && <p className="text-sm text-muted-foreground">현재 권한으로는 열람만 할 수 있습니다.</p>}

          <UnitsTable buildingId={building.id} params={list.params} onSort={list.toggleSort} onPage={list.setPage} onEdit={(u) => setEditor({ unit: u })} />
        </>
      )}

      {editor && building && (
        <UnitDialog
          key={editor.unit?.id ?? "new"}
          buildingId={building.id}
          unit={editor.unit}
          onClose={() => setEditor(null)}
          onSaved={(msg) => {
            setEditor(null);
            setStatus(msg);
            toast.success(msg);
          }}
        />
      )}
    </div>
  );
}
