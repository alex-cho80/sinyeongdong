"use client";

import Link from "next/link";
import { CircleAlert, CircleCheck, Inbox, TriangleAlert } from "lucide-react";
import { Fragment } from "react";
import { StatusBadge, type BadgeKind } from "@/components/admin/StatusBadge";
import { TableFrame } from "@/components/admin/list-controls";
import { TargetRateSummary } from "@/components/admin/TargetRateSummary";
import { ConsentComposition } from "@/components/public/ConsentComposition";
import { RateBar } from "@/components/public/RateBar";
import { REGISTER_NOTE } from "@/components/public/KpiCards";
import { Skeleton } from "@/components/ui/skeleton";
import { KIND_LABELS, describeProviderError, scrubText } from "@/lib/connections";
import {
  BLOCKER_LABELS,
  REASON_FIX,
  SOURCE_LABELS,
  useDashboard,
  type AreaMetrics,
  type Coverage,
  type Dashboard,
  type DashConnection,
  type DashRate,
  type DashSnapshot,
  type HouseholdMetrics,
  type RecentActivity,
} from "@/lib/dashboard";
import { errorMessage } from "@/lib/errors";
import { formatDate, formatDateTime, formatNumber, formatPercent, formatTargetPercent, usePublicSummary, type OfficialStatus } from "@/lib/public";

const CONN_BADGE: Record<DashConnection["status"], BadgeKind> = { CONNECTED: "CONNECTED", ERROR: "ERROR", NOT_CONFIGURED: "NONE" };

function Stat({ id, label, value, children }: { id: string; label: string; value: string; children?: React.ReactNode }) {
  return (
    <div data-testid={id} className="rounded-lg border border-border bg-surface p-4 shadow-sm">
      <p className="text-sm font-medium text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-bold tabular-nums">{value}</p>
      {children && <div className="mt-2 text-sm">{children}</div>}
    </div>
  );
}

/** (I) register figures are not actual households; imported 호 may include non-residential 호. */
export function HouseholdStats({ h }: { h: HouseholdMetrics }) {
  const fig = (v: number | null, unknown: number) => (v === null ? (unknown > 0 ? `— (${formatNumber(unknown)}건 미확인)` : "—") : formatNumber(v));
  return (
    <>
      <Stat id="stat-households" label="건축물대장 기준 세대수" value={fig(h.households, h.households_unknown_buildings)}>
        <span className="text-muted-foreground">
          {REGISTER_NOTE}
          {h.households_zero_buildings > 0 && ` (0으로 적힌 건축물 ${formatNumber(h.households_zero_buildings)}개)`}
        </span>
      </Stat>
      <Stat id="stat-dwellings" label="건축물대장 기준 가구수" value={fig(h.dwellings, h.dwellings_unknown_buildings)}>
        <span className="text-muted-foreground">{REGISTER_NOTE}</span>
      </Stat>
      <Stat id="stat-units" label="전유부(호) 수" value={h.exclusive_units === null ? "—" : formatNumber(h.exclusive_units)}>
        <span className="text-muted-foreground">
          {h.exclusive_units === null
            ? "호 목록을 아직 가져오지 않았습니다"
            : `호 목록을 가져온 건축물 ${formatNumber(h.exclusive_units_buildings)}개 기준 · 주거용이 아닌 호가 포함될 수 있음`}
        </span>
      </Stat>
    </>
  );
}

/** Why a result is still 잠정, each with the screen that fixes it (codes never shown raw). */
function Reasons({ snap, provisionalOwners }: { snap: DashSnapshot; provisionalOwners: number }) {
  const codes = Array.from(new Set([...(snap.blockers ?? []), ...(snap.provisional ? (snap.reasons ?? []) : [])]));
  const known = codes.filter((c) => REASON_FIX[c] || BLOCKER_LABELS[c]);
  if (known.length === 0 && provisionalOwners === 0) return null;
  return (
    <ul data-testid="snapshot-blockers" aria-label="잠정 사유" className="space-y-1.5 text-sm">
      {known.map((c) => {
        const fix = REASON_FIX[c];
        return (
          <li key={c} className="flex gap-2 text-consent-pending-text">
            <TriangleAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              {BLOCKER_LABELS[c] ?? fix!.text}
              {fix?.href && (
                <>
                  {" "}
                  <Link href={fix.href} className="font-semibold text-pub-accent underline-offset-4 hover:underline">
                    {fix.fix} →
                  </Link>
                </>
              )}
            </span>
          </li>
        );
      })}
      {provisionalOwners > 0 && (
        <li className="flex gap-2 text-consent-pending-text">
          <TriangleAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            임시 소유자 {formatNumber(provisionalOwners)}명이 있습니다 — 명부 확보 후 확정하세요.{" "}
            <Link href="/admin/owners" className="font-semibold text-pub-accent underline-offset-4 hover:underline">
              소유자 관리 →
            </Link>
          </span>
        </li>
      )}
    </ul>
  );
}

