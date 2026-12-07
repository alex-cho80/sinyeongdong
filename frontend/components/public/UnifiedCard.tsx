import { AchievedBar } from "./ConsentHero";
import { formatNumber, formatPercent, formatTargetPercent, type OfficialStatus, type PolicyTarget, type UnifiedTarget, type UnifiedTargetKey } from "@/lib/public";
import { cn } from "@/lib/utils";

export const UNIFIED_TITLE = "통합 동의율";
export const UNIFIED_BASIS = "토지 또는 건축물의 소유자(토지등소유자) 기준 · 건축물과 건물 없는 토지를 사람 단위로 합산 (한 사람은 1인)";
/** the resident-facing page: one figure, no 건물/토지 wording */
export const PUBLIC_TITLE = "토지등소유자 동의율";
export const PUBLIC_BASIS = "토지 또는 건축물 소유자 기준 · 한 사람은 1인으로 산정";

const CHIP: Record<OfficialStatus, { text: string; cls: string }> = {
  PROVISIONAL: { text: "잠정", cls: "border-amber-300 bg-amber-50 text-amber-900" },
  OFFICIAL: { text: "공식", cls: "border-emerald-300 bg-emerald-50 text-emerald-900" },
  UNAVAILABLE: { text: "미확정", cls: "border-pub-border bg-slate-100 text-pub-muted" },
};

export const UNIFIED_TARGET_LABEL: Record<UnifiedTargetKey, string> = {
  LEGAL_30: "법정 30% 해제 요청 (도시정비법 제21조 제1항 제3호)",
  LEGAL_MAJORITY: "법정 과반수 해제 동의 (제21조 제1항 제4호)",
  COMMITTEE_INTERIM: "위원회 1차 목표",
  COMMITTEE_FINAL: "위원회 2차 목표",
};

const ratioText = (t: UnifiedTarget) => `${formatTargetPercent(t)} ${t.op === "GT" ? "초과" : "이상"}`;

export interface UnifiedPanelProps {
  status: OfficialStatus;
  /** 동의 (agree) 수 */
  agree: number | null;
  /** 모수 = 소유자 확인 단위 + 소유자 미지정 자산(각 1단위): the maximum denominator */
  total: number | null;
  /** 의사 확인 기준 동의율 (agree / total) */
  rate: number | null;
  targets: UnifiedTarget[];
  /** admin only: reasons / extra line */
  footer?: React.ReactNode;
  className?: string;
  /** resident-facing page: public title/basis, no composition line */
  variant?: "admin" | "public";
  /** resident page: the 달성 gauge with the committee 1차/2차 목표 markers (percent only) */
  gauge?: { target: PolicyTarget | null; interim: PolicyTarget | null };
}

/**
 * 통합 동의율: 토지등소유자 한 집단 (법 제2조 제9호 가목). The figure is agree / 모수, where 모수 counts each
 * owner-unknown asset as one unit (so it is the maximum; 소유자 확정 시 줄어들 수 있음). The thresholds are
 * agreements NEEDED over that 모수 — never a 달성 verdict (the result is 잠정 until verified).
 */
export function UnifiedPanel({ status, agree, total, rate, targets, footer, className, variant = "admin", gauge }: UnifiedPanelProps) {
  const pub = variant === "public";
  const chip = CHIP[status];
  const hasFigure = status !== "UNAVAILABLE" && rate !== null;
  return (
    <section
      aria-labelledby="unified-h"
      data-testid="unified"
      className={cn("overflow-hidden rounded-2xl border border-pub-border border-t-4 border-t-pub-accent bg-pub-surface p-5 shadow-sm sm:p-6", className)}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="unified-h" className="text-lg font-bold text-pub-ink sm:text-xl">
          {pub ? PUBLIC_TITLE : UNIFIED_TITLE}
        </h2>
        <span data-testid="status-chip-UNIFIED" className={cn("rounded-full border px-3 py-0.5 text-sm font-semibold", chip.cls)}>
          {chip.text}
        </span>
      </div>
      <p data-testid="unified-basis" className="text-sm text-pub-muted">
        {pub ? PUBLIC_BASIS : UNIFIED_BASIS}
      </p>

      <div className="mt-4 flex flex-wrap items-end justify-between gap-x-8 gap-y-3">
        <div>
          <p className="text-sm font-semibold text-pub-muted">달성 동의율</p>
          {hasFigure ? (
            <p data-testid="unified-figure" className="mt-1 text-5xl font-bold leading-none tracking-tight tabular-nums text-pub-navy sm:text-6xl">
              {formatPercent(rate)}
            </p>
          ) : (
            <p data-testid="unified-headline" className="mt-1 text-3xl font-bold text-pub-muted sm:text-4xl">
              산정 불가
            </p>
          )}
        </div>
        {!pub && agree !== null && total !== null && (
          <dl data-testid="unified-counts" className="grid grid-cols-[auto_auto] gap-x-4 gap-y-0.5 text-base sm:text-right">
            <dt className="text-pub-muted">동의</dt>
            <dd className="font-bold tabular-nums text-pub-navy">{formatNumber(agree)}</dd>
            <dt className="text-pub-muted">모수</dt>
            <dd className="font-bold tabular-nums text-pub-navy">{formatNumber(total)}</dd>
          </dl>
        )}
      </div>
      {pub && hasFigure && rate !== null && (
        <AchievedBar rate={rate} target={gauge?.target ?? null} interim={gauge?.interim ?? null} label={PUBLIC_TITLE} />
      )}
      {targets.length > 0 && (
        <table data-testid="unified-targets" className="mt-4 w-full text-left text-sm sm:text-base">
          <caption className="sr-only">기준별 필요 동의 수 (모수 기준)</caption>
          <thead>
            <tr className="border-b border-pub-border text-pub-muted">
              <th scope="col" className="py-1.5 pr-3 font-semibold">기준</th>
              <th scope="col" className="py-1.5 pr-3 font-semibold">비율</th>
              <th scope="col" className="py-1.5 pr-3 text-right font-semibold">필요 동의</th>
              <th scope="col" className="py-1.5 text-right font-semibold">추가 필요</th>
            </tr>
          </thead>
          <tbody>
            {targets.map((t) => (
              <tr key={t.key} data-testid={`unified-target-${t.key}`} className="border-b border-pub-border/60 last:border-0">
                <th scope="row" className="py-2 pr-3 font-medium text-pub-ink">{UNIFIED_TARGET_LABEL[t.key]}</th>
                <td className="py-2 pr-3 tabular-nums text-pub-muted">{ratioText(t)}</td>
                <td className="py-2 pr-3 text-right tabular-nums font-semibold text-pub-ink">{t.needed === null ? "—" : `${formatNumber(t.needed)}명`}</td>
                <td className="py-2 text-right tabular-nums font-semibold text-pub-navy">
                  {t.additional_needed === null ? "—" : t.additional_needed === 0 ? "추가 필요 없음" : `${formatNumber(t.additional_needed)}명`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {targets.length > 0 && (
        <p className="mt-2 text-sm text-pub-muted">필요 동의 수는 위 모수 기준이며, 동의서 접수(의사 확인) 기준입니다. 서류 요건 확인 전이라 도달 여부를 판정하지 않습니다.</p>
      )}
      {footer}
    </section>
  );
}
