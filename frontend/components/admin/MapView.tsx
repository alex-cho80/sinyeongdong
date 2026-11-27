"use client";

import { useQueryClient } from "@tanstack/react-query";
import { List, Minus, Plus, RefreshCw, Search, LocateFixed } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import type { MapControl } from "@/components/admin/MapCanvas";
import { MapLegend } from "@/components/admin/MapLegend";
import { ParcelPanel, Swatch } from "@/components/admin/ParcelPanel";
import { ParcelShapeFetch } from "@/components/admin/ParcelShapeFetch";
import { useDistricts } from "@/lib/districts";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import {
  LIST_LIMIT,
  PARCEL_LIMIT,
  PARCEL_STATUSES,
  isKnownStatus,
  centerOf,
  countByStatus,
  gisKeys,
  searchParcels,
  statusLabel,
  useBoundary,
  useGisStatus,
  useParcels,
  withStatus,
  type ParcelFeature,
  type LegendKey,
  type ParcelStatus,
} from "@/lib/gis";

// MapLibre needs WebGL and `window`: client-only, never part of the server render
const MapCanvas = dynamic(() => import("@/components/admin/MapCanvas"), {
  ssr: false,
  loading: () => (
    <div role="status" className="flex h-full min-h-[420px] items-center justify-center text-sm text-muted-foreground">
      지도를 불러오는 중…
    </div>
  ),
});

function districtRequired(e: ApiError): boolean {
  const d = (e.body as { detail?: { code?: string } } | null)?.detail;
  return typeof d === "object" && d?.code === "district_id_required";
}

function Notice({ featureOff }: { featureOff: boolean }) {
  return (
    <section aria-labelledby="map-notice" className="max-w-2xl rounded-md border border-border bg-surface p-6">
      <h2 id="map-notice" className="text-lg font-semibold">
        정비구역 경계 미확보 — 공식 경계 파일을 등록하세요
      </h2>
      {featureOff && <p className="mt-2 font-medium text-danger">지도 기능이 비활성화되어 있습니다</p>}
      <p className="mt-2 text-sm text-muted-foreground">
        고시된 정비구역 경계(GeoJSON)가 등록되어야 지도를 표시합니다. 경계를 임의로 추정하거나 만들어 그리지 않습니다.
      </p>
      <Link
        href="/admin/public-data"
        className="mt-4 inline-block rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90"
      >
        경계 파일 업로드 (공공데이터 연계)
      </Link>
    </section>
  );
}

export function MapView() {
  const status = useGisStatus();
  const districts = useDistricts();
  const district = districts.data?.[0];
  return (
    <section aria-labelledby="page-title" className="space-y-4">
      <h1 id="page-title" className="text-2xl font-semibold">
        정비구역 지도
      </h1>
      {status.isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : status.error instanceof ApiError && status.error.status === 422 && districtRequired(status.error) ? (
        <p role="alert" className="max-w-2xl rounded-md border border-border bg-muted px-3 py-2 text-sm">
          구역이 여러 개 등록되어 있어 지도를 표시할 수 없습니다. 하나의 구역만 사용하세요.
        </p>
      ) : status.error instanceof ApiError && status.error.status === 404 ? (
        <Notice featureOff />
      ) : status.isError ? (
        <div className="space-y-2 text-sm">
          <p className="text-danger" role="alert">
            지도 상태를 불러오지 못했습니다.
          </p>
          <Button type="button" variant="outline" size="sm" onClick={() => void status.refetch()}>
            다시 시도
          </Button>
        </div>
      ) : status.data?.boundary !== "AVAILABLE" && (status.data?.parcels_with_geometry ?? 0) > 0 ? (
        // no official boundary, but parcel polygons exist: outlines only, clearly not the boundary
        <MapWorkspace boundaryVersion={null} outline />
      ) : status.data?.boundary !== "AVAILABLE" ? (
        <Notice featureOff={false} />
      ) : (
        <MapWorkspace boundaryVersion={status.data.boundary_version} />
      )}
      {district && status.data && <ParcelShapeFetch districtId={district.id} />}
    </section>
  );
}

