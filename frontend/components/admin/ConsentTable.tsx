"use client";

/**
 * 동의 대상자 목록 (0012): the units of ONE population (tabs 건물 / 토지). Each unit lists its
 * members — one editable row per OWNER (동의 상태, 동의서 제출, 검증, 확인일, 방법, 비고) — and the
 * unit's DERIVED result (공유: agree count / members against the joint threshold). A person's consent
 * is entered once and shows in every unit (both populations) the person belongs to.
 */
import { Copy, HelpCircle } from "lucide-react";
import { Fragment, useEffect, useId, useMemo, useState } from "react";
import { toast } from "sonner";
import { ExplainDialog } from "@/components/admin/ExplainDialog";
import { InlineEditCell } from "@/components/admin/InlineEditCell";
import { IntentLabel, IntentSelect } from "@/components/admin/IntentSelect";
import { PopulationChips, memberSelectLabel, populationLine } from "@/components/admin/MemberConsent";
import { useIsNarrow } from "@/components/admin/UnitsTable";
import { Button } from "@/components/ui/button";
import {
  HOUSING_LABEL,
  INTENTS,
  INTENT_LABEL,
  METHOD_MAX,
  NOTE_MAX,
  POPULATION_LABEL,
  coOwnerMismatch,
  jointLine,
  shortId,
  useAssetOptions,
  useConsentList,
  useOwnerPopulations,
  useSetConsent,
  type Capabilities,
  type ConsentFilters,
  type ConsentRow,
  type Intent,
  type Population,
  type UnitRow,
} from "@/lib/consents";
import { formatDateTime } from "@/lib/public";
import { cn } from "@/lib/utils";

type Editor = ReturnType<typeof useSetConsent>;

const PAGE_SIZES = [50, 100, 200] as const;
const nameOf = (m: ConsentRow) => m.display_name || `소유자 ${shortId(m.owner_id)}`;

const VERIFY_RULE =
  "동의 상태나 동의서 제출을 바꾸면 이미 검증된 동의서는 검증이 해제됩니다. 다시 검증하려면 검증 권한자가 확인해야 합니다. 동의서가 제출되지 않은 소유자는 검증할 수 없습니다.";
const JOINT_RULE =
  "공유(여러 소유자) 대상은 각 공유자의 동의를 따로 입력합니다. 동의한 공유자 비율이 정책의 공유자 기준(예: 4분의 3) 이상이면 '동의', 남은 사람이 모두 동의해도 기준에 못 미치면 '비동의', 그 밖에는 '미확인'(보류가 있으면 '보류')입니다. 공식 동의율에는 검증된 동의서를 낸 공유자만 셉니다. (잠정 규칙, 행정기관 확인 필요)";

