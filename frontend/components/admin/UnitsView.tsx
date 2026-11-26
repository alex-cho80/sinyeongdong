"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { AssetPicker } from "@/components/admin/AssetPicker";
import { FormError, SaveStatus, TextField } from "@/components/admin/form-bits";
import { ListToolbar, Pager, SortTh, SourceBadge, STICKY_TD, TableFrame } from "@/components/admin/list-controls";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { adminErrorMessage, canWriteAssets, fieldErrors, invalidateAssets, useBuilding, useListParams, useUnitList, type AssetOption, type Unit } from "@/lib/assets";
import { useSession } from "@/lib/session";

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

/** 세대 및 전유부 관리: pick a building, then its units. 대장 세대·가구 수 and registered units are shown apart. */
export function UnitsView() {
  const { user } = useSession();
  const canWrite = canWriteAssets(user);
  const [building, setBuilding] = useState<AssetOption | null>(null);
  const list = useListParams();
  const b = useBuilding(building?.id ?? null);
  const units = useUnitList(building?.id ?? null, list.params);
  const [editor, setEditor] = useState<{ unit: Unit | null } | null>(null);
  const [status, setStatus] = useState("");
  const { sort } = list.params;
  const items = units.data?.items ?? [];

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">세대 및 전유부 관리</h1>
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
      </div>

      {!building ? (
        <p className="rounded-md border border-border bg-surface p-6 text-center text-sm text-muted-foreground">건축물을 검색해 선택하면 전유부 목록이 나타납니다.</p>
      ) : (
        <>
          <section aria-label="세대·가구 수와 전유부 수" className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-border bg-surface p-3">
              <p className="text-xs text-muted-foreground">건축물대장 세대수</p>
              <p data-testid="household-count" className="text-2xl font-bold tabular-nums">
                {b.data ? (b.data.household_count ?? "—") : "…"}
              </p>
            </div>
            <div className="rounded-lg border border-border bg-surface p-3">
              <p className="text-xs text-muted-foreground">건축물대장 가구수</p>
              <p data-testid="dwelling-count" className="text-2xl font-bold tabular-nums">
                {b.data ? (b.data.dwelling_count ?? "—") : "…"}
              </p>
            </div>
            <div className="rounded-lg border border-border bg-surface p-3">
              <p className="text-xs text-muted-foreground">등록된 전유부 수</p>
              <p data-testid="unit-count" className="text-2xl font-bold tabular-nums">
                {units.data ? units.data.total : "…"}
              </p>
            </div>
          </section>
          <p className="rounded-md bg-consent-pending-soft px-3 py-2 text-sm text-consent-pending-text">{HOUSEHOLD_NOTE}</p>

          <SaveStatus message={status} />
          <div className="flex flex-wrap items-end justify-between gap-3">
            <ListToolbar label="전유부 검색" placeholder="동 또는 호" onSearch={list.setQ} pageSize={list.params.pageSize} onPageSize={list.setPageSize} />
            <Button type="button" disabled={!canWrite} onClick={() => setEditor({ unit: null })}>
              전유부 추가
            </Button>
          </div>
          {user && !canWrite && <p className="text-sm text-muted-foreground">현재 권한으로는 열람만 할 수 있습니다.</p>}

          {units.isLoading ? (
            <Skeleton className="h-32 w-full" />
          ) : units.error ? (
            <p role="alert" className="text-sm text-danger">
              {adminErrorMessage(units.error)}
            </p>
          ) : items.length === 0 ? (
            <p className="rounded-md border border-border bg-surface p-6 text-center text-sm text-muted-foreground">등록된 전유부가 없습니다.</p>
          ) : (
            <>
              <TableFrame label="전유부 목록">
                <table className="w-full min-w-[36rem] text-left text-sm">
                  <thead className="bg-muted text-xs">
                    <tr>
                      <SortTh column="dong" sort={sort} onSort={list.toggleSort} sticky>
                        동
                      </SortTh>
                      <SortTh column="ho" sort={sort} onSort={list.toggleSort}>
                        호
                      </SortTh>
                      <SortTh sort={sort}>전유부 대장 번호</SortTh>
                      <SortTh sort={sort}>출처</SortTh>
                      {canWrite && <SortTh sort={sort}>관리</SortTh>}
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((u) => (
                      <tr key={u.id} className="border-t border-border">
                        <th scope="row" className={`px-3 py-2 text-left font-medium ${STICKY_TD}`}>
                          {u.dong ?? "—"}
                        </th>
                        <td className="px-3 py-2">{u.ho ?? "—"}</td>
                        <td className="px-3 py-2 text-xs">{u.register_unit_id ?? "—"}</td>
                        <td className="px-3 py-2">
                          <SourceBadge source={u.source} />
                        </td>
                        {canWrite && (
                          <td className="px-3 py-2">
                            <Button type="button" variant="outline" size="sm" aria-label={`${u.dong ?? ""} ${u.ho ?? ""} 수정`} onClick={() => setEditor({ unit: u })}>
                              수정
                            </Button>
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableFrame>
              <Pager page={list.params.page} pageSize={list.params.pageSize} total={units.data?.total ?? 0} onPage={list.setPage} />
            </>
          )}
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
