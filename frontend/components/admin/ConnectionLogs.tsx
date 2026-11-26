"use client";

import { Fragment, useState } from "react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useSyncLogs, scrubText } from "@/lib/connections";
import { errorMessage } from "@/lib/errors";
import { formatDateTime } from "@/lib/public";

const num = (v: unknown) => (typeof v === "number" ? v : "—");

/** Latest 50 sync logs of one connection (the backend caps the list). Error text is scrubbed server-side. */
export function ConnectionLogs({ connectionId }: { connectionId: string }) {
  const q = useSyncLogs(connectionId, true);
  const [open, setOpen] = useState<string | null>(null);

  if (q.isLoading) return <Skeleton className="h-16 w-full" />;
  if (q.error)
    return (
      <p role="alert" className="text-sm text-danger">
        {errorMessage(q.error)}
      </p>
    );
  const logs = q.data ?? [];
  if (logs.length === 0) return <p className="text-sm text-muted-foreground">아직 동기화 기록이 없습니다.</p>;

  return (
    <div className="overflow-x-auto">
      <table aria-label="동기화 로그" className="w-full min-w-[40rem] text-left text-sm">
        <thead>
          <tr className="border-b border-border text-xs text-muted-foreground">
            {["시작", "종료", "결과", "수집", "신규", "수정", "변경 없음", "충돌", "오류"].map((h) => (
              <th key={h} scope="col" className="px-2 py-1.5 font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {logs.map((l) => {
            const samples = l.diff?.samples ?? [];
            return (
              <Fragment key={l.id}>
                <tr className="border-b border-border align-top">
                  <td className="px-2 py-1.5">{formatDateTime(l.started_at)}</td>
                  <td className="px-2 py-1.5">{l.finished_at ? formatDateTime(l.finished_at) : "—"}</td>
                  <td className="px-2 py-1.5 font-medium">{l.ok === null ? "진행 중" : l.ok ? "성공" : "실패"}</td>
                  <td className="px-2 py-1.5 tabular-nums">{l.fetched}</td>
                  <td className="px-2 py-1.5 tabular-nums">{num(l.diff?.created)}</td>
                  <td className="px-2 py-1.5 tabular-nums">{num(l.diff?.updated)}</td>
                  <td className="px-2 py-1.5 tabular-nums">{num(l.diff?.unchanged)}</td>
                  <td className="px-2 py-1.5 tabular-nums">{num(l.diff?.conflicts)}</td>
                  <td className="px-2 py-1.5">
                    {l.error ? <span className="break-words">{scrubText(l.error)}</span> : "—"}
                    {samples.length > 0 && (
                      <Button
                        type="button"
                        variant="link"
                        size="sm"
                        className="h-auto px-1 py-0"
                        aria-expanded={open === l.id}
                        onClick={() => setOpen(open === l.id ? null : l.id)}
                      >
                        변경 샘플 보기
                      </Button>
                    )}
                  </td>
                </tr>
                {open === l.id && (
                  <tr className="border-b border-border bg-muted/40">
                    <td colSpan={9} className="px-2 py-2">
                      <ul className="space-y-0.5 text-xs">
                        {samples.map((s, i) => (
                          <li key={i}>
                            {s.kind} · {s.key} · {s.change}
                            {s.fields && s.fields.length > 0 ? ` (${s.fields.join(", ")})` : ""}
                          </li>
                        ))}
                      </ul>
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
