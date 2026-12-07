/**
 * 목표 동의율 (item N): pure helpers shared by the settings card, the guided dialog and the
 * dashboard summary. The target is always an exact fraction typed by the user; percentages are
 * for reading only. Nothing here suggests or prefills a legal value.
 */
import { fractionInput, type LawRef, type PoliciesResponse, type PolicyRow } from "./settings";

export type Op = "GTE" | "GT";
export interface Fraction {
  num: number;
  den: number;
}

const gcd = (a: number, b: number): number => (b === 0 ? a : gcd(b, a % b));

/** "3/4" -> {num: 3, den: 4} (null when absent or malformed). */
export function parseFrac(v: string | null | undefined): Fraction | null {
  if (!v) return null;
  const m = /^(\d+)\/(\d+)$/.exec(v.trim());
  if (!m) return null;
  const num = Number(m[1]);
  const den = Number(m[2]);
  return den > 0 ? { num, den } : null;
}

/**
 * Percentage of an exact fraction for reading: exact when it has at most two decimals
 * ("75%", "12.5%"), otherwise rounded to two decimals and marked approximate.
 */
export function percentOf(f: Fraction): { text: string; exact: boolean } {
  for (const places of [0, 1, 2]) {
    const scaled = f.num * 100 * 10 ** places;
    if (scaled % f.den === 0) return { text: `${(scaled / f.den / 10 ** places).toFixed(places)}%`, exact: true };
  }
  return { text: `${((f.num * 100) / f.den).toFixed(2)}%`, exact: false };
}

/** Live echo next to the fraction inputs: "= 75%" or "≈ 66.67%" (null while incomplete/invalid). */
export function percentEcho(num: string, den: string): string | null {
  const r = fractionInput(num, den);
  if (!("value" in r) || r.value === null) return null;
  const p = percentOf(parseFrac(r.value)!);
  return `${p.exact ? "=" : "≈"} ${p.text}`;
}

export const OP_WORD: Record<Op, string> = { GTE: "이상", GT: "초과" };

/** "75% 이상 (3/4)" / "약 66.67% 이상 (2/3)". */
export function targetText(f: Fraction, op: Op): string {
  const p = percentOf(f);
  return `${p.exact ? "" : "약 "}${p.text} ${OP_WORD[op]} (${f.num}/${f.den})`;
}

/**
 * % shortcut: only a WHOLE percentage converts (75 -> 3/4, 50 -> 1/2, 100 -> 1/1). Anything else
 * (33.3, 66.67, 0, 101) is refused: such values are not the exact fraction the law states, so the
 * user types the fraction itself (e.g. 1/3).
 */
export function percentToFraction(input: string): Fraction | { error: string } {
  const t = input.trim().replace(/%$/, "").trim();
  if (!/^\d{1,3}$/.test(t)) {
    return { error: "퍼센트는 1~100 사이의 정수(예: 75)만 분수로 바꿉니다. 33.3%처럼 나누어떨어지지 않는 값은 분자·분모(예: 1/3)로 직접 입력하세요." };
  }
  const p = Number(t);
  if (p < 1 || p > 100) return { error: "1~100 사이의 정수만 입력할 수 있습니다." };
  const g = gcd(p, 100);
  return { num: p / g, den: 100 / g };
}

/**
 * A plain-Korean example for the chosen rule, with a sample size that is a multiple of the
 * denominator (about 80): 3/4 이상 -> "80명 중 60명이면 달성, 59명이면 미달".
 */
export function ruleExample(f: Fraction, op: Op): { text: string; impossible: boolean } {
  const n = f.den >= 80 ? f.den : f.den * Math.ceil(80 / f.den);
  const atLeast = Math.floor((n * f.num + f.den - 1) / f.den); // ceil(n * f)
  const need = op === "GTE" ? atLeast : Math.floor((n * f.num) / f.den) + 1;
  if (need > n) return { text: `${n}명 중 ${n}명이 모두 동의해도 달성할 수 없습니다 (100% 초과는 불가능).`, impossible: true };
  const exactHit = (n * f.num) % f.den === 0;
  let text = `${n}명 중 ${need}명이면 달성, ${need - 1}명이면 미달`;
  if (op === "GT" && exactHit) text += ` (정확히 ${percentOf(f).text}인 ${need - 1}명은 '초과'가 아니어서 미달)`;
  if (op === "GTE" && exactHit) text += ` (정확히 ${percentOf(f).text}인 ${need}명도 '이상'이므로 달성)`;
  return { text, impossible: false };
}

