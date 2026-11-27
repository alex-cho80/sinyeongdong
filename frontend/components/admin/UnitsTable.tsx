"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { toast } from "sonner";
import { FormError, TextField } from "@/components/admin/form-bits";
import { IntentSelect } from "@/components/admin/IntentSelect";
import { Pager, SortTh, SourceBadge, STICKY_TD, TableFrame } from "@/components/admin/list-controls";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import {
  ASSET_KEYS,
  adminErrorMessage,
  canSeeContact,
  canWriteAssets,
  invalidateAssets,
  useDebounced,
  useUnitList,
  type ListParams,
  type Page,
  type Unit,
} from "@/lib/assets";
import { capabilitiesFor, useSetConsent, type Intent } from "@/lib/consents";
import { invalidateAfterPeopleChange, type Owner } from "@/lib/people";
import { useSession } from "@/lib/session";

const DEFAULT_PARAMS: ListParams = { q: "", sort: "", page: 1, pageSize: 50 };

export const unitLabel = (u: Pick<Unit, "dong" | "ho" | "register_unit_id">) =>
  [u.dong, u.ho].filter(Boolean).join(" ") || u.register_unit_id || "호 미상";

/**
 * 세대(호) list with each 호's owner state and consent. Consent is entered per voter unit (the
 * owner-based unit containing this 호) through the existing consent PUT; without an owner there is
 * nothing to record a consent for, so the select stays disabled. Owners are only ever created by a
 * person (소유자 지정), never automatically.
 */
