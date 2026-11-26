"use client";

/**
 * Thin ECharts wrapper (tree-shaken: only line/bar, grid, tooltip, canvas).
 * Loaded through next/dynamic with ssr:false by the chart components; the
 * bundle is self-hosted, nothing is fetched from a CDN.
 */
import { BarChart, LineChart } from "echarts/charts";
import { GridComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

echarts.use([LineChart, BarChart, GridComponent, TooltipComponent, CanvasRenderer]);

export type EChartOption = Parameters<ReturnType<typeof echarts.init>["setOption"]>[0];

export default function EChart({ option, height }: { option: EChartOption; height: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<ReturnType<typeof echarts.init> | null>(null);

  useEffect(() => {
    if (!ref.current) return;
    const c = echarts.init(ref.current, undefined, { renderer: "canvas" });
    chart.current = c;
    c.setOption({ animation: false, ...option }, true);
    const ro = new ResizeObserver(() => c.resize());
    ro.observe(ref.current);
    return () => {
      ro.disconnect();
      c.dispose();
      chart.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- init once; option updates below
  }, []);

  useEffect(() => {
    chart.current?.setOption({ animation: false, ...option }, true);
  }, [option]);

  // decorative: the same data is available as a table (see TrendChart / TypeBreakdown)
  return <div ref={ref} aria-hidden="true" style={{ height, width: "100%" }} data-testid="echart-canvas" />;
}
