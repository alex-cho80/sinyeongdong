/** Types, formatting and data hooks for the public read-only summary: GET /api/public/summary (the
 *  app) or the published snapshot `public-data/summary.json` (the GitHub Pages export, docs/21). */
import { useQuery } from "@tanstack/react-query";
import { ApiError, apiFetch } from "@/lib/api";

export interface SuppressedCount {
  suppressed: true;
  lt: number;
}
export type Count = number | SuppressedCount;
export type OfficialStatus = "PROVISIONAL" | "OFFICIAL" | "UNAVAILABLE";
export type DataSource = "MOCK" | "REAL" | "MIXED" | "NONE";
/** (M) the approved policy's target as entered: 3/4 GTE = "4분의 3 이상". Policy, never a default. */
export interface PolicyTarget {
  num: number;
  den: number;
  op: "GTE" | "GT";
}

export type Population = "BUILDING" | "LAND";

export type TrendBasis = "ALL" | "OWNER_KNOWN";
export interface TrendPoint {
  date: string;
  rate: number;
  basis: TrendBasis;
}
export const TREND_BASIS_LABEL: Record<TrendBasis, string> = {
  ALL: "의사 확인 기준 동의율",
  OWNER_KNOWN: "이전 방식(소유자 확인된 곳 기준)",
};

/**
 * (0012) ONE population's public block: 건물 동의율 or 토지 동의율 (never combined). Each block has its own
 * cells (derived unit results), rates, status, approved target and small-cell hiding.
 */
export interface PopulationSummary {
  population: Population;
  voter_units: number | null;
  /** `agree` is the rate numerator; the four cells sum to the denominator. (`agree_incomplete_joint`
   *  existed before 0012 and is never sent now: a partly agreed 공유 unit is 미확인/보류/비동의.) */
  counts: { agree: Count; agree_incomplete_joint?: Count; disagree: Count; pending: Count; unknown: Count };
  intent_rate: number | null;
  official_rate: number | null;
  status: OfficialStatus;
  /** this population's target as a float, OFFICIAL results only */
  target_ratio: number | null;
  /** this population's approved target whatever the status; null without one. With an interim target
   *  this is the FINAL (2차) one. */
  target: PolicyTarget | null;
  /** (0017) BUILDING only: the approved policy's optional INTERIM (1차) target; null/absent without one.
   *  A marker only — the public page never shows a verdict for it. */
  interim_target?: PolicyTarget | null;
  additional_needed: number | null;
  /** PUBLIC_RATE_BAND_ENABLED only: "n% 이상" lower bound while the rate is withheld */
  intent_rate_band?: number | null;
  /** (S) one point per day on the basis it names: "ALL" = rate_all (the headline's basis), "OWNER_KNOWN" = a day
   *  computed before item S (owner-known rate; never joined to the ALL line) */
  trend: TrendPoint[];
  /** why a PROVISIONAL result is not official, in words */
  provisional_reasons: string[];
  /** a small cell hid something in this block */
  suppressed?: boolean;
  /** (0013) LAND only: which parcels the 토지 동의율 covers (see LAND_BASIS_TEXT); null for BUILDING */
  land_basis?: LandBasis | null;
  /** (S) in-scope assets of this population with no owner yet (호 / 호 없는 건물 / 건물 없는 대); null = unknown */
  unassigned_assets?: Count | null;
  /** (S) conservative LOWER BOUND agree / (units + unassigned): each unassigned asset = one more 미확인 owner */
  rate_all?: number | null;
}

/**
 * (S) The public headline's lower bound: `rate_all` while the result is PROVISIONAL and some in-scope assets have
 * no owner (each counted as one more 미확인 owner); null otherwise (OFFICIAL, nothing unassigned, unknown/hidden
 * unassigned count, or a withheld `rate_all`). The one rule shared by the hero, the details and the admin preview.
 */
