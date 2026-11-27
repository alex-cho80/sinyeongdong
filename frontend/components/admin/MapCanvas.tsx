"use client";

/**
 * The MapLibre canvas. Loaded only on the client (next/dynamic, ssr:false from MapView).
 *
 * Privacy: the style is defined in code (one background layer) and every source is an in-memory
 * GeoJSON object. There is no glyphs/sprite/tile URL anywhere, so the page makes no request to any
 * other host. An external basemap is a Phase 2 decision.
 */
import maplibregl, { type Map as MlMap, type MapGeoJSONFeature, type StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useRef, useState, type KeyboardEvent, type MutableRefObject } from "react";
import {
  MIXED_PATTERN_ID,
  PARCEL_STATUSES,
  type LegendKey,
  STATUS_COLOR,
  boundsOf,
  makeStripePattern,
  statusLabel,
  type BoundaryFeature,
  type ParcelCollection,
} from "@/lib/gis";
import { mapColors, palette } from "@/lib/theme";

export interface MapControl {
  zoomIn: () => void;
  zoomOut: () => void;
  reset: () => void;
  focusMap: () => void;
}

interface Props {
  /** null = no official boundary: parcel outlines only (never drawn as a boundary) */
  boundary: BoundaryFeature | null;
  parcels: ParcelCollection;
  visible: ReadonlySet<LegendKey>;
  showBoundary: boolean;
  showParcels: boolean;
  selectedPnu: string | null;
  focus: { center: [number, number]; n: number } | null;
  onSelect: (pnu: string) => void;
  onFail: (kind: "webgl" | "render") => void;
  controlRef: MutableRefObject<MapControl | null>;
}

const HIT_LAYERS = ["parcel-fill", "parcel-mixed"];
const PARCEL_LAYERS = ["parcel-fill", "parcel-mixed", "parcel-line", "parcel-line-none", "parcel-partial", "parcel-highlight"];

// background only: no sources, no glyphs, no sprite
export const MAP_STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: "background", type: "background", paint: { "background-color": palette.mutedSurface } }],
};

const get = (k: string) => ["get", k];
type Expr = unknown[];

/** Layer filters for the set of visible statuses. MIXED is never part of the colour layer. */
export function layerFilters(visible: ReadonlySet<LegendKey>): Record<string, Expr> {
  const known = [...visible].filter((v) => v !== "OTHER");
  // statuses outside the closed set stay visible (neutral grey) unless "OTHER" is switched off
  const inList: Expr = visible.has("OTHER")
    ? ["any", ["in", get("status"), ["literal", known]], ["!", ["in", get("status"), ["literal", [...PARCEL_STATUSES]]]]]
    : ["in", get("status"), ["literal", known]];
  const never: Expr = ["==", 1, 0];
  return {
    "parcel-fill": ["all", inList, ["!=", get("status"), "MIXED"]],
    "parcel-mixed": visible.has("MIXED") ? ["==", get("status"), "MIXED"] : never,
    "parcel-line": ["all", inList, ["!=", get("status"), "NONE"]],
    "parcel-line-none": ["all", inList, ["==", get("status"), "NONE"]],
    "parcel-partial": ["all", inList, ["==", get("partial"), true]],
  };
}

const statusColorExpr = (): Expr => [
  "match",
  get("status"),
  ...Object.entries(STATUS_COLOR).flat(),
  mapColors.other, // unknown value: neutral grey, never a consent colour
];

const reducedMotion = () => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

declare global {
  interface Window {
    /** E2E inspection hook; only installed when NEXT_PUBLIC_E2E === "1" (never in production builds). */
    __gisTest?: { ready: boolean; project: (pnu: string) => { x: number; y: number } | null; status: (pnu: string) => string | null };
  }
}

