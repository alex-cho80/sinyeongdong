"use client";

/**
 * Admin consent entry: types, queries and the optimistic `useSetConsent` mutation.
 *
 * Rules mirrored from the backend (the backend stays the enforcement point):
 * - intent / document_submitted / joint ratio changes void a verification unless the same
 *   request verifies again; the UI shows the verification as cleared immediately.
 * - every PUT carries the row's current `version`; a stale one is a 409 `stale_version`.
 * - changes to one row are sent strictly one after another (the next uses the version returned
 *   by the previous PUT); a failure reverts that change and every change queued behind it.
 *
 * Nothing here is written to localStorage/sessionStorage.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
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

export interface ConsentRow {
  voter_id: string;
  jibun: string | null;
  building_name: string | null;
  housing_type: string | null;
  dong: string | null;
  ho: string | null;
  owner_display_name: string | null;
  excluded: boolean;
  unit_reasons: string[];
  active: boolean;
  intent: Intent;
  document_submitted: boolean;
  document_verified: boolean;
  confirmed_on: string | null;
  agreed_on: string | null;
  method: string | null;
  note: string | null;
  /** co-owner consent of a multi-owner unit as exact counts ("2 of 3"); both null = not recorded */
  joint_agree_count: number | null;
  joint_total_count: number | null;
  /** owners in the unit = the expected joint_total_count (persons; persons-vs-shares is open, D4) */
  owner_count: number;
  /** (D') 공유지연명 공유인 counts of the unit's own LAND assets (reference only) */
  parcel_co_owner_counts?: number[];
  updated_by: string | null;
  updated_at: string | null;
  version: number;
  /** only on /consents/superseded */
  superseded_by?: string[];
}

export interface ConsentPage {
  items: ConsentRow[];
  total: number;
  /** only on /consents/superseded: active units that came back with a prior consent (re-check) */
  reactivated?: ConsentRow[];
}

export interface ConsentPatch {
  intent?: Intent;
  document_submitted?: boolean;
  document_verified?: boolean;
  confirmed_on?: string | null;
  method?: string | null;
  note?: string | null;
  /** always sent together (both null clears) */
  joint_agree_count?: number | null;
  joint_total_count?: number | null;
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
    (patch.document_submitted !== undefined && patch.document_submitted !== row.document_submitted) ||
    (patch.joint_agree_count !== undefined && patch.joint_agree_count !== row.joint_agree_count) ||
    (patch.joint_total_count !== undefined && patch.joint_total_count !== row.joint_total_count);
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

// ---- summary ---------------------------------------------------------------
export interface ConsentSummary {
  /** null = not determined (never rendered as 0) */
  counts: Record<Intent, number | null>;
  denominator: number | null;
  intentRate: number | null;
  officialRate: number | null;
  /** unknown is treated as provisional: never claim an official figure we cannot vouch for */
  provisional: boolean;
  targetReached: boolean | null;
  asOf: string | null;
  /** AGREE units in neither rate because the co-owner consent is not established (null = unknown) */
  agreeIncompleteJoint: number | null;
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** Accepts both the dashboard `latest_snapshot` and the PUT response `summary` shapes. */
export function normalizeSummary(raw: Record<string, unknown> | null | undefined): ConsentSummary | null {
  if (!raw) return null;
  const c = (raw.counts_by_intent ?? {}) as Record<string, unknown>;
  const counts = Object.fromEntries(INTENTS.map((i) => [i, num(c[i])])) as Record<Intent, number | null>;
  const provisional = raw.provisional !== false;
  return {
    counts,
    denominator: num(raw.denominator),
    intentRate: num(raw.intent_rate_float) ?? num(raw.intent_rate),
    officialRate: num(raw.official_rate_float) ?? num(raw.official_rate),
    provisional,
    targetReached: provisional ? null : typeof raw.target_reached === "boolean" ? raw.target_reached : null,
    asOf: typeof raw.as_of === "string" ? raw.as_of : null,
    agreeIncompleteJoint: num(raw.agree_incomplete_joint),
  };
}

// ---- queries ---------------------------------------------------------------
export interface ConsentFilters {
  buildingId: string;
  parcelId: string;
  intent: Intent | "";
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
      const p = new URLSearchParams({ page: String(f.page), page_size: String(f.pageSize) });
      if (f.buildingId) p.set("building_id", f.buildingId);
      if (f.parcelId) p.set("parcel_id", f.parcelId);
      if (f.intent) p.set("intent", f.intent);
      const fresh = await apiFetch<ConsentPage>(`/api/admin/consents?${p}`, { cache: "no-store" });
      // a late/slow refetch must never lower a row's version: keep a newer copy we already saved
      return { ...fresh, items: fresh.items.map((r) => keepNewer(r, newestCached(qc, r.voter_id))) };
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
    queryFn: () => apiFetch<ConsentPage>("/api/admin/consents/superseded", { cache: "no-store" }),
  });
}