function MapWorkspace({ boundaryVersion, outline = false }: { boundaryVersion: string | null; outline?: boolean }) {
  const qc = useQueryClient();
  const boundary = useBoundary(!outline);
  const parcels = useParcels(true);
  const [visible, setVisible] = useState<ReadonlySet<LegendKey>>(() => new Set<LegendKey>([...PARCEL_STATUSES, "OTHER"]));
  const [showBoundary, setShowBoundary] = useState(true);
  const [showParcels, setShowParcels] = useState(true);
  const [listView, setListView] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [focus, setFocus] = useState<{ center: [number, number]; n: number } | null>(null);
  const [searchMsg, setSearchMsg] = useState("");
  const [query, setQuery] = useState("");
  const [fail, setFail] = useState<"webgl" | "render" | null>(null);
  const [overrides, setOverrides] = useState<Record<string, ParcelStatus>>({});
  const controlRef = useRef<MapControl | null>(null);
  const listButton = useRef<HTMLButtonElement>(null);

  // fresh server data replaces local (post-save) status overrides
  useEffect(() => setOverrides({}), [parcels.dataUpdatedAt]);

  const data = useMemo(() => (parcels.data ? withStatus(parcels.data, overrides) : null), [parcels.data, overrides]);
  const counts = useMemo(() => countByStatus(data?.features ?? []), [data]);
  const rows = useMemo(() => (data ? data.features.filter((f) => visible.has(isKnownStatus(f.properties.status) ? f.properties.status : "OTHER")) : []), [data, visible]);

  const toggle = useCallback((s: LegendKey) => {
    setVisible((cur) => {
      const next = new Set(cur);
      if (next.has(s)) next.delete(s);
      else next.add(s);
      return next;
    });
  }, []);

  // the element that opened the panel (a list row, the search box, the map): focus returns there
  const opener = useRef<HTMLElement | null>(null);
  const rememberOpener = () => {
    const a = document.activeElement;
    // a click on the map focuses MapLibre's (non-tabbable) canvas: that opener is "the map"
    // (focusMap targets the labelled tab stop), anything else (list row, search) is remembered
    if (a instanceof HTMLElement && a !== document.body && !a.closest("[data-parcel-panel]") && !a.closest('[role="application"]'))
      opener.current = a;
    else opener.current = null;
  };

  const select = useCallback(
    (f: ParcelFeature, fly: boolean) => {
      rememberOpener();
      setSelected(f.properties.pnu);
      const center = centerOf(f.geometry);
      if (fly && center) setFocus((cur) => ({ center, n: (cur?.n ?? 0) + 1 }));
    },
    [],
  );

  const onSearch = (e: FormEvent) => {
    e.preventDefault();
    if (!data || !query.trim()) return;
    const hits = searchParcels(data.features, query);
    if (hits.length === 0) {
      setSearchMsg("일치하는 필지가 없습니다");
      return;
    }
    setSearchMsg(hits.length > 1 ? `${hits.length}건이 일치합니다. 첫 번째 필지를 표시합니다.` : "");
    select(hits[0]!, true);
  };

  const close = useCallback(() => {
    setSelected(null);
    // focus goes back to whatever opened the panel (if it is still on the page), else to the map,
    // else to the list toggle when there is no map
    const back = opener.current;
    opener.current = null;
    if (back && back.isConnected) back.focus();
    else if (controlRef.current) controlRef.current.focusMap();
    else listButton.current?.focus();
  }, []);

  const recolour = useCallback((pnu: string, status: ParcelStatus) => setOverrides((o) => (o[pnu] === status ? o : { ...o, [pnu]: status })), []);

  if (!outline && boundary.isError && boundary.error instanceof ApiError && boundary.error.status === 404) return <Notice featureOff={false} />;
  const loadError = (!outline && boundary.isError) || parcels.isError;
  const truncated = (data?.features.length ?? 0) >= PARCEL_LIMIT;
  const webglMissing = fail === "webgl";

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <form onSubmit={onSearch} role="search" className="flex flex-1 basis-72 items-center gap-2">
          <Input
            type="search"
            aria-label="지번 또는 PNU 검색"
            placeholder="지번·주소 또는 19자리 PNU"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setSearchMsg("");
            }}
            className="max-w-sm"
          />
          <Button type="submit" size="sm" disabled={!data}>
            <Search aria-hidden="true" className="mr-1 h-4 w-4" />
            검색
          </Button>
        </form>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" size="sm" aria-label="확대" onClick={() => controlRef.current?.zoomIn()} disabled={webglMissing}>
            <Plus aria-hidden="true" className="h-4 w-4" />
          </Button>
          <Button type="button" variant="outline" size="sm" aria-label="축소" onClick={() => controlRef.current?.zoomOut()} disabled={webglMissing}>
            <Minus aria-hidden="true" className="h-4 w-4" />
          </Button>
          <Button type="button" variant="outline" size="sm" aria-label="경계로 초기화" onClick={() => controlRef.current?.reset()} disabled={webglMissing}>
            <LocateFixed aria-hidden="true" className="h-4 w-4" />
          </Button>
          <Button
            ref={listButton}
            type="button"
            variant="outline"
            size="sm"
            aria-pressed={listView || webglMissing}
            disabled={webglMissing}
            onClick={() => setListView((v) => !v)}
          >
            <List aria-hidden="true" className="mr-1 h-4 w-4" />
            목록으로 보기
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              void qc.invalidateQueries({ queryKey: gisKeys.parcels });
              void qc.invalidateQueries({ queryKey: gisKeys.status });
            }}
          >
            <RefreshCw aria-hidden="true" className="mr-1 h-4 w-4" />
            지도 새로고침
          </Button>
        </div>
      </div>

      {outline && (
        <p data-testid="outline-mode" role="note" className="rounded-md border border-consent-pending bg-consent-pending-soft px-3 py-2 text-sm text-consent-pending-text">
          필지 윤곽만 표시합니다 — 공식 정비구역 경계가 아닙니다. 고시된 경계 파일을 등록하면 경계가 함께 표시됩니다.
        </p>
      )}
      <div className="flex flex-wrap gap-4 text-sm">
        {!outline && (
          <label className="inline-flex items-center gap-2">
            <input type="checkbox" className="h-4 w-4 accent-primary" checked={showBoundary} onChange={(e) => setShowBoundary(e.target.checked)} />
            경계
          </label>
        )}
        <label className="inline-flex items-center gap-2">
          <input type="checkbox" className="h-4 w-4 accent-primary" checked={showParcels} onChange={(e) => setShowParcels(e.target.checked)} />
          필지
        </label>
        {boundaryVersion && <span className="text-muted-foreground">경계 버전: {boundaryVersion}</span>}
      </div>

      <div role="status" aria-live="polite" className="text-sm">
        {searchMsg && <p className="text-muted-foreground">{searchMsg}</p>}
      </div>

      {truncated && (
        <p role="status" className="rounded-md border border-consent-pending bg-consent-pending-soft px-3 py-2 text-sm font-medium text-consent-pending-text">
          필지가 많아 일부만 표시됩니다
        </p>
      )}
      {webglMissing && (
        <p role="alert" className="rounded-md border border-border bg-muted px-3 py-2 text-sm">
          이 브라우저에서 WebGL을 사용할 수 없어 지도를 표시하지 못했습니다. 아래 목록과 검색으로 필지를 확인하고 수정할 수 있습니다.
        </p>
      )}
      {fail === "render" && (
        <p role="alert" className="rounded-md border border-border bg-muted px-3 py-2 text-sm">
          지도 표시 중 오류가 발생했습니다. 일부 요소가 보이지 않을 수 있으니 목록으로 보기를 이용하세요.
        </p>
      )}

      {loadError ? (
        <div className="space-y-2 text-sm">
          <p className="text-danger" role="alert">
            지도 데이터를 불러오지 못했습니다.
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              void boundary.refetch();
              void parcels.refetch();
            }}
          >
            다시 시도
          </Button>
        </div>
      ) : !data || (!outline && !boundary.data) ? (
        <Skeleton className="h-96 w-full" />
      ) : (
        <div className="flex flex-col gap-3 lg:flex-row">
          <div className="min-w-0 flex-1 space-y-3">
            {!webglMissing && (
              <div className="h-[calc(100vh-16rem)] min-h-[420px]">
                <MapCanvas
                  boundary={outline ? null : (boundary.data ?? null)}
                  parcels={data}
                  visible={visible}
                  showBoundary={showBoundary}
                  showParcels={showParcels}
                  selectedPnu={selected}
                  focus={focus}
                  onSelect={(pnu) => {
                    const f = data.features.find((x) => x.properties.pnu === pnu);
                    if (f) select(f, false);
                    else {
                      rememberOpener();
                      setSelected(pnu);
                    }
                  }}
                  onFail={setFail}
                  controlRef={controlRef}
                />
              </div>
            )}
            {(listView || webglMissing) && <ParcelTable rows={rows} selected={selected} onPick={(f) => select(f, true)} />}
            <MapLegend counts={counts} visible={visible} onToggle={toggle} />
          </div>
          {selected && <ParcelPanel key={selected} pnu={selected} onClose={close} onStatus={recolour} />}
        </div>
      )}
    </div>
  );
}

