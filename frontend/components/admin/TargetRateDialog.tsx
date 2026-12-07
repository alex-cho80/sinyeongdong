"use client";

/**
 * 목표 동의율 설정/수정 (item N): a guided form that always saves a NEW policy version.
 *
 * - Nothing is suggested: every field starts empty unless the user explicitly starts from one
 *   of their own earlier versions (labelled '이전 버전 값'); the change reason is never prefilled.
 * - The target is an exact fraction; the % shortcut converts whole percentages only.
 * - (0017) Section 1 also holds the optional 1차 목표(건물): an interim target strictly below the final
 *   (2차) one, same 이상/초과. Left empty, the policy has no interim target (the screens show one target).
 * - Sections are a flat list of numbered <FormSection>s. (0012) Section 5 is the 토지 동의율
 *   (land owners, COUNT based — not an area rule): an optional target with its own 이상/초과 and
 *   the co-owner switch. Left empty, the land rate simply has no target (and stays 잠정).
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { TriangleAlert } from "lucide-react";
import { useId, useMemo, useState, type ReactNode } from "react";
import { ConfirmDialog } from "@/components/admin/ConfirmDialog";
import { FormError, TextField } from "@/components/admin/form-bits";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ApiError, apiFetch } from "@/lib/api";
import { hasRole, useSession } from "@/lib/session";
import {
  POLICIES_KEY,
  fractionInput,
  invalidateAfterPolicy,
  isHttpUrl,
  settingsErrorMessage,
  type LawRef,
  type PoliciesResponse,
  type PolicyRow,
} from "@/lib/settings";
import {
  COOWNER_WORD,
  LAND_LOTS_CHECKBOX,
  LAND_LOTS_WORD,
  PUBLIC_OWNERS_CHECKBOX,
  PUBLIC_OWNERS_WORD,
  OP_WORD,
  TARGET_APPROVE_CONSEQUENCE,
  lawRefText,
  parseFrac,
  percentEcho,
  interimError,
  percentToFraction,
  rowInterimTarget,
  rowLandTarget,
  ruleExample,
  targetState,
  targetText,
  type Op,
} from "@/lib/targetRate";
import { cn } from "@/lib/utils";

export const REASON_MAX = 500;
const URL_ERROR = "http:// 또는 https:// 로 시작하는 주소만 입력할 수 있습니다.";
const AREA_BLOCKED =
  "면적 기준 동의율은 아직 구현되지 않아 이 설정은 승인할 수 없습니다(초안으로만 저장됩니다). 토지는 별도로 동의율을 계산해야 하므로 '토지 면적 동의율' 항목은 이후 추가됩니다.";

interface RefDraft {
  law: string;
  article: string;
  note: string;
  url: string;
}
interface Draft {
  tNum: string;
  tDen: string;
  op: "" | Op;
  /** (0017) optional interim (1차) 건물 target (both empty = none); strictly below the final target */
  iNum: string;
  iDen: string;
  jNum: string;
  jDen: string;
  area: "" | "yes" | "no";
  /** (0012) 토지 동의율 target: optional (both empty = no land target) */
  lNum: string;
  lDen: string;
  lOp: "" | Op;
  /** (0012) "no" = statute (공유자 1인), "yes" = each co-owner counts; "" = not chosen yet
   *  (never preselected: the user picks it, like every other legal parameter) */
  each: "" | "no" | "yes";
  /** (0013) false (default, the user's rule) = only parcels without a building; never preselected
   *  true — ticking it is an explicit legal choice */
  lots: boolean;
  /** (0014) exclude 국·공유지 소유자 — off by default (statute), never preselected */
  pubEx: boolean;
  refs: RefDraft[];
  reason: string;
}

const emptyRef = (): RefDraft => ({ law: "", article: "", note: "", url: "" });
const EMPTY: Draft = {
  tNum: "", tDen: "", op: "", iNum: "", iDen: "", jNum: "", jDen: "", area: "", lNum: "", lDen: "", lOp: "", each: "", lots: false, pubEx: false,
  refs: [emptyRef()], reason: "",
};

function toRef(r: LawRef): RefDraft {
  if (typeof r === "string") return { ...emptyRef(), law: r };
  return { law: r.law ?? "", article: r.article ?? "", note: r.note ?? "", url: r.url ?? "" };
}