export function lowerBoundRate(d: Pick<PopulationSummary, "status" | "unassigned_assets" | "rate_all">): number | null {
  const u = d.unassigned_assets ?? null;
  return d.status === "PROVISIONAL" && typeof u === "number" && u > 0 && d.rate_all != null ? d.rate_all : null;
}

/** The four derived cells of one population (agree = the rate numerator). */
export interface Cells {
  agree: Count;
  disagree: Count;
  pending: Count;
  unknown: Count;
}
export const CELL_KEYS = ["agree", "disagree", "pending", "unknown"] as const;

export interface FullBasis {
  /** true = the owner-unknown assets are folded into 미확인 (the headline is the lower bound) */
  full: boolean;
  /** the cells on the shown basis: 미확인 = owner-known 미확인 + unassigned assets when `full` */
  counts: Cells;
  /** the unassigned assets folded into 미확인 (0 when not `full`) */
  unassigned: number;
  /** owner-known units (the sum of the owner-known cells); null when any cell is hidden ("n 미만") */
  ownerKnown: number | null;
  /** the population on the shown basis (= denominator_all when `full`); null when any cell is hidden */
  total: number | null;
  /** each cell's share of `total` (0..1); null for every cell when `total` is null or 0 (never 0% of nothing) */
  shares: Record<(typeof CELL_KEYS)[number], number | null>;
}

/**
 * (S, full basis) The ONE derivation behind every population figure on both dashboards. While the rate is
 * PROVISIONAL and the unassigned-asset count is known, positive and the lower bound `rateAll` is shown (i.e.
 * exactly when the headline is the lower bound), the unassigned assets are part of the population: each one is
 * one more 미확인 owner, so 미확인 = unknown + unassigned and the total = units + unassigned (= denominator_all).
 * Otherwise (OFFICIAL, nothing unassigned, null = unknown, a hidden `{lt}` count, a withheld rate_all, any hidden
 * cell) the owner-known cells are returned unchanged. Shares are exact fractions; see `formatShare` for display.
 */
export function fullBasisCounts(input: {
  status: OfficialStatus;
  counts: Cells;
  unassigned: Count | null | undefined;
  rateAll: number | null | undefined;
}): FullBasis {
  const { status, counts } = input;
  const cells: Cells = { agree: counts.agree, disagree: counts.disagree, pending: counts.pending, unknown: counts.unknown };
  const hidden = CELL_KEYS.some((k) => isSuppressed(cells[k]));
  const ownerKnown = hidden ? null : CELL_KEYS.reduce((s, k) => s + (cells[k] as number), 0);
  const u = input.unassigned ?? null;
  const full = !hidden && status === "PROVISIONAL" && typeof u === "number" && u > 0 && input.rateAll != null;
  const unassigned = full ? (u as number) : 0;
  const shown: Cells = full ? { ...cells, unknown: (cells.unknown as number) + unassigned } : cells;
  const total = ownerKnown === null ? null : ownerKnown + unassigned;
  const shares = Object.fromEntries(
    CELL_KEYS.map((k) => [k, total !== null && total > 0 ? (shown[k] as number) / total : null]),
  ) as FullBasis["shares"];
  return { full, counts: shown, unassigned, ownerKnown, total, shares };
}

/**
 * (S, full basis) One public population's figures on the headline's basis: the cells (미확인 incl. the owner-unknown
 * assets while the headline is the lower bound) and the 동의 대상 count (= units + unassigned then; the owner-known
 * `voter_units` otherwise, including its null when a cell is hidden).
 */
export function populationFigures(r: PopulationSummary): { counts: PopulationSummary["counts"]; voterUnits: Count | null; basis: FullBasis } {
  const basis = fullBasisCounts({ status: r.status, counts: r.counts, unassigned: r.unassigned_assets, rateAll: r.rate_all });
  return basis.full
    ? { counts: { ...r.counts, ...basis.counts }, voterUnits: basis.total, basis }
    : { counts: r.counts, voterUnits: r.voter_units, basis };
}

