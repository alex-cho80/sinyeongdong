"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { CheckField, FormError, SaveStatus, TextField } from "@/components/admin/form-bits";
import { ListToolbar, Pager, SortTh, SourceBadge, STICKY_TD, TableFrame } from "@/components/admin/list-controls";
import { OwnerConsentCell, OwnerConsentPanel } from "@/components/admin/OwnerConsentPanel";
import { OwnershipPanel } from "@/components/admin/OwnershipPanel";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { adminErrorMessage, canSeeContact, canWriteAssets, fieldErrors, useListParams } from "@/lib/assets";
import { AGENCY_HELP, AGENCY_LABEL, AGENCY_REQUIRED, CONTACT_UNREADABLE, OWNER_KIND_LABEL, looksLikeAgency, normaliseAgency, OWNER_PATH, WHEREABOUTS_NOTE_MAX, invalidateAfterPeopleChange, maskContact, useOwner, useOwnerList, type Owner, type OwnerKind } from "@/lib/people";
import { useSession } from "@/lib/session";
import { ConfirmOwnerNameDialog } from "@/components/admin/ConfirmOwnerName";
import { PublicExcludedBadge } from "@/components/admin/PublicExcludedBadge";
import { usePublicOwnersExcluded } from "@/lib/settings";

function Flags({ o }: { o: Owner }) {
  const flags = [
    o.whereabouts_unknown && "소재불명",
    o.address_mismatch && "주소 불일치",
    o.rrn_absent_in_register && "대장에 등록번호 없음",
  ].filter(Boolean) as string[];
  if (flags.length === 0 && !o.whereabouts_note) return <span className="text-muted-foreground">—</span>;
  return (
    <div className="space-y-1">
      <ul className="flex flex-wrap gap-1">
        {flags.map((f) => (
          <li key={f} className="rounded-full bg-consent-pending-soft px-2 py-0.5 text-xs font-semibold text-consent-pending-text">
            {f}
          </li>
        ))}
      </ul>
      {o.whereabouts_note && <p className="text-xs text-muted-foreground">{o.whereabouts_note}</p>}
    </div>
  );
}

/** Masked by default; 보기 reveals this one row until it unmounts (navigation). Nothing is stored. */
function ContactCell({ name, contact, unreadable }: { name: string; contact: string | null | undefined; unreadable?: boolean }) {
  const [shown, setShown] = useState(false);
  // stored but not decryptable with the current CONNECTION_ENC_KEY (the server sends no value)
  if (unreadable) return <span className="text-xs text-danger">{CONTACT_UNREADABLE}</span>;
  if (!contact) return <span className="text-muted-foreground">—</span>;
  return (
    <div className="flex items-center gap-2">
      <span data-testid="contact-value" className="font-mono text-xs">
        {shown ? contact : maskContact(contact)}
      </span>
      <Button type="button" variant="outline" size="sm" aria-pressed={shown} aria-label={`${name} 연락처 ${shown ? "숨기기" : "보기"}`} onClick={() => setShown((v) => !v)}>
        {shown ? "숨기기" : "보기"}
      </Button>
    </div>
  );
}