/** Values of one of the user's own earlier versions (the reason is never copied). */
function draftFrom(row: PolicyRow | null): Draft {
  if (!row) return { ...EMPTY, refs: [emptyRef()] };
  const t = parseFrac(row.target_ratio);
  const j = parseFrac(row.joint_rep_threshold);
  const l = parseFrac(row.land_target_ratio ?? null);
  const i = parseFrac(row.interim_target_ratio ?? null);
  return {
    iNum: i ? String(i.num) : "",
    iDen: i ? String(i.den) : "",
    lNum: l ? String(l.num) : "",
    lDen: l ? String(l.den) : "",
    lOp: l && row.land_target_op ? row.land_target_op : "",
    each: row.land_count_each_coowner ? "yes" : "no",
    lots: row.land_include_building_lots === true,
    pubEx: row.exclude_public_owners === true,
    tNum: t ? String(t.num) : "",
    tDen: t ? String(t.den) : "",
    op: row.target_op,
    jNum: j ? String(j.num) : "",
    jDen: j ? String(j.den) : "",
    area: row.area_requirement_applies ? "yes" : "no",
    refs: row.law_refs && row.law_refs.length > 0 ? row.law_refs.map(toRef) : [emptyRef()],
    reason: "",
  };
}

const usedRefs = (refs: RefDraft[]) => refs.filter((r) => r.law.trim() || r.article.trim() || r.note.trim() || r.url.trim());

function validate(d: Draft): Record<string, string> {
  const e: Record<string, string> = {};
  const t = fractionInput(d.tNum, d.tDen);
  if ("error" in t) e.target = t.error;
  else if (t.value === null) e.target = "목표 동의율의 분자와 분모를 입력하세요.";
  if (!d.op) e.op = "판정 방식(이상/초과)을 선택하세요.";
  const ie = interimError(d.iNum, d.iDen, "value" in t && t.value ? parseFrac(t.value) : null);
  if (ie) e.interim = ie;
  const j = fractionInput(d.jNum, d.jDen);
  if ("error" in j) e.joint = j.error;
  else if (j.value === null) e.joint = "공유 대표 기준의 분자와 분모를 입력하세요.";
  if (!d.area) e.area = "면적 요건을 적용하는지 선택하세요.";
  const l = fractionInput(d.lNum, d.lDen);
  if ("error" in l) e.land = l.error;
  else if (l.value !== null && !d.lOp) e.landOp = "토지 동의율의 판정 방식(이상/초과)을 선택하세요.";
  else if (l.value === null && d.lOp) e.land = "토지 목표 동의율의 분자와 분모를 입력하거나 판정 방식 선택을 지우세요.";
  if (!d.each) e.each = "토지 공유자 산정 방식을 선택하세요.";
  d.refs.forEach((r, i) => {
    const touched = r.law.trim() || r.article.trim() || r.note.trim() || r.url.trim();
    if (touched && !r.law.trim()) e[`law${i}`] = "법령명을 입력하세요.";
    if (r.url.trim() && !isHttpUrl(r.url)) e[`url${i}`] = URL_ERROR;
  });
  if (usedRefs(d.refs).length === 0) e.law0 = "법령 근거를 하나 이상 입력하세요.";
  const reason = d.reason.trim();
  if (!reason) e.reason = "변경 사유를 입력하세요.";
  else if (reason.length > REASON_MAX) e.reason = `변경 사유는 ${REASON_MAX}자 이하로 입력하세요.`;
  return e;
}

function FormSection({ n, title, children, describe }: { n: number; title: string; children: ReactNode; describe?: string }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="space-y-2 border-t border-border pt-4 first:border-t-0 first:pt-0">
      <h3 id={id} className="flex items-baseline gap-2 text-base font-semibold">
        <span aria-hidden="true" className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-pub-accentSoft text-xs font-bold text-pub-accent">
          {n}
        </span>
        {title}
      </h3>
      {describe && <p className="text-sm text-muted-foreground">{describe}</p>}
      {children}
    </section>
  );
}

