"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/admin/ConfirmDialog";
import { CheckField, FormError, SaveStatus, TextField } from "@/components/admin/form-bits";
import { STICKY_TD, TableFrame } from "@/components/admin/list-controls";
import { TargetRateCard } from "@/components/admin/TargetRateCard";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { formatDateTime } from "@/lib/public";
import {
  OP_LABEL,
  fracText,
  invalidateAfterPolicy,
  fractionEcho,
  fractionInput,
  isHttpUrl,
  ratioText,
  settingsErrorMessage,
  usePolicies,
  type ActivePolicy,
  type LawRef,
  type PolicyRow,
} from "@/lib/settings";
import { cn } from "@/lib/utils";

export const APPROVE_CONSEQUENCE =
  "승인하면 이후 산정 결과의 공식(잠정) 동의율이 이 정책 기준으로 계산됩니다. 법령·행정기관 확인이 끝난 정책만 승인하세요.";
const REFERENCE_NOTE = "참고: 도시 및 주거환경정비법 제21조·시행령 제33조 (검토·확인 필요)";
const URL_ERROR = "http:// 또는 https:// 로 시작하는 주소만 입력할 수 있습니다.";

function LawRefs({ refs }: { refs: LawRef[] | null }) {
  if (!refs || refs.length === 0) return <>—</>;
  return (
    <ul className="space-y-0.5">
      {refs.map((r, i) => {
        if (typeof r === "string") return <li key={i}>{r}</li>;
        const label = [r.law, r.article].filter(Boolean).join(" ");
        return (
          <li key={i}>
            {r.url && isHttpUrl(r.url) ? (
              <a href={r.url} target="_blank" rel="noopener noreferrer" className="text-primary underline-offset-4 hover:underline">
                {label}
                <span className="sr-only"> (새 창)</span>
              </a>
            ) : (
              label
            )}
            {r.note && <span className="text-muted-foreground"> — {r.note}</span>}
          </li>
        );
      })}
    </ul>
  );
}

function Explanation() {
  return (
    <section aria-labelledby="pol-why" className="rounded-lg border border-border bg-surface p-4 text-sm">
      <h2 id="pol-why" className="text-base font-semibold">
        왜 동의율이 &lsquo;잠정&rsquo;인가요?
      </h2>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-muted-foreground">
        <li>승인된 정책이 없으면 공식 동의율은 &apos;잠정&apos;으로만 표시됩니다. 목표 동의율과 판정 방식(이상/초과)이 확정되지 않았기 때문에 목표 달성 여부도 판단하지 않습니다.</li>
        <li>정책을 승인해도 소유권 미확인 항목(데이터 검증 화면의 &lsquo;잠정 사유&rsquo;)이 남아 있으면 계속 잠정입니다.</li>
        <li>이 화면은 법령 내용을 제안하지 않습니다. 모든 값과 근거는 법령·행정기관 확인 후 직접 입력하세요.</li>
      </ul>
      <p className="mt-2 text-xs text-muted-foreground">{REFERENCE_NOTE}</p>
    </section>
  );
}

function Effective({ active }: { active: ActivePolicy }) {
  if (active.version === 0) {
    return (
      <section aria-labelledby="pol-eff" className="rounded-lg border border-consent-pending bg-consent-pending-soft p-4 text-sm text-consent-pending-text">
        <h2 id="pol-eff" className="text-base font-semibold">
          기본(잠정) 정책 — 승인된 정책 없음
        </h2>
        <p className="mt-1">
          목표 동의율: 없음(미정) · 공동소유 대표 동의 기준: {fracText(active.joint_rep_threshold)} · 면적 요건: {active.area_requirement_applies ? "적용" : "미적용"}
        </p>
        <p className="mt-1">프로그램 안의 임시 기준이며 저장된 정책 버전이 아닙니다. 공식 판정에 쓰이지 않습니다.</p>
      </section>
    );
  }
  return (
    <section aria-labelledby="pol-eff" className="rounded-lg border border-border bg-surface p-4 text-sm">
      <h2 id="pol-eff" className="text-base font-semibold">
        현재 적용 중인 정책: 버전 {active.version}
      </h2>
      <p className="mt-1 text-muted-foreground">
        목표 동의율 {fracText(active.target_ratio)} {OP_LABEL[active.target_op]} · 공동소유 대표 동의 기준 {fracText(active.joint_rep_threshold)} · 면적 요건{" "}
        {active.area_requirement_applies ? "적용" : "미적용"}
      </p>
    </section>
  );
}

