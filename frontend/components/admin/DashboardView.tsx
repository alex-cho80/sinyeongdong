"use client";

import Link from "next/link";
import { TriangleAlert } from "lucide-react";
import { StatusBadge, type BadgeKind } from "@/components/admin/StatusBadge";
import { RateBar } from "@/components/public/RateBar";
import { REGISTER_NOTE } from "@/components/public/KpiCards";
import { Skeleton } from "@/components/ui/skeleton";
import { KIND_LABELS, describeProviderError, scrubText } from "@/lib/connections";
import { BLOCKER_LABELS, SOURCE_LABELS, useDashboard, type AreaMetrics, type DashConnection, type DashSnapshot, type HouseholdMetrics } from "@/lib/dashboard";
import { errorMessage } from "@/lib/errors";
import { formatDate, formatDateTime, formatNumber, usePublicSummary, type OfficialStatus } from "@/lib/public";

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

function Snapshot({ snap }: { snap: DashSnapshot }) {
  // null means "cannot be computed": never shown as 0%
  const officialStatus: OfficialStatus = snap.official_rate === null ? "UNAVAILABLE" : snap.provisional ? "PROVISIONAL" : "OFFICIAL";
  return (
    <div data-testid="snapshot" className="space-y-3">
      <div className="grid gap-4 md:grid-cols-2">
        <RateBar
          label="의사 확인 기준 동의율"
          basis="동의 의사를 밝힌 대상자 / 전체 동의 대상자"
          rate={snap.intent_rate}
          reason={snap.intent_rate === null ? "현재 산정할 수 없습니다." : undefined}
        />
        <RateBar
          label="공식(잠정) 동의율"
          basis="검증이 끝난 동의만 반영한 값"
          rate={snap.official_rate}
          status={officialStatus}
          reason={
            snap.official_rate === null
              ? "검증이 끝나지 않아 아직 산정하지 않았습니다."
              : snap.provisional
                ? "검증이 끝나지 않은 잠정 값입니다. 확정 전에 달라질 수 있습니다."
                : "승인된 정책 기준의 공식 값입니다."
          }
        />
      </div>
      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted-foreground">
        <div className="flex gap-2">
          <dt>산정 기준일</dt>
          <dd className="font-medium text-foreground">{formatDate(snap.as_of)}</dd>
        </div>
        <div className="flex gap-2">
          <dt>마지막 갱신</dt>
          <dd className="font-medium text-foreground">{formatDateTime(snap.created_at)}</dd>
        </div>
        {typeof snap.agree_incomplete_joint === "number" && snap.agree_incomplete_joint > 0 && (
          <div data-testid="snapshot-incomplete-joint" className="flex gap-2">
            <dt>공유자 동의 확인 중 (동의율 미반영)</dt>
            <dd className="font-medium text-foreground">
              <Link href="/admin/validation" className="text-primary underline-offset-4 hover:underline">
                {formatNumber(snap.agree_incomplete_joint)}건
              </Link>
            </dd>
          </div>
        )}
        {snap.unverified_asset_count !== null && snap.unverified_asset_count > 0 && (
          <div className="flex gap-2">
            <dt>미검증 자산</dt>
            <dd className="font-medium text-foreground">{formatNumber(snap.unverified_asset_count)}건</dd>
          </div>
        )}
      </dl>
      {snap.blockers && snap.blockers.length > 0 && (
        <ul data-testid="snapshot-blockers" aria-label="잠정 사유" className="space-y-1 text-sm">
          {snap.blockers.map((b) => (
            <li key={b} className="flex gap-2 text-consent-pending-text">
              <TriangleAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{BLOCKER_LABELS[b] ?? b}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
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
          <dt className="text-muted-foreground">의사 확인 기준 동의율</dt>
          <dd className="font-medium">{rate(d.intent_rate)}</dd>
          <dt className="text-muted-foreground">공식(잠정) 동의율</dt>
          <dd className="font-medium">
            {d.official_status === "UNAVAILABLE" ? "산정 불가" : `${rate(d.official_rate)}${d.official_status === "PROVISIONAL" ? " (잠정)" : ""}`}
          </dd>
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
    <div className="space-y-5">
      <h1 className="text-2xl font-semibold">종합 대시보드</h1>

      <nav aria-label="바로가기" className="flex flex-wrap gap-2">
        <Link href="/admin/consents" className="rounded-md border border-input bg-surface px-4 py-2 text-sm font-medium hover:bg-muted">
          동의 입력
        </Link>
        <Link href="/admin/public-data" className="rounded-md border border-input bg-surface px-4 py-2 text-sm font-medium hover:bg-muted">
          공공데이터 연계
        </Link>
      </nav>

      {q.isLoading ? (
        <Skeleton className="h-48 w-full" />
      ) : q.error || !d ? (
        <p role="alert" className="text-sm text-danger">
          {errorMessage(q.error)}
        </p>
      ) : (
        <>
          {mock > 0 && (
            <div role="alert" className="flex items-start gap-2 rounded-md border border-consent-pending bg-consent-pending-soft px-4 py-3 text-sm font-semibold text-consent-pending-text">
              <TriangleAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
              <span>가상 데이터 {formatNumber(mock)}건이 포함되어 있습니다. 주민 화면에는 '시험 데이터'로 표시됩니다. 실제 운영 전에는 제거하세요.</span>
            </div>
          )}

          <section aria-labelledby="dash-conn">
            <h2 id="dash-conn" className="mb-2 text-lg font-semibold">
              공공데이터 연결 상태
            </h2>
            <ul className="grid gap-3 md:grid-cols-3">
              {d.connections.map((c) => (
                <li key={c.service_kind} data-testid={`conn-${c.service_kind}`} className="rounded-lg border border-border bg-surface p-4 shadow-sm">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium">{KIND_LABELS[c.service_kind] ?? c.service_kind}</span>
                    <StatusBadge kind={CONN_BADGE[c.status]} />
                  </div>
                  <p className="mt-2 text-sm text-muted-foreground">마지막 동기화: {c.last_sync_at ? formatDateTime(c.last_sync_at) : "없음"}</p>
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

          <section aria-labelledby="dash-data" className="space-y-3">
            <h2 id="dash-data" className="text-lg font-semibold">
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

          <section aria-labelledby="dash-snap" className="space-y-3">
            <h2 id="dash-snap" className="text-lg font-semibold">
              최근 산정 결과
            </h2>
            {d.latest_snapshot ? <Snapshot snap={d.latest_snapshot} /> : <p className="text-sm text-muted-foreground">아직 산정된 결과가 없습니다.</p>}
          </section>

          {d.area && <AreaSection area={d.area} />}

          <PublicPreview />
        </>
      )}
    </div>
  );
}