/**
 * Display rule for a share (documented in docs/09 and the design-system page notes): every share is rounded ON ITS
 * OWN, half up, to one decimal — the same rounding as the headline, so 동의's share always equals the headline
 * figure and each number can be checked by one division. The four shown shares therefore add up to 100.0 within
 * rounding (at most ±0.2 for four cells), never more. A non-zero count whose share rounds to 0.0 is shown as
 * "0.1% 미만" (never 0.0% for something that exists); a real 0 count is "0.0%"; no share (null) is "".
 */
export function formatShare(share: number | null, count: Count): string {
  if (share === null) return "";
  if (!isSuppressed(count) && count > 0 && Math.round(share * 1000) === 0) return "0.1% 미만";
  return formatPercent(share);
}


/** (0013) "BUILDINGLESS" = owners of parcels WITHOUT a building (default policy); "ALL_LOTS" = the
 *  owners of the lots under buildings are counted too (policy land_include_building_lots). */
export type LandBasis = "BUILDINGLESS" | "ALL_LOTS";
export const LAND_BASIS_TEXT: Record<LandBasis, string> = {
  BUILDINGLESS: "건물이 없는 토지의 소유자 동의율",
  ALL_LOTS: "건물이 서 있는 필지의 토지 소유자 포함",
};

/** The one-line basis under a rate's title; the land line follows the snapshot's own land_basis. */
export function populationBasis(pop: Population, landBasis?: LandBasis | null): string {
  if (pop === "BUILDING") return POPULATION_BASIS.BUILDING;
  return `${LAND_BASIS_TEXT[landBasis ?? "BUILDINGLESS"]} · 소유자 수 기준`;
}

export interface PublicSummary {
  as_of: string | null;
  updated_at: string | null;
  parcels: number;
  buildings: number;
  /** 세대수 / 가구수: null = unknown (no buildings, or `*_unknown_buildings` lack the value). */
  households: number | null;
  households_unknown_buildings: number;
  dwellings: number | null;
  dwellings_unknown_buildings: number;
  /** (I) in-scope buildings whose register says 세대수 0 (often a blank 단독주택) */
  households_zero_buildings?: number;
  /** (I) imported 전유 호 in scope (may include non-residential 호); null = none imported */
  exclusive_units?: number | null;
  exclusive_units_buildings?: number;
  /** (0012) 건물 동의율 */
  building: PopulationSummary;
  /** (0012) 토지 동의율 (토지 소유자 수 기준) */
  land: PopulationSummary;
  /** 통합 동의율 (토지등소유자 한 집단); absent in a snapshot file written before it existed */
  unified?: UnifiedSummary | null;
  by_housing_type: { type: string; count: Count }[];
  data_source: DataSource;
  basis_note: string;
  /** the small-cell threshold in force (PUBLIC_MIN_CELL); 1 = no hiding (an operator decision); older backends omit */
  min_cell?: number;
  /** (0014) the latest result left the 국·공유지 소유자 out by policy */
  public_agency_excluded?: boolean;
  /** GitHub Pages snapshot only (docs/21): when an admin published it ("공개 화면 갱신") */
  published_at?: string | null;
}

/** (통합) one threshold over the maximum denominator: LEGAL_30 = 도시정비법 제21조 제1항 제3호, LEGAL_MAJORITY = 제4호
 *  (과반수), COMMITTEE_* = the approved policy's 1차 / 2차 target. Needed agreements only, never a 달성 verdict. */
export type UnifiedTargetKey = "LEGAL_30" | "LEGAL_MAJORITY" | "COMMITTEE_INTERIM" | "COMMITTEE_FINAL";
export interface UnifiedTarget {
  key: UnifiedTargetKey;
  num: number;
  den: number;
  op: "GTE" | "GT";
  needed: number | null;
  additional_needed: number | null;
}

