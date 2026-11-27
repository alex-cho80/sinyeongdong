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
  voter_units: number | null;
  /**
   * `agree` is the rate numerator. `agree_incomplete_joint` = units marked 동의 whose co-owner consent is
   * not established yet (공유자 동의 확인 중): in neither rate and never part of `agree`.
   */
  counts: { agree: Count; agree_incomplete_joint: Count; disagree: Count; pending: Count; unknown: Count };
  intent_rate: number | null;
  official_rate: number | null;
  official_status: OfficialStatus;
  /** policy target as a float, OFFICIAL results only */
  target_ratio: number | null;
  /** (M) the approved policy target whatever the status; null/absent without an approved target */
  target?: PolicyTarget | null;
  additional_needed: number | null;
  /**
   * (M) PUBLIC_RATE_BAND_ENABLED only: while the rate is withheld by the small-cell rule, a lower bound
   * of the 의사 확인 기준 rate in whole percent (a multiple of 5), shown as "n% 이상" — never an exact rate.
   */
  intent_rate_band?: number | null;
  trend: { date: string; intent_rate: number | null }[];
  by_housing_type: { type: string; count: Count }[];
  data_source: DataSource;
  basis_note: string;
  /** the small-cell threshold in force (PUBLIC_MIN_CELL); 1 = no hiding (an operator decision); older backends omit */
  min_cell?: number;
  /** why a PROVISIONAL result is not official, in words (e.g. "편입 필지 목록 미확인 (잠정)") */
  provisional_reasons?: string[];
}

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
