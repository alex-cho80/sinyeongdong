"use client";

/**
 * Admin consent entry (migration 0012): consent is entered ONCE per OWNER and counts in every
 * population (건물 동의율 / 토지 동의율) the owner belongs to. A voter unit's result is DERIVED by
 * the server from its members' own intents (공유 → the joint threshold), never edited directly.
 *
 * Rules mirrored from the backend (the backend stays the enforcement point):
 * - an intent / document_submitted change voids a verification unless the same request verifies
 *   again; the UI shows the verification as cleared immediately.
 * - every PUT carries the owner consent's current `version`; a stale one is a 409 `stale_version`.
 * - changes to one owner are sent strictly one after another (the next uses the version returned
 *   by the previous PUT); a failure reverts that change and every change queued behind it.
 * - unit results and both rates come from the server response (no optimistic arithmetic: a
 *   derived 공유 result cannot be guessed safely).
 *
 * Nothing here is written to localStorage/sessionStorage.
 */
import { keepPreviousData, useMutation, useQueries, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { ApiError, apiFetch } from "./api";
import { errorMessage } from "./errors";
import type { Role } from "./session";

export type Intent = "AGREE" | "DISAGREE" | "PENDING" | "UNKNOWN";
export const INTENTS: readonly Intent[] = ["AGREE", "DISAGREE", "PENDING", "UNKNOWN"];
/** 보류 is not 미확인, and 미확인 is not 비동의. */
export const INTENT_LABEL: Record<Intent, string> = {
  AGREE: "동의",
  DISAGREE: "비동의",
  PENDING: "보류",
  UNKNOWN: "미확인",
};

export type Population = "BUILDING" | "LAND";
export const POPULATION_LABEL: Record<Population, string> = { BUILDING: "건물", LAND: "토지" };
export const RATE_LABEL: Record<Population, string> = { BUILDING: "건물 동의율", LAND: "토지 동의율" };

/** ONE owner's consent (a member of a unit). `version` null = no record yet (next recalculation). */
export interface OwnerConsent {
  owner_id: string;
  display_name: string | null;
  is_provisional: boolean;
  whereabouts_unknown: boolean;
  kind: "PRIVATE" | "PUBLIC" | null;
  intent: Intent;
  document_submitted: boolean;
  document_verified: boolean;
  confirmed_on: string | null;
  agreed_on: string | null;
  method: string | null;
  note: string | null;
  version: number | null;
  updated_at: string | null;
  updated_by: string | null;
}

/** The editable row of the consent mutation: one owner. */
export type ConsentRow = OwnerConsent;

/** A voter unit of one population with its members' own consents and the DERIVED result. */
export interface UnitRow {
  voter_id: string;
  population: Population;
  jibun: string | null;
  building_name: string | null;
  housing_type: string | null;
  dong: string | null;
  ho: string | null;
  owner_display_name: string | null;
  excluded: boolean;
  unit_reasons: string[];
  owner_count: number;
  active: boolean;
  /** derived from the members (never MIXED) */
  result: Intent;
  agree_count: number;
  verified_agree_count: number;
  /** counts in the official numerator (enough members with a VERIFIED document) */
  official: boolean;
  /** "3/4" for a 공유 unit, "1/1" for one owner */
  threshold: string;
  threshold_num: number;
  threshold_den: number;
  members: OwnerConsent[];
  /** (D') 공유지연명 공유인 counts of the unit's own LAND assets (reference only) */
  parcel_co_owner_counts?: number[];
}

export interface UnitPage {
  items: UnitRow[];
  total: number;
  counts?: Record<Population, number>;
}

/** LEGACY (before 0012) unit record, read-only (re-review list). */
export interface LegacyRow {
  voter_id: string;
  jibun: string | null;
  building_name: string | null;
  dong: string | null;
  ho: string | null;
  owner_display_name: string | null;
  owner_count: number;
  intent: Intent;
  joint_agree_count: number | null;
  joint_total_count: number | null;
  migrated_to_owners: boolean;
  superseded_by?: string[];
  updated_at: string | null;
}

export interface ConsentPatch {
  intent?: Intent;
  document_submitted?: boolean;
  document_verified?: boolean;
  confirmed_on?: string | null;
  method?: string | null;
  note?: string | null;
}

export const METHOD_MAX = 30;
export const NOTE_MAX = 2000;

// ---- roles -----------------------------------------------------------------
export interface Capabilities {
  /** intent, 제출, 확인일, 방법, 비고 */
  data: boolean;
  /** 검증 */
  verify: boolean;
}

export function capabilitiesFor(role: Role | null | undefined): Capabilities {
  switch (role) {
    case "SUPER_ADMIN":
    case "ADMIN":
      return { data: true, verify: true };
    case "DATA_ENTRY":
      return { data: true, verify: false };
    case "CONSENT_REVIEWER":
      return { data: false, verify: true };
    default:
      return { data: false, verify: false };
  }
}

export function roleHint(roleLabel: string, caps: Capabilities): string {
  const items = caps.data
    ? caps.verify
      ? "동의 상태, 동의서 제출, 검증, 확인일, 확인 방법, 비고"
      : "동의 상태, 동의서 제출, 확인일, 확인 방법, 비고 (검증 제외)"
    : caps.verify
      ? "검증만"
      : "없음 (열람 전용)";
  return `현재 권한: ${roleLabel} — 수정 가능 항목: ${items}`;
}

// ---- row helpers -----------------------------------------------------------
/** Client-side mirror of the backend's edit rules, used for the optimistic value only. */
export function applyPatch(row: ConsentRow, patch: ConsentPatch): ConsentRow {
  const next: ConsentRow = { ...row, ...patch } as ConsentRow;
  const voids =
    (patch.intent !== undefined && patch.intent !== row.intent) ||
    (patch.document_submitted !== undefined && patch.document_submitted !== row.document_submitted);
  if (voids && row.document_verified && patch.document_verified !== true) next.document_verified = false;
  return next;
}

/** True when this patch will clear an existing verification (so the UI can say so). */
export function resetsVerification(row: ConsentRow, patch: ConsentPatch): boolean {
  return row.document_verified && !applyPatch(row, patch).document_verified && patch.document_verified === undefined;
}

export const HOUSING_LABEL: Record<string, string> = {
  DETACHED: "단독주택",
  MULTI_HOUSEHOLD: "다가구주택",
  MULTI_UNIT: "다세대주택",
  ROW_HOUSE: "연립주택",
  APARTMENT: "아파트",
  NON_RESIDENTIAL: "비주거",
  OTHER: "기타",
  UNCLASSIFIED: "미분류",
};

export const shortId = (id: string) => (id.length > 10 ? `${id.slice(0, 8)}…` : id);

/** "3/4" -> "4분의 3" (the joint threshold in words). */
export function thresholdWords(u: Pick<UnitRow, "threshold_num" | "threshold_den">): string {
  return `${u.threshold_den}분의 ${u.threshold_num}`;
}

/** a/n ≥ num/den, exact integer comparison (never floats). */
export const thresholdMet = (u: Pick<UnitRow, "agree_count" | "owner_count" | "threshold_num" | "threshold_den">) =>
  u.owner_count > 0 && u.agree_count * u.threshold_den >= u.threshold_num * u.owner_count;

/**
 * A 공유 unit's derivation in words, e.g. "공유자 3명 중 2명 동의 · 대표 기준 4분의 3 이상 미달 → 미확인".
 * The result itself always comes from the server (derive_unit); this only explains it.
 */
export function jointLine(u: UnitRow): string {
  return `공유자 ${u.owner_count}명 중 ${u.agree_count}명 동의 · 대표 기준 ${thresholdWords(u)} 이상 ${thresholdMet(u) ? "충족" : "미달"} → ${INTENT_LABEL[u.result]}`;
}

/** (D') reference warning: the parcel's 공유인 count differs from the unit's owner count */
export const coOwnerMismatch = (r: Pick<UnitRow, "parcel_co_owner_counts" | "owner_count">) => {
  const counts = r.parcel_co_owner_counts ?? [];
  const coOwned = r.owner_count > 1 || counts.some((c) => c > 1);
  return coOwned && counts.some((c) => c !== r.owner_count);
};

// ---- summary (two rates, never combined) -------------------------------------
export interface Target {
  num: number;
  den: number;
  op: "GTE" | "GT";
}

export interface RateSummary {
  population: Population;
  /** null = not determined (never rendered as 0) */
  counts: Record<Intent, number | null>;
  denominator: number | null;
  intentRate: number | null;
  officialRate: number | null;
  provisional: boolean;
  reasons: string[];
  target: Target | null;
  targetReached: boolean | null;
  additionalNeeded: number | null;
  /** 공유 units with some agreement that is not (yet) enough: counted as 미확인/보류/비동의 */
  jointPartial: number | null;
  agreeUnverified: number | null;
}

/** 토지등소유자 한 집단 (통합): the single 모수 and 동의 count shown on the owner screens. */
export interface UnifiedHead {
  denominator: number | null;
  agree: number | null;
  rate: number | null;
  provisional: boolean;
}

export interface ConsentSummary {
  building: RateSummary | null;
  land: RateSummary | null;
  unified: UnifiedHead | null;
  /** either rate provisional (unknown = provisional) */
  provisional: boolean;
  asOf: string | null;
  blockers: string[];
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const strs = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);

function normalizeRate(raw: unknown, population: Population): RateSummary | null {
  if (!raw || typeof raw !== "object") return null;
  const r = raw as Record<string, unknown>;
  const c = (r.counts_by_result ?? {}) as Record<string, unknown>;
  const provisional = r.provisional !== false;
  const t = r.target as Record<string, unknown> | null | undefined;
  return {
    population,
    counts: Object.fromEntries(INTENTS.map((i) => [i, num(c[i])])) as Record<Intent, number | null>,
    denominator: num(r.denominator),
    intentRate: num(r.intent_rate_float) ?? num(r.intent_rate),
    officialRate: provisional ? null : num(r.official_rate_float) ?? num(r.official_rate),
    provisional,
    reasons: strs(r.reasons),
    target: t && num(t.num) !== null && num(t.den) && (t.op === "GTE" || t.op === "GT") ? { num: t.num as number, den: t.den as number, op: t.op } : null,
    targetReached: provisional ? null : typeof r.target_reached === "boolean" ? r.target_reached : null,
    additionalNeeded: provisional ? null : num(r.additional_needed),
    jointPartial: num(r.joint_partial),
    agreeUnverified: num(r.agree_unverified),
  };
}

function normalizeUnified(raw: unknown): UnifiedHead | null {
  if (!raw || typeof raw !== "object") return null;
  const r = raw as Record<string, unknown>;
  const den = num(r.denominator);
  if (den === null) return null;
  return { denominator: den, agree: num(r.intent_agree), rate: num(r.intent_rate_float) ?? num(r.intent_rate), provisional: r.provisional !== false };
}

/** Accepts both the dashboard `latest_snapshot` and the PUT response `summary` shapes. */
export function normalizeSummary(raw: Record<string, unknown> | null | undefined): ConsentSummary | null {
  if (!raw) return null;
  return {
    building: normalizeRate(raw.building_rate, "BUILDING"),
    land: normalizeRate(raw.land_rate, "LAND"),
    unified: normalizeUnified(raw.unified_rate),
    provisional: raw.provisional !== false,
    asOf: typeof raw.as_of === "string" ? raw.as_of : null,
    blockers: strs(raw.blockers),
  };
}

// ---- queries ---------------------------------------------------------------
export interface ConsentFilters {
  population: Population;
  buildingId: string;
  parcelId: string;
  /** filter on the DERIVED unit result */
  intent: Intent | "";
  /** true: 공유 (multi-owner) units only */
  jointOnly: boolean;
  page: number;
  pageSize: number;
}

export const consentKeys = {
  list: ["consents", "list"] as const,
  listWith: (f: ConsentFilters) => ["consents", "list", f] as const,
  summary: ["consents", "summary"] as const,
  superseded: ["consents", "superseded"] as const,
  explain: (id: string) => ["consents", "explain", id] as const,
};

export function useConsentList(f: ConsentFilters) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: consentKeys.listWith(f),
    queryFn: async () => {
      const p = new URLSearchParams({ page: String(f.page), page_size: String(f.pageSize), population: f.population });
      if (f.buildingId) p.set("building_id", f.buildingId);
      if (f.parcelId) p.set("parcel_id", f.parcelId);
      if (f.intent) p.set("intent", f.intent);
      if (f.jointOnly) p.set("joint", "true");
      const fresh = await apiFetch<UnitPage>(`/api/admin/consents?${p}`, { cache: "no-store" });
      // a late/slow refetch must never lower an owner's version: keep a newer copy we already saved
      return {
        ...fresh,
        items: fresh.items.map((u) => ({ ...u, members: u.members.map((m) => keepNewer(m, newestCached(qc, m.owner_id))) })),
      };
    },
    placeholderData: keepPreviousData,
  });
}

