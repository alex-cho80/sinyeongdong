/** Types, formatting and data hook for the public read-only summary (GET /api/public/summary). */
import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api";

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
  /** this population's approved target whatever the status; null without one */
  target: PolicyTarget | null;
  additional_needed: number | null;
  /** PUBLIC_RATE_BAND_ENABLED only: "n% 이상" lower bound while the rate is withheld */
  intent_rate_band?: number | null;
  trend: { date: string; intent_rate: number | null }[];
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

/** (S) the headline caption when unassigned assets are counted as 미확인 */
export const lowerBoundCaption = (n: number) => `소유자 미지정 ${n.toLocaleString("ko-KR")}곳은 각각 미확인 1명으로 계산한 최소 수치`;
/** (S) the owner-known figure, shown as the secondary line */
export const assignedRateLine = (m: number, rate: number, fmt: (r: number) => string) =>
  `소유자가 확인된 ${m.toLocaleString("ko-KR")}곳 기준 ${fmt(rate)}`;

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
  by_housing_type: { type: string; count: Count }[];
  data_source: DataSource;
  basis_note: string;
  /** the small-cell threshold in force (PUBLIC_MIN_CELL); 1 = no hiding (an operator decision); older backends omit */
  min_cell?: number;
  /** (0014) the latest result left the 국·공유지 소유자 out by policy */
  public_agency_excluded?: boolean;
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

export const usePublicSummary = () => useQuery(publicSummaryOptions);