const RATE_TITLE = { BUILDING: "건물 동의율", LAND: "토지 동의율" } as const;

/** (0012) one population's card: 의사 확인 기준 bar with its target marker (only when that target exists
 *  and the result is OFFICIAL), the 잠정/공식 chip, its own reasons and counts. */
function RateCard({ rate, population }: { rate: DashRate | null; population: "BUILDING" | "LAND" }) {
  const title = RATE_TITLE[population];
  if (!rate)
    return (
      <RateBar label={title} basis={population === "BUILDING" ? "건물·호 소유자 기준" : "토지 소유자 수 기준"} rate={null} status="UNAVAILABLE"
        reason="이전 버전의 결과라 표시하지 않습니다. 재계산하면 바뀝니다." />
    );
  const status: OfficialStatus = !rate.denominator ? "UNAVAILABLE" : rate.provisional ? "PROVISIONAL" : "OFFICIAL";
  const official = status === "OFFICIAL";
  const t = rate.target;
  const c = rate.counts_by_result;
  const own = (rate.reasons ?? []).filter((r) => r === "LAND_TARGET_NOT_SET");
  return (
    <RateBar
      label={title}
      basis={`${population === "BUILDING" ? "건물·호 소유자" : "토지 소유자 수"} 기준 · 의사 확인 기준(동의 의사 / 전체 대상)`}
      rate={rate.intent_rate}
      status={status}
      // the marker only for an approved target of an OFFICIAL result (a provisional figure gets no verdict line)
      target={official && t ? t.num / t.den : null}
      reason={
        rate.intent_rate === null
          ? "현재 산정할 수 없습니다."
          : official
            ? `공식 동의율 ${rate.official_rate === null ? "—" : formatPercent(rate.official_rate)}${t ? (rate.target_reached ? " · 목표 달성" : ` · 목표까지 ${rate.additional_needed ?? "—"}명(단위) 더 필요`) : ""}`
            : `잠정 값입니다. ${t ? `목표 ${formatTargetPercent({ ...t })} ${t.op === "GT" ? "초과" : "이상"} — 잠정이라 판정하지 않습니다.` : "목표가 정해지지 않았습니다."}`
      }
    >
      {own.length > 0 && (
        <p data-testid={`land-target-missing`} className="mb-2 text-sm text-consent-pending-text">
          {BLOCKER_LABELS.LAND_TARGET_NOT_SET}
        </p>
      )}
      {c && (
        <ConsentComposition
          shares={rate.intent_rate !== null}
          counts={{ agree: c.AGREE ?? 0, disagree: c.DISAGREE ?? 0, pending: c.PENDING ?? 0, unknown: c.UNKNOWN ?? 0 }}
        />
      )}
      {(rate.joint_partial ?? 0) > 0 && (
        <p data-testid={`snapshot-joint-partial-${population}`} className="mt-2 text-sm text-muted-foreground">
          공유 대상 중 기준 미달{" "}
          <Link href="/admin/validation" className="text-primary underline-offset-4 hover:underline">
            {formatNumber(rate.joint_partial!)}건
          </Link>{" "}
          (동의율 미반영)
        </p>
      )}
    </RateBar>
  );
}