export function useConsentSummary() {
  return useQuery({
    queryKey: consentKeys.summary,
    queryFn: async () => {
      const d = await apiFetch<{ latest_snapshot: Record<string, unknown> | null }>("/api/admin/dashboard", {
        cache: "no-store",
      });
      return normalizeSummary(d.latest_snapshot);
    },
  });
}

export function useSuperseded() {
  return useQuery({
    queryKey: consentKeys.superseded,
    queryFn: () => apiFetch<{ items: LegacyRow[]; total: number }>("/api/admin/consents/superseded", { cache: "no-store" }),
  });
}

export interface Explain {
  voter_id: string;
  active: boolean;
  population?: Population;
  reasons: string[];
  unit_reasons: string[];
  result?: Intent;
  agree_count?: number;
  owner_count?: number;
  verified_agree_count?: number;
  threshold?: string;
}

export function useExplain(voterId: string | null) {
  return useQuery({
    queryKey: consentKeys.explain(voterId ?? ""),
    queryFn: () => apiFetch<Explain>(`/api/admin/consents/${encodeURIComponent(voterId!)}/explain`, { cache: "no-store" }),
    enabled: !!voterId,
    staleTime: 0,
  });
}

// ---- one owner: units of both populations ---------------------------------
export interface OwnerUnits {
  consent: OwnerConsent;
  units: UnitRow[];
}

