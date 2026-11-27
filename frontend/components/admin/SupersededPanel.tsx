"use client";

import { IntentLabel } from "@/components/admin/IntentSelect";
import { shortId, useSuperseded } from "@/lib/consents";
import { formatDateTime } from "@/lib/public";

/** Read-only list of consent targets that ownership changes merged into or replaced by others. */
export function SupersededPanel() {
  const q = useSuperseded();
  const items = q.data?.items ?? [];
  const reactivated = q.data?.reactivated ?? [];
  return (
    <section aria-labelledby="superseded-title" className="space-y-3">
      {reactivated.length > 0 && (
        <div data-testid="reactivated" className="space-y-2 rounded-lg border border-consent-pending bg-consent-pending-soft p-4">
          <h2 className="text-base font-semibold text-consent-pending-text">다시 활성화된 대상 — 예전 동의 상태 확인 필요</h2>
          <p className="text-sm">
            소유 정보가 다시 생겨 아래 대상이 예전 동의 상태({reactivated.length}건)를 그대로 가진 채 산정에 돌아왔습니다. 그 사이 사정이 바뀌었을 수
            있으니 동의 상태와 동의서 검증을 다시 확인하세요.
          </p>
          <ul className="list-disc pl-5 text-sm">
            {reactivated.map((r) => (
              <li key={r.voter_id}>
                {r.owner_display_name || `대상 ${shortId(r.voter_id)}`} · <IntentLabel intent={r.intent} />
                {r.document_verified ? " · 동의서 검증됨" : ""}
              </li>
            ))}
          </ul>
        </div>
      )}
      <h2 id="superseded-title" className="text-lg font-semibold">
        재검토 필요 (대체된 대상)
      </h2>
      <p className="text-sm text-muted-foreground">
        소유자 또는 소유 관계가 바뀌어 아래 동의 대상은 다른 대상과 병합되거나 대체되었습니다. 예전에 입력한 동의 상태는 새 대상에 자동으로 옮겨지지
        않으므로, 새 대상의 동의 상태를 다시 확인해 입력해 주세요. 이 목록은 읽기 전용입니다.
      </p>
      {q.isLoading ? (
        <p>불러오는 중…</p>
      ) : q.isError ? (
        <p role="alert" className="text-danger">
          목록을 불러오지 못했습니다.
        </p>
      ) : items.length === 0 ? (
        <p className="rounded-md border border-border bg-surface p-4 text-sm">재검토가 필요한 대체된 대상이 없습니다.</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full min-w-[60rem] border-collapse text-sm">
            <caption className="sr-only">대체된 동의 대상 목록 (읽기 전용)</caption>
            <thead>
              <tr className="bg-muted text-left">
                {["소유자", "법적 동의 대상 식별번호", "지번", "건축물명", "기존 동의 상태", "확인일", "최종 수정", "대체한 대상"].map((h) => (
                  <th key={h} scope="col" className="whitespace-nowrap border-b border-border px-3 py-2 font-semibold">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.voter_id} className="border-b border-border last:border-0">
                  <th scope="row" className="px-3 py-2 text-left font-medium">
                    {r.owner_display_name || `대상 ${shortId(r.voter_id)}`}
                  </th>
                  <td className="px-3 py-2">
                    <code title={r.voter_id} className="text-xs">
                      {shortId(r.voter_id)}
                    </code>
                  </td>
                  <td className="px-3 py-2">{r.jibun ?? "—"}</td>
                  <td className="px-3 py-2">{r.building_name ?? "—"}</td>
                  <td className="px-3 py-2">
                    <IntentLabel intent={r.intent} />
                  </td>
                  <td className="px-3 py-2">{r.confirmed_on ?? "—"}</td>
                  <td className="px-3 py-2">{formatDateTime(r.updated_at)}</td>
                  <td className="px-3 py-2">
                    {r.superseded_by && r.superseded_by.length > 0 ? (
                      r.superseded_by.map((id) => (
                        <code key={id} title={id} className="mr-1 text-xs">
                          {shortId(id)}
                        </code>
                      ))
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