/** 토지등소유자 한 집단: 건축물 + 건물 없는 순수 토지, 사람 단위 (한 사람은 1인). null/absent = an older snapshot. */
export interface UnifiedSummary {
  status: OfficialStatus;
  voter_units: number | null;
  counts: { agree: Count; disagree: Count; pending: Count; unknown: Count };
  intent_rate: number | null;
  unassigned_assets?: Count | null;
  /** 모수 = owner-known units + owner-unknown assets (each one unit): the maximum denominator; null when withheld */
  denominator_all?: number | null;
  rate_all?: number | null;
  trend?: TrendPoint[];
  provisional_reasons?: string[];
  suppressed?: boolean;
}

export const POPULATION_TITLE: Record<Population, string> = { BUILDING: "건물 동의율", LAND: "토지 동의율" };
export const POPULATION_BASIS: Record<Population, string> = {
  BUILDING: "건물·호 소유자 기준",
  LAND: "토지 소유자 수 기준",
};

export const PRIVACY_NOTE = "일부 집계는 개인 식별 방지를 위해 표시하지 않습니다";

export const isSuppressed = (c: Count): c is SuppressedCount => typeof c === "object" && c !== null;

export const formatNumber = (n: number) => n.toLocaleString("ko-KR");

/** "5 미만" for suppressed cells, a grouped number otherwise. */
export const formatCount = (c: Count) => (isSuppressed(c) ? `${c.lt} 미만` : formatNumber(c));

/** Rate (0..1) -> "41.6%". Callers must handle null themselves; this never maps null to 0. */
export const formatPercent = (rate: number) => `${(Math.round(rate * 1000) / 10).toFixed(1)}%`;

/** (M) 3/4 -> "4분의 3" (Korean reads the denominator first). */
export const formatFraction = (t: PolicyTarget) => `${t.den}분의 ${t.num}`;

/** (M) GTE -> 이상, GT -> 초과 */
export const targetOpWord = (t: PolicyTarget) => (t.op === "GT" ? "초과" : "이상");

/**
 * The public target as a PERCENT only (user decision): 3/4 -> "75%"; a non-exact one gets "약" and one
 * decimal: 2/3 -> "약 66.7%". The fraction and 이상/초과 stay for the admin screens, the bar's
 * aria text (``targetAriaText``) and the reading guide.
 */
export function formatTargetPercent(t: PolicyTarget): string {
  const p = (t.num * 100) / t.den;
  return Number.isInteger(p) ? `${p}%` : `약 ${(Math.round(p * 10) / 10).toFixed(1)}%`;
}

/** "목표 75% 이상" / "목표 약 66.7% 초과" — screen-reader text of the bar (the meaning of the target). */
export const targetAriaText = (t: PolicyTarget) => `목표 ${formatTargetPercent(t)} ${targetOpWord(t)}`;

/**
 * (0017) The interim (1차) target to show next to ``target`` (the final, 2차 one): only when both exist and
 * the interim one is strictly below the final one (anything else is ignored, never guessed).
 */
export function interimTargetOf(data: Pick<PopulationSummary, "target" | "interim_target">): PolicyTarget | null {
  const t = data.target ?? null;
  const i = data.interim_target ?? null;
  if (!t || !i || !(i.den > 0) || !(t.den > 0)) return null;
  return i.num * t.den < t.num * i.den ? i : null;
}

/** (0017) "1차 목표 51% 이상, 2차 목표 75% 이상" — the bar's screen-reader text with two targets. */
export const stagedTargetAriaText = (interim: PolicyTarget, final: PolicyTarget) =>
  `1차 ${targetAriaText(interim)}, 2차 ${targetAriaText(final)}`;

/** "YYYY-MM-DD" -> "2026년 11월 20일" without any timezone conversion. */
export function formatDate(value: string | null): string {
  if (!value) return "—";
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (!m) return "—";
  return `${m[1]}년 ${Number(m[2])}월 ${Number(m[3])}일`;
}