function FracInputs({
  label,
  num,
  den,
  onNum,
  onDen,
  error,
}: {
  label: string;
  num: string;
  den: string;
  onNum: (v: string) => void;
  onDen: (v: string) => void;
  error?: string;
}) {
  const id = useId();
  const echo = percentEcho(num, den);
  const desc = [error ? `${id}-err` : null, `${id}-echo`].filter(Boolean).join(" ");
  const cls = "h-11 w-24 rounded-md border border-input bg-background px-3 text-base tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <label className="sr-only" htmlFor={`${id}-n`}>{`${label} 분자`}</label>
        <input id={`${id}-n`} value={num} onChange={(e) => onNum(e.target.value)} inputMode="numeric" autoComplete="off" maxLength={7}
          aria-invalid={error ? true : undefined} aria-describedby={desc} className={cls} />
        <span aria-hidden="true" className="text-lg text-muted-foreground">/</span>
        <label className="sr-only" htmlFor={`${id}-d`}>{`${label} 분모`}</label>
        <input id={`${id}-d`} value={den} onChange={(e) => onDen(e.target.value)} inputMode="numeric" autoComplete="off" maxLength={7}
          aria-invalid={error ? true : undefined} aria-describedby={desc} className={cls} />
        <output id={`${id}-echo`} aria-live="polite" className="min-w-20 text-lg font-semibold tabular-nums text-pub-ink">
          {echo ?? ""}
        </output>
      </div>
      {error && (
        <p id={`${id}-err`} role="alert" className="text-sm font-medium text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

function FieldError({ id, children }: { id?: string; children?: string }) {
  if (!children) return null;
  return (
    <p id={id} role="alert" className="text-sm font-medium text-danger">
      {children}
    </p>
  );
}

interface DiffRow {
  label: string;
  before: string;
  after: string;
}

function diffRows(d: Draft, approved: PolicyRow): DiffRow[] {
  const t = fractionInput(d.tNum, d.tDen);
  const tf = "value" in t && t.value ? parseFrac(t.value) : null;
  const j = fractionInput(d.jNum, d.jDen);
  const before = parseFrac(approved.target_ratio);
  const refsNow = usedRefs(d.refs).map((r) => lawRefText({ law: r.law.trim(), article: r.article.trim() || null, note: r.note.trim() || null, url: null }));
  return [
    {
      label: "목표 동의율",
      before: before ? targetText(before, approved.target_op) : "미정",
      after: tf && d.op ? targetText(tf, d.op) : tf ? `${tf.num}/${tf.den} (판정 방식 미선택)` : "입력 전",
    },
    { label: "1차 목표 (건물)", before: rowInterimTarget(approved), after: interimAfter(d) },
    { label: "공유 대표 기준", before: approved.joint_rep_threshold, after: "value" in j && j.value ? j.value : "입력 전" },
    { label: "면적 요건", before: approved.area_requirement_applies ? "적용" : "적용하지 않음", after: d.area === "yes" ? "적용" : d.area === "no" ? "적용하지 않음" : "선택 전" },
    { label: "토지 동의율 목표", before: rowLandTarget(approved), after: landAfter(d) },
    { label: "국·공유지 소유자", before: PUBLIC_OWNERS_WORD[approved.exclude_public_owners ? "true" : "false"], after: PUBLIC_OWNERS_WORD[d.pubEx ? "true" : "false"] },
    { label: "토지 동의율 대상 필지", before: LAND_LOTS_WORD[approved.land_include_building_lots ? "true" : "false"], after: LAND_LOTS_WORD[d.lots ? "true" : "false"] },
    { label: "토지 공유자 산정", before: COOWNER_WORD[approved.land_count_each_coowner ? "true" : "false"], after: d.each ? COOWNER_WORD[d.each === "yes" ? "true" : "false"] : "선택 전" },
    { label: "법령 근거", before: (approved.law_refs ?? []).map(lawRefText).join(" · ") || "—", after: refsNow.join(" · ") || "입력 전" },
  ];
}

function interimAfter(d: Draft): string {
  const r = fractionInput(d.iNum, d.iDen);
  const f = "value" in r && r.value ? parseFrac(r.value) : null;
  if (!f) return "미설정";
  return d.op ? targetText(f, d.op) : `${f.num}/${f.den} (판정 방식 미선택)`;
}

function landAfter(d: Draft): string {
  const l = fractionInput(d.lNum, d.lDen);
  const lf = "value" in l && l.value ? parseFrac(l.value) : null;
  if (!lf) return "미설정";
  return d.lOp ? targetText(lf, d.lOp) : `${lf.num}/${lf.den} (판정 방식 미선택)`;
}

function Diff({ rows, version }: { rows: DiffRow[]; version: number }) {
  const changed = rows.filter((r) => r.before !== r.after).length;
  return (
    <section aria-labelledby="tr-diff" data-testid="target-diff" className="rounded-lg border border-border bg-pub-bg p-3">
      <h3 id="tr-diff" className="text-sm font-semibold">
        현재 승인된 값(버전 {version})과 비교 — {changed === 0 ? "바뀐 항목 없음" : `${changed}개 항목 변경`}
      </h3>
      <div className="mt-2 overflow-x-auto">
        <table aria-label="승인된 값과 비교" className="w-full min-w-[32rem] text-left text-sm">
          <thead className="text-xs text-muted-foreground">
            <tr>
              <th scope="col" className="py-1 pr-3 font-medium">항목</th>
              <th scope="col" className="py-1 pr-3 font-medium">승인된 값</th>
              <th scope="col" className="py-1 font-medium">새 값</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const diff = r.before !== r.after;
              return (
                <tr key={r.label} data-changed={diff ? "true" : "false"} className={cn("border-t border-border align-top", diff && "bg-consent-pending-soft")}>
                  <th scope="row" className="py-1.5 pr-3 font-medium">
                    {r.label}
                    {diff && <span className="ml-1 rounded-full bg-consent-pending-text px-1.5 py-0.5 text-[11px] font-semibold text-white">변경</span>}
                  </th>
                  <td className="py-1.5 pr-3 text-muted-foreground">{r.before}</td>
                  <td className={cn("py-1.5", diff && "font-semibold text-consent-pending-text")}>{r.after}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export interface TargetSaved {
  row: PolicyRow;
  /** the version that was effective before this save (null = none) */
  previous: PolicyRow | null;
}

export function TargetRateDialog({
  data,
  initialSource,
  onClose,
  onSaved,
}: {
  data: PoliciesResponse;
  /** version to start from (explicit '이전 버전 값'); null = empty form */
  initialSource: number | null;
  onClose: () => void;
  onSaved: (s: TargetSaved) => void;
}) {
  const qc = useQueryClient();
  const { user } = useSession();
  const canApprove = hasRole(user, "SUPER_ADMIN");
  const id = useId();
  const { approved, latest } = targetState(data);
  const byVersion = useMemo(() => new Map(data.items.map((p) => [p.version, p])), [data.items]);
  const [source, setSource] = useState<number | null>(initialSource !== null && byVersion.has(initialSource) ? initialSource : null);
  const [d, setD] = useState<Draft>(() => draftFrom(source !== null ? byVersion.get(source) ?? null : null));
  // the newest version this form has seen: the server refuses the save if another one appears (409)
  const [seen, setSeen] = useState(latest);
  const [pct, setPct] = useState("");
  const [pctError, setPctError] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const [confirming, setConfirming] = useState(false);

  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((x) => ({ ...x, [k]: v }));
  const setRef = (i: number, k: keyof RefDraft, v: string) => setD((x) => ({ ...x, refs: x.refs.map((r, j) => (j === i ? { ...r, [k]: v } : r)) }));

  const save = useMutation({
    mutationFn: (approve: boolean) => {
      const t = fractionInput(d.tNum, d.tDen);
      const j = fractionInput(d.jNum, d.jDen);
      const l = fractionInput(d.lNum, d.lDen);
      const land = "value" in l ? l.value : null;
      const it = fractionInput(d.iNum, d.iDen);
      const interim = "value" in it ? it.value : null;
      return apiFetch<PolicyRow>("/api/admin/policies", {
        method: "PUT",
        body: {
          target_ratio: "value" in t ? t.value : null,
          target_op: d.op,
          // (0017) sent only when entered; never defaulted (absent = no interim target)
          ...(interim ? { interim_target_ratio: interim } : {}),
          joint_rep_threshold: "value" in j ? j.value : null,
          area_requirement_applies: d.area === "yes",
          land_target_ratio: land,
          land_target_op: land ? d.lOp || null : null,
          land_count_each_coowner: d.each === "yes",
          land_include_building_lots: d.lots,
          exclude_public_owners: d.pubEx,
          law_refs: usedRefs(d.refs).map((r) => ({ law: r.law.trim(), article: r.article.trim() || null, note: r.note.trim() || null, url: r.url.trim() || null })),
          approved: approve,
          change_reason: d.reason.trim(),
          expected_latest_version: seen,
          based_on_version: source,
        },
      });
    },
    onSuccess: (row) => {
      setConfirming(false);
      invalidateAfterPolicy(qc);
      onSaved({ row, previous: approved });
    },
    onError: (e) => {
      setConfirming(false);
      if (e instanceof ApiError && e.code === "policy changed") setStale(true);
      setFormError(settingsErrorMessage(e));
    },
  });

  async function reload() {
    await qc.refetchQueries({ queryKey: POLICIES_KEY });
    const fresh = qc.getQueryData<PoliciesResponse>(POLICIES_KEY);
    if (fresh) setSeen(targetState(fresh).latest);
    setStale(false);
    setFormError("최신 상태를 불러왔습니다. 비교 내용을 다시 확인한 뒤 저장하세요.");
  }

  function check(): boolean {
    const e = validate(d);
    setErrors(e);
    setFormError(Object.keys(e).length > 0 ? "입력하지 않았거나 잘못된 항목이 있습니다. 표시된 항목을 확인하세요." : null);
    return Object.keys(e).length === 0;
  }

  function applyPercent() {
    const r = percentToFraction(pct);
    if ("error" in r) {
      setPctError(r.error);
      return;
    }
    setPctError(null);
    setD((x) => ({ ...x, tNum: String(r.num), tDen: String(r.den) }));
  }

  function chooseSource(v: string) {
    const n = v === "" ? null : Number(v);
    setSource(n);
    setD((x) => ({ ...draftFrom(n !== null ? byVersion.get(n) ?? null : null), reason: x.reason }));
    setErrors({});
  }

  const tVal = fractionInput(d.tNum, d.tDen);
  const tf = "value" in tVal && tVal.value ? parseFrac(tVal.value) : null;
  const example = tf && d.op ? ruleExample(tf, d.op) : null;
  const sourceRow = source !== null ? byVersion.get(source) ?? null : null;
  const areaYes = d.area === "yes";
  const busy = save.isPending;
  const title = approved ? "목표 동의율 수정" : "목표 동의율 설정";

  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
        <DialogContent aria-describedby={`${id}-desc`} className="max-h-[92vh] max-w-3xl overflow-y-auto p-5 sm:p-6">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription id={`${id}-desc`}>
              저장하면 새 정책 버전이 만들어집니다. 기존 버전은 바뀌지 않고 기록으로 남습니다. 모든 값은 법령·행정기관 확인 후 직접 입력하세요.
            </DialogDescription>
          </DialogHeader>

          <form aria-label={title} noValidate onSubmit={(e) => e.preventDefault()} className="space-y-4">
            <div className="flex flex-wrap items-end gap-3 rounded-md border border-border bg-pub-bg p-3">
              <div className="space-y-1">
                <label htmlFor={`${id}-src`} className="block text-sm font-medium">
                  시작 값
                </label>
                <select id={`${id}-src`} value={source ?? ""} onChange={(e) => chooseSource(e.target.value)}
                  className="h-11 rounded-md border border-input bg-background px-3 text-sm">
                  <option value="">빈 양식 (직접 입력)</option>
                  {data.items.map((p) => (
                    <option key={p.version} value={p.version}>
                      이전 버전 값: 버전 {p.version} ({p.approved ? "승인됨" : "초안"})
                    </option>
                  ))}
                </select>
              </div>
              <p className="min-w-0 flex-1 text-sm text-muted-foreground" aria-live="polite">
                {sourceRow ? (
                  <>
                    <span className="mr-1 inline-block rounded-full bg-pub-accentSoft px-2 py-0.5 text-xs font-semibold text-pub-accent">이전 버전 값</span>
                    버전 {sourceRow.version}에 직접 입력했던 값으로 채웠습니다. 바꿀 항목만 고치세요. 변경 사유는 새로 적습니다.
                  </>
                ) : (
                  "모든 항목이 비어 있습니다. 법령·행정기관 확인 후 직접 입력하세요."
                )}
              </p>
            </div>

            <FormSection n={1} title="목표 동의율 (건물 동의율)" describe="건물·호 소유자 기준 동의율의 목표입니다. 분수(분자/분모)로 입력합니다. 퍼센트는 읽기 편하도록 보여 줄 뿐이고 저장되는 값은 분수 그대로입니다.">
              <FracInputs label="목표 동의율" num={d.tNum} den={d.tDen} onNum={(v) => set("tNum", v)} onDen={(v) => set("tDen", v)} error={errors.target} />
              <div className="flex flex-wrap items-end gap-2">
                <div className="space-y-1">
                  <label htmlFor={`${id}-pct`} className="text-sm font-medium">
                    퍼센트로 입력 (정수만)
                  </label>
                  <div className="flex items-center gap-1">
                    <input id={`${id}-pct`} value={pct} onChange={(e) => setPct(e.target.value)} inputMode="numeric" autoComplete="off" maxLength={6}
                      aria-invalid={pctError ? true : undefined} aria-describedby={pctError ? `${id}-pct-err` : `${id}-pct-hint`}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          applyPercent();
                        }
                      }}
                      className="h-11 w-24 rounded-md border border-input bg-background px-3 text-base tabular-nums" />
                    <span aria-hidden="true">%</span>
                  </div>
                </div>
                <Button type="button" variant="outline" className="h-11" onClick={applyPercent}>
                  분수로 바꾸기
                </Button>
              </div>
              <p id={`${id}-pct-hint`} className="text-xs text-muted-foreground">
                정수 퍼센트만 정확한 분수로 바꿉니다(예: 50 → 1/2). 1/3처럼 나누어떨어지지 않는 비율은 분자·분모에 직접 입력하세요.
              </p>
              <FieldError id={`${id}-pct-err`}>{pctError ?? undefined}</FieldError>
              <div data-testid="interim-target-field" className="space-y-1 rounded-md border border-border p-3">
                <p className="text-sm font-medium">1차 목표 (건물, 선택)</p>
                <p className="text-sm text-muted-foreground">
                  중간 단계 목표가 있으면 입력합니다. 위의 목표 동의율이 최종(2차) 목표이고, 1차 목표는 그보다 작아야 합니다. 판정 방식(이상/초과)은 같습니다. 비워 두면 목표는 하나만 표시됩니다.
                </p>
                <FracInputs label="1차 목표(건물)" num={d.iNum} den={d.iDen} onNum={(v) => set("iNum", v)} onDen={(v) => set("iDen", v)} error={errors.interim} />
              </div>
            </FormSection>

            <FormSection n={2} title="판정 방식">
              <fieldset aria-describedby={`${id}-op-help`} className="space-y-2">
                <legend className="sr-only">판정 방식</legend>
                <div className="grid gap-2 sm:grid-cols-2">
                  {(["GTE", "GT"] as const).map((v) => (
                    <label key={v} className={cn("flex min-h-11 cursor-pointer items-start gap-2 rounded-md border p-3", d.op === v ? "border-pub-accent bg-pub-accentSoft" : "border-border")}>
                      <input type="radio" name={`${id}-op`} value={v} checked={d.op === v} onChange={() => set("op", v)} aria-describedby={`${id}-op-${v}`} className="mt-1 h-4 w-4" />
                      <span>
                        <span className="font-semibold">{OP_WORD[v]}</span>
                        <span id={`${id}-op-${v}`} className="block text-sm text-muted-foreground">
                          {v === "GTE" ? "목표 비율과 같아도 달성입니다." : "목표 비율보다 많아야 달성입니다 (같으면 미달)."}
                        </span>
                      </span>
                    </label>
                  ))}
                </div>
                <p id={`${id}-op-help`} data-testid="rule-example" aria-live="polite"
                  className={cn("rounded-md px-3 py-2 text-sm", example?.impossible ? "bg-consent-disagree-soft text-consent-disagree-text" : "bg-pub-bg text-pub-ink")}>
                  {example ? `예: ${example.text}` : "목표 동의율과 판정 방식을 입력하면 예시가 여기에 나옵니다."}
                </p>
                <FieldError>{errors.op}</FieldError>
              </fieldset>
            </FormSection>

            <FormSection n={3} title="공유 대표 기준" describe="여러 사람이 함께 소유한 세대에서 대표 동의로 인정하는 공유자 동의 비율입니다 (분수, 법령 확인 필요).">
              <FracInputs label="공유 대표 기준" num={d.jNum} den={d.jDen} onNum={(v) => set("jNum", v)} onDen={(v) => set("jDen", v)} error={errors.joint} />
            </FormSection>

            <FormSection n={4} title="면적 요건 적용">
              <fieldset className="space-y-2">
                <legend className="sr-only">면적 요건 적용</legend>
                <div className="flex flex-wrap gap-2">
                  {([["no", "적용하지 않음"], ["yes", "적용"]] as const).map(([v, label]) => (
                    <label key={v} className={cn("flex min-h-11 cursor-pointer items-center gap-2 rounded-md border px-3", d.area === v ? "border-pub-accent bg-pub-accentSoft" : "border-border")}>
                      <input type="radio" name={`${id}-area`} value={v} checked={d.area === v} onChange={() => set("area", v)} className="h-4 w-4" />
                      {label}
                    </label>
                  ))}
                </div>
                {areaYes && (
                  <p role="alert" data-testid="area-warning" className="flex items-start gap-2 rounded-md border border-consent-pending bg-consent-pending-soft px-3 py-2 text-sm font-medium text-consent-pending-text">
                    <TriangleAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                    <span>{AREA_BLOCKED}</span>
                  </p>
                )}
                <FieldError>{errors.area}</FieldError>
              </fieldset>
            </FormSection>
            <FormSection n={5} title="토지 동의율 (토지 소유자 수 기준)"
              describe="토지 소유자 수로 계산하는 별도의 동의율입니다(면적 기준 아님). 목표를 비워 두면 토지 동의율은 목표 없이 잠정으로 표시됩니다. 법령·행정기관 확인 후 직접 입력하세요.">
              <FracInputs label="토지 목표 동의율" num={d.lNum} den={d.lDen} onNum={(v) => set("lNum", v)} onDen={(v) => set("lDen", v)} error={errors.land} />
              <fieldset className="space-y-2">
                <legend className="text-sm font-medium">토지 동의율 판정 방식</legend>
                <div className="flex flex-wrap gap-2">
                  {(["GTE", "GT"] as const).map((v) => (
                    <label key={v} className={cn("flex min-h-11 cursor-pointer items-center gap-2 rounded-md border px-3", d.lOp === v ? "border-pub-accent bg-pub-accentSoft" : "border-border")}>
                      <input type="radio" name={`${id}-lop`} value={v} checked={d.lOp === v} onChange={() => set("lOp", v)} aria-label={`토지 동의율 ${OP_WORD[v]}`} className="h-4 w-4" />
                      {OP_WORD[v]}
                    </label>
                  ))}
                  {d.lOp && (
                    <Button type="button" variant="ghost" size="sm" className="min-h-11" onClick={() => set("lOp", "")}>
                      판정 방식 지우기
                    </Button>
                  )}
                </div>
                <FieldError>{errors.landOp}</FieldError>
              </fieldset>
              <fieldset className="space-y-2" aria-describedby={`${id}-each-help`}>
                <legend className="text-sm font-medium">토지 공유자 산정</legend>
                <div className="grid gap-2 sm:grid-cols-2">
                  {([["no", COOWNER_WORD.false, "법령 해석(기본): 한 필지의 공유자는 공유 대표 기준을 채우면 1인으로 셉니다."],
                     ["yes", COOWNER_WORD.true, "구청이 대지권 구분을 확인한 경우 등: 공유자 한 사람 한 사람을 토지소유자로 셉니다."]] as const).map(([v, label, help]) => (
                    <label key={v} className={cn("flex min-h-11 cursor-pointer items-start gap-2 rounded-md border p-3", d.each === v ? "border-pub-accent bg-pub-accentSoft" : "border-border")}>
                      <input type="radio" name={`${id}-each`} value={v} checked={d.each === v} onChange={() => set("each", v)} className="mt-1 h-4 w-4" />
                      <span>
                        <span className="font-semibold">{label}</span>
                        <span className="block text-sm text-muted-foreground">{help}</span>
                      </span>
                    </label>
                  ))}
                </div>
                <p id={`${id}-each-help`} className="text-xs text-muted-foreground">행정기관 확인 필요 항목입니다.</p>
                <FieldError>{errors.each}</FieldError>
              </fieldset>
              <fieldset className="space-y-2" aria-describedby={`${id}-lots-help`}>
                <legend className="text-sm font-medium">토지 동의율 대상 필지</legend>
                <label className={cn("flex min-h-11 cursor-pointer items-start gap-2 rounded-md border p-3", d.lots ? "border-pub-accent bg-pub-accentSoft" : "border-border")}>
                  <input type="checkbox" checked={d.lots} onChange={(e) => set("lots", e.target.checked)} className="mt-1 h-4 w-4" />
                  <span className="font-semibold">{LAND_LOTS_CHECKBOX}</span>
                </label>
                <p id={`${id}-lots-help`} className="text-sm text-muted-foreground" data-testid="land-lots-help">
                  {d.lots
                    ? "선택됨: 건물이 없는 토지의 소유자에 더해, 건물이 서 있는 필지의 토지 소유자(호 소유자의 대지권, 단독·근생 건물의 필지 소유자)도 토지 동의율에 셉니다. 그 필지의 소유 정보가 검증되지 않으면 동의율은 잠정입니다."
                    : "기본: 토지 동의율은 건물이 없는 토지(‘토지만 있는 필지’)의 소유자 동의율입니다. 건물이 서 있는 필지의 토지 소유는 저장되어 있어도 어느 동의율에도 세지 않습니다."}
                </p>
              </fieldset>
            </FormSection>

            <FormSection n={6} title="동의율 산정 대상"
              describe="건물·토지 두 동의율에 누구를 넣을지 정합니다. 기본은 법령대로 재산관리청(국·공유지 소유자)을 각각 1인으로 셉니다.">
              <label className={cn("flex min-h-11 cursor-pointer items-start gap-2 rounded-md border p-3", d.pubEx ? "border-pub-accent bg-pub-accentSoft" : "border-border")}>
                <input type="checkbox" checked={d.pubEx} onChange={(e) => set("pubEx", e.target.checked)} className="mt-1 h-4 w-4" />
                <span className="font-semibold">{PUBLIC_OWNERS_CHECKBOX}</span>
              </label>
              <p data-testid="public-owners-help" className="text-sm text-muted-foreground">
                {d.pubEx
                  ? "선택됨: 종류가 '공공'인 소유자는 건물·토지 동의율의 분모와 분자 모두에서 빠집니다(목록에 '산정 제외(공공)' 표시). 해제하면 법령 기본으로 돌아갑니다."
                  : "기본: 재산관리청은 기관마다 1인으로 동의율에 들어갑니다(시행령 제33조 제1항 제5호)."}
              </p>
            </FormSection>

            <FormSection n={7} title="법령 근거" describe="목표 동의율의 근거가 되는 법령을 하나 이상 적습니다.">
              <div className="space-y-3">
                {d.refs.map((r, i) => (
                  <div key={i} className="grid gap-2 rounded-md border border-border p-3 sm:grid-cols-2">
                    <TextField label={`법령명 ${i + 1}`} value={r.law} onChange={(v) => setRef(i, "law", v)} error={errors[`law${i}`]} maxLength={200} />
                    <TextField label={`조항 ${i + 1}`} value={r.article} onChange={(v) => setRef(i, "article", v)} maxLength={100} />
                    <TextField label={`비고 ${i + 1}`} value={r.note} onChange={(v) => setRef(i, "note", v)} maxLength={500} />
                    <TextField label={`URL ${i + 1}`} value={r.url} onChange={(v) => setRef(i, "url", v)} error={errors[`url${i}`]} type="url" inputMode="url" maxLength={500} autoComplete="off" />
                    {d.refs.length > 1 && (
                      <div className="sm:col-span-2">
                        <Button type="button" variant="ghost" size="sm" onClick={() => set("refs", d.refs.filter((_, j) => j !== i))}>
                          근거 {i + 1} 삭제
                        </Button>
                      </div>
                    )}
                  </div>
                ))}
                {d.refs.length < 50 && (
                  <Button type="button" variant="outline" size="sm" onClick={() => set("refs", [...d.refs, emptyRef()])}>
                    근거 추가
                  </Button>
                )}
              </div>
            </FormSection>

            <FormSection n={8} title="변경 사유">
              <div className="space-y-1">
                <label htmlFor={`${id}-reason`} className="text-sm font-medium">
                  변경 사유 (필수, {REASON_MAX}자 이하)
                </label>
                <textarea id={`${id}-reason`} value={d.reason} onChange={(e) => set("reason", e.target.value)} rows={3} maxLength={REASON_MAX}
                  aria-invalid={errors.reason ? true : undefined} aria-describedby={`${id}-reason-count${errors.reason ? ` ${id}-reason-err` : ""}`}
                  className="w-full rounded-md border border-input bg-background px-3 py-2 text-base" />
                <p id={`${id}-reason-count`} className="text-right text-xs tabular-nums text-muted-foreground">
                  {d.reason.trim().length}/{REASON_MAX}자 · 감사 기록에 남습니다. 개인정보는 적지 마세요.
                </p>
                <FieldError id={`${id}-reason-err`}>{errors.reason}</FieldError>
              </div>
            </FormSection>

            {approved && <Diff rows={diffRows(d, approved)} version={approved.version} />}

            {formError && <FormError>{formError}</FormError>}
            {stale && (
              <Button type="button" variant="outline" onClick={() => void reload()}>
                최신 상태 불러오기
              </Button>
            )}

            <div className="flex flex-col-reverse gap-2 border-t border-border pt-4 sm:flex-row sm:justify-end">
              <Button type="button" variant="outline" className="min-h-11" onClick={onClose} disabled={busy}>
                취소
              </Button>
              <Button type="button" variant="outline" className="min-h-11" disabled={busy} onClick={() => check() && save.mutate(false)}>
                {busy && !confirming ? "저장 중…" : "초안 저장"}
              </Button>
              {canApprove && (
                <Button type="button" className="min-h-11" disabled={busy || areaYes} aria-describedby={areaYes ? `${id}-noapprove` : undefined}
                  onClick={() => check() && setConfirming(true)}>
                  저장 후 승인
                </Button>
              )}
            </div>
            {canApprove && areaYes && (
              <p id={`${id}-noapprove`} className="text-right text-xs text-muted-foreground">
                면적 요건을 적용하면 승인할 수 없습니다 (초안 저장만 가능).
              </p>
            )}
          </form>
          <ConfirmDialog
            open={confirming}
            title="저장하고 승인할까요?"
            confirmLabel="승인 확인"
            busy={busy}
            error={null}
            onClose={() => setConfirming(false)}
            onConfirm={() => save.mutate(true)}
          >
            <p className="font-medium text-foreground">{TARGET_APPROVE_CONSEQUENCE}</p>
            {tf && d.op && <p>새 목표 동의율: {targetText(tf, d.op)}</p>}
            <p>새 1차 목표(건물): {interimAfter(d)}</p>
            <p>새 토지 동의율 목표: {landAfter(d)}</p>
            <p>토지 동의율 대상 필지: {LAND_LOTS_WORD[d.lots ? "true" : "false"]}</p>
            <p>국·공유지 소유자: {PUBLIC_OWNERS_WORD[d.pubEx ? "true" : "false"]}</p>
            {approved && parseFrac(approved.target_ratio) && <p>현재 승인된 목표: {targetText(parseFrac(approved.target_ratio)!, approved.target_op)} (버전 {approved.version})</p>}
            <p>다른 잠정 사유가 남아 있으면 동의율은 계속 &lsquo;잠정&rsquo;으로 표시됩니다.</p>
          </ConfirmDialog>
        </DialogContent>
    </Dialog>
  );
}
