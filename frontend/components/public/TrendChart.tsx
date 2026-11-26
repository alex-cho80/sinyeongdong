"use client";

import dynamic from "next/dynamic";
import { useMemo } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate, formatPercent, type PublicSummary } from "@/lib/public";
import { palette } from "@/lib/theme";

const EChart = dynamic(() => import("./EChart"), { ssr: false, loading: () => <Skeleton className="h-56 w-full" /> });

export function TrendChart({ trend }: { trend: PublicSummary["trend"] }) {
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
          lineStyle: { color: palette.primary, width: 3 },
          itemStyle: { color: palette.primary },
        },
      ],
    }),
    [points],
  );

  return (
    <section aria-labelledby="trend-h" className="rounded-lg border border-border bg-surface p-5 shadow-sm">
      <h2 id="trend-h" className="text-base font-semibold">
        의사 확인 기준 동의율 추이
      </h2>
      {points.length === 0 ? (
        <p className="mt-3 rounded-md bg-muted p-4 text-sm text-muted-foreground">
          추이를 표시할 수 없습니다. 집계가 쌓이면 표시되며, 일부 집계는 개인 식별 방지를 위해 표시하지 않습니다.
        </p>
      ) : (
        <>
          <div className="mt-3">
            <EChart option={option} height={224} />
          </div>
          <table className="sr-only">
            <caption>의사 확인 기준 동의율 추이 (표)</caption>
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