/** Numerator / denominator inputs with a live "= xx.xx%" echo (display only). */
function FractionField({
  legend,
  num,
  den,
  onNum,
  onDen,
  error,
  hint,
}: {
  legend: string;
  num: string;
  den: string;
  onNum: (v: string) => void;
  onDen: (v: string) => void;
  error?: string;
  hint: string;
}) {
  const id = useId();
  const echo = fractionEcho(num, den);
  const desc = [`${id}-hint`, error ? `${id}-err` : null, echo ? `${id}-echo` : null].filter(Boolean).join(" ");
  const cls = "h-9 w-24 rounded-md border border-input bg-background px-2 text-sm tabular-nums";
  return (
    <fieldset className="space-y-1" aria-describedby={desc}>
      <legend className="text-sm font-medium">{legend}</legend>
      <div className="flex items-center gap-2">
        <label className="sr-only" htmlFor={`${id}-num`}>{`${legend} 분자`}</label>
        <input id={`${id}-num`} value={num} onChange={(e) => onNum(e.target.value)} inputMode="numeric" autoComplete="off" maxLength={7}
          aria-invalid={error ? true : undefined} aria-describedby={desc} className={cls} />
        <span aria-hidden="true">/</span>
        <label className="sr-only" htmlFor={`${id}-den`}>{`${legend} 분모`}</label>
        <input id={`${id}-den`} value={den} onChange={(e) => onDen(e.target.value)} inputMode="numeric" autoComplete="off" maxLength={7}
          aria-invalid={error ? true : undefined} aria-describedby={desc} className={cls} />
        <span id={`${id}-echo`} aria-live="polite" className="text-sm tabular-nums text-muted-foreground">
          {echo ?? ""}
        </span>
      </div>
      <p id={`${id}-hint`} className="text-xs text-muted-foreground">
        {hint}
      </p>
      {error && (
        <p id={`${id}-err`} role="alert" className="text-xs font-medium text-danger">
          {error}
        </p>
      )}
    </fieldset>
  );
}

interface RefDraft {
  law: string;
  article: string;
  note: string;
  url: string;
}
const emptyRef = (): RefDraft => ({ law: "", article: "", note: "", url: "" });