const kst = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

/** ISO timestamp -> "2026년 11월 26일 12:04" in Asia/Seoul. */
export function formatDateTime(value: string | null): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "—";
  const p = Object.fromEntries(kst.formatToParts(d).map((x) => [x.type, x.value]));
  return `${p.year}년 ${p.month}월 ${p.day}일 ${p.hour}:${p.minute}`;
}

export const fetchPublicSummary = () =>
  apiFetch<PublicSummary>("/api/public/summary", { method: "GET", cache: "no-store" });

export const REFRESH_MS = 30_000;

export const publicSummaryOptions = {
  queryKey: ["public", "summary"] as const,
  queryFn: fetchPublicSummary,
  refetchInterval: REFRESH_MS,
  refetchOnWindowFocus: true,
  staleTime: 0,
  // a transient failure should not blank a page that already has data
  retry: (count: number, err: unknown) => count < 2 && !(err as { status?: number }).status,
};

// ---- GitHub Pages snapshot (static export, docs/21) -------------------------------------------

/** Same-origin path of the published snapshot under the export's basePath; no host, no /api. The
 *  basePath is passed in by frontend/pages-site (the main app bundle never reads it). */
export const staticSummaryUrl = (basePath = "") => `${basePath}/public-data/summary.json`;

/** The published file: the public summary in an envelope written by the backend's publisher. */
export interface PublishedSnapshot {
  schema_version: number;
  generated_at: string;
  policy: { approved: boolean; provisional: boolean };
  mock_data: boolean;
  summary: PublicSummary;
}

/** Nothing published yet (404), or a file this page does not understand / must not show. */
export class SnapshotUnavailable extends Error {
  readonly reason: "not_published" | "invalid";
  constructor(reason: "not_published" | "invalid") {
    super(reason);
    this.name = "SnapshotUnavailable";
    this.reason = reason;
  }
}

/** Validates the envelope; test data (mock_data / MOCK / MIXED) is never shown even if a file carried it. */
export function readSnapshot(raw: unknown): PublicSummary {
  const d = raw as Partial<PublishedSnapshot> | null;
  const s = d?.summary as PublicSummary | undefined;
  if (!d || d.schema_version !== 1 || d.mock_data !== false || !s || typeof s !== "object" || !s.building || !s.land) {
    throw new SnapshotUnavailable("invalid");
  }
  if (s.data_source === "MOCK" || s.data_source === "MIXED") throw new SnapshotUnavailable("invalid");
  return { ...s, published_at: typeof d.generated_at === "string" ? d.generated_at : null };
}

export async function fetchStaticSummary(url: string): Promise<PublicSummary> {
  const res = await fetch(url, { method: "GET", cache: "no-store", credentials: "omit" });
  if (res.status === 404) throw new SnapshotUnavailable("not_published");
  if (!res.ok) throw new ApiError(res.status, `http_${res.status}`, null);
  const body: unknown = await res.json().catch(() => null);
  return readSnapshot(body);
}

/** The file changes only when an admin publishes: a slow poll is enough. */
export const STATIC_REFRESH_MS = 5 * 60_000;

export const staticSummaryOptions = (url: string) => ({
  queryKey: ["public", "static-summary", url] as const,
  queryFn: () => fetchStaticSummary(url),
  refetchInterval: STATIC_REFRESH_MS,
  refetchOnWindowFocus: true,
  staleTime: 0,
  retry: (count: number, err: unknown) =>
    count < 2 && !(err instanceof SnapshotUnavailable) && !(err as { status?: number }).status,
});

/** ``staticUrl`` set (the GitHub Pages export): read that file; otherwise GET /api/public/summary.
 *  One page always uses the same source, so the options never switch under a mounted hook. */
export const usePublicSummary = (staticUrl?: string) =>
  useQuery<PublicSummary>(staticUrl ? staticSummaryOptions(staticUrl) : publicSummaryOptions);