export const ownerKey = (ownerId: string) => ["consents", "owner", ownerId] as const;

const fetchOwner = (ownerId: string) =>
  apiFetch<OwnerUnits>(`/api/admin/consents/owners/${encodeURIComponent(ownerId)}`, { cache: "no-store" });

/** The owner's own consent and every active unit (건물 / 토지) the owner is a member of. */
export function useOwnerUnits(ownerId: string | null) {
  return useQuery({ queryKey: ownerKey(ownerId ?? ""), queryFn: () => fetchOwner(ownerId!), enabled: !!ownerId, staleTime: 30_000 });
}

/** The populations an owner's consent counts in, in a fixed order (건물, 토지). */
export function populationsOf(units: Pick<UnitRow, "population" | "active">[]): Population[] {
  const set = new Set(units.filter((u) => u.active !== false).map((u) => u.population));
  return (["BUILDING", "LAND"] as const).filter((p) => set.has(p));
}

/**
 * owner id -> the populations the owner counts in (undefined while loading or on error: then nothing is
 * claimed). The unit rows of the list screens do not say which OTHER population a member belongs to, so
 * this reads GET /api/admin/consents/owners/{id} once per owner (cached 30 s and shared by every screen;
 * refreshed by the consent PUT response and by any owner/ownership change, which invalidate "consents").
 */