// ---- small pieces -----------------------------------------------------------
function HeaderHelp({ text, label }: { text: string; label: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <span className="relative inline-flex">
      <button
        type="button"
        aria-label={label}
        aria-describedby={open ? id : undefined}
        aria-expanded={open}
        onClick={() => setOpen(true)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
        className="rounded-full text-muted-foreground hover:text-foreground"
      >
        <HelpCircle aria-hidden="true" className="h-4 w-4" />
      </button>
      {open && (
        <span role="tooltip" id={id} className="absolute left-0 top-6 z-40 w-72 rounded-md border border-border bg-surface p-2 text-left text-xs font-normal text-foreground shadow-md">
          {text}
        </span>
      )}
    </span>
  );
}

function CopyId({ id }: { id: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      <code title={id} className="text-xs">
        {shortId(id)}
      </code>
      <button
        type="button"
        aria-label={`법적 동의 대상 식별번호 ${shortId(id)} 복사`}
        className="rounded-sm p-1 text-muted-foreground hover:text-foreground"
        onClick={() => {
          void navigator.clipboard?.writeText(id).then(
            () => toast.success("식별번호를 복사했습니다."),
            () => toast.error("복사하지 못했습니다."),
          );
        }}
      >
        <Copy aria-hidden="true" className="h-3.5 w-3.5" />
      </button>
    </span>
  );
}

function housingText(value: string | null) {
  if (!value) return "—";
  return value
    .split(", ")
    .map((t) => HOUSING_LABEL[t] ?? t)
    .join(", ");
}

function place(u: UnitRow): string {
  const parts = [u.jibun, u.building_name, [u.dong, u.ho].filter(Boolean).join(" ") || null].filter(Boolean);
  return parts.join(" · ") || "—";
}

// ---- filters ---------------------------------------------------------------
function AssetFilter({ kind, label, value, onChange }: { kind: "buildings" | "parcels"; label: string; value: string; onChange: (id: string) => void }) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<{ id: string; label: string } | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setQ(text.trim()), 300);
    return () => clearTimeout(t);
  }, [text]);
  const opts = useAssetOptions(kind, q);
  const list = opts.data ?? [];
  const extra = picked && value === picked.id && !list.some((o) => o.id === picked.id) ? [picked] : [];
  const inputId = useId();
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={inputId} className="text-xs font-medium text-muted-foreground">
        {label}
      </label>
      <div className="flex gap-1">
        <input id={inputId} type="search" placeholder="검색" aria-label={`${label} 검색`} value={text} onChange={(e) => setText(e.target.value)}
          className="h-9 w-28 rounded-md border border-input bg-surface px-2 text-sm" />
        <select
          aria-label={`${label} 선택`}
          value={value}
          onChange={(e) => {
            const o = [...extra, ...list].find((x) => x.id === e.target.value);
            setPicked(o ?? null);
            onChange(e.target.value);
          }}
          className="h-9 w-44 rounded-md border border-input bg-surface px-2 text-sm"
        >
          <option value="">전체</option>
          {[...extra, ...list].map((o) => (
            <option key={o.id} value={o.id}>
              {o.label}
            </option>
          ))}
        </select>
      </div>
    </div>
  );
}

// ---- one owner's controls (shared by the table row and the mobile card) ------
function useMemberBits(m: ConsentRow, caps: Capabilities) {
  const reasonId = useId();
  const noRecord = m.version === null;
  const verifyReason = !caps.verify ? "검증은 동의 검토 권한이 있는 사용자만 할 수 있습니다." : !m.document_submitted ? "제출된 동의서가 있어야 검증할 수 있습니다." : null;
  return { reasonId, noRecord, verifyReason, who: nameOf(m) };
}

function OwnerName({ m, pops }: { m: ConsentRow; pops: Population[] | undefined }) {
  return (
    <>
      <span>{nameOf(m)}</span>
      {m.is_provisional && <span className="ml-1 rounded-full bg-consent-pending-soft px-1.5 py-0.5 text-[11px] font-semibold text-consent-pending-text">임시</span>}
      {m.whereabouts_unknown && <span className="block text-xs font-normal text-muted-foreground">소재불명</span>}
      <PopulationChips pops={pops} className="mt-1 flex" />
    </>
  );
}

function IntentControl({ m, editor, caps, pops }: { m: ConsentRow; editor: Editor; caps: Capabilities; pops: Population[] | undefined }) {
  const { noRecord, who } = useMemberBits(m, caps);
  const line = populationLine(pops);
  return (
    <>
      <IntentSelect aria-label={memberSelectLabel(who)} value={m.intent} disabled={!caps.data || noRecord}
        busy={editor.busy.has(`${m.owner_id}:intent`)} onChange={(intent) => editor.submit(m, { intent })} />
      {editor.busy.has(`${m.owner_id}:intent`) && <p className="mt-1 text-xs text-muted-foreground">저장 중</p>}
      {noRecord && <p className="mt-1 text-xs text-muted-foreground">재계산 후 입력할 수 있습니다.</p>}
      {line && pops?.length === 2 && <p className="mt-1 text-xs text-muted-foreground">{line}</p>}
      {editor.notices.has(m.owner_id) && (
        <p className="mt-1 text-xs font-medium text-consent-pending-text">검증이 해제되었습니다. 다시 검증해야 공식 동의율에 반영됩니다.</p>
      )}
    </>
  );
}

