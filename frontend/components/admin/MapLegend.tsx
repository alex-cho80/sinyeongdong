"use client";

import { ChevronDown, ChevronUp } from "lucide-react";
import { useId, useState } from "react";
import { Swatch } from "@/components/admin/ParcelPanel";
import { PARCEL_STATUSES, PARTIAL_LABEL, STATUS_LABEL, type LegendKey, type StatusCounts } from "@/lib/gis";
import { palette } from "@/lib/theme";

interface Props {
  counts: StatusCounts;
  visible: ReadonlySet<LegendKey>;
  onToggle: (s: LegendKey) => void;
}

/**
 * Always-visible legend (collapsible). Every entry carries its Korean label, MIXED is a stripe
 * swatch and 일부만 편입 a dashed one: colour is never the only carrier. Each status has a checkbox
 * that hides/shows it on the map and in the list.
 */
export function MapLegend({ counts, visible, onToggle }: Props) {
  const [open, setOpen] = useState(true);
  const bodyId = useId();
  return (
    <section aria-label="범례" className="rounded-md border border-border bg-surface p-3 text-sm">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-semibold">범례</h2>
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-controls={bodyId}
          className="inline-flex items-center gap-1 rounded px-1.5 py-1 text-xs text-muted-foreground hover:text-foreground"
        >
          {open ? <ChevronUp aria-hidden="true" className="h-4 w-4" /> : <ChevronDown aria-hidden="true" className="h-4 w-4" />}
          {open ? "범례 접기" : "범례 펼치기"}
        </button>
      </div>
      <div id={bodyId} hidden={!open}>
        <ul className="mt-2 grid grid-cols-1 gap-1.5 sm:grid-cols-2 lg:grid-cols-1">
          {PARCEL_STATUSES.map((s) => (
            <li key={s}>
              <label className="flex cursor-pointer items-center gap-2">
                <input
                  type="checkbox"
                  checked={visible.has(s)}
                  onChange={() => onToggle(s)}
                  className="h-4 w-4 shrink-0 accent-primary"
                />
                <Swatch status={s} />
                <span>{STATUS_LABEL[s]}</span>
                <span data-testid={`legend-count-${s}`} className="ml-auto tabular-nums text-muted-foreground">
                  {counts[s]}
                </span>
              </label>
            </li>
          ))}
          {counts.other > 0 && (
            <li>
              <label className="flex cursor-pointer items-center gap-2">
                <input type="checkbox" checked={visible.has("OTHER")} onChange={() => onToggle("OTHER")} className="h-4 w-4 shrink-0 accent-primary" />
                <Swatch status="OTHER" />
                <span>알 수 없음</span>
                <span data-testid="legend-count-OTHER" className="ml-auto tabular-nums text-muted-foreground">
                  {counts.other}
                </span>
              </label>
            </li>
          )}
          <li className="flex items-center gap-2">
            <span className="inline-block h-4 w-4 shrink-0" aria-hidden="true" />
            <span
              aria-hidden="true"
              style={{ borderColor: palette.foreground }}
              className="inline-block h-3.5 w-3.5 shrink-0 rounded-sm border-2 border-dashed"
            />
            <span>{PARTIAL_LABEL}</span>
            <span data-testid="legend-count-partial" className="ml-auto tabular-nums text-muted-foreground">
              {counts.partial}
            </span>
          </li>
        </ul>
        <p className="mt-2 text-xs text-muted-foreground">혼합 상태는 사선 무늬로 표시합니다. 일부만 편입 필지는 굵은 점선 테두리입니다.</p>
      </div>
    </section>
  );
}
