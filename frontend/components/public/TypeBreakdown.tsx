"use client";

import dynamic from "next/dynamic";
import { useMemo } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { PRIVACY_NOTE, formatCount, isSuppressed, type PublicSummary } from "@/lib/public";
import { palette } from "@/lib/theme";

const EChart = dynamic(() => import("./EChart"), { ssr: false, loading: () => <Skeleton className="h-56 w-full" /> });

export function TypeBreakdown({ buckets }: { buckets: PublicSummary["by_housing_type"] }) {
  const option = useMemo(() => {
    // reversed so the first (largest) bucket is on top of a horizontal category axis
    const rows = [...buckets].reverse();
    return {
      grid: { left: 8, right: 56, top: 8, bottom: 8, containLabel: true },
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      xAxis: { type: "value", minInterval: 1, axisLabel: { color: palette.muted } },
      yAxis: {
        type: "category",
        data: rows.map((b) => (isSuppressed(b.count) ? `${b.type} (${formatCount(b.count)})` : b.type)),
        axisLabel: { color: palette.foreground },
      },
      series: [
        {
          type: "bar",
          // a suppressed bucket has no bar: its value is unknown, not zero
          data: rows.map((b) => (isSuppressed(b.count) ? null : b.count)),
          itemStyle: { color: palette.primary },
          label: { show: true, position: "right", color: palette.foreground },
        },
      ],
    };
  }, [buckets]);

  return (
    <section aria-labelledby="type-h" className="rounded-lg border border-border bg-surface p-5 shadow-sm">
      <h2 id="type-h" className="text-base font-semibold">
        건축물 유형별
      </h2>
      {buckets.length === 0 ? (
        <p className="mt-3 rounded-md bg-muted p-4 text-sm text-muted-foreground">표시할 건축물 유형 집계가 없습니다.</p>
      ) : (
        <>
          <div className="mt-3">
            <EChart option={option} height={Math.max(120, buckets.length * 40 + 24)} />
          </div>
          {buckets.some((b) => isSuppressed(b.count)) && (
            <p className="mt-2 text-xs text-muted-foreground">{PRIVACY_NOTE}.</p>
          )}
          <table className="sr-only">
            <caption>건축물 유형별 (표)</caption>
            <thead>
              <tr>
                <th scope="col">유형</th>
                <th scope="col">건축물 수</th>
              </tr>
            </thead>
            <tbody>
              {buckets.map((b) => (
                <tr key={b.type}>
                  <th scope="row">{b.type}</th>
                  <td>{formatCount(b.count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
