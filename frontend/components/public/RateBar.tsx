import type { ReactNode } from "react";
import { formatPercent, type OfficialStatus } from "@/lib/public";
import { cn } from "@/lib/utils";

const CHIP: Record<OfficialStatus, { text: string; cls: string }> = {
  PROVISIONAL: { text: "잠정", cls: "border-amber-300 bg-amber-50 text-amber-900" },
  OFFICIAL: { text: "공식", cls: "border-emerald-300 bg-emerald-50 text-emerald-900" },
  UNAVAILABLE: { text: "미확정", cls: "border-pub-border bg-slate-100 text-pub-muted" },
};

interface Props {
  label: string;
  /** definition of this rate (what it counts), always shown with the figure */
  basis: string;
  rate: number | null;
  /** only the official card passes a status; UNAVAILABLE shows 산정 불가 and a 미확정 chip */
  status?: OfficialStatus;
  /** why the rate is missing / what the figure means */
  reason?: ReactNode;
  footer?: ReactNode;
  /** policy target (0..1) drawn as a marker on the bar — only pass it when one exists */
  target?: number | null;
  /** label under the target marker (default "동의 기준 n%") */
  targetLabel?: string;
  /** (0017) optional interim (1차) target (0..1): a second marker, labelled ABOVE the bar */
  interimTarget?: number | null;
  interimLabel?: string;
  /** hero = the large headline figure */
  variant?: "hero" | "card";
  children?: ReactNode;
  className?: string;
  /** (K) headline when there is no figure (default "산정 불가"): e.g. "아직 자료 없음", "일부 집계 비공개" */
  nullHeadline?: string;
  /** (K) a visible count shown under a missing rate (e.g. "동의 확인 45건") — never a hidden cell */
  highlight?: ReactNode;
  /** (K) public page: body text >= 16px */
  large?: boolean;
}

export function RateBar({
  label,
  basis,
  rate: rawRate,
  status,
  reason,
  footer,
  target,
  targetLabel,
  interimTarget,
  interimLabel,
  variant = "card",
  children,
  className,
  nullHeadline = "산정 불가",
  highlight,
  large = false,
}: Props) {
  const body = large ? "text-base" : "text-sm";
  // an UNAVAILABLE status means "cannot be computed": a stray number must never be shown
  const rate = status === "UNAVAILABLE" ? null : rawRate;
  const id = `rate-${label.replace(/[^0-9A-Za-z가-힣]+/g, "-")}`;
  // 공식 qualifies a FIGURE: OFFICIAL with no numeric rate (withheld by the small-cell rule) shows
  // only "산정 불가" + its reason, never a 공식 badge. 잠정 describes the state and stays (Task 13 ruling).
  const chip =
    status === "PROVISIONAL" || status === "UNAVAILABLE" || (status === "OFFICIAL" && rate !== null) ? CHIP[status] : null;
  const pct = rate === null ? null : Math.min(100, Math.max(0, Math.round(rate * 1000) / 10));
  const hero = variant === "hero";
  const targetPct = target === null || target === undefined ? null : Math.min(100, Math.max(0, Math.round(target * 1000) / 10));
  const interimPct =
    targetPct === null || interimTarget === null || interimTarget === undefined ? null : Math.min(100, Math.max(0, Math.round(interimTarget * 1000) / 10));
  const align = (p: number) => (p > 80 ? "right-0" : p < 20 ? "left-0" : "-translate-x-1/2");

  return (
    <section
      aria-labelledby={id}
      className={cn("rounded-2xl border border-pub-border bg-pub-surface p-5 shadow-sm sm:p-6", hero && "border-t-4 border-t-pub-accent", className)}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={id} className={cn("font-bold text-pub-ink", hero ? "text-lg sm:text-xl" : "text-base sm:text-lg")}>
          {label}
        </h2>
        {chip && <span className={cn("rounded-full border px-3 py-0.5 text-sm font-semibold", chip.cls)}>{chip.text}</span>}
      </div>
      <p className={cn("mt-1 leading-relaxed text-pub-muted", body)}>{basis}</p>

      {rate === null || pct === null ? (
        <div className="mt-4">
          <p className={cn("font-bold text-pub-muted", hero ? "text-4xl" : "text-3xl")}>{nullHeadline}</p>
          {reason && <p className={cn("mt-1.5 leading-relaxed text-pub-muted", body)}>{reason}</p>}
          {highlight && <div className="mt-3">{highlight}</div>}
        </div>
      ) : (
        <div className="mt-4">
          <p className={cn("font-bold tabular-nums leading-none tracking-tight", hero ? "text-6xl text-pub-navy sm:text-7xl" : "text-4xl text-pub-navy")}>
            {formatPercent(rate)}
          </p>
          <div className={cn("relative", targetPct !== null && "mb-8", interimPct !== null ? "mt-8" : "mt-4")}>
            <div
              role="progressbar"
              aria-label={label}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={pct}
              aria-valuetext={formatPercent(rate)}
              className={cn("w-full overflow-hidden rounded-full bg-slate-200", hero ? "h-4" : "h-3")}
            >
              <div className="h-full rounded-full bg-pub-accent" style={{ width: `${pct}%` }} />
            </div>
            {interimPct !== null && (
              <div data-testid="interim-target-marker" className="absolute -bottom-1 -top-1" style={{ left: `${interimPct}%` }}>
                <div aria-hidden="true" className="-ml-px h-full w-0.5 bg-pub-navy/70" />
                <p className={cn("absolute bottom-full mb-1 whitespace-nowrap text-xs font-semibold text-pub-navy", align(interimPct))}>
                  {interimLabel ?? `1차 ${formatPercent(interimTarget!)}`}
                </p>
              </div>
            )}
            {targetPct !== null && (
              <div data-testid="target-marker" className="absolute -bottom-1 -top-1" style={{ left: `${targetPct}%` }}>
                <div aria-hidden="true" className="-ml-px h-full w-0.5 bg-pub-navy" />
                <p
                  className={cn(
                    "absolute top-full mt-1 whitespace-nowrap text-xs font-semibold text-pub-navy",
                    // keep the label inside the card at either end (no horizontal scroll)
                    targetPct > 80 ? "right-0" : targetPct < 20 ? "left-0" : "-translate-x-1/2",
                  )}
                >
                  {targetLabel ?? `동의 기준 ${formatPercent(target!)}`}
                </p>
              </div>
            )}
          </div>
          {reason && <p className={cn("mt-2 leading-relaxed text-pub-muted", body)}>{reason}</p>}
        </div>
      )}
      {children && <div className="mt-5">{children}</div>}
      {footer && <div className={cn("mt-4 border-t border-pub-border pt-3 text-pub-muted", body)}>{footer}</div>}
    </section>
  );
}
