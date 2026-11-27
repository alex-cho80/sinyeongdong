"use client";

import { useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { ConnectionEditor } from "@/components/admin/ConnectionEditor";
import { ConnectionLogs } from "@/components/admin/ConnectionLogs";
import { StatusBadge } from "@/components/admin/StatusBadge";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/api";
import { DASHBOARD_KEY, type DashConnection } from "@/lib/dashboard";
import {
  CONNECTIONS_KEY,
  connectionErrorMessage,
  deriveStatus,
  describeProviderError,
  describeTestResult,
  logsKey,
  scrubText,
  type Connection,
  type ServiceKind,
  type SyncLog,
  type Template,
  type TestOutcome,
  type TestResult,
} from "@/lib/connections";
import { formatDateTime, formatNumber } from "@/lib/public";
import { hasRole, type Role } from "@/lib/session";

interface Props {
  kind: ServiceKind;
  /** "02" style tile number; omitted for MOCK cards */
  number?: string;
  title: string;
  scopeNote: ReactNode;
  template?: Template;
  connection?: Connection;
  role: Role | undefined;
  /** this kind's row of GET /api/admin/dashboard (the single source of truth for the status) */
  dash?: DashConnection;
  /** extra section at the bottom of the card (e.g. 공유지연명(참고) on the LAND_REGISTER card) */
  children?: ReactNode;
}

/** One tile of the 공공데이터 연계 checklist (or a MOCK connection card). */
export function ConnectionCard({ kind, number, title, scopeNote, template, connection, role, dash, children }: Props) {
  const qc = useQueryClient();
  const headingId = useId();
  const user = role ? { email: "", role } : null;
  const canConfigure = hasRole(user, "SUPER_ADMIN");
  const canOperate = hasRole(user, "SUPER_ADMIN", "ADMIN");
  const isMock = kind === "MOCK";

  const [editing, setEditing] = useState(false);
  const [showLogs, setShowLogs] = useState(false);
  const [busy, setBusy] = useState<"test" | "sync" | "toggle" | null>(null);
  const [test, setTest] = useState<TestOutcome | null>(null);
  const [sync, setSync] = useState<{ ok: boolean; text: string } | null>(null);

  const derived = deriveStatus(connection, dash);
  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: CONNECTIONS_KEY }), qc.invalidateQueries({ queryKey: DASHBOARD_KEY })]);

  async function runTest() {
    if (!connection) return;
    setBusy("test");
    setTest(null);
    try {
      const r = await apiFetch<TestResult>(`/api/admin/connections/${connection.id}/test`, { method: "POST" });
      setTest(describeTestResult(r));
    } catch (e) {
      setTest({ ok: false, headline: connectionErrorMessage(e), latencyMs: null, detail: null });
    } finally {
      setBusy(null);
      void refresh();
    }
  }

  async function runSync() {
    if (!connection) return;
    setBusy("sync");
    setSync(null);
    try {
      const log = await apiFetch<SyncLog>(`/api/admin/connections/${connection.id}/sync`, { method: "POST" });
      const d = log.diff ?? {};
      const n = (k: string) => formatNumber(typeof d[k] === "number" ? (d[k] as number) : 0);
      setSync({
        ok: log.ok !== false,
        text:
          log.ok === false
            ? `동기화에 실패했습니다. ${describeProviderError(log.error)}`
            : `동기화를 마쳤습니다. 수집 ${formatNumber(log.fetched)}건 · 신규 ${n("created")} · 수정 ${n("updated")} · 변경 없음 ${n("unchanged")} · 충돌 ${n("conflicts")}`,
      });
      void qc.invalidateQueries({ queryKey: logsKey(connection.id) });
      void qc.invalidateQueries({ queryKey: ["admin", "dashboard"] });
      void qc.invalidateQueries({ queryKey: ["public", "summary"] });
    } catch (e) {
      setSync({ ok: false, text: connectionErrorMessage(e) });
    } finally {
      setBusy(null);
      void refresh();
    }
  }

  async function toggleEnabled() {
    if (!connection) return;
    setBusy("toggle");
    try {
      await apiFetch(`/api/admin/connections/${connection.id}/enabled`, { method: "PATCH", body: { enabled: !connection.enabled } });
      toast.success(connection.enabled ? "사용을 중지했습니다." : "사용을 재개했습니다.");
    } catch (e) {
      toast.error(connectionErrorMessage(e));
    } finally {
      setBusy(null);
      void refresh();
    }
  }

  const lastTest = connection?.last_test_at
    ? `${formatDateTime(connection.last_test_at)} · ${connection.last_test_ok ? "성공" : `실패 — ${describeProviderError(connection.last_test_message)}`}`
    : null;

  return (
    <section aria-labelledby={headingId} className="rounded-lg border border-border bg-surface p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start gap-3">
        {number && (
          <span aria-hidden="true" className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-primary text-sm font-bold text-primary-foreground">
            {number}
          </span>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 id={headingId} className="text-base font-semibold">
              {number ? `${number} ${title}` : title}
            </h3>
            {isMock ? (
              <span className="rounded-full bg-consent-pending-soft px-2.5 py-0.5 text-xs font-semibold text-consent-pending-text">가상 데이터</span>
            ) : (
              <StatusBadge kind={derived.status} testId={`status-${kind}`} />
            )}
            {isMock && <StatusBadge kind={derived.status} testId={`status-${kind}`} />}
            {derived.hint && <span className="text-xs text-muted-foreground">{derived.hint}</span>}
          </div>
          <p className="mt-1 text-sm text-muted-foreground">{scopeNote}</p>
          {derived.status === "ERROR" && dash?.last_error && (
            <p className="mt-1 text-sm text-consent-disagree-text">
              {describeProviderError(dash.last_error)}
              <span className="block break-all text-xs opacity-80">상세: {scrubText(dash.last_error)}</span>
            </p>
          )}
        </div>
      </div>

      {template && (
        <p className="mt-3 text-sm">
          <span className="text-muted-foreground">{template.display_name} · </span>
          <a
            href={template.application_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 font-medium text-primary underline-offset-4 hover:underline"
          >
            공식 신청·안내 페이지 (새 탭)
            <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
          </a>
        </p>
      )}

      {connection && !editing && (
        <dl className="mt-3 grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
          <dt className="text-muted-foreground">서비스 이름</dt>
          <dd>{connection.service_name}</dd>
          {!isMock && (
            <>
              <dt className="text-muted-foreground">엔드포인트</dt>
              <dd className="break-all">{connection.endpoint}</dd>
              <dt className="text-muted-foreground">인증키</dt>
              <dd>
                {connection.has_key ? (
                  <>
                    <code className="rounded bg-muted px-1.5 py-0.5">{connection.key_masked ?? "****"}</code> <span className="text-xs text-muted-foreground">키 저장됨</span>
                  </>
                ) : (
                  "없음"
                )}
              </dd>
            </>
          )}
          {kind === "LAND_REGISTER" && connection.extra_params?.domain && (
            <>
              <dt className="text-muted-foreground">도메인</dt>
              <dd>{connection.extra_params.domain}</dd>
            </>
          )}
          {lastTest && (
            <>
              <dt className="text-muted-foreground">마지막 테스트</dt>
              <dd>{lastTest}</dd>
            </>
          )}
        </dl>
      )}

      {isMock && (
        <p className="mt-3 rounded-md bg-consent-pending-soft px-3 py-2 text-sm text-consent-pending-text">
          이 연결이 만드는 데이터는 가상 데이터입니다. 주민 화면에는 '시험 데이터'로 표시됩니다.
        </p>
      )}

      {editing && canConfigure && (
        <div className="mt-4">
          <ConnectionEditor
            kind={kind}
            connection={connection}
            template={template}
            onSaved={() => {
              setEditing(false);
              setTest(null);
              void refresh();
            }}
            onCancel={() => setEditing(false)}
          />
        </div>
      )}

      <div className="mt-4 flex flex-wrap gap-2">
        {canConfigure && !editing && !isMock && (
          <Button type="button" variant="outline" size="sm" onClick={() => setEditing(true)}>
            연결 설정
          </Button>
        )}
        {canOperate && connection && (
          <>
            <Button type="button" variant="outline" size="sm" disabled={busy !== null} onClick={runTest}>
              {busy === "test" ? "테스트 중…" : "연결 테스트"}
            </Button>
            {isMock && (
              <Button type="button" variant="outline" size="sm" disabled={busy !== null || !connection.enabled} onClick={runSync}>
                {busy === "sync" ? "동기화 중…" : "데이터 동기화"}
              </Button>
            )}
            <Button type="button" variant="outline" size="sm" disabled={busy !== null} onClick={toggleEnabled}>
              {connection.enabled ? "사용 중지" : "사용 재개"}
            </Button>
          </>
        )}
        {connection && (
          <Button type="button" variant="ghost" size="sm" aria-expanded={showLogs} onClick={() => setShowLogs((v) => !v)}>
            로그
          </Button>
        )}
      </div>

      {canOperate && connection && !isMock && (
        <p className="mt-2 text-xs text-muted-foreground">
          필지별 조회 서비스라 개별 동기화는 없습니다. 아래 '구역 전체 동기화'에서 편입 필지 기준으로 실행합니다.
        </p>
      )}

      {test && (
        <div
          data-testid="test-result"
          role="status"
          aria-live="polite"
          className={`mt-3 rounded-md border px-3 py-2 text-sm ${test.ok ? "border-consent-agree bg-consent-agree-soft text-consent-agree-text" : "border-consent-disagree bg-consent-disagree-soft text-consent-disagree-text"}`}
        >
          <p className="font-medium">
            {test.ok ? "성공 · " : "실패 · "}
            {test.headline}
            {test.latencyMs !== null && <span className="font-normal"> (응답 {test.latencyMs}ms)</span>}
          </p>
          {test.detail && <p className="mt-1 break-all text-xs opacity-80">상세: {test.detail}</p>}
        </div>
      )}
      {sync && (
        <div
          data-testid="sync-result"
          role="status"
          aria-live="polite"
          className={`mt-3 rounded-md border px-3 py-2 text-sm ${sync.ok ? "border-consent-agree bg-consent-agree-soft text-consent-agree-text" : "border-consent-disagree bg-consent-disagree-soft text-consent-disagree-text"}`}
        >
          {sync.text}
        </div>
      )}

      {showLogs && connection && (
        <div className="mt-4">
          <h4 className="mb-2 text-sm font-semibold">최근 동기화 로그 (최대 50건)</h4>
          <ConnectionLogs connectionId={connection.id} />
        </div>
      )}
      {children && <div className="mt-4">{children}</div>}
    </section>
  );
}
