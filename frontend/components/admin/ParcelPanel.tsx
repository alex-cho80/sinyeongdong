"use client";

/**
 * Right-hand side panel (bottom sheet on small screens) for one parcel: land/building facts and the
 * consent targets linked to it, with inline intent editing through the same `useSetConsent` queue
 * the 동의 대상자 관리 screen uses. Owner display names only: contact data never reaches this screen.
 */
import { useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { IntentSelect } from "@/components/admin/IntentSelect";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api";
import {
  HOUSING_LABEL,
  capabilitiesFor,
  shortId,
  useSetConsent,
  type ConsentRow,
  type Intent,
} from "@/lib/consents";
import { mapColors } from "@/lib/theme";
import { MIXED_SWATCH_CSS, isKnownStatus, PARTIAL_LABEL, STATUS_COLOR, gisKeys, statusLabel, useParcelDetail, type ParcelDetail, type ParcelStatus, type VoterUnit } from "@/lib/gis";
import { useSession } from "@/lib/session";

interface Props {
  pnu: string;
  onClose: () => void;
  /** the server-confirmed status of a parcel changed (after a save): recolour it on the map */
  onStatus: (pnu: string, status: ParcelStatus) => void;
}

/** The consent row the shared queue needs; only what the PUT and the optimistic rules read. */
function rowOf(u: VoterUnit, d: ParcelDetail): ConsentRow {
  return {
    voter_id: u.voter_id,
    jibun: d.address,
    building_name: null,
    housing_type: null,
    dong: null,
    ho: null,
    owner_display_name: u.owners.join(", ") || null,
    excluded: u.excluded,
    unit_reasons: [],
    active: true,
    intent: u.intent,
    document_submitted: u.document_submitted,
    document_verified: u.document_verified,
    confirmed_on: null,
    agreed_on: null,
    method: null,
    note: null,
    joint_agree_ratio: null,
    updated_by: null,
    updated_at: null,
    version: u.version,
  };
}

const fmtCount = (n: number | null) => (n === null || n === undefined ? "미확인" : String(n));

export function Swatch({ status }: { status: string }) {
  const style =
    status === "MIXED"
      ? { background: MIXED_SWATCH_CSS }
      : { background: isKnownStatus(status) ? STATUS_COLOR[status as Exclude<ParcelStatus, "MIXED">] : mapColors.other };
  return <span aria-hidden="true" style={style} className="inline-block h-3.5 w-3.5 shrink-0 rounded-sm border border-foreground/40" />;
}

export function ParcelPanel({ pnu, onClose, onStatus }: Props) {
  const qc = useQueryClient();
  const { user } = useSession();
  const caps = capabilitiesFor(user?.role);
  const detail = useParcelDetail(pnu);
  const editor = useSetConsent();
  const [pending, setPending] = useState<Record<string, Intent>>({});
  const [refreshing, setRefreshing] = useState<ReadonlySet<string>>(new Set());
  const prevBusy = useRef<ReadonlySet<string>>(new Set());
  const pnuRef = useRef(pnu);
  pnuRef.current = pnu;
  const onStatusRef = useRef(onStatus);
  onStatusRef.current = onStatus;
  const asideRef = useRef<HTMLElement>(null);

  // Escape closes the panel (unless a select list is open: Radix handles that Escape itself)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (document.querySelector('[role="listbox"]')) return;
      onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  // move focus into the panel when it opens so keyboard users land on it
  useEffect(() => {
    asideRef.current?.focus({ preventScroll: true });
  }, [pnu]);

  // A save finished (success OR failure/409): re-read the parcel so version, intent, verification and
  // the parcel's status are server truth again, then recolour the map from that.
  useEffect(() => {
    const done: string[] = [];
    for (const k of prevBusy.current) if (!editor.busy.has(k)) done.push(k.split(":")[0]!);
    prevBusy.current = editor.busy;
    if (done.length === 0) return;
    setRefreshing((s) => new Set([...s, ...done]));
    // a voter unit can sit on several parcels (building on two lots, land here + building there): after
    // EVERY save settles (success, rollback or 409) re-read all parcels so each recolours from the
    // server's status, and the status counts with them
    void qc.invalidateQueries({ queryKey: gisKeys.parcels });
    void qc.invalidateQueries({ queryKey: gisKeys.status });
    void qc
      .invalidateQueries({ queryKey: ["gis", "parcel"], refetchType: "all" })
      .catch(() => undefined)
      .then(() => {
        setPending((p) => Object.fromEntries(Object.entries(p).filter(([v]) => !done.includes(v))));
        setRefreshing((s) => new Set([...s].filter((v) => !done.includes(v))));
        for (const [, data] of qc.getQueriesData<ParcelDetail>({ queryKey: ["gis", "parcel"] }))
          if (data) onStatusRef.current(data.pnu, data.status);
      });
  }, [editor.busy, qc]);

  const d = detail.data;
  const notFound = detail.error instanceof ApiError && detail.error.status === 404;
  const live = detail.isLoading
    ? "필지 정보를 불러오는 중입니다"
    : detail.isError
      ? "필지 정보를 불러오지 못했습니다"
      : "";

  return (
    <aside
      ref={asideRef}
      tabIndex={-1}
      role="complementary"
      aria-label="필지 상세"
      className="fixed inset-x-0 bottom-0 z-30 max-h-[70vh] overflow-y-auto rounded-t-xl border border-border bg-surface p-4 shadow-xl focus:outline-none lg:static lg:z-auto lg:max-h-none lg:w-[24rem] lg:shrink-0 lg:rounded-md lg:shadow-none"
    >
      <div className="flex items-start justify-between gap-2">
        <h2 className="text-lg font-semibold">필지 상세</h2>
        <Button type="button" variant="ghost" size="sm" onClick={onClose} aria-label="필지 상세 닫기">
          <X aria-hidden="true" className="h-4 w-4" />
          <span className="ml-1">닫기</span>
        </Button>
      </div>
      <div role="status" aria-live="polite" className="sr-only">
        <span>{live}</span>
        <span key={editor.announcement.n}>{editor.announcement.text}</span>
      </div>

      {detail.isLoading && <p className="mt-3 text-sm text-muted-foreground">불러오는 중…</p>}
      {detail.isError && (
        <div className="mt-3 space-y-2 text-sm">
          <p className="text-danger">{notFound ? "필지를 찾을 수 없습니다." : "필지 정보를 불러오지 못했습니다."}</p>
          {!notFound && (
            <Button type="button" size="sm" variant="outline" onClick={() => void detail.refetch()}>
              다시 시도
            </Button>
          )}
        </div>
      )}

      {d && (
        <div className="mt-3 space-y-5 text-sm">
          <section aria-label="필지 정보">
            <p className="text-base font-semibold">{d.address ?? "주소 미확인"}</p>
            <p className="font-mono text-xs text-muted-foreground">{d.pnu}</p>
            <p className="mt-2 flex flex-wrap items-center gap-2" data-testid="panel-status">
              <span className="text-muted-foreground">필지 상태</span>
              <Swatch status={d.status} />
              <span className="font-medium">{statusLabel(d.status)}</span>
              {d.partial && <span className="rounded-full bg-muted px-2 py-0.5 text-xs">{PARTIAL_LABEL}</span>}
            </p>
            <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
              <dt className="text-muted-foreground">토지면적</dt>
              <dd>{d.area_m2 === null ? "미확인" : `${Number(d.area_m2).toLocaleString("ko-KR", { maximumFractionDigits: 2 })}㎡`}</dd>
              <dt className="text-muted-foreground">지목</dt>
              <dd>{d.jimok ?? "미확인"}</dd>
            </dl>
          </section>

          <section aria-label="건축물">
            <h3 className="font-semibold">건축물</h3>
            {d.buildings.length === 0 ? (
              <p className="mt-1 text-muted-foreground">연결된 건축물이 없습니다.</p>
            ) : (
              <>
                <p className="mt-1 text-xs text-muted-foreground">세대·가구 수는 동의 대상 수가 아닙니다. 동의 대상은 소유 관계로 따로 정해집니다.</p>
                <ul className="mt-2 space-y-3">
                  {d.buildings.map((b) => (
                    <li key={b.id} className="rounded-md border border-border p-2.5">
                      <p className="font-medium">{b.name ?? b.register_id ?? "이름 없음"}</p>
                      <p className="text-muted-foreground">
                        {b.housing_type === "UNCLASSIFIED" ? (
                          <>
                            미분류{b.housing_type_suggested ? ` (추정: ${HOUSING_LABEL[b.housing_type_suggested] ?? b.housing_type_suggested}, 미확정)` : ""}
                          </>
                        ) : (
                          (HOUSING_LABEL[b.housing_type] ?? b.housing_type)
                        )}
                      </p>
                      <p>
                        세대 {fmtCount(b.household_count)} · 가구 {fmtCount(b.dwelling_count)}
                      </p>
                      {b.units.length > 0 && (
                        <ul aria-label="전유부" className="mt-1 flex flex-wrap gap-1.5">
                          {b.units.map((u, i) => (
                            <li key={`${u.dong}-${u.ho}-${i}`} className="rounded bg-muted px-1.5 py-0.5 text-xs">
                              {`${u.dong ? `${u.dong}동 ` : ""}${u.ho ? `${u.ho}호` : ""}`.trim() || "표시 없음"}
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>

          <section aria-label="동의 대상자">
            <h3 className="font-semibold">동의 대상자</h3>
            {!caps.data && <p className="mt-1 text-xs text-muted-foreground">열람 전용 — 동의 상태를 수정할 권한이 없습니다.</p>}
            {d.voter_units.length === 0 ? (
              <p className="mt-1 text-muted-foreground">연결된 동의 대상이 없습니다.</p>
            ) : (
              <ul className="mt-2 space-y-3">
                {d.voter_units.map((u) => {
                  const name = u.owners.length > 0 ? u.owners.join(", ") : shortId(u.voter_id);
                  const shown = pending[u.voter_id] ?? u.intent;
                  const busy = editor.busy.has(`${u.voter_id}:intent`);
                  return (
                    <li key={u.voter_id} className="rounded-md border border-border p-2.5">
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="font-medium">{name}</span>
                        <span className="font-mono text-xs text-muted-foreground" title="동의 대상 ID(일부)">
                          {shortId(u.voter_id)}
                        </span>
                      </div>
                      <IntentSelect
                        className="mt-1.5"
                        aria-label={`${name} 동의 상태`}
                        value={shown}
                        busy={busy}
                        disabled={!caps.data || refreshing.has(u.voter_id)}
                        onChange={(intent) => {
                          if (editor.submit(rowOf(u, d), { intent })) setPending((p) => ({ ...p, [u.voter_id]: intent }));
                        }}
                      />
                      {busy && <p className="mt-1 text-xs text-muted-foreground">저장 중</p>}
                      <p className="mt-1.5 text-xs text-muted-foreground">
                        동의서 {u.document_submitted ? "제출" : "미제출"} · {u.document_verified ? "검증됨" : "미검증"}
                        {u.excluded ? " · 산정 제외 대상" : ""}
                      </p>
                      {editor.notices.has(u.voter_id) && (
                        <p className="mt-1 text-xs font-medium text-consent-pending-text">검증이 해제되었습니다. 다시 검증해야 공식 동의율에 반영됩니다.</p>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
            <Link href="/admin/consents" className="mt-3 inline-block text-sm font-medium text-primary underline-offset-4 hover:underline">
              동의 대상자 관리에서 열기
            </Link>
          </section>
        </div>
      )}
    </aside>
  );
}