function Snapshot({ snap, provisionalOwners }: { snap: DashSnapshot; provisionalOwners: number }) {
  // null means "cannot be computed": never shown as 0%; the two rates are never combined
  return (
    <div data-testid="snapshot" className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <div data-testid="dash-rate-BUILDING">
          <RateCard rate={snap.building_rate} population="BUILDING" />
        </div>
        <div data-testid="dash-rate-LAND">
          <RateCard rate={snap.land_rate} population="LAND" />
        </div>
      </div>
      <Reasons snap={snap} provisionalOwners={provisionalOwners} />
      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted-foreground">
        <div className="flex gap-2">
          <dt>산정 기준일</dt>
          <dd className="font-medium text-foreground">{formatDate(snap.as_of)}</dd>
        </div>
        <div className="flex gap-2">
          <dt>마지막 갱신</dt>
          <dd className="font-medium text-foreground">{formatDateTime(snap.created_at)}</dd>
        </div>
        {snap.unverified_asset_count !== null && snap.unverified_asset_count > 0 && (
          <div className="flex gap-2">
            <dt>미검증 자산</dt>
            <dd className="font-medium text-foreground">{formatNumber(snap.unverified_asset_count)}건</dd>
          </div>
        )}
      </dl>
    </div>
  );
}

interface WorkItem {
  key: string;
  label: string;
  done: boolean;
  detail: string;
  href: string;
}

/** (J) "해야 할 일": derived from the real state, done items last; text says the state (never colour only). */
export function workItems(d: Dashboard): WorkItem[] {
  const w = d.work;
  const real = d.connections.filter((c) => c.service_kind !== "MOCK");
  const notOk = real.filter((c) => c.status !== "CONNECTED").length;
  const items: WorkItem[] = [
    { key: "connections", label: "공공데이터 연결 시험", done: notOk === 0, detail: notOk === 0 ? "모두 연결됨" : `${notOk}개 연결 확인 필요`, href: "/admin/public-data" },
  ];
  if (w) {
    items.push({
      key: "list",
      label: "편입 필지 목록 구청 확인",
      done: w.parcel_list_status === "CONFIRMED",
      detail: w.parcel_list_status === "CONFIRMED" ? "확인됨" : w.parcel_list_status === "UNCONFIRMED" ? "구청 확인 표시 필요" : "목록 등록 필요",
      href: "/admin/public-data",
    });
    items.push({ key: "owners", label: "소유자 미지정 호", done: w.units_without_owner === 0, detail: `${formatNumber(w.units_without_owner)}호`, href: "/admin/units" });
    // (L) 단독 등 호 목록 없는 건물과 토지만 있는 필지
    if (w.buildings_without_owner !== undefined)
      items.push({ key: "standalone", label: "소유자 미지정 건물(단독 등)", done: w.buildings_without_owner === 0, detail: `${formatNumber(w.buildings_without_owner)}건`, href: "/admin/units?tab=buildings" });
    if (w.land_only_without_owner !== undefined)
      items.push({ key: "land", label: "소유자 미지정 토지(대지)", done: w.land_only_without_owner === 0, detail: `${formatNumber(w.land_only_without_owner)}필지`, href: "/admin/units?tab=land" });
  }
  items.push({ key: "housing", label: "건물 유형 미분류", done: d.unclassified_buildings === 0, detail: `${formatNumber(d.unclassified_buildings)}건`, href: "/admin/buildings/housing" });
  if (w) {
    const n = w.validation_warnings + w.validation_blockers;
    items.push({ key: "validation", label: "데이터 검증 경고", done: n === 0, detail: `${formatNumber(n)}건`, href: "/admin/validation" });
  }
  if (w?.duplicate_owner_names !== undefined)
    items.push({ key: "duplicates", label: "중복 의심 소유자(이름 같음) 확인", done: w.duplicate_owner_names === 0, detail: `${formatNumber(w.duplicate_owner_names)}건`, href: "/admin/owners" });
  if ((d.provisional_owners ?? 0) > 0)
    items.push({ key: "provisional", label: "임시 소유자 확정", done: false, detail: `${formatNumber(d.provisional_owners!)}명`, href: "/admin/owners" });
  return [...items.filter((i) => !i.done), ...items.filter((i) => i.done)];
}

