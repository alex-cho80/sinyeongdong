"use client";

import dynamic from "next/dynamic";
import { useMemo } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { POPULATION_TITLE, formatDate, formatPercent, type PopulationSummary, type Population } from "@/lib/public";
import { publicPalette as palette } from "@/lib/theme";

const EChart = dynamic(() => import("./EChart"), { ssr: false, loading: () => <Skeleton className="h-56 w-full" /> });

export function TrendChart({ trend, population }: { trend: PopulationSummary["trend"]; population: Population }) {
  const title = `${POPULATION_TITLE[population]} — 의사 확인 기준 추이`;
  const hid = `trend-h-${population}`;
  // never plot a missing rate as 0
  const points = useMemo(
    () => trend.filter((p): p is { date: string; intent_rate: number } => p.intent_rate !== null),
    [trend],
  );
  const option = useMemo(
    () => ({
      grid: { left: 44, right: 16, top: 16, bottom: 28 },
      tooltip: { trigger: "axis", valueFormatter: (v: unknown) => (typeof v === "number" ? `${v.toFixed(1)}%` : "—") },
      xAxis: { type: "category", data: points.map((p) => p.date), axisLabel: { color: palette.muted } },
      yAxis: { type: "value", min: 0, max: 100, axisLabel: { formatter: "{value}%", color: palette.muted } },
      series: [
        {
          name: "의사 확인 기준 동의율",
          type: "line",
          data: points.map((p) => Math.round(p.intent_rate * 1000) / 10),
          showSymbol: points.length < 40,
          lineStyle: { color: palette.accent, width: 3 },
          itemStyle: { color: palette.accent },
        },
      ],
    }),
    [points],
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
          <table className="sr-only">
            <caption>{title} (표)</caption>
            <thead>
              <tr>
                <th scope="col">날짜</th>
                <th scope="col">의사 확인 기준 동의율</th>
              </tr>
            </thead>
            <tbody>
              {points.map((p) => (
                <tr key={p.date}>
                  <th scope="row">{formatDate(p.date)}</th>
                  <td>{formatPercent(p.intent_rate)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