function ParcelTable({ rows, selected, onPick }: { rows: ParcelFeature[]; selected: string | null; onPick: (f: ParcelFeature) => void }) {
  const shown = rows.slice(0, LIST_LIMIT);
  return (
    <div className="rounded-md border border-border bg-surface">
      <p className="border-b border-border px-3 py-2 text-xs text-muted-foreground">
        {rows.length > LIST_LIMIT ? `전체 ${rows.length.toLocaleString("ko-KR")}건 중 처음 ${LIST_LIMIT}건만 표시합니다. 검색으로 특정 필지를 찾으세요.` : `${rows.length.toLocaleString("ko-KR")}건`}
      </p>
      <div className="max-h-96 overflow-y-auto">
        <table aria-label="필지 목록" className="w-full text-left text-sm">
          <thead className="sticky top-0 bg-muted">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">
                지번·주소
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                상태
              </th>
            </tr>
          </thead>
          <tbody>
            {shown.map((f) => (
              <tr key={f.properties.pnu} data-pnu={f.properties.pnu} aria-selected={selected === f.properties.pnu} className="border-t border-border">
                <td className="px-3 py-1.5">
                  <button type="button" onClick={() => onPick(f)} className="text-left font-medium text-primary underline-offset-4 hover:underline">
                    {f.properties.address ?? f.properties.pnu}
                  </button>
                </td>
                <td className="px-3 py-1.5">
                  <span className="inline-flex items-center gap-2">
                    <Swatch status={f.properties.status} />
                    <span data-testid="row-status">{statusLabel(f.properties.status)}</span>
                    {f.properties.partial && <span className="text-xs text-muted-foreground">(일부만 편입)</span>}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