export function useOwnerPopulations(ownerIds: string[]): Map<string, Population[] | undefined> {
  const ids = [...new Set(ownerIds)];
  const results = useQueries({
    queries: ids.map((id) => ({ queryKey: ownerKey(id), queryFn: () => fetchOwner(id), staleTime: 30_000 })),
  });
  return new Map(ids.map((id, i) => {
    const d = results[i]?.data;
    return [id, d ? populationsOf(d.units) : undefined] as const;
  }));
}

export interface AssetOption {
  id: string;
  label: string;
}

/** Search the building/parcel lists that feed the filters (existing admin assets endpoints). */
export function useAssetOptions(kind: "buildings" | "parcels", q: string) {
  return useQuery({
    queryKey: ["consents", "assets", kind, q],
    queryFn: async (): Promise<AssetOption[]> => {
      const p = new URLSearchParams({ page_size: "50" });
      if (q) p.set("q", q);
      const d = await apiFetch<{ items: Record<string, string | null>[] }>(`/api/admin/assets/${kind}?${p}`);
      return d.items.map((i) => ({
        id: i.id as string,
        label:
          kind === "buildings"
            ? (i.name || i.register_id || (i.id as string))!
            : (i.address || i.pnu || (i.id as string))!,
      }));
    },
    staleTime: 60_000,
  });
}

