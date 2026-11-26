import type { ReactNode } from "react";
import { formatPercent, type OfficialStatus } from "@/lib/public";
import { cn } from "@/lib/utils";

const BADGE: Record<"PROVISIONAL" | "OFFICIAL", { text: string; cls: string }> = {
  PROVISIONAL: { text: "잠정", cls: "bg-consent-pending-soft text-consent-pending-text" },
  OFFICIAL: { text: "공식", cls: "bg-consent-agree-soft text-consent-agree-text" },
};

interface Props {
  label: string;
  /** definition of this rate (what it counts), always shown with the figure */
  basis: string;
  rate: number | null;
  /** only the official card passes a status; UNAVAILABLE shows 산정 불가 and no badge */
  status?: OfficialStatus;
  /** why the rate is missing / what the figure means */
  reason?: string;
  footer?: ReactNode;
  className?: string;
}

export function RateBar({ label, basis, rate: rawRate, status, reason, footer, className }: Props) {
  // an UNAVAILABLE status means "cannot be computed": a stray number must never be shown
  const rate = status === "UNAVAILABLE" ? null : rawRate;
  const id = `rate-${label.replace(/[^0-9A-Za-z가-힣]+/g, "-")}`;
  // 공식 qualifies a FIGURE: OFFICIAL with no numeric rate (withheld by the small-cell rule) shows
  // only "산정 불가" + its reason, never a 공식 badge. 잠정 describes the state and stays (Task 13 ruling).
  const badge =
    status === "PROVISIONAL" || (status === "OFFICIAL" && rate !== null) ? BADGE[status] : null;
  const pct = rate === null ? null : Math.min(100, Math.max(0, Math.round(rate * 1000) / 10));

  return (
    <section aria-labelledby={id} className={cn("rounded-lg border border-border bg-surface p-5 shadow-sm", className)}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={id} className="text-base font-semibold">
          {label}
        </h2>
        {badge && <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-semibold", badge.cls)}>{badge.text}</span>}
      </div>
      <p className="mt-1 text-sm text-muted-foreground">{basis}</p>

      {rate === null || pct === null ? (
        <div className="mt-4">
          <p className="text-3xl font-bold text-muted-foreground">산정 불가</p>
          {reason && <p className="mt-1 text-sm text-muted-foreground">{reason}</p>}
        </div>
      ) : (
        <div className="mt-4">
          <p className="text-4xl font-bold tabular-nums text-primary">{formatPercent(rate)}</p>
          <div
            role="progressbar"
            aria-label={label}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={pct}
            aria-valuetext={formatPercent(rate)}
            className="mt-3 h-3 w-full overflow-hidden rounded-full bg-muted"
          >
            <div className="h-full rounded-full bg-primary" style={{ width: `${pct}%` }} />
          </div>
          {reason && <p className="mt-2 text-sm text-muted-foreground">{reason}</p>}
        </div>
      )}
      {footer && <div className="mt-3 border-t border-border pt-3 text-sm text-muted-foreground">{footer}</div>}
    </section>
  );
}
