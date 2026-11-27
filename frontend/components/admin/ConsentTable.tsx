"use client";

import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type SortingState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown, Copy, HelpCircle } from "lucide-react";
import { useEffect, useId, useMemo, useState } from "react";
import { toast } from "sonner";
import { ExplainDialog } from "@/components/admin/ExplainDialog";
import { InlineEditCell } from "@/components/admin/InlineEditCell";
import { IntentSelect } from "@/components/admin/IntentSelect";
import { Button } from "@/components/ui/button";
import {
  HOUSING_LABEL,
  INTENTS,
  INTENT_LABEL,
  METHOD_MAX,
  NOTE_MAX,
  jointMismatchText,
  coOwnerMismatch,
  jointStale,
  jointText,
  parseJointCounts,
  shortId,
  useAssetOptions,
  useConsentList,
  useSetConsent,
  type Capabilities,
  type ConsentFilters,
  type ConsentRow,
  type Intent,
} from "@/lib/consents";
import { formatDateTime } from "@/lib/public";
import { cn } from "@/lib/utils";

type Editor = ReturnType<typeof useSetConsent>;

const PAGE_SIZES = [50, 100, 200] as const;
const ownerOf = (r: ConsentRow) => r.owner_display_name || `대상 ${shortId(r.voter_id)}`;

const VERIFY_RULE =
  "동의 상태나 동의서 제출을 바꾸면 이미 검증된 동의서는 검증이 해제됩니다. 다시 검증하려면 검증 권한자가 확인해야 합니다. 동의서가 제출되지 않은 대상은 검증할 수 없습니다.";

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
        <span
          role="tooltip"
          id={id}
          className="absolute left-0 top-6 z-40 w-64 rounded-md border border-border bg-surface p-2 text-left text-xs font-normal text-foreground shadow-md"
        >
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

function HousingCell({ value }: { value: string | null }) {
  if (!value) return <span>—</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {value.split(", ").map((t) =>
        t === "UNCLASSIFIED" ? (
          <span key={t} className="rounded-full bg-consent-pending-soft px-2 py-0.5 text-xs font-medium text-consent-pending-text">
            미분류
          </span>
        ) : (
          <span key={t}>{HOUSING_LABEL[t] ?? t}</span>
        ),
      )}
    </span>
  );
}

function SubmittedCell({ row, editor, caps }: { row: ConsentRow; editor: Editor; caps: Capabilities }) {
  const busy = editor.busy.has(`${row.voter_id}:document_submitted`);
  return (
    <input
      type="checkbox"
      className="h-5 w-5"
      aria-label={`${ownerOf(row)} 동의서 제출`}
      aria-busy={busy || undefined}
      checked={row.document_submitted}
      disabled={!caps.data}
      onChange={(e) => editor.submit(row, { document_submitted: e.target.checked })}
    />
  );
}

function VerifiedCell({ row, editor, caps }: { row: ConsentRow; editor: Editor; caps: Capabilities }) {
  const reasonId = useId();
  const busy = editor.busy.has(`${row.voter_id}:document_verified`);
  const blockedByDoc = !row.document_submitted;
  const reason = !caps.verify
    ? "검증은 동의 검토 권한이 있는 사용자만 할 수 있습니다."
    : blockedByDoc
      ? "제출된 동의서가 있어야 검증할 수 있습니다."
      : null;
  return (
    <span className="inline-flex flex-col items-start">
      <input
        type="checkbox"
        className="h-5 w-5"
        aria-label={`${ownerOf(row)} 검증`}
        aria-busy={busy || undefined}
        aria-describedby={reason ? reasonId : undefined}
        checked={row.document_verified}
        disabled={!caps.verify || blockedByDoc}
        onChange={(e) => editor.submit(row, { document_verified: e.target.checked })}
      />
      {reason && (
        <span id={reasonId} className="sr-only">
          {reason}
        </span>
      )}
    </span>
  );
}

