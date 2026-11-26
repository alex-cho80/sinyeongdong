"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { ImportWizard } from "@/components/admin/ImportWizard";
import { canSeeContact } from "@/lib/assets";
import { IMPORT_SPECS, columnsFor, sampleCsv, sampleCsvHref, visibleKinds, type ImportKind } from "@/lib/importSpec";
import { invalidateAfterPeopleChange } from "@/lib/people";
import { useSession } from "@/lib/session";
import { invalidateAssets } from "@/lib/assets";
import { cn } from "@/lib/utils";

export const NUMERIC_WARNING =
  "엑셀에서 식별번호·전화번호 열(PNU, 대장 번호, owner_key, 연락처 등)을 숫자 서식으로 두면 앞자리 0과 뒤쪽 자릿수가 사라집니다. 해당 열은 반드시 '텍스트' 서식으로 만든 뒤 입력하세요. 숫자 셀로 들어온 식별번호는 오류 행으로 처리됩니다.";

/** 가져오기: one tab per kind, the column guide from the backend SPEC, a header-only sample CSV and the ImportWizard. */
export function ImportsView() {
  const { user } = useSession();
  const qc = useQueryClient();
  const isAdmin = canSeeContact(user);
  const kinds = visibleKinds(isAdmin);
  const asked = useSearchParams().get("kind") as ImportKind | null;
  const [picked, setPicked] = useState<ImportKind | null>(null);
  const kind: ImportKind = [picked, asked].find((k): k is ImportKind => !!k && kinds.includes(k)) ?? "parcels";
  const spec = IMPORT_SPECS[kind];
  const cols = columnsFor(kind, isAdmin);
  const hiddenCols = IMPORT_SPECS[kind].columns.filter((c) => c.adminOnly && !isAdmin);

  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-semibold">가져오기</h1>
      <p className="text-sm text-muted-foreground">엑셀(.xlsx)이나 CSV로 자료를 올립니다. 올리면 먼저 미리보기가 만들어지고, 관리자가 승인해야 반영됩니다.</p>

      <div role="tablist" aria-label="가져올 자료 종류" className="flex flex-wrap gap-1 border-b border-border">
        {kinds.map((k) => (
          <button
            key={k}
            role="tab"
            type="button"
            id={`imp-tab-${k}`}
            aria-selected={kind === k}
            aria-controls="imp-panel"
            onClick={() => setPicked(k)}
            className={cn("-mb-px border-b-2 px-4 py-2 text-sm font-medium", kind === k ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground")}
          >
            {IMPORT_SPECS[k].label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id="imp-panel" aria-labelledby={`imp-tab-${kind}`} className="space-y-5">
        <section aria-labelledby="imp-cols" className="space-y-3 rounded-lg border border-border bg-surface p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="imp-cols" className="text-base font-semibold">
              필수 컬럼 안내 · {spec.label}
            </h2>
            <a
              href={sampleCsvHref(kind, isAdmin)}
              download={`sample-${kind}.csv`}
              className="text-sm font-medium text-primary underline-offset-4 hover:underline"
              title={`머리글만 있는 빈 양식: ${sampleCsv(kind, isAdmin).trim()}`}
            >
              샘플 CSV 받기
            </a>
          </div>
          <p className="text-sm text-muted-foreground">{spec.summary}</p>
          <p role="note" className="rounded-md bg-consent-pending-soft px-3 py-2 text-sm text-consent-pending-text">
            {NUMERIC_WARNING}
          </p>
          <div className="overflow-x-auto">
            <table aria-label={`${spec.label} 컬럼 목록`} className="w-full min-w-[36rem] text-left text-sm">
              <thead className="bg-muted text-xs">
                <tr>
                  {["컬럼", "필수 여부", "입력 형식", "설명"].map((h) => (
                    <th key={h} scope="col" className="px-3 py-2 font-medium">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {cols.map((c) => (
                  <tr key={c.name} className="border-t border-border align-top">
                    <th scope="row" className="px-3 py-2 text-left font-mono text-xs font-medium">
                      {c.name}
                    </th>
                    <td className="px-3 py-2">
                      <span className={c.required ? "font-semibold text-consent-disagree-text" : "text-muted-foreground"}>{c.required ? "필수" : "선택"}</span>
                    </td>
                    <td className="px-3 py-2">{c.type}</td>
                    <td className="px-3 py-2 text-xs text-muted-foreground">{c.note ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {hiddenCols.length > 0 && <p className="text-xs text-muted-foreground">연락처(contact) 열은 관리자만 사용할 수 있습니다. 이 열이 파일에 있어도 현재 권한으로는 처리되지 않습니다.</p>}
          {user && !isAdmin && <p className="text-xs text-muted-foreground">미리보기까지는 올릴 수 있고, 승인·되돌리기는 관리자만 할 수 있습니다.</p>}
        </section>

        <section aria-labelledby="imp-run" className="space-y-2">
          <h2 id="imp-run" className="text-base font-semibold">
            파일 올리기
          </h2>
          <ImportWizard
            key={kind}
            kind={kind}
            label={spec.label}
            columns={cols.map((c) => c.name)}
            onDone={() => {
              invalidateAssets(qc);
              if (kind !== "parcels" && kind !== "buildings") invalidateAfterPeopleChange(qc);
            }}
          />
        </section>
      </div>
    </div>
  );
}
