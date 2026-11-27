"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Globe } from "lucide-react";
import { useRef, useState } from "react";
import { FormError } from "@/components/admin/form-bits";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatDateTime } from "@/lib/public";
import {
  PUBLISH_STATUS_KEY,
  confirmPublish,
  deleteToken,
  previewPublish,
  publishMessage,
  saveToken,
  usePublishStatus,
  type PublishPreview,
} from "@/lib/publish";
import { hasRole, useSession } from "@/lib/session";

/** SUPER_ADMIN only: write-only token entry. The value lives in this component's state until sent. */
function TokenForm({ configured, source }: { configured: boolean; source: string | null }) {
  const qc = useQueryClient();
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function save() {
    if (!value.trim()) return;
    setBusy(true);
    setMsg(null);
    try {
      const st = await saveToken(value.trim());
      setValue("");
      qc.setQueryData(PUBLISH_STATUS_KEY, st);
      setMsg({ ok: true, text: "토큰을 암호화해 저장했습니다. 저장된 토큰은 다시 볼 수 없습니다." });
    } catch (e) {
      setMsg({ ok: false, text: publishMessage(e) });
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setMsg(null);
    try {
      qc.setQueryData(PUBLISH_STATUS_KEY, await deleteToken());
      setMsg({ ok: true, text: "저장된 토큰을 삭제했습니다." });
    } catch (e) {
      setMsg({ ok: false, text: publishMessage(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-2 rounded-md border border-border p-3">
      <p className="text-sm">
        GitHub 토큰:{" "}
        <strong>{configured ? (source === "ENV" ? "서버 환경변수로 설정됨" : "저장됨(암호화)") : "설정 안 됨"}</strong>
      </p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <div className="min-w-64 flex-1 space-y-1">
          <Label htmlFor="pages-token">새 토큰 (fine-grained, 이 저장소 Contents 쓰기만)</Label>
          <Input
            id="pages-token"
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
        </div>
        <Button type="submit" disabled={busy || !value.trim()}>
          토큰 저장
        </Button>
        {source === "STORED" && (
          <Button type="button" variant="outline" disabled={busy} onClick={() => void remove()}>
            토큰 삭제
          </Button>
        )}
      </form>
      <p role={msg && !msg.ok ? "alert" : "status"} className={`min-h-5 text-sm ${msg && !msg.ok ? "text-danger" : "text-muted-foreground"}`}>
        {msg?.text}
      </p>
    </div>
  );
}

/**
 * "공개 화면 갱신": dry run (the exact JSON) → explicit confirm → GitHub Pages. ADMIN / SUPER_ADMIN
 * only (hiding is cosmetic: the backend checks the role, CSRF and the MFA session, and audits).
 */
export function PublishPagesCard() {
  const { user } = useSession();
  const allowed = hasRole(user, "ADMIN", "SUPER_ADMIN");
  const status = usePublishStatus(allowed);
  const qc = useQueryClient();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const [preview, setPreview] = useState<PublishPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  if (!allowed) return null;
  const st = status.data;

  async function openPreview() {
    setBusy(true);
    setResult(null);
    setDialogError(null);
    try {
      setPreview(await previewPublish());
    } catch (e) {
      setResult({ ok: false, text: publishMessage(e) });
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    if (!preview) return;
    setBusy(true);
    setDialogError(null);
    try {
      const r = await confirmPublish(preview);
      qc.setQueryData(PUBLISH_STATUS_KEY, r.status);
      setPreview(null);
      setResult({
        ok: true,
        text: r.unchanged
          ? "이미 같은 내용이 공개되어 있어 새로 올리지 않았습니다."
          : `공개했습니다${r.commit ? ` (커밋 ${r.commit.slice(0, 7)})` : ""}. GitHub Pages 반영까지 1~2분 걸릴 수 있습니다.`,
      });
    } catch (e) {
      setDialogError(publishMessage(e));
      void qc.invalidateQueries({ queryKey: PUBLISH_STATUS_KEY });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="pub-pages-h" className="space-y-3 rounded-lg border border-border bg-surface p-4">
      <div>
        <h2 id="pub-pages-h" className="flex items-center gap-2 text-base font-semibold">
          <Globe aria-hidden="true" className="h-4 w-4" />
          공개 화면 갱신 (GitHub Pages)
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          주민 공개 화면(GitHub Pages)은 이 버튼을 누를 때만 바뀝니다. 공개 요약(집계)만 올라가며, 5 미만 집계는 설정과 관계없이 항상
          가립니다. 시험(MOCK) 데이터는 공개되지 않습니다.
        </p>
      </div>
      {st && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
          <dt className="text-muted-foreground">공개 위치</dt>
          <dd>
            <code>
              {st.target.repo} · {st.target.branch} · {st.target.path}
            </code>
          </dd>
          <dt className="text-muted-foreground">마지막 공개</dt>
          <dd data-testid="pages-last-published">{st.last_published ? formatDateTime(st.last_published.at) : "아직 없음"}</dd>
          <dt className="text-muted-foreground">가림 기준</dt>
          <dd>{st.min_cell <= 1 ? "가리지 않음 (모든 숫자 공개)" : `${st.min_cell} 미만`}</dd>
        </dl>
      )}
      {st && st.min_cell < 5 && (
        <p role="note" data-testid="pages-small-cells-note" className="text-sm font-medium text-foreground">
          작은 숫자도 그대로 공개됩니다(운영자 설정 PAGES_MIN_CELL). 미리보기에서 공개될 숫자를 확인한 뒤 공개하세요.
        </p>
      )}
      {st?.breaker.open && (
        <p role="alert" className="text-sm text-danger">
          {publishMessage("circuit_open")}
        </p>
      )}
      {st && !st.token_configured && <p className="text-sm text-muted-foreground">{publishMessage("token_not_configured")}</p>}
      <Button type="button" onClick={() => void openPreview()} disabled={busy}>
        {busy && !preview ? "미리보기 만드는 중…" : "공개 화면 갱신"}
      </Button>
      <p role={result && !result.ok ? "alert" : "status"} aria-live="polite" className={`min-h-5 text-sm ${result && !result.ok ? "font-medium text-danger" : "text-muted-foreground"}`}>
        {result?.text}
      </p>
      {hasRole(user, "SUPER_ADMIN") && st && <TokenForm configured={st.token_configured} source={st.token_source} />}

      <Dialog open={preview !== null} onOpenChange={(o) => !o && !busy && setPreview(null)}>
        <DialogContent
          role="alertdialog"
          className="max-w-3xl"
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            cancelRef.current?.focus();
          }}
        >
          <DialogHeader>
            <DialogTitle>공개 화면 갱신 — 미리보기</DialogTitle>
            <DialogDescription asChild>
              <div className="space-y-1 text-sm text-muted-foreground">
                <p>아래 내용이 그대로 공개 저장소에 올라갑니다. 공개 저장소의 기록은 지울 수 없으니 확인 후 진행하세요.</p>
                {preview && (
                  <p>
                    기준 시각 {formatDateTime(preview.generated_at)} · SHA-256 <code>{preview.sha256.slice(0, 12)}</code>
                  </p>
                )}
              </div>
            </DialogDescription>
          </DialogHeader>
          {preview && !preview.publishable && (
            <div role="alert" className="space-y-1 rounded-md border border-danger p-3 text-sm text-danger">
              {preview.refusals.map((r) => (
                <p key={r}>{publishMessage(r)}</p>
              ))}
            </div>
          )}
          <pre data-testid="pages-preview-json" tabIndex={0} aria-label="공개될 JSON" className="max-h-80 overflow-auto rounded-md bg-muted p-3 text-xs">
            {preview?.content}
          </pre>
          {dialogError && <FormError>{dialogError}</FormError>}
          <div className="flex justify-end gap-2">
            <Button ref={cancelRef} type="button" variant="outline" disabled={busy} onClick={() => setPreview(null)}>
              취소
            </Button>
            <Button type="button" disabled={busy || !preview?.publishable} onClick={() => void confirm()}>
              {busy ? "공개 중…" : "확인하고 공개"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </section>
  );
}