/** The effective approved version and the newest draft made after it (pending approval). */
export function targetState(data: PoliciesResponse): { approved: PolicyRow | null; pending: PolicyRow | null; latest: number } {
  const approved = data.active.approved ? data.items.find((p) => p.approved && p.version === data.active.version) ?? null : null;
  const after = approved?.version ?? 0;
  const pending = data.items.filter((p) => !p.approved && p.version > after).sort((a, b) => b.version - a.version)[0] ?? null;
  const latest = data.items.reduce((m, p) => Math.max(m, p.version), 0);
  return { approved, pending, latest };
}

export function rowTarget(p: PolicyRow): string {
  const f = parseFrac(p.target_ratio);
  return f ? targetText(f, p.target_op) : "미정";
}

/** (0017) interim (1차) 건물 target of a version: "51% 이상 (51/100)" or "미설정" (same 이상/초과 as the final). */
export function rowInterimTarget(p: PolicyRow): string {
  const f = parseFrac(p.interim_target_ratio ?? null);
  return f ? targetText(f, p.target_op) : "미설정";
}

/** (0017) the building target(s) of a version in one line: "1차 51% 이상 (51/100) · 2차 75% 이상 (3/4)" with an
 *  interim target, otherwise exactly ``rowTarget`` (unchanged wording). */
export function rowBuildingTargets(p: PolicyRow): string {
  const i = parseFrac(p.interim_target_ratio ?? null);
  return i ? `1차 ${rowInterimTarget(p)} · 2차 ${rowTarget(p)}` : rowTarget(p);
}

/**
 * (0017) The interim (1차) target input checked against the final (2차) one: optional; when given it
 * must be a valid fraction strictly BELOW the final target (which must then be entered too).
 */
export function interimError(iNum: string, iDen: string, finalTarget: Fraction | null): string | null {
  const r = fractionInput(iNum, iDen);
  if ("error" in r) return r.error;
  if (r.value === null) return null;
  if (!finalTarget) return "1차 목표를 쓰려면 최종(2차) 목표 동의율도 입력하세요.";
  const i = parseFrac(r.value)!;
  if (i.num * finalTarget.den >= finalTarget.num * i.den) return "1차 목표는 최종(2차) 목표 동의율보다 작아야 합니다.";
  return null;
}

/** (0012) 토지 동의율 target of a version: "30% 이상 (3/10)" or "미설정". */
export function rowLandTarget(p: PolicyRow): string {
  const f = parseFrac(p.land_target_ratio ?? null);
  return f && p.land_target_op ? targetText(f, p.land_target_op) : "미설정";
}

/** (0013) which parcels the 토지 동의율 is computed over (policy land_include_building_lots) */
export const LAND_LOTS_WORD = {
  false: "건물이 없는 토지만",
  true: "건물이 서 있는 필지의 토지 소유자 포함",
} as const;

export const LAND_LOTS_CHECKBOX = "건물이 서 있는 필지의 토지 소유자도 토지 동의율에 포함 (법적 해석 확인 후 선택)";

/** (0014) the policy option exclude_public_owners, in words */
export const PUBLIC_OWNERS_WORD = {
  false: "국·공유지 소유자 포함 (재산관리청 각각 1인, 법령 기본)",
  true: "국·공유지 소유자 제외",
} as const;
export const PUBLIC_OWNERS_CHECKBOX =
  "국·공유지 소유자(재산관리청, 종류가 공공인 소유자)를 동의율 산정에서 제외 — 시행령 제33조는 재산관리청을 각각 1인으로 산정하므로 구청 확인 필요";

export const COOWNER_WORD = {
  false: "토지 공유자는 1인으로 (대표 1인)",
  true: "토지 공유자를 각각 1인으로",
} as const;

export function lawRefText(r: LawRef): string {
  if (typeof r === "string") return r;
  return [r.law, r.article].filter(Boolean).join(" ") + (r.note ? ` — ${r.note}` : "");
}

export const TARGET_APPROVE_CONSEQUENCE =
  "승인하면 사용자 대시보드의 목표 동의율이 바뀝니다. 계산 결과의 정책 버전이 바뀌며 과거 기록은 이전 버전으로 남습니다.";