function PolicyForm({ onDone, onCancel }: { onDone: (msg: string) => void; onCancel: () => void }) {
  const qc = useQueryClient();
  const id = useId();
  // Exact fractions: numerator / denominator, EMPTY by default (never prefilled or suggested).
  const [ratioNum, setRatioNum] = useState("");
  const [ratioDen, setRatioDen] = useState("");
  const [op, setOp] = useState<"" | "GTE" | "GT">("");
  const [jointNum, setJointNum] = useState("");
  const [jointDen, setJointDen] = useState("");
  const [area, setArea] = useState(false);
  const [refs, setRefs] = useState<RefDraft[]>([emptyRef()]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => apiFetch<PolicyRow>("/api/admin/policies", { method: "PUT", body }),
    onSuccess: (p) => {
      invalidateAfterPolicy(qc);
      onDone(`정책 버전 ${p.version}을(를) 초안으로 저장했습니다. 승인 전에는 산정에 쓰이지 않습니다.`);
    },
    onError: (e) => setFormError(settingsErrorMessage(e)),
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const next: Record<string, string> = {};
    const target = fractionInput(ratioNum, ratioDen);
    if ("error" in target) next.ratio = `목표 동의율: ${target.error}`;
    if (!op) next.op = "목표 판정 방식(이상/초과)을 선택하세요.";
    const jointR = fractionInput(jointNum, jointDen);
    if ("error" in jointR) next.joint = `공동소유 대표 동의 기준: ${jointR.error}`;
    else if (jointR.value === null) next.joint = "공동소유 대표 동의 기준의 분자와 분모를 입력하세요.";
    const used = refs.filter((r) => r.law.trim() || r.article.trim() || r.note.trim() || r.url.trim());
    refs.forEach((r, i) => {
      const touched = r.law.trim() || r.article.trim() || r.note.trim() || r.url.trim();
      if (touched && !r.law.trim()) next[`law${i}`] = "법령명을 입력하세요.";
      if (r.url.trim() && !isHttpUrl(r.url)) next[`url${i}`] = URL_ERROR;
    });
    if (used.length === 0) next.law0 = "법령 근거를 하나 이상 입력하세요.";
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length > 0) return;
    save.mutate({
      target_ratio: "value" in target ? target.value : null,
      target_op: op,
      joint_rep_threshold: "value" in jointR ? jointR.value : null,
      area_requirement_applies: area,
      law_refs: used.map((r) => ({ law: r.law.trim(), article: r.article.trim() || null, note: r.note.trim() || null, url: r.url.trim() || null })),
      approved: false,
    });
  }

  const setRef = (i: number, k: keyof RefDraft, v: string) => setRefs(refs.map((r, j) => (j === i ? { ...r, [k]: v } : r)));

  return (
    <form aria-label="새 정책 버전" onSubmit={submit} noValidate className="space-y-4 rounded-lg border border-border bg-surface p-4">
      <h2 className="text-base font-semibold">새 정책 버전 작성</h2>
      <p className="text-sm text-muted-foreground">저장하면 승인되지 않은 새 버전(초안)이 만들어집니다. 기존 버전은 바뀌지 않습니다.</p>
      <div className="grid gap-4 md:grid-cols-2">
        <FractionField
          legend="목표 동의율"
          num={ratioNum}
          den={ratioDen}
          onNum={setRatioNum}
          onDen={setRatioDen}
          error={errors.ratio}
          hint="목표 동의율은 법령·행정기관 확인 후 분수(예: 분자 2, 분모 3)로 입력하세요. 비워 두면 초안으로만 저장되고 승인할 수 없습니다."
        />
        <fieldset className="space-y-1" aria-describedby={errors.op ? `${id}-op-err` : undefined}>
          <legend className="text-sm font-medium">목표 판정 방식</legend>
          <div className="flex gap-4">
            {(["GTE", "GT"] as const).map((v) => (
              <label key={v} className="flex items-center gap-2 text-sm">
                <input type="radio" name={`${id}-op`} value={v} checked={op === v} onChange={() => setOp(v)} className="h-4 w-4" />
                {OP_LABEL[v]}
              </label>
            ))}
          </div>
          {errors.op && (
            <p id={`${id}-op-err`} role="alert" className="text-xs font-medium text-danger">
              {errors.op}
            </p>
          )}
        </fieldset>
        <FractionField
          legend="공동소유 대표 동의 기준"
          num={jointNum}
          den={jointDen}
          onNum={setJointNum}
          onDen={setJointDen}
          error={errors.joint}
          hint="공동소유 세대에서 대표 동의로 인정하는 공유자 동의 비율을 분수로 입력하세요 (법령 확인 필요)."
        />
        <div className="pt-6">
          <CheckField
            label="면적 요건 적용"
            checked={area}
            onChange={setArea}
            hint="토지면적 요건을 함께 판정할 때만 선택하세요. 면적 기준 판정은 아직 구현되지 않아(2단계) 이 항목을 선택한 정책은 초안으로만 저장되고 승인할 수 없습니다."
          />
        </div>
      </div>

      <fieldset className="space-y-3">
        <legend className="text-sm font-medium">법령 근거</legend>
        {refs.map((r, i) => (
          <div key={i} className="grid gap-2 rounded-md border border-border p-3 md:grid-cols-4">
            <TextField label={`법령명 ${i + 1}`} value={r.law} onChange={(v) => setRef(i, "law", v)} error={errors[`law${i}`]} maxLength={200} />
            <TextField label={`조항 ${i + 1}`} value={r.article} onChange={(v) => setRef(i, "article", v)} maxLength={100} />
            <TextField label={`비고 ${i + 1}`} value={r.note} onChange={(v) => setRef(i, "note", v)} maxLength={500} />
            <TextField label={`출처 URL ${i + 1}`} value={r.url} onChange={(v) => setRef(i, "url", v)} error={errors[`url${i}`]} type="url" inputMode="url" maxLength={500} autoComplete="off" />
            {refs.length > 1 && (
              <div className="md:col-span-4">
                <Button type="button" variant="ghost" size="sm" onClick={() => setRefs(refs.filter((_, j) => j !== i))}>
                  근거 {i + 1} 삭제
                </Button>
              </div>
            )}
          </div>
        ))}
        {refs.length < 50 && (
          <Button type="button" variant="outline" size="sm" onClick={() => setRefs([...refs, emptyRef()])}>
            근거 추가
          </Button>
        )}
      </fieldset>

      {formError && <FormError>{formError}</FormError>}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onCancel}>
          취소
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? "저장 중…" : "초안으로 저장"}
        </Button>
      </div>
    </form>
  );
}