function useDocChecks({ m, editor, caps }: { m: ConsentRow; editor: Editor; caps: Capabilities }) {
  const { reasonId, noRecord, verifyReason, who } = useMemberBits(m, caps);
  return {
    submitted: (
      <input type="checkbox" className="h-5 w-5" aria-label={`${who} 동의서 제출`} aria-busy={editor.busy.has(`${m.owner_id}:document_submitted`) || undefined}
        checked={m.document_submitted} disabled={!caps.data || noRecord} onChange={(e) => editor.submit(m, { document_submitted: e.target.checked })} />
    ),
    verified: (
      <>
        <input type="checkbox" className="h-5 w-5" aria-label={`${who} 검증`} aria-describedby={verifyReason ? reasonId : undefined}
          aria-busy={editor.busy.has(`${m.owner_id}:document_verified`) || undefined} checked={m.document_verified}
          disabled={!caps.verify || !m.document_submitted || noRecord} onChange={(e) => editor.submit(m, { document_verified: e.target.checked })} />
        {verifyReason && (
          <span id={reasonId} className="sr-only">
            {verifyReason}
          </span>
        )}
      </>
    ),
    confirmed: (
      <InlineEditCell label={`${who} 확인일`} type="date" value={m.confirmed_on} disabled={!caps.data || noRecord}
        saving={editor.busy.has(`${m.owner_id}:confirmed_on`)} onCommit={(v) => editor.submit(m, { confirmed_on: v })} />
    ),
    method: (
      <InlineEditCell label={`${who} 확인 방법`} value={m.method} maxLength={METHOD_MAX} disabled={!caps.data || noRecord}
        saving={editor.busy.has(`${m.owner_id}:method`)} onCommit={(v) => editor.submit(m, { method: v })} />
    ),
    note: (
      <InlineEditCell label={`${who} 비고`} value={m.note} maxLength={NOTE_MAX} disabled={!caps.data || noRecord}
        saving={editor.busy.has(`${m.owner_id}:note`)} className="max-w-[16rem]" onCommit={(v) => editor.submit(m, { note: v })} />
    ),
  };
}

function MemberCells({ m, editor, caps, pops }: { m: ConsentRow; editor: Editor; caps: Capabilities; pops: Population[] | undefined }) {
  const c = useDocChecks({ m, editor, caps });
  return (
    <>
      <th scope="row" className="sticky left-0 z-10 w-[9rem] min-w-[9rem] bg-surface px-3 py-2 text-left align-top font-medium">
        <OwnerName m={m} pops={pops} />
      </th>
      <td className="sticky left-[9rem] z-10 min-w-[10.5rem] bg-surface px-3 py-2 align-top">
        <IntentControl m={m} editor={editor} caps={caps} pops={pops} />
      </td>
      <td className="px-3 py-2 align-top">{c.submitted}</td>
      <td className="px-3 py-2 align-top">{c.verified}</td>
      <td className="px-3 py-2 align-top">{c.confirmed}</td>
      <td className="px-3 py-2 align-top">{c.method}</td>
      <td className="px-3 py-2 align-top">{c.note}</td>
      <td className="px-3 py-2 align-top text-xs">
        {m.updated_by ? <code title={m.updated_by}>{shortId(m.updated_by)}</code> : "—"}
        <br />
        {formatDateTime(m.updated_at)}
      </td>
    </>
  );
}

