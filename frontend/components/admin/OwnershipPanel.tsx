"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, CircleDashed } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";
import { AssetPicker } from "@/components/admin/AssetPicker";
import { FormError, TextField } from "@/components/admin/form-bits";
import { SourceBadge } from "@/components/admin/list-controls";
import { PopulationChips } from "@/components/admin/MemberConsent";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { apiFetch } from "@/lib/api";
import { adminErrorMessage, canWriteAssets, ownerKindHint, useDebounced, useUnitList, type AssetOption, type Parcel } from "@/lib/assets";
import { ASSET_TYPE_LABEL, OWNER_PATH, invalidateAfterPeopleChange, shareText, useAssetLabel, type AssetType, type Ownership } from "@/lib/people";
import { useSession } from "@/lib/session";
import { unitPlaceLabel } from "@/lib/units";

export const CONSEQUENCE = "동의 대상이 다시 계산(재산정)되어 동의 현황의 수치가 바뀔 수 있습니다.";
const unitLabel = (u: { dong: string | null; ho: string | null; register_unit_id: string | null; id: string }) =>
  unitPlaceLabel(u.dong, u.ho) || u.register_unit_id || u.id.slice(0, 8);

export function validateShare(num: string, den: string): { num?: string; den?: string } {
  const out: { num?: string; den?: string } = {};
  const n = /^\d{1,9}$/.test(num.trim()) ? Number(num) : null;
  const d = /^\d{1,9}$/.test(den.trim()) ? Number(den) : null;
  if (d === null || d <= 0) out.den = "분모는 1 이상의 정수여야 합니다.";
  if (n === null) out.num = "분자는 0 이상의 정수여야 합니다.";
  else if (d !== null && d > 0 && n > d) out.num = "분자는 분모보다 클 수 없습니다.";
  return out;
}

/** (D') hint only: the parcel's 공유지연명 소유구분 is 국·공유지 but this owner is PRIVATE. Never blocks. */
function PublicLandHint({ parcelId, ownerKind }: { parcelId: string | null; ownerKind?: string }) {
  const q = useQuery({
    queryKey: ["admin", "parcel-ref", parcelId],
    queryFn: () => apiFetch<Parcel>(`/api/admin/assets/parcels/${parcelId}`),
    enabled: !!parcelId && ownerKind === "PRIVATE",
    staleTime: 60_000,
  });
  const hint = ownerKindHint(q.data?.parcel_ownership_class, ownerKind);
  return hint ? (
    <span role="note" data-testid="public-land-hint" className="mt-1 block rounded-md bg-consent-pending-soft px-3 py-2 text-xs text-consent-pending-text">
      {hint}
    </span>
  ) : null;
}

