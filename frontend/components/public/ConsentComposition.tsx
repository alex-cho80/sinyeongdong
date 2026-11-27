import { CircleCheck, CircleDashed, CircleHelp, CircleX, Clock, type LucideIcon } from "lucide-react";
import type { CSSProperties } from "react";
import { formatShare, isSuppressed, type Count, type PopulationSummary } from "@/lib/public";
import { publicConsent } from "@/lib/theme";
import { CountValue } from "./KpiCards";

type Key = keyof typeof publicConsent;

/** Each state has its own pattern as well as its own hue: colour is never the only carrier. */
const W = "rgba(255,255,255,0.55)";
export function patternStyle(key: Key): CSSProperties {
  const c = publicConsent[key].fill;
  switch (key) {
    case "agree":
      return { backgroundColor: c };
    case "agreeIncompleteJoint":
      return { backgroundColor: c, backgroundImage: `repeating-linear-gradient(45deg, transparent 0 5px, ${W} 5px 8px)` };
    case "disagree":
      return { backgroundColor: c, backgroundImage: `repeating-linear-gradient(-45deg, transparent 0 6px, ${W} 6px 8px)` };
    case "pending":
      return { backgroundColor: c, backgroundImage: `radial-gradient(circle, ${W} 1.4px, transparent 1.6px)`, backgroundSize: "6px 6px" };
    case "unknown":
      return {
        backgroundColor: c,
        backgroundImage: `repeating-linear-gradient(0deg, transparent 0 5px, ${W} 5px 6px), repeating-linear-gradient(90deg, transparent 0 5px, ${W} 5px 6px)`,
      };
  }
}

interface Item {
  key: Key;
  label: string;
  value: Count;
  Icon: LucideIcon;
  note?: string;
}

function items(counts: PopulationSummary["counts"]): Item[] {
  return [
    { key: "agree", label: "동의", value: counts.agree, Icon: CircleCheck },
    // 동의 의사는 있으나 공유자 동의가 아직 확인되지 않은 공유 대상: 동의율에도 '동의' 칸에도 넣지 않는다
    ...(counts.agree_incomplete_joint !== undefined && counts.agree_incomplete_joint !== 0
      ? [{ key: "agreeIncompleteJoint" as const, label: "공유자 동의 확인 중", value: counts.agree_incomplete_joint, Icon: CircleDashed, note: "공유자 동의 수 확인 전이라 동의율 미반영" }]
      : []),
    { key: "disagree", label: "비동의", value: counts.disagree, Icon: CircleX },
    { key: "pending", label: "보류", value: counts.pending, Icon: Clock },
    { key: "unknown", label: "미확인", value: counts.unknown, Icon: CircleHelp },
  ];
}

/**
 * 동의 / (공유자 동의 확인 중) / 비동의 / 보류 / 미확인: a segmented bar (only when every cell is a real
 * number and there is at least one target — a suppressed cell makes the shares unknowable, never 0)
 * and the legend with each count. 미확인 is not 비동의, 보류 is not 미확인: four separate cells. Callers pass the
 * cells on the shown basis (`fullBasisCounts(...).counts`: 미확인 includes the owner-unknown assets while the
 * headline is the lower bound); each share is rounded on its own (`formatShare`).
 */
export function ConsentComposition({
  counts,
  shares = true,
  wide = false,
  name = "동의 현황",
  legend = true,
}: {
  counts: PopulationSummary["counts"];
  shares?: boolean;
  /** accessible name of the legend list and the bar (e.g. "건물 동의 현황") */
  name?: string;
  /** false: the bar only (the admin card shows the counts in its own table) */
  legend?: boolean;
  /** full-width placement: one row on large screens */
  wide?: boolean;
}) {
  const list = items(counts);
  // shares=false (the rate itself is undetermined): counts only, no bar and no percentages
  const numeric = shares && list.every((i) => !isSuppressed(i.value));
  const total = numeric ? list.reduce((s, i) => s + (i.value as number), 0) : 0;
  const share = (v: Count) => (numeric && total > 0 && !isSuppressed(v) && v > 0 ? v / total : null);
  const summary = list
    .map((i) => `${i.label} ${isSuppressed(i.value) ? `${i.value.lt} 미만` : i.value}${share(i.value) !== null ? ` (${formatShare(share(i.value), i.value)})` : ""}`)
    .join(", ");

  return (
    <div className="space-y-3">
      {numeric && total > 0 && (
        <div
          role="img"
          aria-label={`${name} 구성: ${summary}`}
          data-testid="composition-bar"
          className="flex h-5 w-full overflow-hidden rounded-full bg-pub-border ring-1 ring-inset ring-pub-border"
        >
          {list
            .filter((i) => (i.value as number) > 0)
            .map((i) => (
              <span key={i.key} className="h-full" style={{ width: `${((i.value as number) / total) * 100}%`, ...patternStyle(i.key) }} />
            ))}
        </div>
      )}
      {legend && (
        <ul aria-label={name} className={`grid grid-cols-2 gap-2 sm:grid-cols-3 ${wide ? (list.length > 4 ? "lg:grid-cols-5" : "lg:grid-cols-4") : ""}`}>
          {list.map(({ key, label, value, Icon, note }) => {
            const s = share(value);
            return (
              <li key={key} className="rounded-xl border border-pub-border bg-pub-surface p-3">
                <p className="flex items-center gap-2 text-sm font-semibold text-pub-ink">
                  <span aria-hidden="true" className="h-3.5 w-3.5 shrink-0 rounded-sm" style={patternStyle(key)} />
                  <Icon aria-hidden="true" className="h-4 w-4 shrink-0 text-pub-muted" />
                  {label}
                </p>
                <p className="mt-1 text-2xl font-bold tabular-nums text-pub-ink">
                  <CountValue value={value} />
                  {s !== null && <span className="ml-1.5 text-sm font-semibold text-pub-muted">{formatShare(s, value)}</span>}
                </p>
                {note && <p className="mt-1 text-xs text-pub-muted">{note}</p>}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