// ---- cache helpers ---------------------------------------------------------
/** The highest-version cached copy of an owner's consent. Used only to refuse downgrades. */
function newestCached(qc: QueryClient, ownerId: string): ConsentRow | undefined {
  let best: ConsentRow | undefined;
  for (const [, data] of qc.getQueriesData<UnitPage>({ queryKey: consentKeys.list })) {
    for (const u of data?.items ?? []) {
      const hit = u.members?.find((m) => m.owner_id === ownerId);
      if (hit && hit.version !== null && (!best || (best.version ?? 0) < hit.version)) best = hit;
    }
  }
  return best;
}

const keepNewer = (incoming: ConsentRow, cached: ConsentRow | undefined) =>
  cached && (cached.version ?? 0) > (incoming.version ?? 0) ? cached : incoming;

/** Write an owner's consent into every cached unit row (both populations) it appears in. */
function writeMember(qc: QueryClient, ownerId: string, fn: (r: ConsentRow) => ConsentRow) {
  qc.setQueriesData<UnitPage>({ queryKey: consentKeys.list }, (old) =>
    old && old.items
      ? {
          ...old,
          items: old.items.map((u) =>
            u.members?.some((m) => m.owner_id === ownerId)
              ? { ...u, members: u.members.map((m) => (m.owner_id === ownerId ? fn(m) : m)) }
              : u,
          ),
        }
      : old,
  );
}

/** Replace cached unit rows by the server's fresh copies (derived result, agree count…). */
function writeUnits(qc: QueryClient, units: UnitRow[]) {
  const byId = new Map(units.map((u) => [u.voter_id, u]));
  qc.setQueriesData<UnitPage>({ queryKey: consentKeys.list }, (old) =>
    old && old.items ? { ...old, items: old.items.map((u) => (byId.has(u.voter_id) ? { ...u, ...byId.get(u.voter_id)!, members: u.members.map((m) => keepNewer(m, byId.get(u.voter_id)!.members.find((x) => x.owner_id === m.owner_id))) } : u)) } : old,
  );
}

// ---- the mutation ----------------------------------------------------------
export const MSG = {
  stale: "다른 관리자가 먼저 수정했습니다. 최신 값으로 갱신했습니다",
  inactive:
    "이 소유자는 더 이상 동의 대상에 속하지 않습니다(소유 정보가 바뀜). 목록을 최신 상태로 갱신했습니다.",
  noRecord: "이 소유자의 동의 기록이 아직 없습니다(재계산 전). 목록을 새로 불러온 뒤 다시 입력하세요.",
  unverifiable: "제출된 동의서가 없어 검증할 수 없습니다. 변경을 되돌렸습니다.",
  failed: "저장하지 못했습니다. 변경을 되돌렸습니다.",
};

export interface PutResponse {
  consent: ConsentRow;
  units: UnitRow[];
  summary: Record<string, unknown> | null;
}

interface Task {
  id: string;
  key: string;
  patch: ConsentPatch;
  notice: boolean;
  cancelled: boolean;
}

/**
 * Per-owner queue. `confirmed` is the last server-confirmed consent (the displayed row handed to the
 * first submit, then the consent returned by each PUT): the ONLY source of the `version` sent.
 * `projected` is confirmed + queued patches, the base for the next optimistic change.
 */
interface Queue {
  tail: Promise<void>;
  tasks: Task[];
  confirmed: ConsentRow;
  projected: ConsentRow;
}

const NOTICE_MS = 10_000;