function WorkQueue({ d }: { d: Dashboard }) {
  const items = workItems(d);
  const open = items.filter((i) => !i.done).length;
  return (
    <section data-testid="work-queue" aria-labelledby="dash-work" className="self-start rounded-2xl border border-pub-border bg-pub-surface p-5">
      <div className="flex items-baseline justify-between gap-2">
        <h2 id="dash-work" className="text-lg font-bold text-pub-ink">
          해야 할 일
        </h2>
        <span className="text-sm font-semibold text-pub-muted">{open === 0 ? "모두 완료" : `${open}건 남음`}</span>
      </div>
      <ol className="mt-3 divide-y divide-pub-border">
        {items.map((i) => (
          <li key={i.key} className="flex items-center gap-3 py-2.5">
            {i.done ? (
              <CircleCheck aria-hidden="true" className="h-5 w-5 shrink-0 text-emerald-700" />
            ) : (
              <CircleAlert aria-hidden="true" className="h-5 w-5 shrink-0 text-amber-700" />
            )}
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-pub-ink">
                {i.label} <span className="sr-only">{i.done ? "완료" : "할 일"}</span>
              </p>
              <p className="text-xs text-pub-muted">{i.detail}</p>
            </div>
            {!i.done && (
              <Link href={i.href} className="inline-flex min-h-11 shrink-0 items-center rounded-md px-2 text-sm font-semibold text-pub-accent underline-offset-4 hover:underline">
                처리하기 →
              </Link>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

function Ratio({ n, of }: { n: number; of: number }) {
  const pct = of > 0 ? Math.round((n / of) * 100) : null;
  return (
    <>
      <p className="mt-1 text-2xl font-bold tabular-nums text-pub-ink">
        {formatNumber(n)}
        <span className="text-base font-semibold text-pub-muted"> / {formatNumber(of)}</span>
      </p>
      {pct !== null && (
        <div aria-hidden="true" className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
          <div className="h-full rounded-full bg-pub-accent" style={{ width: `${pct}%` }} />
        </div>
      )}
    </>
  );
}

function CoverageRow({ c }: { c: Coverage }) {
  return (
    <ul data-testid="coverage" aria-label="자료 확보 현황" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <li className="rounded-xl border border-pub-border bg-pub-surface p-4">
        <p className="text-sm font-semibold text-pub-muted">필지 도형</p>
        <Ratio n={c.parcels_with_geom} of={c.parcels} />
      </li>
      <li className="rounded-xl border border-pub-border bg-pub-surface p-4">
        <p className="text-sm font-semibold text-pub-muted">건물 이름</p>
        <Ratio n={c.buildings_named} of={c.buildings} />
      </li>
      <li className="rounded-xl border border-pub-border bg-pub-surface p-4">
        <p className="text-sm font-semibold text-pub-muted">호 목록</p>
        <p className="mt-1 text-2xl font-bold tabular-nums text-pub-ink">
          {formatNumber(c.unit_buildings)}
          <span className="text-base font-semibold text-pub-muted">건물</span>
        </p>
        <p className="text-xs text-pub-muted">전유부 {formatNumber(c.units)}호</p>
      </li>
      <li className="rounded-xl border border-pub-border bg-pub-surface p-4">
        <p className="text-sm font-semibold text-pub-muted">소유자</p>
        <p className="mt-1 text-2xl font-bold tabular-nums text-pub-ink">
          {formatNumber(c.owners)}
          <span className="text-base font-semibold text-pub-muted">명</span>
        </p>
        <p className="text-xs text-pub-muted">{c.owners_provisional > 0 ? `임시 소유자 ${formatNumber(c.owners_provisional)}명 포함` : "임시 소유자 없음"}</p>
      </li>
    </ul>
  );
}

const IMPORT_KIND: Record<string, string> = {
  parcels: "토지", buildings: "건축물", owners: "소유자", ownerships: "소유 정보", consents: "동의", district_parcels: "편입 필지 목록", units: "전유부",
};
const IMPORT_STATUS: Record<string, string> = {
  PREVIEW: "미리보기", APPROVED: "승인", ROLLED_BACK: "되돌림", DISCARDED: "폐기", EXPIRED: "만료",
};

function RecentActivityTable({ a }: { a: RecentActivity }) {
  const rows = [
    ...a.syncs.map((s) => ({
      at: s.started_at,
      what: "연결 동기화",
      target: KIND_LABELS[s.service_kind] ?? s.service_kind,
      result: s.ok === null ? "진행 중" : s.ok ? "성공" : "실패",
      count: `${formatNumber(s.fetched)}건 조회`,
    })),
    ...a.imports.map((i) => ({
      at: i.created_at,
      what: "엑셀 가져오기",
      target: IMPORT_KIND[i.kind] ?? i.kind,
      result: IMPORT_STATUS[i.status] ?? i.status,
      count: i.rows === null ? "—" : `${formatNumber(i.valid ?? 0)} / ${formatNumber(i.rows)}행 유효`,
    })),
  ].sort((x, y) => (x.at < y.at ? 1 : -1));
  return (
    <section aria-labelledby="dash-activity" data-testid="recent-activity" className="space-y-2">
      <h2 id="dash-activity" className="text-lg font-bold text-pub-ink">
        최근 작업
      </h2>
      {rows.length === 0 ? (
        <p className="rounded-xl border border-dashed border-pub-border bg-pub-surface p-4 text-sm text-pub-muted">
          아직 동기화나 가져오기 기록이 없습니다. 공공데이터 연계 또는 가져오기에서 시작하세요.
        </p>
      ) : (
        <TableFrame label="최근 작업">
          <table className="w-full min-w-[34rem] text-left text-sm">
            <caption className="sr-only">최근 동기화·가져오기 (건수만)</caption>
            <thead className="bg-muted text-xs">
              <tr>
                {["시각", "작업", "대상", "결과", "건수"].map((h) => (
                  <th key={h} scope="col" className="px-3 py-2 font-semibold">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, n) => (
                <tr key={n} className="border-t border-border">
                  <td className="whitespace-nowrap px-3 py-2 tabular-nums">{formatDateTime(r.at)}</td>
                  <td className="px-3 py-2">{r.what}</td>
                  <td className="px-3 py-2">{r.target}</td>
                  <td className={`px-3 py-2 font-semibold ${r.result === "실패" ? "text-consent-disagree-text" : ""}`}>{r.result}</td>
                  <td className="px-3 py-2 tabular-nums">{r.count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableFrame>
      )}
    </section>
  );
}

/** "1234.50" m² or "—" + "n건 미확인" (a partial sum is never shown as the total). */
function AreaValue({ value, missing }: { value: string | null; missing: number }) {
  if (value === null) {
    return (
      <>
        <span role="img" aria-label="확인되지 않음">
          —
        </span>
        {missing > 0 && <span className="ml-2 text-sm font-normal text-muted-foreground">{formatNumber(missing)}건 미확인</span>}
      </>
    );
  }
  return <>{Number(value).toLocaleString("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ㎡</>;
}

function AreaSection({ area }: { area: AreaMetrics }) {
  return (
    <section aria-labelledby="dash-area" data-testid="area-metrics" className="space-y-2">
      <h2 id="dash-area" className="text-lg font-semibold">
        면적 지표
      </h2>
      <dl className="grid gap-3 md:grid-cols-3">
        <div className="rounded-lg border border-border bg-surface p-4 shadow-sm">
          <dt className="text-sm font-medium text-muted-foreground">전체 토지면적 (산정 대상 필지)</dt>
          <dd className="mt-1 text-xl font-bold tabular-nums">
            <AreaValue value={area.land_area_m2} missing={area.land_area_missing} />
          </dd>
        </div>
        <div className="rounded-lg border border-border bg-surface p-4 shadow-sm">
          <dt className="text-sm font-medium text-muted-foreground">정비구역 편입 면적</dt>
          <dd className="mt-1 text-xl font-bold tabular-nums">
            {area.official_list ? <AreaValue value={area.included_area_m2} missing={area.included_area_missing} /> : "편입 필지 목록 없음"}
          </dd>
        </div>
        <div className="rounded-lg border border-border bg-surface p-4 shadow-sm">
          <dt className="text-sm font-medium text-muted-foreground">면적 기준 동의율</dt>
          <dd className="mt-1 text-sm">2단계 구현 예정 — 지금은 산정하지 않습니다.</dd>
        </div>
      </dl>
    </section>
  );
}

function PublicPreview() {
  const q = usePublicSummary();
  const d = q.data;
  const rate = (r: number | null) => (r === null ? "산정 불가" : `${(Math.round(r * 1000) / 10).toFixed(1)}%`);
  return (
    <section data-testid="public-preview" aria-labelledby="public-preview-h" className="rounded-lg border border-border bg-surface p-4 shadow-sm">
      <h2 id="public-preview-h" className="text-base font-semibold">
        주민 화면 미리보기
      </h2>
      {q.isLoading ? (
        <Skeleton className="mt-2 h-12 w-full" />
      ) : q.error || !d ? (
        <p className="mt-2 text-sm text-muted-foreground">주민 화면 요약을 불러오지 못했습니다.</p>
      ) : (
        <dl className="mt-2 grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
          {([["건물", d.building], ["토지", d.land]] as const).map(([w, r]) => (
            <Fragment key={w}>
              <dt className="text-muted-foreground">{w} 동의율 (의사 확인 기준)</dt>
              <dd className="font-medium">
                {r.status === "UNAVAILABLE" ? "산정 불가" : `${rate(r.intent_rate)}${r.status === "PROVISIONAL" ? " (잠정)" : ""}`}
              </dd>
            </Fragment>
          ))}
          <dt className="text-muted-foreground">데이터 구분</dt>
          <dd className="font-medium">{d.data_source === "MOCK" || d.data_source === "MIXED" ? "시험 데이터 포함" : d.data_source === "NONE" ? "집계 대상 없음" : "실제 데이터"}</dd>
          <dt className="text-muted-foreground">산정 기준일</dt>
          <dd>{formatDate(d.as_of)}</dd>
        </dl>
      )}
      <p className="mt-2 text-xs text-muted-foreground">
        <Link href="/" className="text-primary underline-offset-4 hover:underline">
          주민 화면 열기
        </Link>
      </p>
    </section>
  );
}

export function DashboardView() {
  const q = useDashboard();
  const d = q.data;
  const mock = d?.counts_by_source.MOCK ?? 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-pub-ink">종합 대시보드</h1>
          <p className="mt-1 text-sm text-pub-muted">동의 현황, 해야 할 일, 자료 확보 상태를 한눈에 봅니다. 개인정보는 표시하지 않습니다.</p>
        </div>
        <nav aria-label="바로가기" className="flex flex-wrap gap-2">
          <Link href="/admin/consents" className="inline-flex min-h-11 items-center rounded-md bg-pub-navy px-4 text-sm font-semibold text-white hover:bg-pub-navy/90">
            동의 입력
          </Link>
          <Link href="/admin/public-data" className="inline-flex min-h-11 items-center rounded-md border border-input bg-surface px-4 text-sm font-semibold hover:bg-muted">
            공공데이터 연계
          </Link>
        </nav>
      </div>

      <TargetRateSummary />

      {q.isLoading ? (
        <div aria-busy="true" className="space-y-4">
          <p className="sr-only" role="status">
            대시보드를 불러오는 중입니다
          </p>
          <div className="grid gap-4 lg:grid-cols-3">
            <Skeleton className="h-64 w-full rounded-2xl lg:col-span-2" />
            <Skeleton className="h-64 w-full rounded-2xl" />
          </div>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {Array.from({ length: 4 }, (_, i) => (
              <Skeleton key={i} className="h-24 rounded-xl" />
            ))}
          </div>
        </div>
      ) : q.error || !d ? (
        <div role="alert" className="rounded-2xl border border-consent-disagree bg-consent-disagree-soft p-5 text-consent-disagree-text">
          <p className="font-semibold">{errorMessage(q.error)}</p>
          <button
            type="button"
            onClick={() => void q.refetch()}
            className="mt-3 inline-flex min-h-11 items-center rounded-md bg-pub-navy px-4 text-sm font-semibold text-white"
          >
            다시 시도
          </button>
        </div>
      ) : (
        <>
          {mock > 0 && (
            <div role="alert" className="flex items-start gap-2 rounded-md border border-consent-pending bg-consent-pending-soft px-4 py-3 text-sm font-semibold text-consent-pending-text">
              <TriangleAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
              <span>가상 데이터 {formatNumber(mock)}건이 포함되어 있습니다. 주민 화면에는 '시험 데이터'로 표시됩니다. 실제 운영 전에는 제거하세요.</span>
            </div>
          )}

          <div className="grid gap-5 xl:grid-cols-3">
            <section aria-labelledby="dash-snap" className="space-y-3 xl:col-span-2">
              <h2 id="dash-snap" className="text-lg font-bold text-pub-ink">
                최근 산정 결과
              </h2>
              {d.latest_snapshot ? (
                <Snapshot snap={d.latest_snapshot} provisionalOwners={d.provisional_owners ?? 0} />
              ) : (
                <div data-testid="snapshot-empty" className="flex items-start gap-3 rounded-2xl border border-dashed border-pub-border bg-pub-surface p-5">
                  <Inbox aria-hidden="true" className="mt-0.5 h-6 w-6 shrink-0 text-pub-accent" />
                  <div>
                    <p className="font-semibold text-pub-ink">아직 산정된 결과가 없습니다.</p>
                    <p className="mt-1 text-sm text-pub-muted">
                      편입 필지 목록과 소유자(또는 세대별 동의 입력의 임시 소유자)가 등록되면 동의율이 계산됩니다. &lsquo;해야 할 일&rsquo; 목록부터 진행하세요.
                    </p>
                  </div>
                </div>
              )}
            </section>
            <WorkQueue d={d} />
          </div>

          {d.coverage && (
            <section aria-labelledby="dash-cov" className="space-y-3">
              <h2 id="dash-cov" className="text-lg font-bold text-pub-ink">
                자료 확보 현황
              </h2>
              <CoverageRow c={d.coverage} />
            </section>
          )}

          <section aria-labelledby="dash-data" className="space-y-3">
            <h2 id="dash-data" className="text-lg font-bold text-pub-ink">
              데이터 현황
            </h2>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {d.households && <HouseholdStats h={d.households} />}
              <Stat id="stat-unclassified" label="유형 미분류 건축물" value={`${formatNumber(d.unclassified_buildings)}건`}>
                <Link href="/admin/buildings/housing" className="font-medium text-primary underline-offset-4 hover:underline">
                  건물 유형 확정 목록으로 이동
                </Link>
              </Stat>
              <Stat id="stat-unmatched" label="대조 실패 필지" value={`${formatNumber(d.unmatched_parcels)}필지`}>
                <span className="text-muted-foreground">연결된 건축물이 없고 나대지로 확인되지 않은 필지입니다.</span>
              </Stat>
              {(d.provisional_owners ?? 0) > 0 && (
                <Stat id="stat-provisional" label="임시 소유자" value={`${formatNumber(d.provisional_owners!)}명`}>
                  <Link href="/admin/owners" className="font-medium text-primary underline-offset-4 hover:underline">
                    명부 확보 후 확정 — 소유자 관리로 이동
                  </Link>
                </Stat>
              )}
              <Stat id="stat-boundary" label="정비구역 경계" value={d.boundary === "AVAILABLE" ? "확보됨" : "미확보"}>
                {d.boundary !== "AVAILABLE" && (
                  <Link href="/admin/public-data" className="font-medium text-primary underline-offset-4 hover:underline">
                    경계 파일 올리기
                  </Link>
                )}
              </Stat>
            </div>

            <div data-testid="source-counts" className="rounded-lg border border-border bg-surface p-4 shadow-sm">
              <h3 className="text-sm font-semibold">출처별 건수 (필지 + 건축물)</h3>
              <ul className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                {(["MOCK", "IMPORT", "API", "MANUAL"] as const).map((k) => (
                  <li key={k} className={`rounded-md border px-3 py-2 text-sm ${k === "MOCK" && mock > 0 ? "border-consent-pending bg-consent-pending-soft font-semibold text-consent-pending-text" : "border-border"}`}>
                    {SOURCE_LABELS[k]} <strong className="tabular-nums">{formatNumber(d.counts_by_source[k] ?? 0)}</strong>
                  </li>
                ))}
              </ul>
            </div>
          </section>

          <div className="grid gap-5 xl:grid-cols-2">
            <section aria-labelledby="dash-conn" className="space-y-2">
              <h2 id="dash-conn" className="text-lg font-bold text-pub-ink">
                공공데이터 연결 상태
              </h2>
              <ul className="grid gap-3">
                {d.connections.map((c) => (
                  <li key={c.service_kind} data-testid={`conn-${c.service_kind}`} className="rounded-xl border border-border bg-surface p-4">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold">{KIND_LABELS[c.service_kind] ?? c.service_kind}</span>
                      <StatusBadge kind={CONN_BADGE[c.status]} />
                    </div>
                    <p className="mt-1 text-sm text-muted-foreground">마지막 동기화: {c.last_sync_at ? formatDateTime(c.last_sync_at) : "없음"}</p>
                    {c.last_error && (
                      <p className="mt-1 text-sm text-consent-disagree-text">
                        {describeProviderError(c.last_error)}
                        <span className="block break-all text-xs opacity-80">상세: {scrubText(c.last_error)}</span>
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            </section>
            {d.recent_activity && <RecentActivityTable a={d.recent_activity} />}
          </div>

          {d.area && <AreaSection area={d.area} />}

          <PublicPreview />
        </>
      )}
    </div>
  );
}