function OwnerDialog({ owner, onClose, onSaved }: { owner: Owner | null; onClose: () => void; onSaved: (msg: string) => void }) {
  const qc = useQueryClient();
  const { user } = useSession();
  const showContact = canSeeContact(user);
  // same roles as contact (ADMIN / SUPER_ADMIN): the backend refuses the 소재불명 flag for others
  const canSetWhereabouts = canSeeContact(user);
  const editing = owner !== null;
  const [kind, setKind] = useState<OwnerKind | "">(owner?.kind ?? "");
  const [name, setName] = useState(owner?.display_name ?? "");
  const [agency, setAgency] = useState(owner?.agency_id ?? "");
  const [rrnAbsent, setRrnAbsent] = useState(owner?.rrn_absent_in_register ?? false);
  const [mismatch, setMismatch] = useState(owner?.address_mismatch ?? false);
  const [unknownWhere, setUnknownWhere] = useState(owner?.whereabouts_unknown ?? false);
  const [note, setNote] = useState(owner?.whereabouts_note ?? "");
  const [contact, setContact] = useState("");
  const [clearContact, setClearContact] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  // 재산관리청 names already in use: suggestions so the same agency is typed identically
  const agencies = useQuery({
    queryKey: ["admin", "agencies"],
    queryFn: () => apiFetch<{ items: string[] }>(`${OWNER_PATH}/agencies`),
    enabled: kind === "PUBLIC",
    staleTime: 60_000,
  });

  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = {
        kind,
        display_name: name.trim(),
        agency_id: kind === "PUBLIC" ? normaliseAgency(agency) : null,
        rrn_absent_in_register: rrnAbsent,
        address_mismatch: mismatch,
        whereabouts_unknown: unknownWhere,
        whereabouts_note: note.trim() || null,
      };
      // contact is only ever sent when an admin typed one (or asked to clear it); blank = unchanged
      if (showContact && contact.trim()) body.contact = contact.trim();
      else if (showContact && editing && clearContact) body.contact = null;
      return editing
        ? apiFetch<Owner>(`${OWNER_PATH}/owners/${owner.id}`, { method: "PUT", body })
        : apiFetch<Owner>(`${OWNER_PATH}/owners`, { method: "POST", body });
    },
    onSuccess: (o) => {
      invalidateAfterPeopleChange(qc);
      onSaved(editing ? `${o.display_name} 소유자를 수정했습니다.` : `${o.display_name} 소유자를 등록했습니다. 소유 정보(토지·건축물·전유부)를 추가해야 동의 대상에 포함됩니다.`);
    },
    onError: (e) => {
      setFormError(adminErrorMessage(e));
      setErrors(fieldErrors(e));
    },
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const next: Record<string, string> = {};
    if (!kind) next.kind = "소유자 종류를 선택하세요.";
    if (!name.trim()) next.display_name = "표시명을 입력하세요.";
    if (kind === "PUBLIC" && !normaliseAgency(agency)) next.agency_id = AGENCY_REQUIRED;
    if (unknownWhere && !note.trim()) next.whereabouts_note = "소재불명으로 표시하려면 확인 근거를 입력하세요.";
    if (note.trim().length > WHEREABOUTS_NOTE_MAX) next.whereabouts_note = `${WHEREABOUTS_NOTE_MAX}자 이하로 입력하세요.`;
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length === 0) save.mutate();
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{editing ? "소유자 수정" : "소유자 추가"}</DialogTitle>
          <DialogDescription>소유자 정보를 바꾸면 동의 대상이 다시 계산됩니다. 개인 식별번호는 입력받지 않습니다.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-3" noValidate>
          <div className="space-y-1">
            <Label htmlFor="owner-kind">종류</Label>
            <select
              id="owner-kind"
              value={kind}
              aria-invalid={errors.kind ? true : undefined}
              onChange={(e) => {
                const k = e.target.value as OwnerKind | "";
                setKind(k);
                // prefill the 재산관리청 이름 from an agency-like 표시명 (editable; never overwrites a typed value)
                if (k === "PUBLIC" && !agency.trim() && looksLikeAgency(name)) setAgency(normaliseAgency(name));
              }}
              className="h-10 w-full rounded-md border border-input bg-surface px-3 text-sm"
            >
              <option value="">선택</option>
              {(Object.keys(OWNER_KIND_LABEL) as OwnerKind[]).map((k) => (
                <option key={k} value={k}>
                  {OWNER_KIND_LABEL[k]}
                </option>
              ))}
            </select>
            {errors.kind && (
              <p role="alert" className="text-xs font-medium text-danger">
                {errors.kind}
              </p>
            )}
          </div>
          <TextField label="표시명" value={name} onChange={setName} error={errors.display_name} maxLength={200} autoComplete="off" required />
          {kind === "PUBLIC" && (
            <div className="space-y-1">
              <Label htmlFor="owner-agency">
                {AGENCY_LABEL} <span aria-hidden="true">*</span>
              </Label>
              <input
                id="owner-agency"
                list="owner-agency-names"
                value={agency}
                onChange={(e) => setAgency(e.target.value)}
                onBlur={() => setAgency((a) => normaliseAgency(a))}
                maxLength={64}
                autoComplete="off"
                required
                aria-required="true"
                aria-invalid={errors.agency_id ? true : undefined}
                aria-describedby="owner-agency-help"
                className="h-10 w-full rounded-md border border-input bg-surface px-3 text-sm"
              />
              <datalist id="owner-agency-names" data-testid="agency-suggestions">
                {(agencies.data?.items ?? []).map((a) => (
                  <option key={a} value={a} />
                ))}
              </datalist>
              <p id="owner-agency-help" className="text-xs text-muted-foreground">
                {AGENCY_HELP}
              </p>
              {errors.agency_id && (
                <p role="alert" className="text-xs font-medium text-danger">
                  {errors.agency_id}
                </p>
              )}
            </div>
          )}
          <fieldset className="space-y-1.5">
            <legend className="text-sm font-medium">소재 확인 표시</legend>
            <CheckField
              label="소재불명"
              checked={unknownWhere}
              onChange={setUnknownWhere}
              disabled={!canSetWhereabouts}
              hint={
                canSetWhereabouts
                  ? "소재불명인 소유자는 동의 대상(분모)에서 빠집니다. 확인 근거를 아래에 반드시 적으세요."
                  : "소재불명 표시는 관리자·최고관리자만 바꿀 수 있습니다."
              }
            />
            <CheckField label="주소 불일치" checked={mismatch} onChange={setMismatch} />
            <CheckField label="대장에 등록번호 없음" checked={rrnAbsent} onChange={setRrnAbsent} />
          </fieldset>
          <TextField
            label={unknownWhere ? "소재불명 근거 (필수)" : "소재 메모"}
            value={note}
            onChange={setNote}
            error={errors.whereabouts_note}
            maxLength={WHEREABOUTS_NOTE_MAX}
            required={unknownWhere}
          />
          {showContact && (
            <div className="space-y-1.5">
              <TextField
                label="연락처"
                value={contact}
                onChange={setContact}
                error={errors.contact}
                autoComplete="off"
                inputMode="tel"
                maxLength={200}
                data-1p-ignore
                data-lpignore="true"
                data-bwignore
                data-form-type="other"
                hint={
                  editing && owner.contact_unreadable
                    ? "등록된 연락처를 복호화할 수 없습니다(암호키 확인). 새 값을 입력하면 교체되고, 지우기를 선택하면 삭제됩니다."
                    : editing && owner.contact
                      ? "등록된 연락처가 있습니다. 바꿀 때만 새 값을 입력하세요."
                      : "관리자만 입력·열람할 수 있습니다."
                }
              />
              {editing && (owner.contact || owner.contact_unreadable) && <CheckField label="등록된 연락처 지우기" checked={clearContact} onChange={setClearContact} />}
            </div>
          )}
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

