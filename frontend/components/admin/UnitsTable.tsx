"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { toast } from "sonner";
import { FormError, TextField } from "@/components/admin/form-bits";
import { IntentSelect } from "@/components/admin/IntentSelect";
import { Pager, SortTh, SourceBadge, STICKY_TD, TableFrame } from "@/components/admin/list-controls";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { ConfirmDialog } from "@/components/admin/ConfirmDialog";
import { ConfirmOwnerNameDialog } from "@/components/admin/ConfirmOwnerName";
import { ApiError, apiFetch } from "@/lib/api";
import {
  ASSET_KEYS,
  adminErrorMessage,
  canSeeContact,
  canWriteAssets,
  createProvisionalOwner,
  createProvisionalOwners,
  displayBuildingName,
  invalidateAssets,
  maskName,
  provisionalConfirmSkipped,
  replaceProvisionalOwner,
  setProvisionalConfirmSkipped,
  useAllUnits,
  useDebounced,
  useUnitList,
  type ListParams,
  type Page,
  type Unit,
  type UnitAcross,
  type UnitFilters,
} from "@/lib/assets";
import { capabilitiesFor, useSetConsent, type Intent } from "@/lib/consents";
import { invalidateAfterPeopleChange, type Owner } from "@/lib/people";
import { hasRole, useSession } from "@/lib/session";

const DEFAULT_PARAMS: ListParams = { q: "", sort: "", page: 1, pageSize: 50 };

export const unitLabel = (u: Pick<Unit, "dong" | "ho" | "register_unit_id">) =>
  [u.dong, u.ho].filter(Boolean).join(" ") || u.register_unit_id || "호 미상";

/** True below ~768px (rows become cards). Without matchMedia (tests, SSR) it is false. */
export function useIsNarrow(): boolean {
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    const mq = typeof window !== "undefined" ? window.matchMedia?.("(max-width: 767px)") : undefined;
    if (!mq) return;
    const on = () => setNarrow(mq.matches);
    on();
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);
  return narrow;
}

const NO_FILTERS: UnitFilters = { owner: "all", intent: "" };

/**
 * 세대(호) list with each 호's owner state and consent. Consent is entered per voter unit (the
 * owner-based unit containing this 호) through the existing consent PUT; without an owner there is
 * nothing to record a consent for, so the select stays disabled. Owners are only ever created by a
 * person (소유자 지정), never automatically.
 *
 * ``buildingId`` null = every 호 across buildings (GET /api/admin/assets/units) with a 건물 column,
 * owner/consent filters and masked owner names; below ~768px rows render as cards.
 */