/** The derived unit result with the 공유 line and the official / excluded / reference notes. */
function ResultBlock({ u }: { u: UnitRow }) {
  return (
    <div data-testid={`unit-result-${u.voter_id}`}>
      <IntentLabel intent={u.result} />
      {u.owner_count > 1 && <p className="mt-1 text-xs text-muted-foreground">{jointLine(u)}</p>}
      {u.result === "AGREE" && !u.official && <p className="mt-1 text-xs text-consent-pending-text">동의서 검증 전 (공식 미반영)</p>}
      {u.excluded && <p className="mt-1 text-xs text-muted-foreground">분모 제외 대상 (소재불명)</p>}
      {coOwnerMismatch(u) && (
        <p data-testid={`co-owner-ref-${u.voter_id}`} className="mt-1 text-xs text-consent-pending-text">
          참고: 공유지연명 공유인 {(u.parcel_co_owner_counts ?? []).join("·")}명 — 소유자 수와 다름(동의율 영향 없음)
        </p>
      )}
    </div>
  );
}

function UnitCells({ u, rows, onExplain }: { u: UnitRow; rows: number; onExplain: () => void }) {
  return (
    <>
      <td rowSpan={rows} className="px-3 py-2 align-top">
        <span className="block font-medium">{place(u)}</span>
        <span className="block text-xs text-muted-foreground">{housingText(u.housing_type)}</span>
        <CopyId id={u.voter_id} />
      </td>
      <td rowSpan={rows} className="px-3 py-2 align-top">
        <ResultBlock u={u} />
      </td>
      <td rowSpan={rows} className="px-3 py-2 align-top">
        <Button type="button" variant="outline" size="sm" aria-label={`${place(u)} 근거 보기`} onClick={onExplain}>
          근거
        </Button>
      </td>
    </>
  );
}

/** < 768px: one card per unit, one block per owner (same controls and labels as the table). */
function UnitCard({ u, editor, caps, pops, onExplain }: { u: UnitRow; editor: Editor; caps: Capabilities; pops: Map<string, Population[] | undefined>; onExplain: () => void }) {
  return (
    <li data-testid="consent-card" data-unit={u.voter_id} className="space-y-3 rounded-lg border border-border bg-surface p-3 text-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-semibold">{place(u)}</p>
          <p className="text-xs text-muted-foreground">{housingText(u.housing_type)}</p>
          <CopyId id={u.voter_id} />
        </div>
        <Button type="button" variant="outline" size="sm" aria-label={`${place(u)} 근거 보기`} onClick={onExplain}>
          근거
        </Button>
      </div>
      <div className="rounded-md bg-muted/60 p-2">
        <p className="text-xs font-medium text-muted-foreground">{POPULATION_LABEL[u.population]} 단위 결과</p>
        <ResultBlock u={u} />
      </div>
      <ul className="space-y-2" aria-label={`${place(u)} 소유자`}>
        {u.members.map((m) => (
          <MemberCard key={m.owner_id} m={m} editor={editor} caps={caps} pops={pops.get(m.owner_id)} />
        ))}
      </ul>
    </li>
  );
}

function MemberCard({ m, editor, caps, pops }: { m: ConsentRow; editor: Editor; caps: Capabilities; pops: Population[] | undefined }) {
  const c = useDocChecks({ m, editor, caps });
  return (
    <li className="space-y-2 rounded-md border border-border p-2">
      <div className="font-medium">
        <OwnerName m={m} pops={pops} />
      </div>
      <IntentControl m={m} editor={editor} caps={caps} pops={pops} />
      <div className="flex flex-wrap gap-4">
        <label className="flex min-h-11 items-center gap-2">
          {c.submitted}
          <span aria-hidden="true">동의서 제출</span>
        </label>
        <label className="flex min-h-11 items-center gap-2">
          {c.verified}
          <span aria-hidden="true">검증</span>
        </label>
      </div>
      <dl className="grid grid-cols-[auto_1fr] items-center gap-x-3 gap-y-1 text-xs">
        <dt className="text-muted-foreground">확인일</dt>
        <dd>{c.confirmed}</dd>
        <dt className="text-muted-foreground">확인 방법</dt>
        <dd>{c.method}</dd>
        <dt className="text-muted-foreground">비고</dt>
        <dd>{c.note}</dd>
      </dl>
    </li>
  );
}

