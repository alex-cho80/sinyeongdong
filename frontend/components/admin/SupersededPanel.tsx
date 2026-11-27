"use client";

import { IntentLabel } from "@/components/admin/IntentSelect";
import { shortId, useSuperseded } from "@/lib/consents";
import { formatDateTime } from "@/lib/public";

/**
 * (0012) Read-only list of LEGACY consent records (entered per mixed voter unit before per-owner
 * consent) that were not carried over — mostly 공유 units, where who agreed is unknown. Re-enter each
 * co-owner's own consent in the 건물 / 토지 tabs; the records stay as they are.
 */
export function SupersededPanel() {
  const q = useSuperseded();
  const items = q.data?.items ?? [];
  return (
    <section aria-labelledby="superseded-title" className="space-y-3">
      <h2 id="superseded-title" className="text-lg font-semibold">
        재입력 필요 (이전 방식 기록)
      </h2>
      <p className="text-sm text-muted-foreground">
        소유자별 입력으로 바뀌기 전에 동의 대상 단위로 입력된 기록 중 소유자별로 옮기지 못한 것입니다(공유 대상은 누가 동의했는지 알 수 없어 자동으로
        옮기지 않음). 해당 소유자 각자의 동의를 건물·토지 탭에서 다시 입력하세요. 이 목록은 읽기 전용이며 기록은 지우지 않습니다.
      </p>
      {q.isLoading ? (
        <p>불러오는 중…</p>
      ) : q.isError ? (
        <p role="alert" className="text-danger">
          목록을 불러오지 못했습니다.
        </p>
      ) : items.length === 0 ? (
        <p className="rounded-md border border-border bg-surface p-4 text-sm">다시 입력할 이전 방식 기록이 없습니다.</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full min-w-[60rem] border-collapse text-sm">
            <caption className="sr-only">이전 방식 동의 기록 목록 (읽기 전용)</caption>
            <thead>
              <tr className="bg-muted text-left">
                {["소유자", "이전 식별번호", "지번", "건축물명", "기존 동의 상태", "공유자 동의 수", "최종 수정", "현재 동의 대상"].map((h) => (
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
                  <td className="px-3 py-2 tabular-nums">
                    {r.joint_agree_count !== null && r.joint_total_count !== null ? `${r.joint_agree_count}/${r.joint_total_count}` : "—"}
                    {r.owner_count > 1 && <span className="ml-1 text-xs text-muted-foreground">(소유자 {r.owner_count}명)</span>}
                  </td>
                  <td className="px-3 py-2">{formatDateTime(r.updated_at)}</td>
                  <td className="px-3 py-2">
                    {r.superseded_by && r.superseded_by.length > 0
                      ? r.superseded_by.map((id) => (
                          <code key={id} title={id} className="mr-1 text-xs">
                            {shortId(id)}
                          </code>
                        ))
                      : "—"}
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
