"use client";

import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import { TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { AssetPicker } from "@/components/admin/AssetPicker";
import { FormError, SaveStatus, TextField } from "@/components/admin/form-bits";
import { ListToolbar, Pager, SortTh, SourceBadge, STICKY_TD, TableFrame } from "@/components/admin/list-controls";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import {
  AREA_RE,
  INT_RE,
  adminErrorMessage,
  canWriteAssets,
  displayBuildingName,
  fieldErrors,
  invalidateAssets,
  parcelLabel,
  useAssetList,
  useListParams,
  type AssetOption,
  type Building,
  type Parcel,
} from "@/lib/assets";
import { VILLA_HINT, typeLabel } from "@/lib/housing";
import { useSession } from "@/lib/session";

// owner-approved lot-unique rule (docs/04 §1): an estimate, so it is flagged and an admin edit replaces it
const LOT_NAME_HINT =
  "주소 API 추정 건물명: 이 필지에 건축물이 하나뿐이고 같은 지번(본번-부번)의 주소 API 결과에 건물명이 하나만 있어 넣은 이름입니다. 건물관리번호로 확인된 이름은 아닙니다. 수정하면 관리자 입력 이름이 됩니다.";

const intOrNull = (s: string) => (s.trim() === "" ? null : Number(s.trim()));

function BuildingDialog({ building, onClose, onSaved }: { building: Building | null; onClose: () => void; onSaved: (msg: string) => void }) {
  const qc = useQueryClient();
  const editing = building !== null;
  const [registerId, setRegisterId] = useState(building?.register_id ?? "");
  const [name, setName] = useState(building?.name ?? "");
  const [mgmt, setMgmt] = useState(building?.mgmt_bld_no ?? "");
  const [mainUse, setMainUse] = useState(building?.main_use_name ?? "");
  const [etcUse, setEtcUse] = useState(building?.etc_use_text ?? "");
  const [floors, setFloors] = useState(building?.floors != null ? String(building.floors) : "");
  const [area, setArea] = useState(building?.total_floor_area_m2 != null ? String(building.total_floor_area_m2) : "");
  const [households, setHouseholds] = useState(building?.household_count != null ? String(building.household_count) : "");
  const [dwellings, setDwellings] = useState(building?.dwelling_count != null ? String(building.dwelling_count) : "");
  const [parcelIds, setParcelIds] = useState<string[]>(building?.parcel_ids ?? []);
  const [touchedParcels, setTouchedParcels] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [pick, setPick] = useState<AssetOption | null>(null);

  // labels of the already linked parcels (the building only carries ids)
  const labels = useQueries({
    queries: parcelIds.map((id) => ({
      queryKey: ["admin", "asset-label", "LAND", id],
      staleTime: 60_000,
      queryFn: async () => parcelLabel(await apiFetch<Parcel>(`/api/admin/assets/parcels/${id}`)),
    })),
  });

  const save = useMutation({
    mutationFn: () => {
      // housing_type is deliberately not part of this form: it is confirmed only on 건물 유형 확정
      const body: Record<string, unknown> = {
        name: name.trim() || null,
        mgmt_bld_no: mgmt.trim() || null,
        main_use_name: mainUse.trim() || null,
        etc_use_text: etcUse.trim() || null,
        floors: intOrNull(floors),
        total_floor_area_m2: area.trim() || null,
        household_count: intOrNull(households),
        dwelling_count: intOrNull(dwellings),
      };
      if (editing) {
        if (touchedParcels) body.parcel_ids = parcelIds;
        return apiFetch<Building>(`/api/admin/assets/buildings/${building.id}`, { method: "PUT", body });
      }
      return apiFetch<Building>("/api/admin/assets/buildings", { method: "POST", body: { register_id: registerId.trim(), ...body, parcel_ids: parcelIds } });
    },
    onSuccess: (b) => {
      invalidateAssets(qc);
      onSaved(editing ? `${b.name ?? b.register_id} 건축물을 수정했습니다.` : `${b.name ?? b.register_id} 건축물을 등록했습니다. 유형은 '미분류'이며 건물 유형 확정에서 정합니다.`);
    },
    onError: (e) => {
      setFormError(adminErrorMessage(e));
      setErrors(fieldErrors(e));
    },
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const next: Record<string, string> = {};
    if (!editing && !registerId.trim()) next.register_id = "건축물대장 번호(register_id)를 입력하세요.";
    for (const [k, v, label] of [
      ["floors", floors, "층수"],
      ["household_count", households, "세대수"],
      ["dwelling_count", dwellings, "가구수"],
    ] as const) {
      if (v.trim() && !INT_RE.test(v.trim())) next[k] = `${label}는 0 이상의 정수로 입력하세요.`;
    }
    if (area.trim() && !AREA_RE.test(area.trim())) next.total_floor_area_m2 = "연면적은 0 이상의 숫자(소수 둘째 자리까지)로 입력하세요.";
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length === 0) save.mutate();
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{editing ? "건축물 수정" : "건축물 추가"}</DialogTitle>
          <DialogDescription>
            주택 유형은 여기서 정하지 않습니다. 저장 후 '건물 유형 확정'에서 대장 표기를 확인하고 확정하세요.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2" noValidate>
          <TextField label="건축물대장 번호 (register_id)" value={registerId} onChange={setRegisterId} error={errors.register_id} disabled={editing} maxLength={64} autoComplete="off" required />
          <TextField label="건축물명" value={name} onChange={setName} error={errors.name} maxLength={200} />
          {building?.name_source === "API_ADDRESS_LOT" && (
            <p className="text-xs text-consent-pending-text sm:col-span-2">
              현재 이름은 API 추정(필지 기준)입니다. 확인 후 저장하면 관리자 입력 이름으로 바뀝니다.
            </p>
          )}
          <TextField label="관리건축물대장 번호" value={mgmt} onChange={setMgmt} error={errors.mgmt_bld_no} maxLength={64} />
          <TextField label="주용도" value={mainUse} onChange={setMainUse} error={errors.main_use_name} maxLength={100} />
          <TextField label="기타용도" value={etcUse} onChange={setEtcUse} error={errors.etc_use_text} />
          <TextField label="층수" value={floors} onChange={setFloors} error={errors.floors} inputMode="numeric" />
          <TextField label="연면적(㎡)" value={area} onChange={setArea} error={errors.total_floor_area_m2} inputMode="decimal" />
          <TextField label="세대수 (대장 기준)" value={households} onChange={setHouseholds} error={errors.household_count} inputMode="numeric" />
          <TextField label="가구수 (대장 기준)" value={dwellings} onChange={setDwellings} error={errors.dwelling_count} inputMode="numeric" />

          <fieldset className="space-y-2 sm:col-span-2">
            <legend className="text-sm font-medium">연결된 필지</legend>
            {parcelIds.length === 0 ? (
              <p className="text-sm text-muted-foreground">연결된 필지가 없습니다.</p>
            ) : (
              <ul className="flex flex-wrap gap-2">
                {parcelIds.map((id, i) => (
                  <li key={id} className="flex items-center gap-1 rounded-md border border-border bg-muted px-2 py-1 text-xs">
                    {labels[i]?.data ?? "불러오는 중…"}
                    <button
                      type="button"
                      aria-label={`${labels[i]?.data ?? "필지"} 연결 해제`}
                      className="rounded px-1 text-muted-foreground hover:text-foreground"
                      onClick={() => {
                        setParcelIds((all) => all.filter((x) => x !== id));
                        setTouchedParcels(true);
                      }}
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <AssetPicker
              kind="parcels"
              label="필지 추가"
              value={pick}
              onChange={(v) => {
                if (v && !parcelIds.includes(v.id)) {
                  setParcelIds((all) => [...all, v.id]);
                  setTouchedParcels(true);
                }
                setPick(null);
              }}
            />
          </fieldset>

          <div className="space-y-2 sm:col-span-2">
            {formError && <FormError>{formError}</FormError>}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={onClose}>
                취소
              </Button>
              <Button type="submit" disabled={save.isPending}>
                {save.isPending ? "저장 중…" : "저장"}
              </Button>
            </div>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function BuildingsView() {
  const { user } = useSession();
  const canWrite = canWriteAssets(user);
  const list = useListParams();
  const q = useAssetList<Building>("buildings", list.params);
  const [editor, setEditor] = useState<{ building: Building | null } | null>(null);
  const [status, setStatus] = useState("");
  const { sort } = list.params;
  const items = q.data?.items ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">건축물 관리</h1>
        <div className="flex flex-wrap items-center gap-2">
          <Link href="/admin/imports?kind=buildings" className="text-sm font-medium text-primary underline-offset-4 hover:underline">
            엑셀로 가져오기
          </Link>
          <Button type="button" disabled={!canWrite} onClick={() => setEditor({ building: null })}>
            건축물 추가
          </Button>
        </div>
      </div>
      {user && !canWrite && <p className="text-sm text-muted-foreground">현재 권한으로는 열람만 할 수 있습니다.</p>}

      <Link href="/admin/buildings/housing" className="block max-w-xl rounded-lg border border-border bg-surface p-4 shadow-sm hover:bg-muted">
        <span className="font-semibold text-primary">건물 유형 확정</span>
        <span className="mt-1 block text-sm text-muted-foreground">
          유형이 확정되지 않은 건축물을 확인하고 유형을 정합니다. 확정해야 주민 화면 통계에 반영됩니다.
        </span>
      </Link>

      <SaveStatus message={status} />
      <ListToolbar label="건축물 검색" placeholder="건축물명, 대장 번호 또는 지번" onSearch={list.setQ} pageSize={list.params.pageSize} onPageSize={list.setPageSize} />

      {q.isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : q.error ? (
        <p role="alert" className="text-sm text-danger">
          {adminErrorMessage(q.error)}
        </p>
      ) : items.length === 0 ? (
        <p className="rounded-md border border-border bg-surface p-6 text-center text-sm text-muted-foreground">등록된 건축물이 없습니다.</p>
      ) : (
        <>
          <TableFrame label="건축물 목록">
            <table className="w-full min-w-[64rem] text-left text-sm">
              <thead className="bg-muted text-xs">
                <tr>
                  <SortTh column="name" sort={sort} onSort={list.toggleSort} sticky>
                    건축물명
                  </SortTh>
                  <SortTh column="register_id" sort={sort} onSort={list.toggleSort}>
                    대장 번호
                  </SortTh>
                  <SortTh sort={sort}>주용도 / 기타용도</SortTh>
                  <SortTh column="floors" sort={sort} onSort={list.toggleSort}>
                    층수
                  </SortTh>
                  <SortTh sort={sort}>연면적(㎡)</SortTh>
                  <SortTh column="household_count" sort={sort} onSort={list.toggleSort}>
                    세대수 / 가구수
                  </SortTh>
                  <SortTh sort={sort}>확정 유형</SortTh>
                  <SortTh sort={sort}>출처</SortTh>
                  {canWrite && <SortTh sort={sort}>관리</SortTh>}
                </tr>
              </thead>
              <tbody>
                {items.map((b) => {
                  const unclassified = b.housing_type === "UNCLASSIFIED";
                  return (
                    <tr key={b.id} className="border-t border-border align-top">
                      <th scope="row" className={`px-3 py-2 text-left font-medium ${STICKY_TD}`}>
                        <span className={b.name ? undefined : "font-normal text-muted-foreground"}>{displayBuildingName(b)}</span>
                        {b.name_source === "API_ADDRESS" && (
                          <span className="ml-1 rounded bg-muted px-1.5 py-0.5 text-xs font-normal text-muted-foreground">주소 API 건물명</span>
                        )}
                        {b.name_source === "API_ADDRESS_LOT" && (
                          <span
                            title={LOT_NAME_HINT}
                            className="ml-1 rounded bg-consent-pending-soft px-1.5 py-0.5 text-xs font-normal text-consent-pending-text"
                          >
                            API 추정(필지 기준)
                          </span>
                        )}
                        {b.name_hint_villa && (
                          <span className="mt-1 flex items-start gap-1 rounded bg-consent-pending-soft px-2 py-1 text-xs font-normal text-consent-pending-text">
                            <TriangleAlert aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                            <span>
                              <strong>빌라</strong> — {VILLA_HINT}
                            </span>
                          </span>
                        )}
                      </th>
                      <td className="px-3 py-2 text-xs">{b.register_id}</td>
                      <td className="px-3 py-2">
                        <div>{b.main_use_name ?? "—"}</div>
                        {b.etc_use_text && <div className="text-xs text-muted-foreground">기타: {b.etc_use_text}</div>}
                      </td>
                      <td className="px-3 py-2 tabular-nums">{b.floors ?? "—"}</td>
                      <td className="px-3 py-2 tabular-nums">{b.total_floor_area_m2 ?? "—"}</td>
                      <td className="px-3 py-2 tabular-nums">
                        {b.household_count ?? "—"} / {b.dwelling_count ?? "—"}
                      </td>
                      <td className="px-3 py-2">
                        <span className={unclassified ? "rounded-full bg-consent-unknown-soft px-2.5 py-0.5 text-xs font-semibold text-consent-unknown-text" : "text-sm"}>{typeLabel(b.housing_type)}</span>
                        {unclassified && (
                          <Link href="/admin/buildings/housing" className="mt-1 block text-xs font-medium text-primary underline-offset-4 hover:underline">
                            유형 확정하기
                          </Link>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        <SourceBadge source={b.source} />
                      </td>
                      {canWrite && (
                        <td className="px-3 py-2">
                          <Button type="button" variant="outline" size="sm" aria-label={`${b.name ?? b.register_id} 수정`} onClick={() => setEditor({ building: b })}>
                            수정
                          </Button>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </TableFrame>
          <Pager page={list.params.page} pageSize={list.params.pageSize} total={q.data?.total ?? 0} onPage={list.setPage} />
        </>
      )}

      {editor && (
        <BuildingDialog
          key={editor.building?.id ?? "new"}
          building={editor.building}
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