// ---- table -----------------------------------------------------------------
export function ConsentTable({ caps, editor, population = "BUILDING" }: { caps: Capabilities; editor: Editor; population?: Population }) {
  const [filters, setFilters] = useState<ConsentFilters>({ population, buildingId: "", parcelId: "", intent: "", jointOnly: false, page: 1, pageSize: 50 });
  useEffect(() => setFilters((f) => (f.population === population ? f : { ...f, population, page: 1 })), [population]);
  const [explain, setExplain] = useState<UnitRow | null>(null);
  const list = useConsentList(filters);
  const items = useMemo(() => list.data?.items ?? [], [list.data]);
  const pops = useOwnerPopulations(items.flatMap((u) => u.members.map((m) => m.owner_id)));
  const narrow = useIsNarrow();
  const total = list.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / filters.pageSize));
  const setFilter = (patch: Partial<ConsentFilters>) => setFilters((f) => ({ ...f, ...patch, page: 1 }));
  const word = POPULATION_LABEL[population];
  const filtered = !!(filters.buildingId || filters.parcelId || filters.intent || filters.jointOnly);

  const empty = filtered ? (
    "조건에 맞는 동의 대상이 없습니다."
  ) : (
    <span data-testid="consents-empty-hint" className="flex flex-col items-center gap-3">
      <span className="text-base font-medium text-foreground">
        {word} 동의 대상은 소유자에서 만들어집니다. {population === "BUILDING" ? "건물·호" : "토지"} 소유자를 먼저 지정하세요.
      </span>
      <a href={population === "BUILDING" ? "/admin/units" : "/admin/units?tab=land"} data-testid="consents-empty-cta"
        className="inline-flex h-11 items-center rounded-md bg-primary px-5 text-sm font-semibold text-primary-foreground shadow-sm hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        세대·건물 소유자/동의로 가기 →
      </a>
      <span>소유자를 지정하면 여기와 세대·건물 목록에서 소유자마다 동의를 입력할 수 있습니다.</span>
    </span>
  );

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3 rounded-lg border border-border bg-surface p-3">
        <AssetFilter kind="buildings" label="건축물" value={filters.buildingId} onChange={(id) => setFilter({ buildingId: id })} />
        <AssetFilter kind="parcels" label="필지(지번)" value={filters.parcelId} onChange={(id) => setFilter({ parcelId: id })} />
        <div className="flex flex-col gap-1">
          <label htmlFor="consent-intent-filter" className="text-xs font-medium text-muted-foreground">
            단위 결과
          </label>
          <select id="consent-intent-filter" value={filters.intent} onChange={(e) => setFilter({ intent: e.target.value as Intent | "" })}
            className="h-9 rounded-md border border-input bg-surface px-2 text-sm">
            <option value="">전체</option>
            {INTENTS.map((i) => (
              <option key={i} value={i}>
                {INTENT_LABEL[i]}
              </option>
            ))}
          </select>
        </div>
        <label className="flex h-9 items-center gap-2 text-sm">
          <input type="checkbox" className="h-4 w-4" checked={filters.jointOnly} onChange={(e) => setFilter({ jointOnly: e.target.checked })} />
          공유 대상만
        </label>
        <div className="flex flex-col gap-1">
          <label htmlFor="consent-page-size" className="text-xs font-medium text-muted-foreground">
            페이지당 건수
          </label>
          <select id="consent-page-size" value={filters.pageSize} onChange={(e) => setFilter({ pageSize: Number(e.target.value) })}
            className="h-9 rounded-md border border-input bg-surface px-2 text-sm">
            {PAGE_SIZES.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </div>
      </div>

      {list.isError && (
        <div role="alert" className="rounded-md border border-danger p-3 text-sm">
          목록을 불러오지 못했습니다.{" "}
          <button type="button" className="underline" onClick={() => void list.refetch()}>
            다시 시도
          </button>
        </div>
      )}

      {narrow ? (
        list.isLoading ? (
          <p className="rounded-lg border border-border bg-surface p-6 text-center text-sm text-muted-foreground">불러오는 중…</p>
        ) : items.length === 0 ? (
          <div className="rounded-lg border border-border bg-surface p-6 text-center text-sm text-muted-foreground">{empty}</div>
        ) : (
          <ul aria-label={`${word} 동의 대상 목록`} className="space-y-3" data-testid={`consent-cards-${population}`}>
            {items.map((u) => (
              <UnitCard key={u.voter_id} u={u} editor={editor} caps={caps} pops={pops} onExplain={() => setExplain(u)} />
            ))}
          </ul>
        )
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full min-w-[96rem] border-collapse text-sm" data-testid={`consent-table-${population}`}>
            <caption className="sr-only">
              {word} 동의 대상 목록. 소유자마다 동의 상태, 동의서 제출, 검증, 확인일, 확인 방법, 비고를 이 표에서 바로 수정할 수 있습니다. 단위 결과는 소유자들의 동의에서 계산됩니다.
            </caption>
            <thead>
              <tr className="bg-muted">
                <th scope="col" className="sticky left-0 z-20 w-[9rem] min-w-[9rem] bg-muted px-3 py-2 text-left font-semibold">소유자 · 반영 동의율</th>
                <th scope="col" className="sticky left-[9rem] z-20 bg-muted px-3 py-2 text-left font-semibold">동의 상태 (소유자)</th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">동의서 제출</th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  <span className="inline-flex items-center gap-1">
                    검증 <HeaderHelp label="검증 규칙 설명" text={VERIFY_RULE} />
                  </span>
                </th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">확인일</th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">확인 방법</th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">비고</th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">최종 수정자·일</th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">{word} 동의 대상 (위치·식별번호)</th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  <span className="inline-flex items-center gap-1">
                    단위 결과 <HeaderHelp label="공유 대상 결과 계산 설명" text={JOINT_RULE} />
                  </span>
                </th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">근거</th>
              </tr>
            </thead>
            <tbody>
              {list.isLoading && (
                <tr>
                  <td colSpan={11} className="p-6 text-center text-muted-foreground">
                    불러오는 중…
                  </td>
                </tr>
              )}
              {!list.isLoading && items.length === 0 && (
                <tr>
                  <td colSpan={11} className="p-6 text-center text-muted-foreground">
                    {empty}
                  </td>
                </tr>
              )}
              {items.map((u) => (
                <Fragment key={u.voter_id}>
                  {u.members.map((m, i) => (
                    <tr key={`${u.voter_id}:${m.owner_id}`} data-unit={u.voter_id}
                      className={cn("border-b border-border hover:bg-muted/40", i === u.members.length - 1 && "border-b-2")}>
                      <MemberCells m={m} editor={editor} caps={caps} pops={pops.get(m.owner_id)} />
                      {i === 0 && <UnitCells u={u} rows={u.members.length} onExplain={() => setExplain(u)} />}
                    </tr>
                  ))}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <nav aria-label="페이지 이동" className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <p>
          {word} 동의 대상 총 {total.toLocaleString("ko-KR")}건 · {filters.page} / {pages} 페이지
        </p>
        <div className="flex gap-2">
          <Button type="button" variant="outline" size="sm" disabled={filters.page <= 1} onClick={() => setFilters((f) => ({ ...f, page: f.page - 1 }))}>
            이전
          </Button>
          <Button type="button" variant="outline" size="sm" disabled={filters.page >= pages} onClick={() => setFilters((f) => ({ ...f, page: f.page + 1 }))}>
            다음
          </Button>
        </div>
      </nav>

      <ExplainDialog voterId={explain?.voter_id ?? null} ownerName={explain ? place(explain) : ""} onClose={() => setExplain(null)} />
    </div>
  );
}
