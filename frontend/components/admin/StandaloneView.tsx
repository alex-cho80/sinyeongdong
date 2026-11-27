"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { AssignOwnerDialog } from "@/components/admin/AssignOwnerDialog";
import { ConfirmDialog } from "@/components/admin/ConfirmDialog";
import { ConfirmOwnerNameDialog } from "@/components/admin/ConfirmOwnerName";
import { IntentSelect } from "@/components/admin/IntentSelect";
import { MemberConsent, UnitResult } from "@/components/admin/MemberConsent";
import { ListToolbar, Pager, STICKY_TD, TableFrame } from "@/components/admin/list-controls";
import { useIsNarrow } from "@/components/admin/UnitsTable";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import {
  OWNERSHIP_CLASS_LABEL,
  adminErrorMessage,
  canSeeContact,
  canWriteAssets,
  displayBuildingName,
  invalidateAssets,
  isPublicLandClass,
  maskName,
  provisionalConfirmSkipped,
  setProvisionalConfirmSkipped,
  shortAddress,
  useListParams,
  type IntentFilter,
  type OwnerState,
  type UnitOwner,
} from "@/lib/assets";
import { capabilitiesFor, useSetConsent, type Intent, type UnitRow } from "@/lib/consents";
import { invalidateAfterPeopleChange } from "@/lib/people";
import { hasRole, useSession } from "@/lib/session";
import {
  createBuildingProvisionals,
  createProvisional,
  replaceProvisional,
  useLandOnlyParcels,
  useStandaloneBuildings,
  type LandOnlyParcel,
  type StandaloneBuilding,
} from "@/lib/standalone";

type Kind = "buildings" | "parcels";

interface Row {
  id: string;
  title: string;
  sub: string;
  figures: string;
  owners: UnitOwner[];
  consent: UnitRow | null;
  /** (0012) the 토지 units of a building's lots */
  landUnits: UnitRow[];
  lotOwners: { owner_id: string; display_name: string }[];
  hint: string | null;
}

const PUBLIC_HINT = "국·공유지(또는 도로)로 보입니다 — 소유자 종류를 공공(PUBLIC)으로 지정하세요. 공공 소유자는 소유자 관리에서 등록합니다.";
const fig = (v: number | null) => (v === null ? "—" : String(v));

function buildingRow(b: StandaloneBuilding): Row {
  return {
    id: b.id,
    title: displayBuildingName({ name: b.name, parcel_address: b.parcel_address }),
    sub: [b.main_use_name, b.parcel_address ? shortAddress(b.parcel_address) : null].filter(Boolean).join(" · ") || b.register_id,
    figures: `세대 ${fig(b.household_count)} · 가구 ${fig(b.dwelling_count)} (대장 기준)`,
    owners: b.owners,
    consent: b.consent,
    landUnits: b.land_consents ?? [],
    lotOwners: b.lot_owners,
    hint: null,
  };
}

