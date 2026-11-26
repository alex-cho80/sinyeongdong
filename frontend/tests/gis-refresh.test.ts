import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GIS_REFRESH_DELAY_MS, gisKeys, scheduleGisRefresh } from "@/lib/gis";

describe("scheduleGisRefresh", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  const fakeQc = () => {
    const keys: unknown[][] = [];
    return { keys, qc: { invalidateQueries: (f: { queryKey: unknown[] }) => (keys.push(f.queryKey), Promise.resolve()) } as never };
  };

  it("coalesces several settles inside the window into ONE refresh", () => {
    const { qc, keys } = fakeQc();
    scheduleGisRefresh(qc);
    vi.advanceTimersByTime(GIS_REFRESH_DELAY_MS - 10);
    scheduleGisRefresh(qc);
    scheduleGisRefresh(qc);
    expect(keys).toHaveLength(0);
    vi.advanceTimersByTime(GIS_REFRESH_DELAY_MS);
    expect(keys.filter((k) => k[1] === "parcels")).toHaveLength(1);
    expect(keys.filter((k) => k[1] === "status")).toHaveLength(1);
    expect(keys).toContainEqual([...gisKeys.parcels]);
    expect(keys).toContainEqual([...gisKeys.status]);
    // T16: the cached parcel details are refreshed as well (prefix of gisKeys.parcel(pnu))
    expect(keys).toContainEqual(["gis", "parcel"]);
    expect(gisKeys.parcel("1").slice(0, 2)).toEqual(["gis", "parcel"]);
  });

  it("a later settle (after the window) refreshes again", () => {
    const { qc, keys } = fakeQc();
    scheduleGisRefresh(qc);
    vi.advanceTimersByTime(GIS_REFRESH_DELAY_MS + 1);
    scheduleGisRefresh(qc);
    vi.advanceTimersByTime(GIS_REFRESH_DELAY_MS + 1);
    expect(keys.filter((k) => k[1] === "parcels")).toHaveLength(2);
  });
});
