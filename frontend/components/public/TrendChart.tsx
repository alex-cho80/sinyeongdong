"use client";

import dynamic from "next/dynamic";
import { useMemo } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { POPULATION_TITLE, TREND_BASIS_LABEL, formatDate, formatPercent, type PopulationSummary, type Population } from "@/lib/public";
import { publicPalette as palette } from "@/lib/theme";

const EChart = dynamic(() => import("./EChart"), { ssr: false, loading: () => <Skeleton className="h-56 w-full" /> });

/** lighter marker colour of the points computed before item S (owner-known basis) */
const OLD_COLOR = "#94A3B8";
const pct = (r: number) => Math.round(r * 1000) / 10;

/**
 * (S, full basis) The trend is plotted on the headline's basis: one line of `basis: "ALL"` points (rate_all = units
 * + owner-unknown assets, each one 미확인 owner). Days computed before item S (`basis: "OWNER_KNOWN"`) are never
 * joined to that line: they are separate, lighter, unconnected markers labelled 이전 방식(소유자 확인된 곳 기준).
 * A missing day is never plotted as 0; the table alternative lists date, rate and basis.
 */
export function TrendChart({ trend, population }: { trend: PopulationSummary["trend"]; population: Population }) {
  const title = `${POPULATION_TITLE[population]} — 의사 확인 기준 추이`;
  const hid = `trend-h-${population}`;
  const points = useMemo(() => trend.filter((p) => typeof p.rate === "number"), [trend]);
  const hasOld = points.some((p) => p.basis === "OWNER_KNOWN");
  const hasAll = points.some((p) => p.basis === "ALL");
  const option = useMemo(
    () => ({
      grid: { left: 44, right: 16, top: 16, bottom: 28 },
      tooltip: { trigger: "axis", valueFormatter: (v: unknown) => (typeof v === "number" ? `${v.toFixed(1)}%` : "—") },
      xAxis: { type: "category", data: points.map((p) => p.date), axisLabel: { color: palette.muted } },
      yAxis: { type: "value", min: 0, max: 100, axisLabel: { formatter: "{value}%", color: palette.muted } },
      series: [
        {
          name: TREND_BASIS_LABEL.ALL,
          type: "line",
          // null on the old-basis days: the line never passes through a point of the other basis
          data: points.map((p) => (p.basis === "ALL" ? pct(p.rate) : null)),
          connectNulls: true,
          showSymbol: true,
          symbol: "circle", // filled: told apart from the hollow 이전 방식 markers by shape, not colour only
          symbolSize: points.length < 40 ? 8 : 4,
          lineStyle: { color: palette.accent, width: 3 },
          itemStyle: { color: palette.accent },
        },
        ...(hasOld
          ? [
              {
                name: TREND_BASIS_LABEL.OWNER_KNOWN,
                type: "line",
                data: points.map((p) => (p.basis === "OWNER_KNOWN" ? pct(p.rate) : null)),
                showSymbol: true,
                symbol: "emptyCircle",
                symbolSize: 8,
                lineStyle: { width: 0, opacity: 0 }, // markers only: never a line
                itemStyle: { color: OLD_COLOR },
              },
            ]
          : []),
      ],
    }),
    [points, hasOld],
  );

  return (
    <section aria-labelledby={hid} data-testid={`trend-${population}`} className="rounded-2xl border border-pub-border bg-pub-surface p-5 shadow-sm sm:p-6">
      <h2 id={hid} className="text-base font-bold text-pub-ink sm:text-lg">
        {title}
      </h2>
      <p className="mt-1 text-sm text-pub-muted">날짜별 의사 확인 기준 동의율입니다(공식 동의율 아님).</p>
      {points.length === 0 ? (
        <p className="mt-3 rounded-xl bg-pub-bg p-4 text-sm leading-relaxed text-pub-muted">
          추이를 표시할 수 없습니다. 집계가 쌓이면 표시되며, 일부 집계는 개인 식별 방지를 위해 표시하지 않습니다.
        </p>
      ) : (
        <>
          <div className="mt-3">
            <EChart option={option} height={224} />
          </div>
          {hasOld && (
            <ul data-testid={`trend-legend-${population}`} aria-hidden="true" className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm text-pub-muted">
              {hasAll && (
                <li className="flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: palette.accent }} />
                  {TREND_BASIS_LABEL.ALL}
                </li>
              )}
              <li className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full border-2" style={{ borderColor: OLD_COLOR }} />
                {TREND_BASIS_LABEL.OWNER_KNOWN}
              </li>
            </ul>
          )}
          <table className="sr-only">
            <caption>{title} (표)</caption>
            <thead>
              <tr>
                <th scope="col">날짜</th>
                <th scope="col">의사 확인 기준 동의율</th>
                <th scope="col">기준</th>
              </tr>
            </thead>
            <tbody>
              {points.map((p) => (
                <tr key={p.date}>
                  <th scope="row">{formatDate(p.date)}</th>
                  <td>{formatPercent(p.rate)}</td>
                  <td>{TREND_BASIS_LABEL[p.basis]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
