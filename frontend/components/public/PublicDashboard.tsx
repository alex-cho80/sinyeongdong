"use client";

import { Lock, TriangleAlert } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import { SnapshotUnavailable, formatDate, formatDateTime, interimTargetOf, isSuppressed, usePublicSummary, type PopulationSummary, type PublicSummary } from "@/lib/public";
import { ConsentHero, type RateState } from "./ConsentHero";
import { UnifiedPanel } from "./UnifiedCard";

export type { RateState } from "./ConsentHero";

/** NEXT_PUBLIC_* is inlined at build time; this is a public, non-secret label. */
const SITE_TITLE = process.env.NEXT_PUBLIC_SITE_TITLE || "신영동 너와나우리마을";

/**
 * Always-present polite live region (empty for REAL data). The banner text is
 * inserted into an existing region so screen readers announce it; the text
 * does not change between 30 s polls, so it is not announced again.
 */
function DataBanner({ source }: { source: PublicSummary["data_source"] | undefined }) {
  const text =
    source === undefined || source === "REAL"
      ? null
      : source === "NONE"
        ? "집계 대상 데이터가 아직 없습니다"
        : "시험 데이터입니다 — 실제 현황이 아닙니다";
  return (
    <div role="status" aria-live="polite" aria-atomic="true" aria-label="데이터 안내">
      {text && (
        <div className="flex items-center justify-center gap-2 border-b border-consent-pending bg-consent-pending-soft px-4 py-3 text-center text-sm font-semibold text-consent-pending-text">
          <TriangleAlert aria-hidden="true" className="h-4 w-4 shrink-0" />
          <span>{text}</span>
        </div>
      )}
    </div>
  );
}

function Header({ data }: { data: PublicSummary | undefined }) {
  return (
    <header className="border-b border-pub-border bg-pub-surface">
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-3 px-4 py-5 sm:px-6 md:flex-row md:items-end md:justify-between md:py-7">
        <div>
          <p className="text-sm font-semibold text-pub-accent">주거환경개선지구 해제 동의현황</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-pub-navy sm:text-3xl">{SITE_TITLE}</h1>
        </div>
        {data && (
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm md:text-right">
            <dt className="text-pub-muted">산정 기준일</dt>
            <dd className="font-semibold text-pub-ink">{formatDate(data.as_of)}</dd>
            <dt className="text-pub-muted">마지막 갱신</dt>
            <dd className="font-semibold text-pub-ink">{formatDateTime(data.updated_at)}</dd>
            {data.published_at !== undefined && (
              <>
                <dt className="text-pub-muted">공개 시점</dt>
                <dd className="font-semibold text-pub-ink">{formatDateTime(data.published_at)}</dd>
              </>
            )}
          </dl>
        )}
      </div>
    </header>
  );
}

function errorMessage(err: unknown): string {
  if (err instanceof SnapshotUnavailable)
    return err.reason === "not_published"
      ? "아직 공개된 현황이 없습니다. 관리자가 공개 화면을 갱신하면 표시됩니다."
      : "공개된 현황 파일을 읽을 수 없습니다. 잠시 후 다시 시도해 주세요.";
  if (err instanceof ApiError && err.status === 429) return "요청이 많아 잠시 제한되었습니다. 잠시 후 다시 시도해 주세요.";
  if (typeof navigator !== "undefined" && navigator.onLine === false)
    return "인터넷 연결을 확인한 뒤 잠시 후 다시 시도해 주세요.";
  return "현황을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.";
}

function Loading() {
  return (
    <div aria-busy="true" className="space-y-4">
      <p className="sr-only" role="status">
        현황을 불러오는 중입니다
      </p>
      <Skeleton className="h-80 w-full rounded-2xl" />
      <Skeleton className="h-14 w-full rounded-xl" />
    </div>
  );
}

/** No consent target exists yet (e.g. no owner register): a designed state, never a 0% rate. */
const isEmpty = (d: PopulationSummary, source: PublicSummary["data_source"]) =>
  d.voter_units === 0 || (d.voter_units === null && source === "NONE");