function OwnershipDialog({ ownerId, ownerKind, ownership, onClose, onSaved }: { ownerId: string; ownerKind?: string; ownership: Ownership | null; onClose: () => void; onSaved: (msg: string) => void }) {
  const qc = useQueryClient();
  const editing = ownership !== null;
  const [type, setType] = useState<AssetType | "">(ownership?.asset_type ?? "");
  const [asset, setAsset] = useState<AssetOption | null>(null);
  const [building, setBuilding] = useState<AssetOption | null>(null);
  const [unit, setUnit] = useState<AssetOption | null>(null);
  const [unitQ, setUnitQ] = useState("");
  const dq = useDebounced(unitQ.trim());
  const [num, setNum] = useState(ownership ? String(ownership.share_num) : "1");
  const [den, setDen] = useState(ownership ? String(ownership.share_den) : "1");
  const [verified, setVerified] = useState<"yes" | "no" | "">(ownership ? (ownership.verified ? "yes" : "no") : "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const units = useUnitList(type === "UNIT" ? (building?.id ?? null) : null, { q: dq, sort: "", page: 1, pageSize: 50 });
  const label = useAssetLabel(ownership?.asset_type ?? "LAND", ownership?.asset_id ?? null);

  const assetId = type === "UNIT" ? (unit?.id ?? "") : (asset?.id ?? "");

  const save = useMutation({
    mutationFn: () => {
      const share = { share_num: Number(num), share_den: Number(den), verified: verified === "yes" };
      return editing
        ? apiFetch<Ownership>(`${OWNER_PATH}/ownerships/${ownership.id}`, { method: "PUT", body: share })
        : apiFetch<Ownership>(`${OWNER_PATH}/ownerships`, { method: "POST", body: { owner_id: ownerId, asset_type: type, asset_id: assetId, ...share } });
    },
    onSuccess: () => {
      invalidateAfterPeopleChange(qc); // the server rebuilt voter units and recalculated
      onSaved(editing ? "소유 정보를 수정했습니다. 동의 대상이 다시 계산되었습니다." : "소유 정보를 추가했습니다. 동의 대상이 다시 계산되었습니다.");
    },
    onError: (e) => setFormError(adminErrorMessage(e)),
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const next: Record<string, string> = { ...validateShare(num, den) };
    if (!editing) {
      if (!type) next.type = "자산 종류를 선택하세요.";
      else if (!assetId) next.asset = type === "UNIT" ? "건축물과 동·호를 선택하세요." : "자산을 검색해 선택하세요.";
    }
    if (!verified) next.verified = "검증 여부를 선택하세요.";
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length === 0) save.mutate();
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{editing ? "소유 정보 수정" : "소유 정보 추가"}</DialogTitle>
          <DialogDescription>저장하면 {CONSEQUENCE}</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-3" noValidate>
          {editing ? (
            <p className="text-sm">
              <span className="font-medium">{ASSET_TYPE_LABEL[ownership.asset_type]}</span> · {label.data ?? "불러오는 중…"}
              <span className="block text-xs text-muted-foreground">자산은 바꿀 수 없습니다. 바꾸려면 삭제 후 다시 추가하세요.</span>
              {ownership.asset_type === "LAND" && <PublicLandHint parcelId={ownership.asset_id} ownerKind={ownerKind} />}
            </p>
          ) : (
            <>
              <div className="space-y-1">
                <Label htmlFor="own-type">자산 종류</Label>
                <select
                  id="own-type"
                  value={type}
                  aria-invalid={errors.type ? true : undefined}
                  onChange={(e) => {
                    setType(e.target.value as AssetType | "");
                    setAsset(null);
                    setBuilding(null);
                    setUnit(null);
                  }}
                  className="h-10 w-full rounded-md border border-input bg-surface px-3 text-sm"
                >
                  <option value="">선택</option>
                  {(Object.keys(ASSET_TYPE_LABEL) as AssetType[]).map((t) => (
                    <option key={t} value={t}>
                      {ASSET_TYPE_LABEL[t]}
                    </option>
                  ))}
                </select>
                {errors.type && (
                  <p role="alert" className="text-xs font-medium text-danger">
                    {errors.type}
                  </p>
                )}
              </div>
              {type === "LAND" && <AssetPicker kind="parcels" label="토지 (PNU 또는 지번 검색)" value={asset} onChange={setAsset} />}
              {type === "LAND" && <PublicLandHint parcelId={asset?.id ?? null} ownerKind={ownerKind} />}
              {type === "BUILDING" && <AssetPicker kind="buildings" label="건축물 (이름 또는 대장 번호 검색)" value={asset} onChange={setAsset} />}
              {type === "UNIT" && (
                <>
                  <AssetPicker
                    kind="buildings"
                    label="건축물 (이름 또는 대장 번호 검색)"
                    value={building}
                    onChange={(v) => {
                      setBuilding(v);
                      setUnit(null);
                      setUnitQ("");
                    }}
                  />
                  {building && (
                    <div className="space-y-2">
                      <TextField label="동·호 검색" value={unitQ} onChange={setUnitQ} autoComplete="off" hint="동 또는 호의 일부를 입력하면 서버에서 찾습니다." />
                      <div className="space-y-1">
                        <Label htmlFor="own-unit">동·호</Label>
                        <select
                          id="own-unit"
                          value={unit?.id ?? ""}
                          onChange={(e) => {
                            const u = units.data?.items.find((x) => x.id === e.target.value);
                            setUnit(u ? { id: u.id, label: unitLabel(u) } : null);
                          }}
                          className="h-10 w-full rounded-md border border-input bg-surface px-3 text-sm"
                        >
                          <option value="">{units.isLoading ? "불러오는 중…" : "선택"}</option>
                          {unit && !units.data?.items.some((x) => x.id === unit.id) && <option value={unit.id}>{unit.label}</option>}
                          {units.data?.items.map((u) => (
                            <option key={u.id} value={u.id}>
                              {unitLabel(u)}
                            </option>
                          ))}
                        </select>
                        {units.data && units.data.total > units.data.items.length && (
                          <p className="text-xs text-muted-foreground">
                            전체 {units.data.total}건 중 {units.data.items.length}건만 표시합니다. 동·호를 검색해 좁혀 주세요.
                          </p>
                        )}
                      </div>
                    </div>
                  )}
                </>
              )}
              {errors.asset && (
                <p role="alert" className="text-xs font-medium text-danger">
                  {errors.asset}
                </p>
              )}
            </>
          )}

          <fieldset className="space-y-1">
            <legend className="text-sm font-medium">지분 (분자 / 분모)</legend>
            <div className="flex items-start gap-2">
              <TextField label="분자" value={num} onChange={setNum} error={errors.num} inputMode="numeric" className="w-28" />
              <span aria-hidden="true" className="pt-9">
                /
              </span>
              <TextField label="분모" value={den} onChange={setDen} error={errors.den} inputMode="numeric" className="w-28" />
            </div>
          </fieldset>

          <fieldset className="space-y-1" aria-describedby={errors.verified ? "own-verified-err" : undefined}>
            <legend className="text-sm font-medium">검증 여부 (등기·대장 등으로 확인했는지)</legend>
            <label className="mr-4 inline-flex items-center gap-2 text-sm">
              <input type="radio" name="verified" checked={verified === "yes"} onChange={() => setVerified("yes")} className="h-4 w-4" />
              검증됨
            </label>
            <label className="inline-flex items-center gap-2 text-sm">
              <input type="radio" name="verified" checked={verified === "no"} onChange={() => setVerified("no")} className="h-4 w-4" />
              검증 안 됨
            </label>
            {errors.verified && (
              <p id="own-verified-err" role="alert" className="text-xs font-medium text-danger">
                {errors.verified}
              </p>
            )}
          </fieldset>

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

function OwnershipRow({ o, canWrite, onEdit, onDelete }: { o: Ownership; canWrite: boolean; onEdit: () => void; onDelete: () => void }) {
  const label = useAssetLabel(o.asset_type, o.asset_id);
  return (
    <tr className="border-t border-border align-top">
      <td className="px-3 py-2">{ASSET_TYPE_LABEL[o.asset_type]}</td>
      <td className="px-3 py-2">
        <PopulationChips pops={[o.asset_type === "LAND" ? "LAND" : "BUILDING"]} />
      </td>
      <td className="px-3 py-2">{label.isError ? "자산을 찾을 수 없습니다" : (label.data ?? "불러오는 중…")}</td>
      <td className="px-3 py-2 tabular-nums">{shareText(o)}</td>
      <td className="px-3 py-2">
        <span
          data-testid="verified-badge"
          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${o.verified ? "bg-consent-agree-soft text-consent-agree-text" : "bg-consent-unknown-soft text-consent-unknown-text"}`}
        >
          {o.verified ? <CircleCheck aria-hidden="true" className="h-3.5 w-3.5" /> : <CircleDashed aria-hidden="true" className="h-3.5 w-3.5" />}
          {o.verified ? "검증됨" : "미검증"}
        </span>
      </td>
      <td className="px-3 py-2">
        <SourceBadge source={o.source} />
      </td>
      {canWrite && (
        <td className="space-x-1 px-3 py-2">
          <Button type="button" variant="outline" size="sm" aria-label={`${ASSET_TYPE_LABEL[o.asset_type]} ${label.data ?? ""} 소유 정보 수정`} onClick={onEdit}>
            수정
          </Button>
          <Button type="button" variant="outline" size="sm" aria-label={`${ASSET_TYPE_LABEL[o.asset_type]} ${label.data ?? ""} 소유 정보 삭제`} onClick={onDelete}>
            삭제
          </Button>
        </td>
      )}
    </tr>
  );
}

/** Ownerships of one owner: add / edit / delete (delete asks first). */
export function OwnershipPanel({ ownerId, ownerKind, ownerships, onChanged }: { ownerId: string; ownerKind?: string; ownerships: Ownership[]; onChanged: (msg: string) => void }) {
  const qc = useQueryClient();
  const { user } = useSession();
  const canWrite = canWriteAssets(user);
  const [editor, setEditor] = useState<{ ownership: Ownership | null } | null>(null);
  const [removing, setRemoving] = useState<Ownership | null>(null);
  const [delError, setDelError] = useState<string | null>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  const remove = useMutation({
    mutationFn: (o: Ownership) => apiFetch(`${OWNER_PATH}/ownerships/${o.id}`, { method: "DELETE" }),
    onSuccess: () => {
      invalidateAfterPeopleChange(qc);
      setRemoving(null);
      const msg = "소유 정보를 삭제했습니다. 동의 대상이 다시 계산되었습니다.";
      toast.success(msg);
      onChanged(msg);
    },
    onError: (e) => setDelError(adminErrorMessage(e)),
  });

  return (
    <section aria-labelledby="ownerships-h" className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <h3 id="ownerships-h" className="text-base font-semibold">
          소유 정보
        </h3>
        <Button type="button" size="sm" disabled={!canWrite} onClick={() => setEditor({ ownership: null })}>
          소유 정보 추가
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        건축물·전유부 소유는 건물 동의율, 건물이 없는 토지의 소유는 토지 동의율의 근거입니다. 건물이 서 있는 필지의 토지 소유(호 소유자의 대지권 등)는 정책에서 포함하도록 정한 경우에만 토지 동의율에 들어갑니다. 편입 필지 목록 밖의 자산은 산정되지 않습니다.
      </p>
      {ownerships.length === 0 ? (
        <p className="rounded-md border border-border bg-surface p-4 text-sm text-muted-foreground">등록된 소유 정보가 없습니다. 소유 정보가 있어야 동의 대상에 포함됩니다.</p>
      ) : (
        <div className="overflow-x-auto rounded-md border border-border">
          <table aria-label="소유 정보 목록" className="w-full min-w-[34rem] text-left text-sm">
            <thead className="bg-muted text-xs">
              <tr>
                {["자산 종류", "산정 동의율", "자산", "지분", "검증", "출처", ...(canWrite ? ["관리"] : [])].map((h) => (
                  <th key={h} scope="col" className="px-3 py-2 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {ownerships.map((o) => (
                <OwnershipRow key={o.id} o={o} canWrite={canWrite} onEdit={() => setEditor({ ownership: o })} onDelete={() => { setDelError(null); setRemoving(o); }} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {editor && (
        <OwnershipDialog
          key={editor.ownership?.id ?? "new"}
          ownerId={ownerId}
          ownerKind={ownerKind}
          ownership={editor.ownership}
          onClose={() => setEditor(null)}
          onSaved={(msg) => {
            setEditor(null);
            toast.success(msg);
            onChanged(msg);
          }}
        />
      )}

      <Dialog open={removing !== null} onOpenChange={(o) => !o && setRemoving(null)}>
        <DialogContent
          role="alertdialog"
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            cancelRef.current?.focus(); // the safe choice is the default
          }}
        >
          <DialogHeader>
            <DialogTitle>소유 정보를 삭제할까요?</DialogTitle>
            <DialogDescription>삭제하면 {CONSEQUENCE} 삭제 기록은 변경 이력에 남습니다.</DialogDescription>
          </DialogHeader>
          {delError && <FormError>{delError}</FormError>}
          <div className="flex justify-end gap-2">
            <Button ref={cancelRef} type="button" variant="outline" onClick={() => setRemoving(null)}>
              취소
            </Button>
            <Button type="button" variant="destructive" disabled={remove.isPending} onClick={() => removing && remove.mutate(removing)}>
              삭제 확인
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </section>
  );
}