function parcelRow(p: LandOnlyParcel): Row {
  const cls = p.parcel_ownership_class;
  return {
    id: p.id,
    title: p.address ? shortAddress(p.address) : p.pnu,
    sub: [p.jimok ? `지목 ${p.jimok}` : null, p.area_m2 ? `${Number(p.area_m2).toLocaleString("ko-KR")}㎡` : null, cls ? `소유구분(참고) ${OWNERSHIP_CLASS_LABEL[cls] ?? cls}` : null]
      .filter(Boolean)
      .join(" · "),
    figures: p.pnu,
    owners: p.owners,
    consent: p.consent,
    landUnits: [],
    lotOwners: [],
    hint: isPublicLandClass(cls) || p.jimok === "도로" ? PUBLIC_HINT : null,
  };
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

function AssetConsentTable({ kind }: { kind: Kind }) {
  const qc = useQueryClient();
  const { user } = useSession();
  const canWrite = canWriteAssets(user);
  const caps = capabilitiesFor(user?.role);
  const canBulk = kind === "buildings" && hasRole(user, "ADMIN", "SUPER_ADMIN");
  const list = useListParams();
  const [owner, setOwner] = useState<OwnerState>("all");
  const [intent, setIntent] = useState<IntentFilter>("");
  const [use, setUse] = useState("");
  const [allLand, setAllLand] = useState(false);
  const filters = { owner, intent, use: use || undefined, allLand };
  const bq = useStandaloneBuildings(list.params, filters, kind === "buildings");
  const pq = useLandOnlyParcels(list.params, filters, kind === "parcels");
  const q = kind === "buildings" ? bq : pq;
  const rows: Row[] = kind === "buildings" ? (bq.data?.items ?? []).map(buildingRow) : (pq.data?.items ?? []).map(parcelRow);
  const summary = q.data?.summary;
  const narrow = useIsNarrow();
  const editor = useSetConsent({ onSettled: (client) => void client.invalidateQueries({ queryKey: ["admin"] }) });
  const [chosen, setChosen] = useState<Record<string, { intent: Intent; version: number }>>({});
  const [pending, setPending] = useState<{ row: Row; intent: Intent } | null>(null);
  const [dontAsk, setDontAsk] = useState(false);
  const [creating, setCreating] = useState<Set<string>>(new Set());
  const [assign, setAssign] = useState<{ row: Row; replace: boolean } | null>(null);
  const [rename, setRename] = useState<{ ownerId: string; name: string } | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkOpen, setBulkOpen] = useState(false);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkError, setBulkError] = useState<string | null>(null);
  const word = kind === "buildings" ? "건물" : "필지";

  const refresh = () => {
    invalidateAssets(qc);
    invalidateAfterPeopleChange(qc);
  };

  async function provisionalThenConsent(row: Row, intent: Intent) {
    setCreating((s) => new Set(s).add(row.id));
    try {
      const r = await createProvisional(kind, row.id);
      const member = r.consent?.members.find((m) => m.owner_id === r.owner_id) ?? r.consent?.members[0];
      if (member && member.version !== null) {
        // (0012) one consent per OWNER: counted in the 건물 and the 토지 rate alike
        setChosen((m) => ({ ...m, [member.owner_id]: { intent, version: member.version! } }));
        editor.submit(member, { intent });
        toast.success(
          `임시 소유자 "${r.display_name}"를 만들고 동의 상태를 기록했습니다${r.lots_added ? ` (소유자 없던 필지 ${r.lots_added}개 포함)` : ""}.`,
        );
      } else {
        toast.message(`임시 소유자 "${r.display_name}"를 만들었습니다. 산정 대상이 아니어서 동의는 기록하지 않았습니다.`);
      }
    } catch (e) {
      toast.error(e instanceof ApiError && e.status === 409 ? `이 ${word}에는 이미 소유자가 있습니다. 목록을 새로 불러옵니다.` : adminErrorMessage(e));
    } finally {
      setCreating((s) => {
        const n = new Set(s);
        n.delete(row.id);
        return n;
      });
      refresh();
    }
  }

  function choose(row: Row, intent: Intent) {
    if (provisionalConfirmSkipped()) void provisionalThenConsent(row, intent);
    else {
      setDontAsk(false);
      setPending({ row, intent });
    }
  }

  async function runBulk() {
    setBulkBusy(true);
    setBulkError(null);
    try {
      const r = await createBuildingProvisionals([...selected]);
      setBulkOpen(false);
      setSelected(new Set());
      toast.success(`임시 소유자 ${r.created}명을 만들었습니다${r.skipped ? ` (건너뜀 ${r.skipped}건)` : ""}.`);
      refresh();
    } catch (e) {
      setBulkError(adminErrorMessage(e));
    } finally {
      setBulkBusy(false);
    }
  }

  const ownerCell = (row: Row) => {
    const only = row.owners.length === 1 && !!row.owners[0]!.is_provisional;
    if (row.owners.length === 0)
      return (
        <div className="space-y-1">
          <span className="flex items-center gap-2 text-muted-foreground">
            {canBulk && (
              <input
                type="checkbox"
                aria-label={`${row.title} 선택`}
                checked={selected.has(row.id)}
                onChange={(e) =>
                  setSelected((s) => {
                    const n = new Set(s);
                    if (e.target.checked) n.add(row.id);
                    else n.delete(row.id);
                    return n;
                  })
                }
                className="h-4 w-4"
              />
            )}
            소유자 미지정
          </span>
          {row.lotOwners.length > 0 && <p className="text-xs text-muted-foreground">필지 소유자 있음 — 같은 소유자로 지정할 수 있습니다</p>}
          {canWrite && (
            <Button type="button" size="sm" aria-label={`${row.title} 소유자 지정`} onClick={() => setAssign({ row, replace: false })}>
              소유자 지정
            </Button>
          )}
        </div>
      );
    return (
      <div className="space-y-1">
        <ul className="space-y-0.5">
          {row.owners.map((o) => (
            <li key={o.owner_id} className="flex flex-wrap items-center gap-1.5">
              <span>{o.is_provisional ? o.display_name : maskName(o.display_name)}</span>
              {o.is_provisional && (
                <span className="rounded-full bg-consent-pending-soft px-2 py-0.5 text-xs font-semibold text-consent-pending-text">임시 소유자</span>
              )}
            </li>
          ))}
        </ul>
        {only && canWrite && (
          <div className="flex flex-wrap gap-1">
            <Button type="button" variant="outline" size="sm" aria-label={`${row.title} 이름 확정`} onClick={() => setRename({ ownerId: row.owners[0]!.owner_id, name: row.owners[0]!.display_name })}>
              이름 확정
            </Button>
            <Button type="button" variant="outline" size="sm" aria-label={`${row.title} 실제 소유자로 바꾸기`} onClick={() => setAssign({ row, replace: true })}>
              실제 소유자로 바꾸기
            </Button>
          </div>
        )}
      </div>
    );
  };

  const consentCell = (row: Row) => {
    const c = row.consent;
    const none = row.owners.length === 0;
    if (!none && c)
      return (
        <div className="space-y-1">
          <MemberConsent unit={c} editor={editor} caps={caps} label={row.title} mask={maskName} chosen={chosen}
            onChosen={(ownerId, i, version) => setChosen((m) => ({ ...m, [ownerId]: { intent: i, version } }))} />
          {row.landUnits.map((u) => (
            <UnitResult key={u.voter_id} unit={u} className="text-muted-foreground" />
          ))}
        </div>
      );
    return (
      <>
        <IntentSelect
          aria-label={`${row.title} 동의 상태`}
          value="UNKNOWN"
          disabled={none ? !caps.data || creating.has(row.id) : true}
          busy={creating.has(row.id)}
          onChange={(i) => {
            if (none) choose(row, i);
          }}
        />
        {none ? (
          <p className="mt-1 text-xs text-muted-foreground">{caps.data ? "동의 상태를 고르면 임시 소유자를 만들고 기록합니다." : "소유자를 지정하면 동의를 입력할 수 있습니다."}</p>
        ) : !c ? (
          <p className="mt-1 text-xs text-muted-foreground">산정 대상이 아닙니다(편입 필지 목록 밖이거나 재계산 전).</p>
        ) : null}
      </>
    );
  };

  const total = kind === "buildings" ? summary?.buildings : summary?.parcels;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <label className="space-y-1 text-sm">
          <span className="block font-medium">소유자 상태</span>
          <select aria-label="소유자 상태" value={owner} onChange={(e) => { setOwner(e.target.value as OwnerState); list.setPage(1); }} className="h-10 rounded-md border border-input bg-surface px-3">
            {OWNER_OPTIONS.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label className="space-y-1 text-sm">
          <span className="block font-medium">동의 상태</span>
          <select aria-label="동의 상태 필터" value={intent} onChange={(e) => { setIntent(e.target.value as IntentFilter); list.setPage(1); }} className="h-10 rounded-md border border-input bg-surface px-3">
            {INTENT_OPTIONS.map(([v, l]) => (
              <option key={v || "all"} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        {kind === "buildings" ? (
          <label className="space-y-1 text-sm">
            <span className="block font-medium">용도</span>
            <select aria-label="용도" value={use} onChange={(e) => { setUse(e.target.value); list.setPage(1); }} className="h-10 rounded-md border border-input bg-surface px-3">
              <option value="">전체</option>
              <option value="단독">단독주택</option>
              <option value="다가구">다가구주택</option>
              <option value="근린생활">근린생활시설</option>
            </select>
          </label>
        ) : (
          <label className="flex min-h-10 items-center gap-2 text-sm">
            <input type="checkbox" checked={allLand} onChange={(e) => { setAllLand(e.target.checked); list.setPage(1); }} className="h-4 w-4" />
            도로·공공 필지도 보기
          </label>
        )}
        <ListToolbar label={`${word} 검색`} placeholder={kind === "buildings" ? "지번, 건물명 또는 대장 번호" : "지번 또는 PNU"} onSearch={list.setQ} pageSize={list.params.pageSize} onPageSize={list.setPageSize} />
      </div>
      {summary && (
        <p data-testid="standalone-summary" className="text-sm font-medium tabular-nums">
          {word} {(total ?? 0).toLocaleString("ko-KR")} · 소유자 미지정 {summary.owner_missing.toLocaleString("ko-KR")} · 동의 {summary.agree.toLocaleString("ko-KR")}
        </p>
      )}
      {canBulk && rows.some((r) => r.owners.length === 0) && (
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" size="sm" disabled={selected.size === 0} onClick={() => setBulkOpen(true)}>
            선택한 건물에 임시 소유자 만들기 ({selected.size})
          </Button>
          <span className="text-xs text-muted-foreground">관리자 전용 · 소유자 없는 건물만 선택할 수 있습니다.</span>
        </div>
      )}
      {q.isLoading ? (
        <Skeleton className="h-32 w-full" />
      ) : q.error ? (
        <p role="alert" className="text-sm text-danger">
          {adminErrorMessage(q.error)}
        </p>
      ) : rows.length === 0 ? (
        <p className="rounded-md border border-border bg-surface p-6 text-center text-sm text-muted-foreground">
          {(total ?? 0) > 0
            ? "조건에 맞는 항목이 없습니다."
            : kind === "buildings"
              ? "호 목록이 없는 건축물(단독주택·근린생활시설 등)이 없습니다."
              : "건축물이 없는 대지(지목 '대')가 없습니다. '도로·공공 필지도 보기'를 켜면 모든 필지를 봅니다."}
        </p>
      ) : narrow ? (
        <ul aria-label={`${word} 목록`} className="space-y-3">
          {rows.map((r) => (
            <li key={r.id} data-testid="standalone-card" className="space-y-2 rounded-lg border border-border bg-surface p-3 text-sm">
              <div>
                <p className="font-semibold">{r.title}</p>
                <p className="text-xs text-muted-foreground">{r.sub}</p>
                <p className="text-xs text-muted-foreground">{r.figures}</p>
              </div>
              <div>{ownerCell(r)}</div>
              <div>{consentCell(r)}</div>
            </li>
          ))}
        </ul>
      ) : (
        <TableFrame label={`${word} 목록`}>
          <table className="w-full min-w-[52rem] text-left text-sm">
            <thead className="bg-muted text-xs">
              <tr>
                <th scope="col" className={`px-3 py-2 ${STICKY_TD}`}>
                  {kind === "buildings" ? "지번 / 건물명" : "지번"}
                </th>
                <th scope="col" className="px-3 py-2">
                  {kind === "buildings" ? "주용도" : "지목·면적"}
                </th>
                <th scope="col" className="px-3 py-2">
                  {kind === "buildings" ? "세대수·가구수" : "PNU"}
                </th>
                <th scope="col" className="px-3 py-2">
                  소유자
                </th>
                <th scope="col" className="px-3 py-2">
                  동의
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="border-t border-border align-top">
                  <th scope="row" className={`px-3 py-2 text-left font-medium ${STICKY_TD}`}>
                    {r.title}
                  </th>
                  <td className="px-3 py-2 text-xs">{r.sub || "—"}</td>
                  <td className="px-3 py-2 text-xs">{r.figures}</td>
                  <td className="px-3 py-2">{ownerCell(r)}</td>
                  <td className="px-3 py-2">{consentCell(r)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableFrame>
      )}
      <Pager page={list.params.page} pageSize={list.params.pageSize} total={q.data?.total ?? 0} onPage={list.setPage} />
      <p aria-live="polite" className="sr-only">
        {editor.announcement.text}
      </p>

      {assign && (
        <AssignOwnerDialog
          label={assign.row.title}
          assetType={kind === "buildings" ? "BUILDING" : "LAND"}
          assetId={assign.row.id}
          assetWord={word}
          description={
            kind === "buildings"
              ? "이 건물의 소유 정보를 등록합니다. 토지 소유자가 다르면 토지는 소유자 관리에서 따로 지정하세요. 개인 식별번호는 받지 않습니다."
              : "이 필지의 토지 소유 정보를 등록합니다. 개인 식별번호는 받지 않습니다."
          }
          replace={assign.replace}
          replaceFn={(ownerId, verified) => replaceProvisional(kind, assign.row.id, ownerId, verified)}
          suggestions={assign.replace ? [] : assign.row.lotOwners}
          hint={assign.row.hint}
          showContact={canSeeContact(user)}
          onClose={() => setAssign(null)}
          onDone={(reentry) => {
            setAssign(null);
            refresh();
            if (reentry) toast.warning(`실제 소유자로 바꿨습니다. 동의 대상이 새로 만들어졌으니 이 ${word}의 동의를 다시 입력하세요.`);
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
          void provisionalThenConsent(p.row, p.intent);
        }}
      >
        <p>
          이 {word}에는 아직 소유자가 없습니다. &ldquo;{pending?.row.title} 소유자(미확인)&rdquo; 임시 소유자를 만들고 동의를 기록합니다.
          {kind === "buildings" && " 아직 소유자가 없는 이 건물의 필지도 같은 임시 소유자에게 주므로, 한 번 입력한 동의가 건물 동의율과 토지 동의율에 함께 반영됩니다(이미 소유자가 있는 필지는 바꾸지 않음)."}{" "}
          소유자 명부를 확보하면 이름을 확정하세요. 동의율은 계속 잠정입니다.
        </p>
        {pending?.row.hint && <p className="mt-2 text-sm text-consent-pending-text">{pending.row.hint}</p>}
        <label className="mt-3 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={dontAsk} onChange={(e) => setDontAsk(e.target.checked)} className="h-4 w-4" />
          이번 세션에서는 다시 묻지 않기
        </label>
      </ConfirmDialog>
      <ConfirmDialog
        open={bulkOpen}
        title={`임시 소유자 ${selected.size}명 만들기`}
        confirmLabel={`${selected.size}개 건물에 만들기`}
        busy={bulkBusy}
        error={bulkError}
        onClose={() => setBulkOpen(false)}
        onConfirm={() => void runBulk()}
      >
        <p>
          선택한 {selected.size}개 건물마다 임시 소유자를 만들고, 소유자가 없는 그 건물의 필지도 함께 묶습니다(이미 소유자가 있으면 건너뜀). 소유 정보는 미검증이라 동의율은 잠정으로
          남습니다.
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
    </div>
  );
}

/**
 * (L) 단독·건물 소유자/동의 — buildings WITHOUT a 호 list (단독주택·다가구·근린생활시설 …) and parcels
 * with no building. Same owner + consent flow as the 세대 list; an explicit user action creates a
 * provisional owner (never automatic).
 */
export function StandaloneView() {
  const [tab, setTab] = useState<Kind>("buildings");
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">단독·건물 소유자/동의</h1>
      <p className="max-w-prose text-sm text-muted-foreground">
        호 목록이 없는 건축물(단독주택·다가구·근린생활시설 등)과 건축물이 없는 토지의 소유자와 동의를 입력합니다. 건물에 임시 소유자를 만들면, 아직 소유자가 없는 그
        건물의 필지도 같은 임시 소유자가 가지며, 그 사람의 동의 한 번이 건물·토지 동의율에 함께 반영됩니다. 건물과 토지의 소유자가 다르면 &lsquo;소유자 지정&rsquo;으로 각각 실제 소유자를 지정하세요.
      </p>
      <div role="tablist" aria-label="대상 종류" className="flex gap-2 border-b border-border">
        {(
          [
            ["buildings", "건물 (호 목록 없음)"],
            ["parcels", "토지만 있는 필지"],
          ] as const
        ).map(([k, l]) => (
          <button
            key={k}
            type="button"
            role="tab"
            aria-selected={tab === k}
            onClick={() => setTab(k)}
            className={`-mb-px min-h-11 border-b-2 px-3 text-sm font-semibold ${tab === k ? "border-primary text-primary" : "border-transparent text-muted-foreground"}`}
          >
            {l}
          </button>
        ))}
      </div>
      <div role="tabpanel">
        <AssetConsentTable key={tab} kind={tab} />
      </div>
    </div>
  );
}
