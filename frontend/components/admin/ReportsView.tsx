"use client";

import { Download } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { PublishPagesCard } from "@/components/admin/PublishPagesCard";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { canSeeContact } from "@/lib/assets";
import { useDashboard, type DashSnapshot } from "@/lib/dashboard";
import { PDF_NOTICE, PRIVACY_NOTICE, REPORTS, downloadReport, exportErrorMessage, type ExportFormat, type ReportSpec } from "@/lib/exports";
import { formatPercent } from "@/lib/public";
import { useSession } from "@/lib/session";

/** A rate that cannot be computed is 산정 불가, never 0%. */
const rate = (v: number | null | undefined) => (typeof v === "number" ? formatPercent(v) : "산정 불가");

function Snapshot({ snap }: { snap: DashSnapshot }) {
  // (0012) 건물 / 토지 rates on their own rows; never combined
  const rows = [
    ["BUILDING", "건물 동의율", snap.building_rate],
    ["LAND", "토지 동의율", snap.land_rate],
  ] as const;
  return (
    <section aria-labelledby="snap-h" data-testid="snapshot" className="rounded-lg border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="snap-h" className="text-base font-semibold">
          최근 산정 결과{snap.as_of ? ` (기준일 ${snap.as_of})` : ""}
        </h2>
      </div>
      {rows.map(([pop, title, r]) => (
        <div key={pop} className="mt-3">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            {title}
            <span className="rounded-full bg-consent-pending-soft px-2.5 py-0.5 text-xs font-semibold text-consent-pending-text">{r?.provisional === false ? "공식" : "잠정"}</span>
          </h3>
          <dl className="mt-1 grid gap-3 sm:grid-cols-3">
            <div>
              <dt className="text-xs text-muted-foreground">산정 분모(동의 대상)</dt>
              <dd data-testid={`snap-denominator-${pop}`} className="text-xl font-bold tabular-nums">
                {typeof r?.denominator === "number" ? r.denominator.toLocaleString("ko-KR") : "산정 불가"}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">의사 확인 기준 동의율</dt>
              <dd data-testid={`snap-intent-${pop}`} className="text-xl font-bold tabular-nums">
                {rate(r?.intent_rate)}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">공식(잠정) 동의율</dt>
              <dd data-testid={`snap-official-${pop}`} className="text-xl font-bold tabular-nums">
                {rate(r?.official_rate)}
              </dd>
            </div>
          </dl>
        </div>
      ))}
      <p className="mt-2 text-xs text-muted-foreground">기준 확정 전에는 잠정 집계이며, 목표 충족 여부를 판정하지 않습니다. 두 동의율은 합치지 않습니다.</p>
    </section>
  );
}

function ReportCard({ report }: { report: ReportSpec }) {
  const [format, setFormat] = useState<ExportFormat | "pdf">("xlsx");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const titleId = `rep-${report.id}`;

  async function run() {
    if (format === "pdf") return;
    setBusy(true);
    setMessage(null);
    try {
      const name = await downloadReport(report.id, format);
      setMessage({ ok: true, text: `${name} 파일을 내려받았습니다.${report.names ? " 다운로드 이력이 기록되었습니다." : ""}` });
    } catch (e) {
      setMessage({ ok: false, text: exportErrorMessage(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby={titleId} className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4 shadow-sm">
      <div>
        <h2 id={titleId} className="text-base font-semibold">
          {report.title}
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">{report.description}</p>
      </div>
      {report.names && (
        <p role="note" className="rounded-md bg-consent-pending-soft px-3 py-2 text-sm text-consent-pending-text">
          {PRIVACY_NOTICE}
        </p>
      )}
      <div className="mt-auto flex flex-wrap items-end gap-2">
        <div className="space-y-1">
          <Label htmlFor={`${titleId}-fmt`}>{report.title} 형식</Label>
          <select
            id={`${titleId}-fmt`}
            value={format}
            onChange={(e) => setFormat(e.target.value as ExportFormat | "pdf")}
            className="h-10 rounded-md border border-input bg-surface px-3 text-sm"
          >
            <option value="xlsx">엑셀 (.xlsx)</option>
            <option value="csv">CSV (.csv)</option>
            <option value="pdf" disabled>
              PDF (준비 중)
            </option>
          </select>
        </div>
        <Button type="button" onClick={run} disabled={busy || format === "pdf"} aria-label={`${report.title} 내려받기`}>
          <Download aria-hidden="true" className="h-4 w-4" />
          {busy ? "만드는 중…" : "내려받기"}
        </Button>
      </div>
      <p role={message && !message.ok ? "alert" : "status"} aria-live="polite" className={`min-h-5 text-sm ${message && !message.ok ? "font-medium text-danger" : "text-muted-foreground"}`}>
        {message?.text}
      </p>
    </section>
  );
}

export function ReportsView() {
  const { user } = useSession();
  const isAdmin = canSeeContact(user);
  const dash = useDashboard();
  const snap = dash.data?.latest_snapshot ?? null;
  const reports = REPORTS.filter((r) => !r.names || isAdmin);

  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-semibold">통계 및 보고서</h1>

      {dash.isLoading ? (
        <Skeleton className="h-28 w-full" />
      ) : snap ? (
        <Snapshot snap={snap} />
      ) : (
        <p className="rounded-md border border-border bg-surface p-4 text-sm text-muted-foreground">아직 산정 결과가 없습니다. 소유 정보를 입력하면 자동으로 산정됩니다.</p>
      )}

      {/* ADMIN / SUPER_ADMIN only (renders nothing for other roles) */}
      <PublishPagesCard />

      <p className="text-sm text-muted-foreground">{PDF_NOTICE}</p>
      {user && !isAdmin && <p className="text-sm text-muted-foreground">소유자 이름이 포함된 보고서는 관리자만 내려받을 수 있어 표시하지 않았습니다.</p>}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {reports.map((r) => (
          <ReportCard key={r.id} report={r} />
        ))}
      </div>

      <section aria-labelledby="rep-history" className="rounded-lg border border-border bg-surface p-4">
        <h2 id="rep-history" className="text-base font-semibold">
          변경 이력
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">동의 의사·서류 상태와 소유 정보가 언제, 누구에 의해 바뀌었는지 확인합니다.</p>
        <Link href="/admin/reports/history" className="mt-2 inline-block text-sm font-medium text-primary underline-offset-4 hover:underline">
          변경 이력 보기
        </Link>
      </section>

      <section aria-labelledby="rep-import" className="rounded-lg border border-border bg-surface p-4">
        <h2 id="rep-import" className="text-base font-semibold">
          자료 가져오기
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">엑셀·CSV로 토지, 건축물, 소유자, 소유 정보를 올립니다. 올린 뒤에는 미리보기를 확인하고 승인합니다.</p>
        <Link href="/admin/imports" className="mt-2 inline-block text-sm font-medium text-primary underline-offset-4 hover:underline">
          가져오기 열기
        </Link>
      </section>
    </div>
  );
}