export interface SetConsentOptions {
  /**
   * Runs after EVERY save attempt of this hook instance has settled (success, rollback after a failure,
   * 409), also when the component that started it has unmounted. Opt-in: the consent screen passes none.
   */
  onSettled?: (qc: QueryClient) => void;
  /** the server's answer of a successful save (fresh units of both populations) */
  onSaved?: (res: PutResponse) => void;
  /**
   * a save of this owner failed and was rolled back (409, 403, 422, network): screens that show a
   * locally chosen value outside the consent list cache must drop it
   */
  onFailed?: (ownerId: string) => void;
}

export function useSetConsent(options: SetConsentOptions = {}) {
  const qc = useQueryClient();
  const onSettledRef = useRef(options.onSettled);
  onSettledRef.current = options.onSettled;
  const onSavedRef = useRef(options.onSaved);
  onSavedRef.current = options.onSaved;
  const onFailedRef = useRef(options.onFailed);
  onFailedRef.current = options.onFailed;
  const put = useMutation({
    mutationFn: (v: { id: string; patch: ConsentPatch; version: number }) =>
      apiFetch<PutResponse>(`/api/admin/consents/owners/${encodeURIComponent(v.id)}`, {
        method: "PUT",
        body: { ...v.patch, version: v.version },
      }),
  });
  const putAsync = put.mutateAsync;

  const queues = useRef(new Map<string, Queue>());
  const busyRef = useRef(new Map<string, number>());
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  const submitRef = useRef<(row: ConsentRow, patch: ConsentPatch) => boolean>(() => false);
  const [busy, setBusy] = useState<ReadonlySet<string>>(new Set());
  const [notices, setNotices] = useState<ReadonlySet<string>>(new Set());
  const [announcement, setAnnouncement] = useState({ text: "", n: 0 });

  const syncBusy = () => setBusy(new Set([...busyRef.current].filter(([, n]) => n > 0).map(([k]) => k)));
  const bump = (key: string, by: 1 | -1) => busyRef.current.set(key, Math.max(0, (busyRef.current.get(key) ?? 0) + by));
  const announce = (text: string) => setAnnouncement((a) => ({ text, n: a.n + 1 }));
  const setNotice = (id: string, on: boolean) => {
    const t = timers.current.get(id);
    if (t) clearTimeout(t);
    timers.current.delete(id);
    setNotices((s) => {
      const n = new Set(s);
      if (on) n.add(id);
      else n.delete(id);
      return n;
    });
    if (on) timers.current.set(id, setTimeout(() => setNotice(id, false), NOTICE_MS));
  };
  useEffect(() => {
    const t = timers.current;
    return () => t.forEach(clearTimeout);
  }, []);

  const fail = (task: Task, e: unknown) => {
    const q = queues.current.get(task.id)!;
    const dropped = q.tasks;
    q.tasks = [];
    for (const t of dropped) {
      t.cancelled = true;
      bump(t.key, -1);
    }
    // restore exactly the fields the dropped patches touched, from the last confirmed server row
    const keys = new Set<string>();
    for (const t of dropped) {
      for (const k of Object.keys(t.patch)) keys.add(k);
      if ("intent" in t.patch || "document_submitted" in t.patch) keys.add("document_verified");
    }
    const confirmed = q.confirmed;
    writeMember(qc, task.id, (r) => {
      // a refetch already brought a NEWER server row (someone else saved): keep it as it is
      if ((r.version ?? 0) > (confirmed.version ?? 0)) return r;
      const next: Record<string, unknown> = { ...r };
      for (const k of keys) next[k] = confirmed[k as keyof ConsentRow];
      return next as unknown as ConsentRow;
    });
    q.projected = confirmed;
    // the owner view (소유자 관리) shows the same consent: back to the server's copy
    void qc.invalidateQueries({ queryKey: ownerKey(task.id), refetchType: "all" });
    setNotice(task.id, false);
    syncBusy();
    announce("저장 실패");
    onFailedRef.current?.(task.id);

    // the retry carries the version that was sent: a concurrent change then answers 409
    const retry = () => submitRef.current(confirmed, task.patch);
    const refetch = () => {
      void qc.invalidateQueries({ queryKey: consentKeys.list, refetchType: "all" });
      void qc.invalidateQueries({ queryKey: consentKeys.summary, refetchType: "all" });
    };
    if (e instanceof ApiError && e.status === 409 && e.code === "stale_version") {
      toast.error(MSG.stale);
      refetch();
    } else if (e instanceof ApiError && e.status === 409 && e.code === "OWNER_NOT_IN_ANY_UNIT") {
      toast.error(MSG.inactive);
      refetch();
    } else if (e instanceof ApiError && e.status === 404) {
      toast.error(MSG.noRecord);
      refetch();
    } else if (e instanceof ApiError && e.status === 403) {
      toast.error(errorMessage(e));
    } else if (e instanceof ApiError && e.status === 422 && e.code === "document_verified requires a submitted document") {
      toast.error(MSG.unverifiable);
    } else if (e instanceof ApiError && e.status === 422) {
      toast.error(errorMessage(e));
    } else {
      toast.error(MSG.failed, { action: { label: "다시 시도", onClick: retry } });
    }
  };

  const run = async (task: Task) => {
    if (task.cancelled) return;
    const q = queues.current.get(task.id)!;
    try {
      const res = await putAsync({ id: task.id, patch: task.patch, version: q.confirmed.version ?? 0 });
      q.confirmed = res.consent;
      q.tasks = q.tasks.filter((t) => t !== task);
      // server row wins, but changes still queued behind this one stay visible
      let next = res.consent;
      for (const t of q.tasks) next = applyPatch(next, t.patch);
      q.projected = next;
      writeUnits(qc, res.units ?? []);
      qc.setQueryData<OwnerUnits>(ownerKey(task.id), { consent: res.consent, units: res.units ?? [] });
      writeMember(qc, task.id, (cur) => ((cur.version ?? 0) > (res.consent.version ?? 0) ? cur : { ...cur, ...next }));
      const summary = normalizeSummary(res.summary);
      if (summary) qc.setQueryData(consentKeys.summary, summary);
      bump(task.key, -1);
      syncBusy();
      announce(task.notice ? "저장됨. 검증이 해제되었습니다" : "저장됨");
      onSavedRef.current?.(res);
    } catch (e) {
      fail(task, e);
    }
    onSettledRef.current?.(qc);
  };

  /**
   * `row` is the owner consent the user is looking at. Returns false only for a no-op (value already
   * what the row will be, or no record yet). A change to a control whose save is still in flight is
   * queued, not dropped.
   */
  const submit = useCallback(
    (row: ConsentRow, patch: ConsentPatch): boolean => {
      if (row.version === null) {
        toast.error(MSG.noRecord);
        return false;
      }
      let q = queues.current.get(row.owner_id);
      if (!q) {
        q = { tail: Promise.resolve(), tasks: [], confirmed: row, projected: row };
        queues.current.set(row.owner_id, q);
      } else if (q.tasks.length === 0) {
        q.confirmed = row;
        q.projected = row;
      }
      const before = q.projected;
      if ((Object.keys(patch) as (keyof ConsentPatch)[]).every((k) => before[k] === patch[k])) return false;

      const key = `${row.owner_id}:${Object.keys(patch)[0]}`;
      const notice = resetsVerification(before, patch);

      // an in-flight REFETCH must not overwrite the optimistic value; but the FIRST fetch of a
      // newly selected filter/page (no data yet) must never be cancelled
      void qc.cancelQueries({ queryKey: consentKeys.list, predicate: (query) => query.state.data !== undefined });
      q.projected = applyPatch(before, patch);
      writeMember(qc, row.owner_id, (r) => applyPatch(r, patch));
      qc.setQueryData<OwnerUnits>(ownerKey(row.owner_id), (old) => (old ? { ...old, consent: applyPatch(old.consent, patch) } : old));
      if (notice) setNotice(row.owner_id, true);
      bump(key, 1);

      const task: Task = { id: row.owner_id, key, patch, notice, cancelled: false };
      q.tasks.push(task);
      syncBusy();
      q.tail = q.tail.then(() => run(task));
      return true;
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [qc],
  );
  submitRef.current = submit;

  return { submit, busy, notices, announcement, isPending: put.isPending };
}