export function rateStates(data: PopulationSummary, source: PublicSummary["data_source"]): { intent: RateState; official: RateState } {
  const suppressed = Object.values(data.counts).some((c) => c !== undefined && isSuppressed(c));
  const empty = isEmpty(data, source);
  const officialRate = data.status === "UNAVAILABLE" ? null : data.official_rate;
  return {
    intent: data.intent_rate !== null ? "rate" : empty ? "empty" : suppressed ? "withheld" : "unverified",
    official:
      officialRate !== null
        ? "rate"
        : empty
          ? "empty"
          : suppressed || data.status === "OFFICIAL" // OFFICIAL without a number = withheld by the small-cell rule
            ? "withheld"
            : "unverified",
  };
}

function Content({ data, showPopulations }: { data: PublicSummary; showPopulations: boolean }) {
  // resident-facing page (user decision): ONE figure — 토지등소유자 동의율 (토지 또는 건축물 소유자, 사람 단위);
  // no 건물/토지 split. An older snapshot file without it shows a designed 산정 불가, never 0%.
  const u = data.unified;
  return (
    <div className="space-y-5">
      {(!showPopulations || u) && (
      <div aria-live="polite">
        <UnifiedPanel
          variant="public"
          status={u?.status ?? "UNAVAILABLE"}
          agree={u && !isSuppressed(u.counts.agree) ? u.counts.agree : null}
          total={u?.denominator_all ?? null}
          rate={u ? (u.rate_all ?? u.intent_rate) : null}
          targets={[]}
          gauge={{ target: data.building.target ?? null, interim: interimTargetOf(data.building) }}
        />
      </div>
      )}
      {/* NOT used by the deployed page (user decision: residents see the one 토지등소유자 동의율 only); the
          two population cards stay available behind this switch for the component tests / a later decision */}
      {showPopulations && (
        <div aria-live="polite">
          <ConsentHero
            building={data.building}
            land={data.land}
            states={{ BUILDING: rateStates(data.building, data.data_source).intent, LAND: rateStates(data.land, data.data_source).intent }}
            minCell={data.min_cell ?? 5}
          />
        </div>
      )}
      <p data-testid="basis-note" className="text-left text-sm text-pub-muted">
        ※ 동의율 산정 근거: 건축물대장 · 토지대장 · 국토교통부 국가중점데이터 · 주소 API · 국가법령정보센터
      </p>
      <p data-testid="reference-note" className="text-left text-sm text-pub-muted">
        ※ 본 동의율은 참고용 자료이며, 산정 방식에 따라 달라질 수 있음
      </p>
    </div>
  );
}

/** ``staticUrl``: the GitHub Pages export reads the published snapshot file there (docs/21). */
export function PublicDashboard({ staticUrl, showPopulations = false }: { staticUrl?: string; showPopulations?: boolean } = {}) {
  const { data, error, isError, isPending, refetch, isFetching } = usePublicSummary(staticUrl);

  return (
    <div className="min-h-screen bg-pub-bg font-public text-pub-ink">
      <DataBanner source={data?.data_source} />
      <Header data={data} />
      <div className="mx-auto w-full max-w-6xl px-4 pb-10 sm:px-6">
        <main id="main" className="mt-5">
          {isPending && !isError && <Loading />}
          {isError && !data && (
            <div role="alert" className="rounded-2xl border border-consent-disagree bg-consent-disagree-soft p-5 text-consent-disagree-text">
              <p className="font-semibold">{errorMessage(error)}</p>
              <button
                type="button"
                onClick={() => void refetch()}
                disabled={isFetching}
                className="mt-3 inline-flex min-h-11 items-center rounded-md bg-pub-navy px-4 text-sm font-semibold text-white disabled:opacity-60"
              >
                다시 시도
              </button>
            </div>
          )}
          {data && (
            <>
              {isError && (
                <p className="mb-3 text-center text-sm text-pub-muted">
                  최신 정보를 불러오지 못해 이전 내용을 표시합니다. 잠시 후 다시 시도해 주세요.
                </p>
              )}
              <Content data={data} showPopulations={showPopulations} />
            </>
          )}
        </main>
        <footer className="mt-8 flex items-center justify-center gap-2 text-sm text-pub-muted">
          <Lock aria-hidden="true" className="h-4 w-4" />
          <span>조회 전용 · 개인정보 비공개</span>
        </footer>
      </div>
    </div>
  );
}