export function PoliciesPanel() {
  const qc = useQueryClient();
  const q = usePolicies();
  const [editing, setEditing] = useState(false);
  const [status, setStatus] = useState("");
  const [approving, setApproving] = useState<PolicyRow | null>(null);
  const [approveError, setApproveError] = useState<string | null>(null);

  const approve = useMutation({
    mutationFn: (v: number) => apiFetch<PolicyRow>(`/api/admin/policies/${v}/approve`, { method: "POST" }),
    onSuccess: (p) => {
      invalidateAfterPolicy(qc);
      const msg = `정책 버전 ${p.version}을(를) 승인했습니다. 산정 결과를 다시 계산했습니다.`;
      setApproving(null);
      setStatus(msg);
      toast.success(msg);
    },
    onError: (e) => setApproveError(settingsErrorMessage(e)),
  });

  if (q.isLoading) return <Skeleton className="h-48 w-full" />;
  if (q.error)
    return (
      <p role="alert" className="text-sm font-medium text-danger">
        {settingsErrorMessage(q.error)}
      </p>
    );
  const data = q.data!;
  const active = data.active;

  return (
    <div className="space-y-4">
      <TargetRateCard data={data} />
      <Effective active={active} />
      <Explanation />
      <SaveStatus message={status} />

      {editing ? (
        <PolicyForm
          onCancel={() => setEditing(false)}
          onDone={(msg) => {
            setEditing(false);
            setStatus(msg);
            toast.success(msg);
          }}
        />
      ) : (
        <Button type="button" onClick={() => setEditing(true)}>
          새 정책 버전 작성
        </Button>
      )}

      {data.items.length === 0 ? (
        <p className="rounded-md border border-border bg-surface p-6 text-center text-sm text-muted-foreground">저장된 정책 버전이 없습니다.</p>
      ) : (
        <TableFrame label="정책 버전 표">
          <table aria-label="정책 버전 목록" className="w-full min-w-[60rem] text-left text-sm">
            <thead className="bg-muted text-xs">
              <tr>
                <th scope="col" className="sticky left-0 z-10 bg-muted px-3 py-2 font-medium">
                  버전
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  상태
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  목표 동의율
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  공동소유 기준
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  면적 요건
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  법령 근거
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  승인
                </th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((p) => {
                const effective = p.approved && active.approved && p.version === active.version;
                return (
                  <tr key={p.version} className={cn("border-t border-border align-top", effective && "bg-consent-agree-soft")}>
                    <th scope="row" className={cn("px-3 py-2 text-left font-semibold", STICKY_TD, effective && "bg-consent-agree-soft")}>
                      {p.version}
                    </th>
                    <td className="px-3 py-2">
                      <span className={cn("inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold", p.approved ? "bg-consent-agree-soft text-consent-agree-text" : "bg-muted")}>
                        {p.approved ? "승인됨" : "초안(미승인)"}
                      </span>
                      {effective && <span className="ml-1 inline-block rounded-full bg-primary px-2.5 py-0.5 text-xs font-semibold text-primary-foreground">현재 적용</span>}
                    </td>
                    <td className="px-3 py-2 tabular-nums">
                      {ratioText(p.target_ratio)} {p.target_ratio != null ? OP_LABEL[p.target_op] : ""}
                      {p.interim_target_ratio && (
                        <span className="block text-xs text-muted-foreground">
                          1차 {ratioText(p.interim_target_ratio)} {OP_LABEL[p.target_op]}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2 tabular-nums">{ratioText(p.joint_rep_threshold)}</td>
                    <td className="px-3 py-2">{p.area_requirement_applies ? "적용" : "미적용"}</td>
                    <td className="px-3 py-2">
                      <LawRefs refs={p.law_refs} />
                    </td>
                    <td className="px-3 py-2">
                      {p.approved ? (
                        <span>
                          {p.approved_by_email ?? "—"}
                          <br />
                          <span className="text-xs text-muted-foreground">{formatDateTime(p.approved_at)}</span>
                        </span>
                      ) : (
                        <div className="space-y-1">
                          <Button
                            type="button"
                            size="sm"
                            aria-label={`버전 ${p.version} 승인`}
                            disabled={p.target_ratio == null || p.area_requirement_applies}
                            onClick={() => {
                              setApproveError(null);
                              setApproving(p);
                            }}
                          >
                            승인
                          </Button>
                          {p.target_ratio == null && <p className="text-xs text-muted-foreground">목표 동의율이 없어 승인할 수 없습니다.</p>}
                          {p.area_requirement_applies && (
                            <p className="text-xs text-muted-foreground">면적 요건 판정이 아직 구현되지 않아 승인할 수 없습니다.</p>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </TableFrame>
      )}

      <ConfirmDialog
        open={approving !== null}
        title={`정책 버전 ${approving?.version ?? ""}을(를) 승인할까요?`}
        confirmLabel="승인 확인"
        busy={approve.isPending}
        error={approveError}
        onClose={() => setApproving(null)}
        onConfirm={() => {
          // backend refuses a null ratio too (422); never send it
          if (approving && approving.target_ratio != null) approve.mutate(approving.version);
        }}
      >
        <p>{APPROVE_CONSEQUENCE}</p>
        {approving && (
          <p>
            목표 동의율 {ratioText(approving.target_ratio)} {OP_LABEL[approving.target_op]} · 공동소유 기준 {ratioText(approving.joint_rep_threshold)} · 면적 요건{" "}
            {approving.area_requirement_applies ? "적용" : "미적용"}
          </p>
        )}
      </ConfirmDialog>
    </div>
  );
}