export interface Explain {
  voter_id: string;
  active: boolean;
  reasons: string[];
  unit_reasons: string[];
}

export function useExplain(voterId: string | null) {
  return useQuery({
    queryKey: consentKeys.explain(voterId ?? ""),
    queryFn: () => apiFetch<Explain>(`/api/admin/consents/${encodeURIComponent(voterId!)}/explain`, { cache: "no-store" }),
    enabled: !!voterId,
    staleTime: 0,
  });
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
/** The highest-version cached copy of a row. Used only to refuse downgrades, never as a version source. */
function newestCached(qc: QueryClient, voterId: string): ConsentRow | undefined {
  let best: ConsentRow | undefined;
  for (const [, data] of qc.getQueriesData<ConsentPage>({ queryKey: consentKeys.list })) {
    const hit = data?.items?.find((r) => r.voter_id === voterId);
    if (hit && (!best || hit.version > best.version)) best = hit;
  }
  return best;
}

const keepNewer = (incoming: ConsentRow, cached: ConsentRow | undefined) =>
  cached && cached.version > incoming.version ? cached : incoming;

/** Write into every cached list page that contains the row (optimistic/confirmed values only). */
function writeRow(qc: QueryClient, voterId: string, fn: (r: ConsentRow) => ConsentRow) {
  qc.setQueriesData<ConsentPage>({ queryKey: consentKeys.list }, (old) =>
    old && old.items ? { ...old, items: old.items.map((r) => (r.voter_id === voterId ? fn(r) : r)) } : old,
  );
}

export interface Delta {
  from: Intent;
  to: Intent;
}

/**
 * Optimistic counts are DERIVED (server summary + deltas of the changes still being saved), never
 * written into the cached summary: a summary that arrives mid-save, a server summary replacing it,
 * or a rollback can then never double-apply or reverse a delta. No summary stays no summary.
 */
export function applyDeltas(summary: ConsentSummary | null | undefined, deltas: readonly Delta[]): ConsentSummary | null | undefined {
  if (!summary || deltas.length === 0) return summary;
  const counts = { ...summary.counts };
  for (const d of deltas) {
    // an undetermined count stays undetermined: a delta cannot make it a number
    if (counts[d.from] !== null) counts[d.from] = counts[d.from]! - 1;
    if (counts[d.to] !== null) counts[d.to] = counts[d.to]! + 1;
  }
  return { ...summary, counts };
}

// ---- the mutation ----------------------------------------------------------
export const MSG = {
  stale: "다른 관리자가 먼저 수정했습니다. 최신 값으로 갱신했습니다",
  inactive:
    "이 동의 대상은 소유자 변경 등으로 다른 대상에 병합되거나 대체되어 더 이상 수정할 수 없습니다. 목록을 최신 상태로 갱신했습니다.",
  unverifiable: "제출된 동의서가 없어 검증할 수 없습니다. 변경을 되돌렸습니다.",
  failed: "저장하지 못했습니다. 변경을 되돌렸습니다.",
};

interface PutResponse {
  row: ConsentRow;
  summary: Record<string, unknown> | null;
}

interface Task {
  id: string;
  key: string;
  patch: ConsentPatch;
  delta: Delta | null;
  notice: boolean;
  cancelled: boolean;
}

/**
 * Per-row queue. `confirmed` is the last server-confirmed row (the displayed row handed to the first
 * submit, then the row returned by each PUT): the ONLY source of the `version` sent. `projected` is
 * confirmed + queued patches, the base for the next optimistic change. The query cache is only ever
 * written to, never read for a version.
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
}

export function useSetConsent(options: SetConsentOptions = {}) {
  const qc = useQueryClient();
  const onSettledRef = useRef(options.onSettled);
  onSettledRef.current = options.onSettled;
  const put = useMutation({
    mutationFn: (v: { id: string; patch: ConsentPatch; version: number }) =>
      apiFetch<PutResponse>(`/api/admin/consents/${encodeURIComponent(v.id)}`, {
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
  const [pendingDeltas, setPendingDeltas] = useState<readonly Delta[]>([]);
  const [announcement, setAnnouncement] = useState({ text: "", n: 0 });

  const syncBusy = () => {
    setBusy(new Set([...busyRef.current].filter(([, n]) => n > 0).map(([k]) => k)));
    const ds: Delta[] = [];
    for (const q of queues.current.values()) for (const t of q.tasks) if (t.delta && !t.cancelled) ds.push(t.delta);
    setPendingDeltas(ds);
  };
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
      if ("intent" in t.patch || "document_submitted" in t.patch || "joint_agree_count" in t.patch) keys.add("document_verified");
    }
    const confirmed = q.confirmed;
    writeRow(qc, task.id, (r) => {
      // a refetch already brought a NEWER server row (someone else saved): keep it as it is
      if (r.version > confirmed.version) return r;
      const next: Record<string, unknown> = { ...r };
      for (const k of keys) next[k] = confirmed[k as keyof ConsentRow];
      return next as unknown as ConsentRow;
    });
    q.projected = confirmed;
    setNotice(task.id, false);
    syncBusy();
    announce("저장 실패");

    // the retry carries the version that was sent: a concurrent change then answers 409
    const retry = () => submitRef.current(confirmed, task.patch);
    // list pages (cached ones too: their versions are stale) and the summary; not explain/superseded
    const refetch = () => {
      void qc.invalidateQueries({ queryKey: consentKeys.list, refetchType: "all" });
      void qc.invalidateQueries({ queryKey: consentKeys.summary, refetchType: "all" });
    };
    if (e instanceof ApiError && e.status === 409 && e.code === "stale_version") {
      toast.error(MSG.stale);
      refetch();
    } else if (e instanceof ApiError && e.status === 409 && e.code === "VOTER_UNIT_INACTIVE") {
      toast.error(MSG.inactive);
      refetch();
    } else if (e instanceof ApiError && e.status === 403) {
      toast.error(errorMessage(e));
    } else if (e instanceof ApiError && e.status === 422 && e.code === "document_verified requires a submitted document") {
      toast.error(MSG.unverifiable);
    } else if (e instanceof ApiError && e.status === 422 && e.code === "joint_total_count_mismatch") {
      const expected = (e.body as { expected_total?: unknown } | null)?.expected_total;
      toast.error(typeof expected === "number" ? jointMismatchText(expected) : "공유자 전체 인원은 이 동의 대상의 소유자 수와 같아야 합니다.");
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
      const res = await putAsync({ id: task.id, patch: task.patch, version: q.confirmed.version });
      q.confirmed = res.row;
      q.tasks = q.tasks.filter((t) => t !== task);
      // server row wins, but changes still queued behind this one stay visible
      let next = res.row;
      for (const t of q.tasks) next = applyPatch(next, t.patch);
      q.projected = next;
      writeRow(qc, task.id, (cur) => (cur.version > res.row.version ? cur : next)); // never lower a version
      const summary = normalizeSummary(res.summary);
      if (summary) qc.setQueryData(consentKeys.summary, summary);
      bump(task.key, -1);
      syncBusy();
      announce(task.notice ? "저장됨. 검증이 해제되었습니다" : "저장됨");
    } catch (e) {
      fail(task, e);
    }
    onSettledRef.current?.(qc);
  };

  /**
   * `row` is the row object the user is looking at. Returns false only for a no-op (value already
   * what the row will be). A change to a control whose save is still in flight is queued, not dropped.
   */
  const submit = useCallback(
    (row: ConsentRow, patch: ConsentPatch): boolean => {
      let q = queues.current.get(row.voter_id);
      if (!q) {
        q = { tail: Promise.resolve(), tasks: [], confirmed: row, projected: row };
        queues.current.set(row.voter_id, q);
      } else if (q.tasks.length === 0) {
        q.confirmed = row;
        q.projected = row;
      }
      const before = q.projected;
      if ((Object.keys(patch) as (keyof ConsentPatch)[]).every((k) => before[k] === patch[k])) return false;

      const key = `${row.voter_id}:${Object.keys(patch)[0]}`;
      const notice = resetsVerification(before, patch);
      const delta: Delta | null =
        patch.intent !== undefined && patch.intent !== before.intent && !row.excluded
          ? { from: before.intent, to: patch.intent }
          : null;

      // an in-flight REFETCH must not overwrite the optimistic value; but the FIRST fetch of a
      // newly selected filter/page (no data yet) must never be cancelled, or the table would keep
      // showing the previous filter's placeholder rows
      void qc.cancelQueries({ queryKey: consentKeys.list, predicate: (query) => query.state.data !== undefined });
      q.projected = applyPatch(before, patch);
      writeRow(qc, row.voter_id, (r) => applyPatch(r, patch));
      if (notice) setNotice(row.voter_id, true);
      bump(key, 1);

      const task: Task = { id: row.voter_id, key, patch, delta, notice, cancelled: false };
      q.tasks.push(task);
      syncBusy();
      q.tail = q.tail.then(() => run(task));
      return true;
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [qc],
  );
  submitRef.current = submit;

  return { submit, busy, notices, pendingDeltas, announcement, isPending: put.isPending };
}

/**
 * "2/3" (co-owners agreeing / co-owners) -> counts; null for empty; "invalid" otherwise. With
 * `defaultTotal` (the unit's owner count) a bare "2" means 2 of `defaultTotal`.
 */
export function parseJointCounts(
  v: string | null,
  defaultTotal?: number,
): { joint_agree_count: number | null; joint_total_count: number | null } | "invalid" {
  if (v === null || v.trim() === "") return { joint_agree_count: null, joint_total_count: null };
  const bare = /^\s*(\d{1,5})\s*$/.exec(v);
  const m = bare && defaultTotal ? [bare[0], bare[1], String(defaultTotal)] : /^\s*(\d{1,5})\s*\/\s*(\d{1,5})\s*$/.exec(v);
  if (!m) return "invalid";
  const a = Number(m[1]);
  const t = Number(m[2]);
  if (t < 1 || a > t) return "invalid";
  return { joint_agree_count: a, joint_total_count: t };
}

/** A stored total that is not the unit's owner count never counts (wrong entry or owners changed). */
/** (D') reference warning: the parcel's 공유인 count differs from the owner count or the entered total */
export const coOwnerMismatch = (r: Pick<ConsentRow, "parcel_co_owner_counts" | "owner_count" | "joint_total_count">) => {
  const counts = r.parcel_co_owner_counts ?? [];
  const coOwned = r.owner_count > 1 || counts.some((c) => c > 1);
  return coOwned && counts.some((c) => c !== r.owner_count || (r.joint_total_count !== null && c !== r.joint_total_count));
};

export const jointStale = (r: Pick<ConsentRow, "joint_total_count" | "owner_count">) =>
  r.joint_total_count !== null && typeof r.owner_count === "number" && r.joint_total_count !== r.owner_count;

export const jointMismatchText = (expected: number) =>
  `공유자 전체 인원은 이 동의 대상의 소유자 수(${expected}명)와 같아야 합니다.`;

export const jointText = (r: Pick<ConsentRow, "joint_agree_count" | "joint_total_count">) =>
  r.joint_agree_count === null || r.joint_total_count === null ? null : `${r.joint_agree_count}/${r.joint_total_count}`;
