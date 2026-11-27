"use client";

import { ChevronDown, Link2, Lock, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import { POPULATION_TITLE, SnapshotUnavailable, populationBasis, populationFigures, formatDate, formatDateTime, isSuppressed, usePublicSummary, type PopulationSummary, type PublicSummary } from "@/lib/public";
import { ConsentComposition } from "./ConsentComposition";
import { ConsentHero, type RateState } from "./ConsentHero";
import { CountValue, KpiCards } from "./KpiCards";
import { TrendChart } from "./TrendChart";

export type { RateState } from "./ConsentHero";

/** NEXT_PUBLIC_* is inlined at build time; this is a public, non-secret label. */
const SITE_TITLE = process.env.NEXT_PUBLIC_SITE_TITLE || "신영동 너와나우리마을";

/** (M) the details section is open by default from this width up (desktop), collapsed below (mobile/tablet). */
export const DETAILS_OPEN_QUERY = "(min-width: 1024px)";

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
          <p className="mt-1.5 flex items-center gap-1.5 text-sm text-pub-muted">
            <Link2 aria-hidden="true" className="h-4 w-4 shrink-0" />
            링크로만 공개되는 현황 · 주민 조회 전용
          </p>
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

function initiallyOpen(): boolean {
  try {
    return typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia(DETAILS_OPEN_QUERY).matches;
  } catch {
    return false;
  }
}

/**
 * (M) Everything below the hero — composition, KPI cards, trend, housing types — in one
 * native disclosure (keyboard + screen-reader support for free, no JS button). Collapsed by default below
 * 1024px, open on desktop; the reader's choice survives the 30 s polls (state lives here, not in the data).
 */
function Details({ data }: { data: PublicSummary }) {
  const [open, setOpen] = useState(initiallyOpen);
  return (
    <details
      data-testid="details"
      open={open}
      onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}
      className="group"
    >
      <summary className="flex min-h-12 cursor-pointer list-none items-center justify-between gap-3 rounded-xl border border-pub-border bg-pub-surface px-5 py-3 text-pub-ink transition-colors duration-200 hover:bg-pub-bg motion-reduce:transition-none [&::-webkit-details-marker]:hidden">
        <span className="min-w-0">
          <span className="block text-base font-bold sm:text-lg">자세한 현황 보기</span>
          <span className="block text-sm text-pub-muted">건물·토지 동의 현황 · 대상 규모 · 추이 · 건축물 유형</span>
        </span>
        <ChevronDown
          aria-hidden="true"
          className="h-5 w-5 shrink-0 text-pub-accent transition-transform duration-200 group-open:rotate-180 motion-reduce:transition-none"
        />
      </summary>
      <div className="mt-5 space-y-5">
        <div className="grid gap-5 lg:grid-cols-2">
          {([data.building, data.land] as const).map((r) => {
            // (S, full basis) the same population as the headline: owner-unknown assets are part of 미확인
            const fig = populationFigures(r);
            return (
            <section key={r.population} aria-labelledby={`comp-h-${r.population}`} className="rounded-2xl border border-pub-border bg-pub-surface p-5 shadow-sm sm:p-6">
              <h2 id={`comp-h-${r.population}`} className="text-lg font-bold text-pub-ink">
                {POPULATION_TITLE[r.population]} 동의 현황
              </h2>
              <p className="mt-1 text-base text-pub-muted">
                {populationBasis(r.population, r.land_basis)} · 동의 대상 <CountValue value={fig.voterUnits} />
                {fig.voterUnits === null ? "" : r.population === "LAND" ? "명(단위)" : "단위"}
              </p>
              <p className="text-sm text-pub-muted">미확인은 비동의가 아니며, 보류와도 다릅니다.</p>
              <div className="mt-4">
                <ConsentComposition counts={fig.counts} name={`${POPULATION_TITLE[r.population]} 동의 현황`} />
              </div>
            </section>
            );
          })}
        </div>

        <h2 className="sr-only">대상 규모</h2>
        <KpiCards data={data} />

        <div className="grid gap-5 lg:grid-cols-2">
          <TrendChart trend={data.building.trend} population="BUILDING" />
          <TrendChart trend={data.land.trend} population="LAND" />
        </div>

      </div>
    </details>
  );
}

function Content({ data }: { data: PublicSummary }) {
  return (
    <div className="space-y-5">
      {/* (0012) ONE hero with the two rates side by side, never combined */}
      <div aria-live="polite">
        <ConsentHero
          building={data.building}
          land={data.land}
          states={{ BUILDING: rateStates(data.building, data.data_source).intent, LAND: rateStates(data.land, data.data_source).intent }}
          minCell={data.min_cell ?? 5}
        />
      </div>
      <Details data={data} />
    </div>
  );
}

/** ``staticUrl``: the GitHub Pages export reads the published snapshot file there (docs/21). */
export function PublicDashboard({ staticUrl }: { staticUrl?: string } = {}) {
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
              <Content data={data} />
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