export function UnitsTable({
  buildingId,
  params = DEFAULT_PARAMS,
  onSort,
  onPage,
  onEdit,
}: {
  buildingId: string;
  params?: ListParams;
  onSort?: (column: string) => void;
  onPage?: (page: number) => void;
  onEdit?: (unit: Unit) => void;
}) {
  const qc = useQueryClient();
  const { user } = useSession();
  const canWrite = canWriteAssets(user);
  const caps = capabilitiesFor(user?.role);
  const units = useUnitList(buildingId, params);
  const [assign, setAssign] = useState<Unit | null>(null);
  // intent chosen here, shown until a refetch brings a newer consent version
  const [chosen, setChosen] = useState<Record<string, { intent: Intent; version: number }>>({});
  const editor = useSetConsent({ onSettled: (client) => void client.invalidateQueries({ queryKey: ASSET_KEYS.units }) });
  const items = units.data?.items ?? [];

  if (units.isLoading) return <Skeleton className="h-32 w-full" />;
  if (units.error)
    return (
      <p role="alert" className="text-sm text-danger">
        {adminErrorMessage(units.error)}
      </p>
    );
  if (items.length === 0)
    return (
      <p className="rounded-md border border-border bg-surface p-6 text-center text-sm text-muted-foreground">
        등록된 전유부가 없습니다. 집합건축물이면 공공데이터 연계의 구역 동기화로 호 목록을 가져올 수 있습니다.
      </p>
    );

  return (
    <>
      <TableFrame label="전유부 목록">
        <table className="w-full min-w-[52rem] text-left text-sm">
          <thead className="bg-muted text-xs">
            <tr>
              <SortTh column="dong" sort={params.sort} onSort={onSort} sticky>
                동
              </SortTh>
              <SortTh column="ho" sort={params.sort} onSort={onSort}>
                호
              </SortTh>
              <SortTh sort={params.sort}>소유자</SortTh>
              <SortTh sort={params.sort}>동의</SortTh>
              <SortTh sort={params.sort}>전유부 대장 번호</SortTh>
              <SortTh sort={params.sort}>출처</SortTh>
              {canWrite && onEdit && <SortTh sort={params.sort}>관리</SortTh>}
            </tr>
          </thead>
          <tbody>
            {items.map((u) => {
              const label = unitLabel(u);
              const owners = u.owners ?? [];
              const c = u.consent ?? null;
              const pick = c && chosen[c.voter_id] && chosen[c.voter_id]!.version >= c.version ? chosen[c.voter_id]!.intent : null;
              return (
                <tr key={u.id} className="border-t border-border align-top">
                  <th scope="row" className={`px-3 py-2 text-left font-medium ${STICKY_TD}`}>
                    {u.dong ?? "—"}
                  </th>
                  <td className="px-3 py-2">{u.ho ?? "—"}</td>
                  <td className="px-3 py-2">
                    {owners.length === 0 ? (
                      <div className="space-y-1">
                        <span className="text-muted-foreground">소유자 미지정</span>
                        {canWrite && (
                          <div>
                            <Button type="button" variant="outline" size="sm" aria-label={`${label} 소유자 지정`} onClick={() => setAssign(u)}>
                              소유자 지정
                            </Button>
                          </div>
                        )}
                      </div>
                    ) : (
                      <ul className="space-y-0.5">
                        {owners.map((o) => (
                          <li key={o.owner_id}>{o.display_name}</li>
                        ))}
                      </ul>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <IntentSelect
                      aria-label={`${label} 동의 상태`}
                      value={pick ?? c?.intent ?? "UNKNOWN"}
                      disabled={!c || !caps.data}
                      busy={!!c && editor.busy.has(`${c.voter_id}:intent`)}
                      onChange={(intent) => {
                        if (!c) return;
                        setChosen((m) => ({ ...m, [c.voter_id]: { intent, version: c.version } }));
                        editor.submit(c, { intent });
                      }}
                    />
                    {owners.length === 0 ? (
                      <p className="mt-1 text-xs text-muted-foreground">소유자를 지정하면 동의를 입력할 수 있습니다.</p>
                    ) : !c ? (
                      <p className="mt-1 text-xs text-muted-foreground">산정 대상이 아닙니다(편입 필지 목록 밖이거나 재계산 전).</p>
                    ) : (c.owner_count ?? 1) > 1 || owners.length > 1 ? (
                      <p className="mt-1 text-xs text-muted-foreground">공유 대상: 동의는 공유자 전체에 대해 하나로 기록됩니다.</p>
                    ) : null}
                  </td>
                  <td className="px-3 py-2 text-xs">{u.register_unit_id ?? "—"}</td>
                  <td className="px-3 py-2">
                    <SourceBadge source={u.source} />
                  </td>
                  {canWrite && onEdit && (
                    <td className="px-3 py-2">
                      <Button type="button" variant="outline" size="sm" aria-label={`${u.dong ?? ""} ${u.ho ?? ""} 수정`} onClick={() => onEdit(u)}>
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
      <Pager page={params.page} pageSize={params.pageSize} total={units.data?.total ?? 0} onPage={onPage ?? (() => undefined)} />
      <p aria-live="polite" className="sr-only">
        {editor.announcement.text}
      </p>
      {assign && (
        <AssignOwnerDialog
          unit={assign}
          showContact={canSeeContact(user)}
          onClose={() => setAssign(null)}
          onDone={() => {
            setAssign(null);
            invalidateAssets(qc);
            invalidateAfterPeopleChange(qc);
            toast.success("소유자를 지정했습니다. 동의 대상이 다시 계산되었습니다.");
          }}
        />
      )}
    </>
  );
}

/** Pick an existing owner or register a minimal one (typed name; no personal ID number), then a UNIT ownership. */
function AssignOwnerDialog({ unit, showContact, onClose, onDone }: { unit: Unit; showContact: boolean; onClose: () => void; onDone: () => void }) {
  const ids = useId();
  const [mode, setMode] = useState<"existing" | "new">("existing");
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [contact, setContact] = useState("");
  const [verified, setVerified] = useState<"yes" | "no" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const term = useDebounced(q.trim());
  const search = useQuery({
    queryKey: ["admin", "owners", "assign-search", term] as const,
    enabled: mode === "existing" && term.length > 0,
    queryFn: () => apiFetch<Page<Owner>>(`/api/admin/people/owners?${new URLSearchParams({ q: term, page_size: "20" })}`),
  });
  const label = unitLabel(unit);

  async function submit() {
    setError(null);
    if (mode === "existing" && !picked) return setError("지정할 소유자를 선택하세요.");
    if (mode === "new" && !name.trim()) return setError("소유자 이름을 입력하세요.");
    if (verified === null) return setError("소유 정보 검증 여부를 선택하세요.");
    setBusy(true);
    try {
      let ownerId = picked;
      if (mode === "new") {
        const body: Record<string, unknown> = { kind: "PRIVATE", display_name: name.trim() };
        if (showContact && contact.trim()) body.contact = contact.trim();
        ownerId = (await apiFetch<Owner>("/api/admin/people/owners", { method: "POST", body })).id;
      }
      await apiFetch("/api/admin/people/ownerships", {
        method: "POST",
        body: { owner_id: ownerId, asset_type: "UNIT", asset_id: unit.id, verified: verified === "yes" },
      });
      onDone();
    } catch (e) {
      setError(adminErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>소유자 지정 — {label}</DialogTitle>
          <DialogDescription>이 호의 소유 정보(전유부 소유권)를 등록합니다. 개인 식별번호는 받지 않습니다. 등록하면 동의 대상이 다시 계산됩니다.</DialogDescription>
        </DialogHeader>
        <fieldset className="space-y-1">
          <legend className="text-sm font-medium">소유자</legend>
          <label className="mr-4 inline-flex items-center gap-2 text-sm">
            <input type="radio" name={`${ids}-mode`} checked={mode === "existing"} onChange={() => setMode("existing")} />
            기존 소유자 선택
          </label>
          <label className="inline-flex items-center gap-2 text-sm">
            <input type="radio" name={`${ids}-mode`} checked={mode === "new"} onChange={() => setMode("new")} />
            새 소유자 등록
          </label>
        </fieldset>
        {mode === "existing" ? (
          <div className="space-y-2">
            <label htmlFor={`${ids}-q`} className="text-sm font-medium">
              소유자 검색
            </label>
            <Input id={`${ids}-q`} value={q} maxLength={200} autoComplete="off" onChange={(e) => setQ(e.target.value)} />
            {search.data && search.data.items.length === 0 && <p className="text-xs text-muted-foreground">검색 결과가 없습니다. 새 소유자로 등록하세요.</p>}
            <div role="radiogroup" aria-label="검색된 소유자" className="max-h-48 space-y-1 overflow-auto">
              {(search.data?.items ?? []).map((o) => (
                <label key={o.id} className="flex items-center gap-2 text-sm">
                  <input type="radio" name={`${ids}-owner`} checked={picked === o.id} onChange={() => setPicked(o.id)} />
                  {o.display_name}
                </label>
              ))}
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            <TextField label="소유자 이름 (필수)" value={name} onChange={setName} maxLength={200} autoComplete="off" />
            {showContact && (
              <TextField
                label="연락처 (선택)"
                value={contact}
                onChange={setContact}
                maxLength={200}
                autoComplete="off"
                inputMode="tel"
                hint="관리자만 입력·열람할 수 있고 암호화해 저장합니다."
              />
            )}
            <p className="text-xs text-muted-foreground">국·공유(기관) 소유자나 소재불명 표시는 소유자 관리 화면에서 등록하세요.</p>
          </div>
        )}
        <fieldset className="space-y-1">
          <legend className="text-sm font-medium">소유 정보 검증</legend>
          <label className="mr-4 inline-flex items-center gap-2 text-sm">
            <input type="radio" name={`${ids}-verified`} checked={verified === "yes"} onChange={() => setVerified("yes")} />
            검증됨 (등기·대장으로 확인)
          </label>
          <label className="inline-flex items-center gap-2 text-sm">
            <input type="radio" name={`${ids}-verified`} checked={verified === "no"} onChange={() => setVerified("no")} />
            미검증 (확인 전 — 동의율은 잠정)
          </label>
        </fieldset>
        {error && <FormError>{error}</FormError>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>
            취소
          </Button>
          <Button type="button" disabled={busy} onClick={submit}>
            {busy ? "지정 중…" : "지정"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
