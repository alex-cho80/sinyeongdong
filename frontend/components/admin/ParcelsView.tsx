"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { FormError, SaveStatus, TextField } from "@/components/admin/form-bits";
import { ListToolbar, Pager, SortTh, SourceBadge, STICKY_TD, TableFrame } from "@/components/admin/list-controls";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { AREA_RE, PNU_RE, adminErrorMessage, canWriteAssets, coOwnerRefText, fieldErrors, invalidateAssets, isPublicLandClass, useAssetList, useListParams, type Parcel } from "@/lib/assets";
import { useSession } from "@/lib/session";

function ParcelDialog({ parcel, onClose, onSaved }: { parcel: Parcel | null; onClose: () => void; onSaved: (msg: string) => void }) {
  const qc = useQueryClient();
  const editing = parcel !== null;
  const [pnu, setPnu] = useState(parcel?.pnu ?? "");
  const [address, setAddress] = useState(parcel?.address ?? "");
  const [jimok, setJimok] = useState(parcel?.jimok ?? "");
  const [area, setArea] = useState(parcel?.area_m2 != null ? String(parcel.area_m2) : "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () => {
      const common = { address: address.trim() || null, jimok: jimok.trim() || null, area_m2: area.trim() || null };
      // PNU is an identifier: always the typed text, never a number
      return editing
        ? apiFetch<Parcel>(`/api/admin/assets/parcels/${parcel.id}`, { method: "PUT", body: common })
        : apiFetch<Parcel>("/api/admin/assets/parcels", { method: "POST", body: { pnu, ...common } });
    },
    onSuccess: (p) => {
      invalidateAssets(qc);
      onSaved(editing ? `${p.pnu} 필지를 수정했습니다.` : `${p.pnu} 필지를 등록했습니다.`);
    },
    onError: (e) => {
      setFormError(adminErrorMessage(e));
      setErrors(fieldErrors(e));
    },
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const next: Record<string, string> = {};
    if (!editing && !PNU_RE.test(pnu)) next.pnu = "PNU는 숫자 19자리여야 합니다.";
    if (area.trim() && !AREA_RE.test(area.trim())) next.area_m2 = "면적은 0 이상의 숫자(소수 둘째 자리까지)로 입력하세요.";
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length === 0) save.mutate();
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{editing ? "토지 수정" : "토지 추가"}</DialogTitle>
          <DialogDescription>PNU는 숫자 19자리 필지고유번호입니다. 등록 후에는 바꿀 수 없습니다.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-3" noValidate>
          {parcel && coOwnerRefText(parcel) && (
            <p data-testid="parcel-co-owner-ref" className="rounded-md bg-muted px-3 py-2 text-xs">
              공유지연명(참고): {coOwnerRefText(parcel)}
              {isPublicLandClass(parcel.parcel_ownership_class) && " — 국·공유지이면 소유자 종류를 공공으로 지정하세요."} 참고용이며 동의율에 쓰지 않습니다.
            </p>
          )}
          <TextField label="PNU (19자리)" value={pnu} onChange={setPnu} error={errors.pnu} disabled={editing} inputMode="numeric" maxLength={19} autoComplete="off" required />
          <TextField label="주소 (지번)" value={address} onChange={setAddress} error={errors.address} maxLength={300} />
          <TextField label="지목" value={jimok} onChange={setJimok} error={errors.jimok} maxLength={50} />
          <TextField label="면적(㎡)" value={area} onChange={setArea} error={errors.area_m2} inputMode="decimal" hint="비워 두면 미확인으로 저장됩니다." />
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

export function ParcelsView() {
  const { user } = useSession();
  const canWrite = canWriteAssets(user);
  const list = useListParams();
  const q = useAssetList<Parcel>("parcels", list.params);
  const [editor, setEditor] = useState<{ parcel: Parcel | null } | null>(null);
  const [status, setStatus] = useState("");
  const { sort } = list.params;
  const items = q.data?.items ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">토지 관리</h1>
        <div className="flex flex-wrap items-center gap-2">
          <Link href="/admin/imports?kind=parcels" className="text-sm font-medium text-primary underline-offset-4 hover:underline">
            엑셀로 가져오기
          </Link>
          <Button type="button" disabled={!canWrite} onClick={() => setEditor({ parcel: null })}>
            토지 추가
          </Button>
        </div>
      </div>
      {user && !canWrite && <p className="text-sm text-muted-foreground">현재 권한으로는 열람만 할 수 있습니다.</p>}
      <SaveStatus message={status} />

      <ListToolbar label="토지 검색" placeholder="PNU, 지번(예: 214-23) 또는 주소" onSearch={list.setQ} pageSize={list.params.pageSize} onPageSize={list.setPageSize} />

      {q.isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : q.error ? (
        <p role="alert" className="text-sm text-danger">
          {adminErrorMessage(q.error)}
        </p>
      ) : items.length === 0 ? (
        <p className="rounded-md border border-border bg-surface p-6 text-center text-sm text-muted-foreground">등록된 토지가 없습니다.</p>
      ) : (
        <>
          <TableFrame label="토지 목록">
            <table className="w-full min-w-[56rem] text-left text-sm">
              <thead className="bg-muted text-xs">
                <tr>
                  <SortTh column="pnu" sort={sort} onSort={list.toggleSort} sticky>
                    지번/PNU
                  </SortTh>
                  <SortTh column="address" sort={sort} onSort={list.toggleSort}>
                    주소
                  </SortTh>
                  <SortTh column="jimok" sort={sort} onSort={list.toggleSort}>
                    지목
                  </SortTh>
                  <SortTh column="area_m2" sort={sort} onSort={list.toggleSort}>
                    면적(㎡)
                  </SortTh>
                  <SortTh sort={sort}>출처</SortTh>
                  <SortTh sort={sort}>소유구분(참고)</SortTh>
                  {canWrite && <SortTh sort={sort}>관리</SortTh>}
                </tr>
              </thead>
              <tbody>
                {items.map((p) => (
                  <tr key={p.id} className="border-t border-border">
                    <th scope="row" className={`px-3 py-2 text-left font-mono text-xs font-medium ${STICKY_TD}`}>
                      {p.pnu}
                    </th>
                    <td className="px-3 py-2">{p.address ?? "—"}</td>
                    <td className="px-3 py-2">{p.jimok ?? "—"}</td>
                    <td className="px-3 py-2 tabular-nums">{p.area_m2 ?? "—"}</td>
                    <td className="px-3 py-2">
                      <SourceBadge source={p.source} />
                    </td>
                    <td className="px-3 py-2 text-xs" title="공유지연명정보(V-World) 참고값 — 동의율에 쓰지 않음">
                      {coOwnerRefText(p) ?? "—"}
                    </td>
                    {canWrite && (
                      <td className="px-3 py-2">
                        <Button type="button" variant="outline" size="sm" aria-label={`${p.pnu} 수정`} onClick={() => setEditor({ parcel: p })}>
                          수정
                        </Button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </TableFrame>
          <Pager page={list.params.page} pageSize={list.params.pageSize} total={q.data?.total ?? 0} onPage={list.setPage} />
        </>
      )}

      {editor && (
        <ParcelDialog
          key={editor.parcel?.id ?? "new"}
          parcel={editor.parcel}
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