export function UnitsTable({
  buildingId,
  params = DEFAULT_PARAMS,
  filters = NO_FILTERS,
  onSort,
  onPage,
  onEdit,
}: {
  buildingId: string | null;
  params?: ListParams;
  filters?: UnitFilters;
  onSort?: (column: string) => void;
  onPage?: (page: number) => void;
  onEdit?: (unit: Unit) => void;
}) {
  const qc = useQueryClient();
  const { user } = useSession();
  const canWrite = canWriteAssets(user);
  const caps = capabilitiesFor(user?.role);
  const across = buildingId === null;
  const one = useUnitList(buildingId, params);
  const all = useAllUnits(params, filters, across);
  const units = across ? all : one;
  const narrow = useIsNarrow();
  const [assign, setAssign] = useState<{ unit: Unit; replace: boolean } | null>(null);
  // (G) 동의 on a 호 without an owner: confirm, create a provisional owner, then save the consent
  const [pending, setPending] = useState<{ unit: Unit; intent: Intent } | null>(null);
  const [dontAsk, setDontAsk] = useState(false);
  const [creating, setCreating] = useState<Set<string>>(new Set());
  const [rename, setRename] = useState<{ ownerId: string; name: string } | null>(null);
  const canBulk = hasRole(user, "ADMIN", "SUPER_ADMIN");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkOpen, setBulkOpen] = useState(false);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkError, setBulkError] = useState<string | null>(null);
  // intent chosen here, shown until a refetch brings a newer consent version
  const [chosen, setChosen] = useState<Record<string, { intent: Intent; version: number }>>({});
  const editor = useSetConsent({ onSettled: (client) => void client.invalidateQueries({ queryKey: ASSET_KEYS.units }) });
  const items = (units.data?.items ?? []) as (Unit & Partial<UnitAcross>)[];
  const summary = across ? all.data?.summary : undefined;

  if (units.isLoading) return <Skeleton className="h-32 w-full" />;
  if (units.error)
    return (
      <p role="alert" className="text-sm text-danger">
        {adminErrorMessage(units.error)}
      </p>
    );

  const counts = summary && (
    <p data-testid="units-summary" className="text-sm font-medium tabular-nums">
      호 {summary.units.toLocaleString("ko-KR")} · 소유자 미지정 {summary.owner_missing.toLocaleString("ko-KR")} · 동의 {summary.agree.toLocaleString("ko-KR")}
    </p>
  );

  if (items.length === 0)
    return (
      <>
        {counts}
        <p className="rounded-md border border-border bg-surface p-6 text-center text-sm text-muted-foreground">
          {across && (summary?.units ?? 0) > 0
            ? "조건에 맞는 호가 없습니다."
            : "등록된 전유부가 없습니다. 집합건축물이면 공공데이터 연계의 구역 동기화로 호 목록을 가져올 수 있습니다."}
        </p>
      </>
    );

  const refresh = () => {
    invalidateAssets(qc);
    invalidateAfterPeopleChange(qc);
  };

  async function provisionalThenConsent(u: Unit, intent: Intent) {
    setCreating((s) => new Set(s).add(u.id));
    try {
      const r = await createProvisionalOwner(u.id);
      if (r.consent) {
        setChosen((m) => ({ ...m, [r.consent!.voter_id]: { intent, version: r.consent!.version } }));
        editor.submit(r.consent, { intent });
        toast.success(`임시 소유자 "${r.display_name}"를 만들고 동의 상태를 기록했습니다.`);
      } else {
        toast.message(`임시 소유자 "${r.display_name}"를 만들었습니다. 이 호는 산정 대상이 아니어서 동의는 기록하지 않았습니다.`);
      }
    } catch (e) {
      toast.error(e instanceof ApiError && e.status === 409 ? "이 호에는 이미 소유자가 있습니다. 목록을 새로 불러옵니다." : adminErrorMessage(e));
    } finally {
      setCreating((s) => {
        const n = new Set(s);
        n.delete(u.id);
        return n;
      });
      refresh();
    }
  }

  function chooseWithoutOwner(u: Unit, intent: Intent) {
    if (provisionalConfirmSkipped()) void provisionalThenConsent(u, intent);
    else {
      setDontAsk(false);
      setPending({ unit: u, intent });
    }
  }

  async function runBulk() {
    setBulkBusy(true);
    setBulkError(null);
    try {
      const r = await createProvisionalOwners([...selected]);
      setBulkOpen(false);
      setSelected(new Set());
      toast.success(`임시 소유자 ${r.created}명을 만들었습니다${r.skipped ? ` (이미 소유자가 있어 건너뜀 ${r.skipped}건)` : ""}.`);
      refresh();
    } catch (e) {
      setBulkError(adminErrorMessage(e));
    } finally {
      setBulkBusy(false);
    }
  }

  const buildingText = (u: Partial<UnitAcross>) =>
    displayBuildingName({ name: u.building_name ?? null, parcel_address: u.building_parcel_address ?? null });

  const ownerCell = (u: Unit, label: string) => {
    const owners = u.owners ?? [];
    const onlyProvisional = owners.length === 1 && !!owners[0]!.is_provisional;
    return owners.length === 0 ? (
      <div className="space-y-1">
        <span className="flex items-center gap-2 text-muted-foreground">
          {canBulk && (
            <input
              type="checkbox"
              aria-label={`${label} 선택`}
              checked={selected.has(u.id)}
              onChange={(e) =>
                setSelected((s) => {
                  const n = new Set(s);
                  if (e.target.checked) n.add(u.id);
                  else n.delete(u.id);
                  return n;
                })
              }
              className="h-4 w-4"
            />
          )}
          소유자 미지정
        </span>
        {canWrite && (
          <div>
            <Button type="button" variant={across ? "default" : "outline"} size="sm" aria-label={`${label} 소유자 지정`} onClick={() => setAssign({ unit: u, replace: false })}>
              소유자 지정
            </Button>
          </div>
        )}
      </div>
    ) : (
      <div className="space-y-1">
        <ul className="space-y-0.5">
          {owners.map((o) => (
            <li key={o.owner_id} className="flex flex-wrap items-center gap-1.5">
              {/* a provisional name is a placeholder, not a person's name: never masked */}
              <span>{o.is_provisional ? o.display_name : across ? maskName(o.display_name) : o.display_name}</span>
              {o.is_provisional && (
                <span className="rounded-full bg-consent-pending-soft px-2 py-0.5 text-xs font-semibold text-consent-pending-text">임시 소유자</span>
              )}
            </li>
          ))}
        </ul>
        {onlyProvisional && canWrite && (
          <div className="flex flex-wrap gap-1">
            <Button type="button" variant="outline" size="sm" aria-label={`${label} 이름 확정`} onClick={() => setRename({ ownerId: owners[0]!.owner_id, name: owners[0]!.display_name })}>
              이름 확정
            </Button>
            <Button type="button" variant="outline" size="sm" aria-label={`${label} 실제 소유자로 바꾸기`} onClick={() => setAssign({ unit: u, replace: true })}>
              실제 소유자로 바꾸기
            </Button>
          </div>
        )}
      </div>
    );
  };

  const consentCell = (u: Unit, label: string) => {
    const owners = u.owners ?? [];
    const c = u.consent ?? null;
    const pick = c && chosen[c.voter_id] && chosen[c.voter_id]!.version >= c.version ? chosen[c.voter_id]!.intent : null;
    return (
      <>
        <IntentSelect
          aria-label={`${label} 동의 상태`}
          value={pick ?? c?.intent ?? "UNKNOWN"}
          // (G) enabled without an owner too: choosing a value then creates a provisional owner
          disabled={owners.length === 0 ? !caps.data || creating.has(u.id) : !c || !caps.data}
          busy={creating.has(u.id) || (!!c && editor.busy.has(`${c.voter_id}:intent`))}
          onChange={(intent) => {
            if (owners.length === 0) return chooseWithoutOwner(u, intent);
            if (!c) return;
            setChosen((m) => ({ ...m, [c.voter_id]: { intent, version: c.version } }));
            editor.submit(c, { intent });
          }}
        />
        {owners.length === 0 ? (
          <p className="mt-1 text-xs text-muted-foreground">
            {caps.data ? "동의 상태를 고르면 임시 소유자를 만들고 기록합니다." : "소유자를 지정하면 동의를 입력할 수 있습니다."}
          </p>
        ) : !c ? (
          <p className="mt-1 text-xs text-muted-foreground">산정 대상이 아닙니다(편입 필지 목록 밖이거나 재계산 전).</p>
        ) : (c.owner_count ?? 1) > 1 || owners.length > 1 ? (
          <p className="mt-1 text-xs text-muted-foreground">공유 대상: 동의는 공유자 전체에 대해 하나로 기록됩니다.</p>
        ) : null}
      </>
    );
  };

  const editButton = (u: Unit) =>
    canWrite && onEdit ? (
      <Button type="button" variant="outline" size="sm" aria-label={`${u.dong ?? ""} ${u.ho ?? ""} 수정`} onClick={() => onEdit(u)}>
        수정
      </Button>
    ) : null;

  const ownerless = items.filter((u) => (u.owners ?? []).length === 0).length;
  return (
    <>
      {counts}
      {canBulk && ownerless > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" size="sm" disabled={selected.size === 0} onClick={() => setBulkOpen(true)}>
            선택한 호에 임시 소유자 만들기 ({selected.size})
          </Button>
          <span className="text-xs text-muted-foreground">관리자 전용 · 소유자가 없는 호만 선택할 수 있습니다.</span>
        </div>
      )}
      {narrow ? (
        <ul aria-label="전유부 목록" className="space-y-3">
          {items.map((u) => {
            const label = unitLabel(u);
            return (
              <li key={u.id} data-testid="unit-card" className="space-y-2 rounded-lg border border-border bg-surface p-3 text-sm">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    {across && <p className="text-xs text-muted-foreground">{buildingText(u)}</p>}
                    <p className="font-semibold">{label}</p>
                  </div>
                  {editButton(u)}
                </div>
                <div>{ownerCell(u, label)}</div>
                <div>{consentCell(u, label)}</div>
              </li>
            );
          })}
        </ul>
      ) : (
        <TableFrame label="전유부 목록">
          <table className="w-full min-w-[52rem] text-left text-sm">
            <thead className="bg-muted text-xs">
              <tr>
                {across ? (
                  <>
                    <SortTh column="building" sort={params.sort} onSort={onSort} sticky>
                      건물
                    </SortTh>
                    <SortTh column="dong" sort={params.sort} onSort={onSort}>
                      동
                    </SortTh>
                  </>
                ) : (
                  <SortTh column="dong" sort={params.sort} onSort={onSort} sticky>
                    동
                  </SortTh>
                )}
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
                return (
                  <tr key={u.id} className="border-t border-border align-top">
                    {across ? (
                      <>
                        <th scope="row" className={`px-3 py-2 text-left font-medium ${STICKY_TD}`}>
                          {buildingText(u)}
                        </th>
                        <td className="px-3 py-2">{u.dong ?? "—"}</td>
                      </>
                    ) : (
                      <th scope="row" className={`px-3 py-2 text-left font-medium ${STICKY_TD}`}>
                        {u.dong ?? "—"}
                      </th>
                    )}
                    <td className="px-3 py-2">{u.ho ?? "—"}</td>
                    <td className="px-3 py-2">{ownerCell(u, label)}</td>
                    <td className="px-3 py-2">{consentCell(u, label)}</td>
                    <td className="px-3 py-2 text-xs">{u.register_unit_id ?? "—"}</td>
                    <td className="px-3 py-2">
                      <SourceBadge source={u.source} />
                    </td>
                    {canWrite && onEdit && <td className="px-3 py-2">{editButton(u)}</td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </TableFrame>
      )}
      <Pager page={params.page} pageSize={params.pageSize} total={units.data?.total ?? 0} onPage={onPage ?? (() => undefined)} />
      <p aria-live="polite" className="sr-only">
        {editor.announcement.text}
      </p>
      {assign && (
        <AssignOwnerDialog
          unit={assign.unit}
          replace={assign.replace}
          showContact={canSeeContact(user)}
          onClose={() => setAssign(null)}
          onDone={(reentry) => {
            setAssign(null);
            refresh();
            if (reentry) toast.warning("실제 소유자로 바꿨습니다. 동의 대상이 새로 만들어졌으니 이 호의 동의를 다시 입력하세요.");
            else toast.success("소유자를 지정했습니다. 동의 대상이 다시 계산되었습니다.");
          }}
        />
      )}
      <ConfirmDialog
        open={pending !== null}
        title="임시 소유자를 만들고 동의를 기록할까요?"
        confirmLabel="확인"
        onClose={() => setPending(null)}
        onConfirm={() => {
          const p = pending!;
          if (dontAsk) setProvisionalConfirmSkipped(true);
          setPending(null);
          void provisionalThenConsent(p.unit, p.intent);
        }}
      >
        <p>
          이 호에는 아직 소유자가 없습니다. &ldquo;… {pending ? unitLabel(pending.unit) : ""} 소유자(미확인)&rdquo; 임시 소유자를 만들고 동의를 기록합니다. 소유자 명부를 확보하면
          이름을 확정하세요. 동의율은 계속 잠정입니다.
        </p>
        <label className="mt-3 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={dontAsk} onChange={(e) => setDontAsk(e.target.checked)} className="h-4 w-4" />
          이번 세션에서는 다시 묻지 않기
        </label>
      </ConfirmDialog>
      <ConfirmDialog
        open={bulkOpen}
        title={`임시 소유자 ${selected.size}명 만들기`}
        confirmLabel={`${selected.size}개 호에 만들기`}
        busy={bulkBusy}
        error={bulkError}
        onClose={() => setBulkOpen(false)}
        onConfirm={() => void runBulk()}
      >
        <p>
          선택한 {selected.size}개 호마다 &ldquo;… 소유자(미확인)&rdquo; 임시 소유자를 만듭니다(이미 소유자가 있는 호는 건너뜀). 소유 정보는 미검증이라 동의율은 잠정으로 남습니다.
          소유자 명부를 확보하면 이름을 확정하세요.
        </p>
      </ConfirmDialog>
      {rename && (
        <ConfirmOwnerNameDialog
          ownerId={rename.ownerId}
          currentName={rename.name}
          onClose={() => setRename(null)}
          onDone={(name) => {
            setRename(null);
            refresh();
            toast.success(`이름을 "${name}"(으)로 확정했습니다. 입력한 동의는 그대로입니다.`);
          }}
        />
      )}
    </>
  );
}