function OwnerDetail({ ownerId, onClose, onChanged }: { ownerId: string; onClose: () => void; onChanged: (msg: string) => void }) {
  const q = useOwner(ownerId);
  const o = q.data;
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="!left-auto !right-0 !top-0 h-full max-h-screen !w-full max-w-2xl !translate-x-0 !translate-y-0 content-start overflow-y-auto rounded-none">
        <DialogHeader>
          <DialogTitle>{o ? `${o.display_name} · 소유 정보` : "소유자"}</DialogTitle>
          <DialogDescription>소유 정보를 추가·수정·삭제하면 동의 대상이 다시 계산됩니다.</DialogDescription>
        </DialogHeader>
        {q.isLoading ? (
          <Skeleton className="h-32 w-full" />
        ) : q.error ? (
          <p role="alert" className="text-sm text-danger">
            {adminErrorMessage(q.error)}
          </p>
        ) : o ? (
          <>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
              <dt className="text-muted-foreground">종류</dt>
              <dd>
                {OWNER_KIND_LABEL[o.kind]}
                {o.agency_id ? ` · ${o.agency_id}` : ""}
              </dd>
              <dt className="text-muted-foreground">출처</dt>
              <dd>
                <SourceBadge source={o.source} />
              </dd>
            </dl>
            <OwnerConsentPanel ownerId={o.id} name={o.display_name} />
            <OwnershipPanel ownerId={o.id} ownerKind={o.kind} ownerships={o.ownerships ?? []} onChanged={onChanged} />
          </>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

export function OwnersView() {
  const { user } = useSession();
  const publicExcluded = usePublicOwnersExcluded(); // (0014) '산정 제외(공공)' badge
  const canWrite = canWriteAssets(user);
  const list = useListParams();
  const qc = useQueryClient();
  const [onlyProvisional, setOnlyProvisional] = useState(false);
  const q = useOwnerList(list.params, onlyProvisional ? true : null);
  const [rename, setRename] = useState<Owner | null>(null);
  const [editor, setEditor] = useState<{ owner: Owner | null } | null>(null);
  const [detail, setDetail] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const { sort } = list.params;
  const items = q.data?.items ?? [];
  // the column exists only for admins AND only when the API actually returned the field
  const showContact = canSeeContact(user) && items.some((o) => "contact" in o);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">소유자 관리</h1>
        <div className="flex flex-wrap items-center gap-2">
          <Link href="/admin/imports?kind=owners" className="text-sm font-medium text-primary underline-offset-4 hover:underline">
            엑셀로 가져오기
          </Link>
          <Button type="button" disabled={!canWrite} onClick={() => setEditor({ owner: null })}>
            소유자 추가
          </Button>
        </div>
      </div>
      {user && !canWrite && <p className="text-sm text-muted-foreground">현재 권한으로는 열람만 할 수 있습니다.</p>}
      <p className="text-xs text-muted-foreground">개인 식별번호(주민번호 등)는 이 시스템에 저장하거나 표시하지 않습니다.</p>
      <SaveStatus message={status} />

      <div className="flex flex-wrap items-end gap-3">
        <ListToolbar label="소유자 검색" placeholder="표시명 또는 재산관리청 이름" onSearch={list.setQ} pageSize={list.params.pageSize} onPageSize={list.setPageSize} />
        <label className="flex min-h-10 items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={onlyProvisional}
            onChange={(e) => {
              setOnlyProvisional(e.target.checked);
              list.setPage(1);
            }}
            className="h-4 w-4"
          />
          임시 소유자만 보기
        </label>
      </div>

      {q.isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : q.error ? (
        <p role="alert" className="text-sm text-danger">
          {adminErrorMessage(q.error)}
        </p>
      ) : items.length === 0 ? (
        <p className="rounded-md border border-border bg-surface p-6 text-center text-sm text-muted-foreground">등록된 소유자가 없습니다.</p>
      ) : (
        <>
          <TableFrame label="소유자 목록">
            <table className="w-full min-w-[56rem] text-left text-sm">
              <thead className="bg-muted text-xs">
                <tr>
                  <SortTh column="display_name" sort={sort} onSort={list.toggleSort} sticky>
                    표시명
                  </SortTh>
                  <SortTh column="kind" sort={sort} onSort={list.toggleSort}>
                    종류
                  </SortTh>
                  <SortTh sort={sort}>동의 · 반영 동의율</SortTh>
                  <SortTh sort={sort}>소재 확인</SortTh>
                  <SortTh sort={sort}>출처</SortTh>
                  {showContact && <SortTh sort={sort}>연락처</SortTh>}
                  <SortTh sort={sort}>관리</SortTh>
                </tr>
              </thead>
              <tbody>
                {items.map((o) => (
                  <tr key={o.id} className="border-t border-border align-top">
                    <th scope="row" className={`px-3 py-2 text-left font-medium ${STICKY_TD}`}>
                      {o.display_name}
                      {o.kind === "PUBLIC" && publicExcluded && (
                        <div className="mt-1">
                          <PublicExcludedBadge />
                        </div>
                      )}
                      {o.is_provisional && (
                        <div className="mt-1 flex flex-wrap items-center gap-1.5">
                          <span className="rounded-full bg-consent-pending-soft px-2 py-0.5 text-xs font-semibold text-consent-pending-text">임시 소유자</span>
                          {canWrite && (
                            <Button type="button" variant="outline" size="sm" aria-label={`${o.display_name} 이름 확정`} onClick={() => setRename(o)}>
                              이름 확정
                            </Button>
                          )}
                        </div>
                      )}
                    </th>
                    <td className="px-3 py-2">
                      {OWNER_KIND_LABEL[o.kind]}
                      {o.agency_id && <div className="text-xs text-muted-foreground">{o.agency_id}</div>}
                    </td>
                    <td className="px-3 py-2">
                      <OwnerConsentCell ownerId={o.id} />
                    </td>
                    <td className="px-3 py-2">
                      <Flags o={o} />
                    </td>
                    <td className="px-3 py-2">
                      <SourceBadge source={o.source} />
                    </td>
                    {showContact && (
                      <td className="px-3 py-2">
                        <ContactCell key={`${o.id}:${q.dataUpdatedAt}`} name={o.display_name} contact={o.contact} unreadable={o.contact_unreadable} />
                      </td>
                    )}
                    <td className="space-x-1 px-3 py-2">
                      <Button type="button" variant="outline" size="sm" aria-label={`${o.display_name} 소유 정보`} onClick={() => setDetail(o.id)}>
                        소유 정보
                      </Button>
                      {canWrite && (
                        <Button type="button" variant="outline" size="sm" aria-label={`${o.display_name} 수정`} onClick={() => setEditor({ owner: o })}>
                          수정
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableFrame>
          <Pager page={list.params.page} pageSize={list.params.pageSize} total={q.data?.total ?? 0} onPage={list.setPage} />
        </>
      )}

      {editor && (
        <OwnerDialog
          key={editor.owner?.id ?? "new"}
          owner={editor.owner}
          onClose={() => setEditor(null)}
          onSaved={(msg) => {
            setEditor(null);
            setStatus(msg);
            toast.success(msg);
          }}
        />
      )}
      {detail && <OwnerDetail ownerId={detail} onClose={() => setDetail(null)} onChanged={setStatus} />}
      {rename && (
        <ConfirmOwnerNameDialog
          ownerId={rename.id}
          currentName={rename.display_name}
          onClose={() => setRename(null)}
          onDone={(name) => {
            setRename(null);
            invalidateAfterPeopleChange(qc);
            setStatus(`이름을 "${name}"(으)로 확정했습니다.`);
          }}
        />
      )}
    </div>
  );
}