// ---- filters ---------------------------------------------------------------
function AssetFilter({
  kind,
  label,
  value,
  onChange,
}: {
  kind: "buildings" | "parcels";
  label: string;
  value: string;
  onChange: (id: string) => void;
}) {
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
        <input
          id={inputId}
          type="search"
          placeholder="검색"
          aria-label={`${label} 검색`}
          value={text}
          onChange={(e) => setText(e.target.value)}
          className="h-9 w-28 rounded-md border border-input bg-surface px-2 text-sm"
        />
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

// ---- table -----------------------------------------------------------------
const col = createColumnHelper<ConsentRow>();

const STICKY_TH = "sticky z-20 bg-muted";
const OWNER_STICKY = "sticky left-0 z-10 w-[9rem] min-w-[9rem] bg-surface";
const INTENT_STICKY = "sticky left-[9rem] z-10 min-w-[10.5rem] bg-surface";

export function ConsentTable({ caps, editor }: { caps: Capabilities; editor: Editor }) {
  const [filters, setFilters] = useState<ConsentFilters>({ buildingId: "", parcelId: "", intent: "", page: 1, pageSize: 50 });
  const [sorting, setSorting] = useState<SortingState>([]);
  const [explain, setExplain] = useState<ConsentRow | null>(null);
  const list = useConsentList(filters);
  const items = useMemo(() => list.data?.items ?? [], [list.data]);
  const total = list.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / filters.pageSize));

  const setFilter = (patch: Partial<ConsentFilters>) => setFilters((f) => ({ ...f, ...patch, page: 1 }));

  const columns = useMemo(
    () => [
      col.accessor("jibun", { id: "jibun", header: "지번", cell: (c) => c.getValue() ?? "—" }),
      col.accessor("building_name", { id: "building_name", header: "건축물명", cell: (c) => c.getValue() ?? "—" }),
      col.accessor("housing_type", { id: "housing_type", header: "유형", enableSorting: false, cell: (c) => <HousingCell value={c.getValue()} /> }),
      col.accessor("dong", { id: "dong", header: "동", cell: (c) => c.getValue() ?? "—" }),
      col.accessor("ho", { id: "ho", header: "호", cell: (c) => c.getValue() ?? "—" }),
      col.accessor((r) => ownerOf(r), { id: "owner", header: "소유자", cell: (c) => c.getValue() }),
      col.accessor("voter_id", { id: "voter_id", header: "법적 동의 대상 식별번호", enableSorting: false, cell: (c) => <CopyId id={c.getValue()} /> }),
      col.accessor("intent", {
        id: "intent",
        header: "동의 상태",
        cell: (c) => {
          const r = c.row.original;
          return (
            <div>
              <IntentSelect
                aria-label={`${ownerOf(r)} 동의 상태`}
                value={r.intent}
                disabled={!caps.data}
                busy={editor.busy.has(`${r.voter_id}:intent`)}
                onChange={(intent) => editor.submit(r, { intent })}
              />
              {editor.busy.has(`${r.voter_id}:intent`) && <p className="mt-1 text-xs text-muted-foreground">저장 중</p>}
              {r.excluded && <p className="mt-1 text-xs text-muted-foreground">분모 제외 대상 (소재불명)</p>}
              {editor.notices.has(r.voter_id) && (
                <p className="mt-1 text-xs font-medium text-consent-pending-text">검증이 해제되었습니다. 다시 검증해야 공식 동의율에 반영됩니다.</p>
              )}
            </div>
          );
        },
      }),
      col.accessor("document_submitted", {
        id: "document_submitted",
        header: "동의서 제출",
        enableSorting: false,
        cell: (c) => <SubmittedCell row={c.row.original} editor={editor} caps={caps} />,
      }),
      col.accessor("document_verified", {
        id: "document_verified",
        header: "검증",
        enableSorting: false,
        cell: (c) => <VerifiedCell row={c.row.original} editor={editor} caps={caps} />,
      }),
      col.accessor("confirmed_on", {
        id: "confirmed_on",
        header: "확인일",
        cell: (c) => {
          const r = c.row.original;
          return (
            <InlineEditCell
              label={`${ownerOf(r)} 확인일`}
              type="date"
              value={r.confirmed_on}
              disabled={!caps.data}
              saving={editor.busy.has(`${r.voter_id}:confirmed_on`)}
              onCommit={(v) => editor.submit(r, { confirmed_on: v })}
            />
          );
        },
      }),
      col.accessor("method", {
        id: "method",
        header: "확인 방법",
        cell: (c) => {
          const r = c.row.original;
          return (
            <InlineEditCell
              label={`${ownerOf(r)} 확인 방법`}
              value={r.method}
              maxLength={METHOD_MAX}
              disabled={!caps.data}
              saving={editor.busy.has(`${r.voter_id}:method`)}
              onCommit={(v) => editor.submit(r, { method: v })}
            />
          );
        },
      }),
      col.accessor("note", {
        id: "note",
        header: "비고",
        enableSorting: false,
        cell: (c) => {
          const r = c.row.original;
          return (
            <InlineEditCell
              label={`${ownerOf(r)} 비고`}
              value={r.note}
              maxLength={NOTE_MAX}
              disabled={!caps.data}
              saving={editor.busy.has(`${r.voter_id}:note`)}
              className="max-w-[16rem]"
              onCommit={(v) => editor.submit(r, { note: v })}
            />
          );
        },
      }),
      col.display({
        id: "joint",
        header: "공유자 동의",
        cell: (c) => {
          const r = c.row.original;
          // only units merged from several co-owners need the "n of m co-owners agree" counts
          if (!r.unit_reasons.includes("CO_OWNERSHIP_MERGED")) return <span className="text-muted-foreground">—</span>;
          // the denominator is the unit's owner count (persons; persons-vs-shares is an open decision, D4)
          const expected = r.owner_count;
          return (
            <div className="space-y-0.5">
              <InlineEditCell
                label={`${ownerOf(r)} 공유자 동의 (동의 인원/전체 인원)`}
                value={jointText(r)}
                maxLength={11}
                disabled={!caps.data}
                saving={editor.busy.has(`${r.voter_id}:joint_agree_count`)}
                placeholder={expected ? `동의 인원 (전체 ${expected}명)` : undefined}
                className="max-w-[7rem] tabular-nums"
                onCommit={(v) => {
                  const p = parseJointCounts(v, expected);
                  if (p === "invalid") {
                    toast.error("공유자 동의는 '동의 인원/전체 인원' 형식(예: 2/3) 또는 동의 인원만 입력하세요. 동의 인원은 전체 인원 이하입니다.");
                    return;
                  }
                  if (p.joint_total_count !== null && expected && p.joint_total_count !== expected) {
                    toast.error(jointMismatchText(expected));
                    return;
                  }
                  editor.submit(r, p);
                }}
              />
              {expected > 0 && (
                <p data-testid={`joint-expected-${r.voter_id}`} className="text-xs text-muted-foreground">
                  전체 {expected}명
                </p>
              )}
              {jointStale(r) && (
                <p data-testid={`joint-stale-${r.voter_id}`} className="text-xs text-consent-pending-text">
                  전체 인원이 소유자 수({expected}명)와 달라 산정 미반영
                </p>
              )}
              {coOwnerMismatch(r) && (
                <p data-testid={`co-owner-ref-${r.voter_id}`} className="text-xs text-consent-pending-text">
                  참고: 공유지연명 공유인 {(r.parcel_co_owner_counts ?? []).join("·")}명 — 소유자 수와 다름(동의율 영향 없음)
                </p>
              )}
            </div>
          );
        },
      }),
      col.display({
        id: "updated",
        header: "최종 수정자·일",
        cell: (c) => {
          const r = c.row.original;
          return (
            <span className="text-xs">
              {r.updated_by ? <code title={r.updated_by}>{shortId(r.updated_by)}</code> : "—"}
              <br />
              {formatDateTime(r.updated_at)}
            </span>
          );
        },
      }),
      col.display({
        id: "explain",
        header: "근거",
        cell: (c) => (
          <Button type="button" variant="outline" size="sm" aria-label={`${ownerOf(c.row.original)} 근거 보기`} onClick={() => setExplain(c.row.original)}>
            근거
          </Button>
        ),
      }),
    ],
    [caps, editor],
  );

  const table = useReactTable({
    data: items,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getRowId: (r) => r.voter_id,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3 rounded-lg border border-border bg-surface p-3">
        <AssetFilter kind="buildings" label="건축물" value={filters.buildingId} onChange={(id) => setFilter({ buildingId: id })} />
        <AssetFilter kind="parcels" label="필지(지번)" value={filters.parcelId} onChange={(id) => setFilter({ parcelId: id })} />
        <div className="flex flex-col gap-1">
          <label htmlFor="consent-intent-filter" className="text-xs font-medium text-muted-foreground">
            동의 상태
          </label>
          <select
            id="consent-intent-filter"
            value={filters.intent}
            onChange={(e) => setFilter({ intent: e.target.value as Intent | "" })}
            className="h-9 rounded-md border border-input bg-surface px-2 text-sm"
          >
            <option value="">전체</option>
            {INTENTS.map((i) => (
              <option key={i} value={i}>
                {INTENT_LABEL[i]}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="consent-page-size" className="text-xs font-medium text-muted-foreground">
            페이지당 건수
          </label>
          <select
            id="consent-page-size"
            value={filters.pageSize}
            onChange={(e) => setFilter({ pageSize: Number(e.target.value) })}
            className="h-9 rounded-md border border-input bg-surface px-2 text-sm"
          >
            {PAGE_SIZES.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </div>
      </div>

      <p className="text-xs text-muted-foreground">열 제목을 눌러 정렬할 수 있습니다. 정렬은 현재 페이지에 표시된 행에만 적용됩니다.</p>

      {list.isError && (
        <div role="alert" className="rounded-md border border-danger p-3 text-sm">
          목록을 불러오지 못했습니다.{" "}
          <button type="button" className="underline" onClick={() => void list.refetch()}>
            다시 시도
          </button>
        </div>
      )}

      <div className="overflow-x-auto rounded-lg border border-border bg-surface">
        <table className="w-full min-w-[110rem] border-collapse text-sm">
          <caption className="sr-only">동의 대상자 목록. 동의 상태, 동의서 제출, 확인일, 확인 방법, 비고는 이 표에서 바로 수정할 수 있습니다.</caption>
          <thead>
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((h) => {
                  const sorted = h.column.getIsSorted();
                  const sticky = h.id === "owner" ? `${STICKY_TH} left-0 w-[9rem] min-w-[9rem]` : h.id === "intent" ? `${STICKY_TH} left-[9rem]` : "bg-muted";
                  return (
                    <th
                      key={h.id}
                      scope="col"
                      aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : h.column.getCanSort() ? "none" : undefined}
                      className={cn("whitespace-nowrap border-b border-border px-3 py-2 text-left font-semibold", sticky)}
                    >
                      <span className="inline-flex items-center gap-1">
                        {h.column.getCanSort() ? (
                          <button type="button" onClick={h.column.getToggleSortingHandler()} className="inline-flex items-center gap-1">
                            {flexRender(h.column.columnDef.header, h.getContext())}
                            {sorted === "asc" ? (
                              <ArrowUp aria-hidden="true" className="h-3.5 w-3.5" />
                            ) : sorted === "desc" ? (
                              <ArrowDown aria-hidden="true" className="h-3.5 w-3.5" />
                            ) : (
                              <ArrowUpDown aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />
                            )}
                          </button>
                        ) : (
                          flexRender(h.column.columnDef.header, h.getContext())
                        )}
                        {h.id === "document_verified" && <HeaderHelp label="검증 규칙 설명" text={VERIFY_RULE} />}
                      </span>
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {list.isLoading && (
              <tr>
                <td colSpan={columns.length} className="p-6 text-center text-muted-foreground">
                  불러오는 중…
                </td>
              </tr>
            )}
            {!list.isLoading && items.length === 0 && (
              <tr>
                <td colSpan={columns.length} className="p-6 text-center text-muted-foreground">
                  {filters.buildingId || filters.parcelId || filters.intent ? (
                    "조건에 맞는 동의 대상이 없습니다."
                  ) : (
                    <span data-testid="consents-empty-hint" className="flex flex-col items-center gap-3">
                      <span className="text-base font-medium text-foreground">동의 대상은 소유자에서 만들어집니다. 소유자를 먼저 지정하세요.</span>
                      <a
                        href="/admin/units"
                        data-testid="consents-empty-cta"
                        className="inline-flex h-11 items-center rounded-md bg-primary px-5 text-sm font-semibold text-primary-foreground shadow-sm hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        세대·건물 소유자/동의로 가기 →
                      </a>
                      <span>호마다 소유자를 지정하면 여기와 세대 목록에서 동의를 입력할 수 있습니다.</span>
                    </span>
                  )}
                </td>
              </tr>
            )}
            {table.getRowModel().rows.map((row) => (
              <tr key={row.id} className="border-b border-border last:border-0 hover:bg-muted/40">
                {row.getVisibleCells().map((cell) => {
                  const content = flexRender(cell.column.columnDef.cell, cell.getContext());
                  if (cell.column.id === "owner")
                    return (
                      <th key={cell.id} scope="row" className={cn("px-3 py-2 text-left font-medium", OWNER_STICKY)}>
                        {content}
                      </th>
                    );
                  return (
                    <td key={cell.id} className={cn("px-3 py-2 align-top", cell.column.id === "intent" && INTENT_STICKY)}>
                      {content}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <nav aria-label="페이지 이동" className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <p>
          총 {total.toLocaleString("ko-KR")}건 · {filters.page} / {pages} 페이지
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

      <ExplainDialog voterId={explain?.voter_id ?? null} ownerName={explain ? ownerOf(explain) : ""} onClose={() => setExplain(null)} />
    </div>
  );
}