/** Pick an existing owner or register a minimal one (typed name; no personal ID number), then a UNIT ownership. */
function AssignOwnerDialog({
  unit,
  replace = false,
  showContact,
  onClose,
  onDone,
}: {
  unit: Unit;
  /** (G) replace the 호's provisional owner (the consent target is re-created) */
  replace?: boolean;
  showContact: boolean;
  onClose: () => void;
  onDone: (consentReentry: boolean) => void;
}) {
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
      if (replace) {
        const r = await replaceProvisionalOwner(unit.id, ownerId!, verified === "yes");
        onDone(r.consent_reentry_required);
        return;
      }
      await apiFetch("/api/admin/people/ownerships", {
        method: "POST",
        body: { owner_id: ownerId, asset_type: "UNIT", asset_id: unit.id, verified: verified === "yes" },
      });
      onDone(false);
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
          <DialogTitle>{replace ? "실제 소유자로 바꾸기" : "소유자 지정"} — {label}</DialogTitle>
          <DialogDescription>
            {replace
              ? "임시 소유자를 실제 소유자로 바꿉니다. 개인 식별번호는 받지 않습니다."
              : "이 호의 소유 정보(전유부 소유권)를 등록합니다. 개인 식별번호는 받지 않습니다. 등록하면 동의 대상이 다시 계산됩니다."}
          </DialogDescription>
          {replace && (
            <p role="note" data-testid="replace-warning" className="rounded-md bg-consent-pending-soft px-3 py-2 text-sm text-consent-pending-text">
              동의 대상은 소유자 기준이라 이 호의 동의 기록이 새로 만들어집니다(동의 대상 번호가 바뀜). 임시 소유자로 입력한 동의는 옮겨지지 않으니 다시 입력해야 합니다. 이전
              기록은 동의 대상자 관리의 &lsquo;재검토 필요&rsquo; 목록에 남습니다.
            </p>
          )}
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
