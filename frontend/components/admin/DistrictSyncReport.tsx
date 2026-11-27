import { KIND_LABELS, describeProviderError, scrubText, type SyncReport } from "@/lib/connections";
import { formatNumber } from "@/lib/public";

const STATUS_TEXT: Record<string, string> = {
  ok: "동기화를 마쳤습니다.",
  partial: "일부만 반영되었습니다. 아래 항목을 확인하세요.",
  no_target_parcels: "편입 필지가 없습니다. 먼저 공식 편입 필지 목록을 가져오세요.",
  deadline_exceeded: "제한 시간을 초과해 일부만 처리했습니다. 다시 실행해 주세요.",
};

const num = (v: unknown) => (typeof v === "number" ? v : 0);

function Item({ label, value, warn }: { label: string; value: number; warn?: boolean }) {
  return (
    <li className={`rounded-md border px-3 py-2 text-sm ${warn && value > 0 ? "border-consent-pending bg-consent-pending-soft text-consent-pending-text" : "border-border bg-surface"}`}>
      {label} <strong className="tabular-nums">{formatNumber(value)}</strong>
    </li>
  );
}

/** Readable Korean view of POST /api/admin/connections/sync-district/{id}. Values are counts and fixed codes only. */
export function DistrictSyncReport({ report }: { report: SyncReport }) {
  const lookupFailed = report.unmatched.filter((u) => u.reason === "lookup_failed").length;
  const otherUnmatched = report.unmatched.length - lookupFailed;
  const kindName = (k: string) => KIND_LABELS[k] ?? k;
  const reasons = Object.entries(report.connection_errors ?? {});

  return (
    <div data-testid="sync-report" className="space-y-3 rounded-md border border-border bg-muted/40 p-4">
      <p className="text-sm font-semibold">{STATUS_TEXT[report.status] ?? "동기화 결과를 확인하세요."}</p>

      <ul aria-label="동기화 결과 집계" className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
        <Item label="대상 필지" value={report.targets} />
        <Item label="처리" value={report.processed} />
        <Item label="신규" value={num(report.diff?.created)} />
        <Item label="수정" value={num(report.diff?.updated)} />
        <Item label="변경 없음" value={num(report.diff?.unchanged)} />
        <Item label="충돌" value={num(report.diff?.conflicts)} warn />
        <Item label="건물 없음(나대지)" value={report.no_building.length} />
        <Item label="조회 실패" value={lookupFailed} warn />
        <Item label="일치 항목 없음" value={otherUnmatched} warn />
        <Item label="잘림" value={report.truncated.length} warn />
        <Item label="오류" value={report.errors.length} warn />
        {report.units && (
          <>
            <Item label="세대(호) 신규" value={report.units.created} />
            <Item label="세대(호) 갱신" value={report.units.updated} />
            <Item label="세대(호) 동 미일치" value={report.units.unmatched} warn />
          </>
        )}
        {report.names && (
          <>
            <Item label="건물명 채움" value={report.names.filled} />
            <Item label="건물명 정확 일치" value={report.names.filled_exact ?? 0} />
            <Item label="건물명 필지 기준 추정" value={report.names.filled_lot ?? 0} />
            <Item label="건물명 후보 여럿(비워 둠)" value={report.names.ambiguous ?? 0} warn />
            <Item label="건물명 미일치" value={report.names.unmatched} warn />
            <Item label="유형 단어뿐(다세대 등)" value={report.names.generic_name ?? 0} warn />
            <Item label="건물명 검색 필지" value={report.names.lots_searched ?? 0} />
            <Item label="필지 결과 있음" value={report.names.lots_with_results ?? 0} />
            <Item label="필지 건물명 1개" value={report.names.lots_with_one_name ?? 0} />
            <Item label="필지 건물명 여러 개" value={report.names.lots_with_several_names ?? 0} />
          </>
        )}
      </ul>
      {(report.unit_count_mismatch?.length ?? 0) > 0 && (
        <div data-testid="unit-count-mismatch" className="text-sm">
          <p>
            <strong>대장 세대수와 가져온 호 수가 다른 건축물</strong> (세대수는 바꾸지 않았습니다):
          </p>
          <ul className="list-disc pl-5">
            {report.unit_count_mismatch!.slice(0, 20).map((m) => (
              <li key={m.register_id}>
                {m.register_id}: 대장 세대수 {m.household_count} · 가져온 호 {m.units}
              </li>
            ))}
          </ul>
        </div>
      )}

      {report.missing_connection.length > 0 && (
        <p className="text-sm">
          <strong>누락된 연결:</strong> {report.missing_connection.map(kindName).join(", ")} — 연결을 저장·테스트한 뒤 사용 중인지 확인하세요.
        </p>
      )}
      {report.disabled_connections.length > 0 && (
        <p className="text-sm">
          <strong>중지된 연결:</strong> {report.disabled_connections.map(kindName).join(", ")}
        </p>
      )}
      {report.stopped_early && (
        <div className="text-sm">
          <p>
            <strong>조기 중단:</strong> 사용할 수 있는 연결이 모두 중지되어 도중에 멈췄습니다.
          </p>
          {reasons.length > 0 && (
            <ul className="mt-1 list-disc pl-5">
              {reasons.map(([k, v]) => (
                <li key={k}>
                  {kindName(k)}: {describeProviderError(v)}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {!report.stopped_early && reasons.length > 0 && (
        <ul className="list-disc pl-5 text-sm">
          {reasons.map(([k, v]) => (
            <li key={k}>
              {kindName(k)}: {describeProviderError(v)}
            </li>
          ))}
        </ul>
      )}
      {report.truncated.length > 0 && (
        <p className="text-sm">
          <strong>잘림:</strong> 일부 필지는 조회 결과가 너무 많아 끝까지 가져오지 못했습니다. 해당 필지는 직접 확인하세요.
        </p>
      )}
      {report.errors.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer font-medium">오류 상세 (처음 5건)</summary>
          <ul className="mt-1 space-y-0.5 text-xs">
            {report.errors.slice(0, 5).map((e, i) => (
              <li key={i} className="break-all">
                {e.pnu ?? "—"} · {kindName(e.step)} · {scrubText(e.error)}
              </li>
            ))}
          </ul>
        </details>
      )}
      <p className="text-xs text-muted-foreground">{report.recalculated ? "동의율 재계산을 마쳤습니다." : "동의율 재계산은 실행되지 않았습니다."}</p>
    </div>
  );
}