export default function MapCanvas(props: Props) {
  const { boundary, parcels, visible, showBoundary, showParcels, selectedPnu, focus, onSelect, onFail, controlRef } = props;
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MlMap | null>(null);
  const latest = useRef(props);
  latest.current = props;
  const appliedParcels = useRef<ParcelCollection | null>(null);
  const hoverId = useRef<string | null>(null);
  const prevSelected = useRef<string | null>(null);
  const lastFocus = useRef<number>(0);
  const [ready, setReady] = useState(false);
  const [tip, setTip] = useState<{ x: number; y: number; address: string; status: string } | null>(null);

  // ---- create the map once; remove it on unmount --------------------------------------------------
  useEffect(() => {
    const el = container.current;
    if (!el) return;
    let map: MlMap;
    try {
      map = new maplibregl.Map({
        container: el,
        style: MAP_STYLE,
        center: [127, 37.5],
        zoom: 12,
        attributionControl: false,
        dragRotate: false,
        pitchWithRotate: false,
        touchPitch: false,
      });
    } catch {
      onFail("webgl");
      return;
    }
    mapRef.current = map;
    let disposed = false;
    // a11y: ONE tab stop (the labelled wrapper below); MapLibre's own canvas tab stop is removed and
    // its built-in zoom control is not added (the page has Korean 확대/축소 buttons already).
    const canvas = map.getCanvas() as HTMLCanvasElement & { setAttribute?: (k: string, v: string) => void };
    canvas.setAttribute?.("tabindex", "-1");

    const fit = (animate: boolean) => {
      const cur = latest.current;
      const b = cur.boundary
        ? boundsOf(cur.boundary.geometry)
        : boundsOf({ coordinates: cur.parcels.features.map((f) => f.geometry?.coordinates ?? []) });
      if (b) map.fitBounds(b, { padding: 48, animate });
    };
    controlRef.current = {
      zoomIn: () => map.zoomIn(),
      zoomOut: () => map.zoomOut(),
      reset: () => fit(!reducedMotion()),
      focusMap: () => el.focus(),
    };

    map.on("load", () => {
      if (disposed) return;
      const p = latest.current;
      map.addImage(MIXED_PATTERN_ID, makeStripePattern());
      map.addSource("parcels", { type: "geojson", data: p.parcels as never, promoteId: "pnu" });
      if (p.boundary) map.addSource("boundary", { type: "geojson", data: p.boundary as never });
      appliedParcels.current = p.parcels;
      const f = layerFilters(p.visible);
      const vis = p.showParcels ? "visible" : "none";
      map.addLayer({
        id: "parcel-fill",
        type: "fill",
        source: "parcels",
        filter: f["parcel-fill"] as never,
        layout: { visibility: vis },
        paint: { "fill-color": statusColorExpr() as never, "fill-opacity": 0.6 },
      });
      map.addLayer({
        id: "parcel-mixed",
        type: "fill",
        source: "parcels",
        filter: f["parcel-mixed"] as never,
        layout: { visibility: vis },
        paint: { "fill-pattern": MIXED_PATTERN_ID, "fill-opacity": 0.85 },
      });
      map.addLayer({
        id: "parcel-line",
        type: "line",
        source: "parcels",
        filter: f["parcel-line"] as never,
        layout: { visibility: vis },
        paint: { "line-color": mapColors.parcelOutline, "line-width": 1 },
      });
      map.addLayer({
        id: "parcel-line-none",
        type: "line",
        source: "parcels",
        filter: f["parcel-line-none"] as never,
        layout: { visibility: vis },
        paint: { "line-color": mapColors.parcelOutline, "line-width": 0.75, "line-dasharray": [2, 2] },
      });
      // 일부만 편입: dashed, thicker outline on top of the normal one
      map.addLayer({
        id: "parcel-partial",
        type: "line",
        source: "parcels",
        filter: f["parcel-partial"] as never,
        layout: { visibility: vis },
        paint: { "line-color": palette.foreground, "line-width": 2.5, "line-dasharray": [1, 1.5] },
      });
      map.addLayer({
        id: "parcel-highlight",
        type: "line",
        source: "parcels",
        layout: { visibility: vis },
        paint: {
          "line-color": ["case", ["boolean", ["feature-state", "selected"], false], palette.foreground, palette.primary] as never,
          "line-width": ["case", ["boolean", ["feature-state", "selected"], false], 4.5, ["boolean", ["feature-state", "hover"], false], 3, 0] as never,
        },
      });
      if (p.boundary)
        map.addLayer({
          id: "boundary-line",
          type: "line",
          source: "boundary",
          layout: { visibility: p.showBoundary ? "visible" : "none", "line-join": "round" },
          paint: { "line-color": palette.primary, "line-width": 4 },
        });
      fit(false);
      setReady(true);
    });

    const hit = (point: unknown): MapGeoJSONFeature | undefined =>
      map.queryRenderedFeatures(point as never, { layers: HIT_LAYERS })[0];

    const setHover = (id: string | null) => {
      if (hoverId.current === id) return;
      if (hoverId.current) map.setFeatureState({ source: "parcels", id: hoverId.current }, { hover: false });
      if (id) map.setFeatureState({ source: "parcels", id }, { hover: true });
      hoverId.current = id;
    };

    map.on("click", (e) => {
      const f = hit(e.point);
      const pnu = f?.properties?.pnu;
      if (typeof pnu === "string") latest.current.onSelect(pnu);
    });
    map.on("mousemove", (e) => {
      const f = hit(e.point);
      const pr = f?.properties;
      if (pr && typeof pr.pnu === "string") {
        setHover(pr.pnu);
        map.getCanvas().style.cursor = "pointer";
        setTip({ x: e.point.x, y: e.point.y, address: String(pr.address ?? pr.pnu), status: statusLabel(String(pr.status)) });
      } else {
        setHover(null);
        map.getCanvas().style.cursor = "";
        setTip(null);
      }
    });
    map.on("mouseout", () => {
      setHover(null);
      setTip(null);
    });
    // style/source/tile errors must never take the page down
    map.on("error", () => latest.current.onFail("render"));

    return () => {
      disposed = true;
      controlRef.current = null;
      mapRef.current = null;
      hoverId.current = null;
      prevSelected.current = null;
      setReady(false);
      map.remove();
    };
    // the map is created exactly once; everything else flows through refs/effects below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---- data: update the source, never re-add it ---------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map || appliedParcels.current === parcels) return;
    (map.getSource("parcels") as maplibregl.GeoJSONSource | undefined)?.setData(parcels as never);
    appliedParcels.current = parcels;
  }, [ready, parcels]);

  // ---- status filter + layer toggles -------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    for (const [id, f] of Object.entries(layerFilters(visible))) map.setFilter(id, f as never);
  }, [ready, visible]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    for (const id of PARCEL_LAYERS) map.setLayoutProperty(id, "visibility", showParcels ? "visible" : "none");
    if (latest.current.boundary) map.setLayoutProperty("boundary-line", "visibility", showBoundary ? "visible" : "none");
  }, [ready, showBoundary, showParcels]);

  // ---- selection + fly-to ---------------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    if (prevSelected.current && prevSelected.current !== selectedPnu)
      map.setFeatureState({ source: "parcels", id: prevSelected.current }, { selected: false });
    if (selectedPnu) map.setFeatureState({ source: "parcels", id: selectedPnu }, { selected: true });
    prevSelected.current = selectedPnu;
  }, [ready, selectedPnu]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map || !focus || focus.n === lastFocus.current) return;
    lastFocus.current = focus.n;
    const target = { center: focus.center, zoom: Math.max(map.getZoom(), 17) };
    if (reducedMotion()) map.jumpTo(target);
    else map.flyTo({ ...target, essential: false });
  }, [ready, focus]);

  // ---- E2E-only inspection hook (absent unless the e2e profile sets NEXT_PUBLIC_E2E=1) ----------------
  useEffect(() => {
    if (process.env.NEXT_PUBLIC_E2E !== "1") return;
    const map = mapRef.current;
    const rect = () => container.current?.getBoundingClientRect();
    window.__gisTest = {
      ready,
      project: (pnu) => {
        const f = latest.current.parcels.features.find((x) => x.properties.pnu === pnu);
        const b = f && boundsOf(f.geometry);
        const r = rect();
        if (!map || !b || !r) return null;
        const p = map.project([(b[0][0] + b[1][0]) / 2, (b[0][1] + b[1][1]) / 2]);
        return { x: r.left + p.x, y: r.top + p.y };
      },
      status: (pnu) => latest.current.parcels.features.find((x) => x.properties.pnu === pnu)?.properties.status ?? null,
    };
    return () => {
      delete window.__gisTest;
    };
  }, [ready, parcels]);

  // keyboard on the single tab stop: arrows pan, +/- zoom (MapLibre's own handler listens on its
  // canvas, which is no longer focusable)
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const map = mapRef.current as (MlMap & { panBy?: (o: [number, number]) => void }) | null;
    if (!map) return;
    const step = 80;
    const pan: Record<string, [number, number]> = {
      ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step],
    };
    if (pan[e.key]) {
      e.preventDefault();
      map.panBy?.(pan[e.key]!);
    } else if (e.key === "+" || e.key === "=") {
      e.preventDefault();
      map.zoomIn();
    } else if (e.key === "-") {
      e.preventDefault();
      map.zoomOut();
    }
  };

  return (
    <div className="relative h-full min-h-[420px] w-full">
      <div
        ref={container}
        role="application"
        aria-label="정비구역 필지 지도"
        aria-roledescription="지도"
        tabIndex={0}
        onKeyDown={onKeyDown}
        data-testid="map-canvas"
        data-ready={ready ? "true" : "false"}
        className="h-full min-h-[420px] w-full rounded-md focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
      />
      {tip && (
        <div
          role="tooltip"
          style={{ left: tip.x + 12, top: tip.y + 12 }}
          className="pointer-events-none absolute z-10 max-w-[16rem] rounded-md border border-border bg-surface px-2.5 py-1.5 text-xs shadow-md"
        >
          <div className="font-medium">{tip.address}</div>
          <div className="text-muted-foreground">{tip.status}</div>
        </div>
      )}
    </div>
  );
}
