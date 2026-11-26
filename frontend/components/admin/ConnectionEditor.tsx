"use client";

import { Eye, EyeOff } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiFetch } from "@/lib/api";
import {
  PROVIDER_FOR_KIND,
  connectionErrorMessage,
  validateDomain,
  validateEndpoint,
  type Connection,
  type ServiceKind,
  type Template,
} from "@/lib/connections";

interface Props {
  kind: ServiceKind;
  connection?: Connection;
  template?: Template;
  /** called after a successful save (the caller refreshes its data and closes the editor) */
  onSaved: () => void;
  onCancel: () => void;
}

/**
 * Create / edit a connection (SUPER_ADMIN only; the backend enforces it).
 *
 * The API key lives ONLY in this component's state. It is sent in the request body of one plain
 * apiFetch call (not a React Query mutation, whose variables would sit in the mutation cache),
 * and cleared on success, on cancel and on unmount. A saved key is never shown back.
 */
export function ConnectionEditor({ kind, connection, template, onSaved, onCancel }: Props) {
  const ids = useId();
  const isLand = kind === "LAND_REGISTER";
  const [name, setName] = useState(connection?.service_name ?? template?.display_name.slice(0, 100) ?? "");
  const [endpoint, setEndpoint] = useState(connection?.endpoint ?? "");
  const [domain, setDomain] = useState(connection?.extra_params?.domain ?? "");
  const [apiKey, setApiKey] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [replacing, setReplacing] = useState(false);
  const [enableNow, setEnableNow] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const first = useRef<HTMLInputElement>(null);

  useEffect(() => {
    first.current?.focus();
    return () => setApiKey(""); // the key must not outlive the editor
  }, []);

  const hasStoredKey = !!connection?.has_key;
  const endpointChanged = !!connection && endpoint.trim() !== (connection.endpoint ?? "");
  const keyRequired = !hasStoredKey || endpointChanged || replacing;
  const suggested = template?.suggested_endpoint ?? null;

  // no stale plaintext: whenever the key field goes away, the typed key and its visibility are dropped
  useEffect(() => {
    if (!keyRequired) {
      setApiKey("");
      setShowKey(false);
    }
  }, [keyRequired]);

  const wipe = () => {
    setApiKey("");
    setShowKey(false);
    setReplacing(false);
  };

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (saving) return;
    const problem =
      (!name.trim() && "서비스 이름을 입력하세요.") ||
      validateEndpoint(endpoint) ||
      (isLand && validateDomain(domain)) ||
      (keyRequired && !apiKey.trim() ? (hasStoredKey ? CODE_KEY_AGAIN : "인증키를 입력하세요.") : null);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    setSaving(true);
    try {
      const extra = isLand ? { extra_params: domain.trim() ? { domain: domain.trim() } : {} } : {};
      if (connection) {
        await apiFetch(`/api/admin/connections/${connection.id}`, {
          method: "PUT",
          body: { service_name: name.trim(), endpoint: endpoint.trim(), ...extra, ...(keyRequired ? { api_key: apiKey.trim() } : {}) },
        });
      } else {
        await apiFetch("/api/admin/connections", {
          method: "POST",
          body: {
            service_kind: kind,
            provider: PROVIDER_FOR_KIND[kind],
            service_name: name.trim(),
            endpoint: endpoint.trim(),
            api_key: apiKey.trim(),
            enabled: enableNow,
            ...extra,
          },
        });
      }
      wipe();
      toast.success("연결 정보를 저장했습니다. '연결 테스트'로 확인하세요.");
      onSaved();
    } catch (err) {
      setError(connectionErrorMessage(err)); // fixed Korean text only; never the request or the key
    } finally {
      setSaving(false);
    }
  }

  const cancel = () => {
    wipe();
    onCancel();
  };

  return (
    <form onSubmit={submit} noValidate className="space-y-4 rounded-md border border-border bg-muted/40 p-4">
      <div className="space-y-1.5">
        <Label htmlFor={`${ids}-name`}>서비스 이름</Label>
        <Input id={`${ids}-name`} ref={first} value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />
      </div>

      <div className="space-y-1.5">
        <Label htmlFor={`${ids}-ep`}>엔드포인트 (https 주소)</Label>
        <Input
          id={`${ids}-ep`}
          value={endpoint}
          inputMode="url"
          autoComplete="off"
          spellCheck={false}
          maxLength={500}
          placeholder="https://"
          aria-describedby={`${ids}-ep-help`}
          onChange={(e) => setEndpoint(e.target.value)}
        />
        <p id={`${ids}-ep-help`} className="text-xs text-muted-foreground">
          https:// 로 시작해야 하며, 인증키나 ? 이후 값은 넣지 마세요.
        </p>
        {suggested && endpoint.trim() !== suggested && (
          <button
            type="button"
            onClick={() => setEndpoint(suggested)}
            className="rounded-full border border-border bg-surface px-3 py-1 text-xs hover:bg-muted"
          >
            제안 주소 사용: {suggested}
          </button>
        )}
        {connection && endpointChanged && hasStoredKey && (
          <p className="text-sm font-medium text-consent-pending-text">
            키 유출 방지를 위해 접속 주소를 바꾸면 인증키를 다시 입력해야 합니다.
          </p>
        )}
      </div>

      {isLand && (
        <div className="space-y-1.5">
          <Label htmlFor={`${ids}-dom`}>도메인 (V-World에 등록한 도메인)</Label>
          <Input
            id={`${ids}-dom`}
            value={domain}
            autoComplete="off"
            spellCheck={false}
            placeholder="example.org"
            aria-describedby={`${ids}-dom-help`}
            onChange={(e) => setDomain(e.target.value)}
          />
          <p id={`${ids}-dom-help`} className="text-xs text-muted-foreground">
            V-World 인증키는 발급 때 등록한 도메인에 묶여 있습니다. 호스트 이름만 입력하세요 (http://, 경로, 포트 제외).
          </p>
        </div>
      )}

      <div className="space-y-1.5">
        {hasStoredKey && !keyRequired ? (
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-sm font-medium">인증키</span>
            <code className="rounded bg-muted px-2 py-1 text-sm">{connection?.key_masked ?? "****"}</code>
            <span className="text-xs text-muted-foreground">키 저장됨</span>
            <Button type="button" variant="outline" size="sm" onClick={() => setReplacing(true)}>
              키 교체
            </Button>
          </div>
        ) : (
          <>
            <Label htmlFor={`${ids}-key`}>인증키</Label>
            <div className="flex gap-2">
              <Input
                id={`${ids}-key`}
                type={showKey ? "text" : "password"}
                autoComplete="new-password"
                spellCheck={false}
                data-1p-ignore
                data-lpignore="true"
                data-bwignore
                data-form-type="other"
                autoCapitalize="off"
                autoCorrect="off"
                value={apiKey}
                placeholder="발급받은 인증키를 붙여넣으세요"
                aria-describedby={`${ids}-key-help`}
                onChange={(e) => setApiKey(e.target.value)}
              />
              <Button
                type="button"
                variant="outline"
                size="icon"
                aria-label={showKey ? "인증키 숨기기" : "인증키 표시"}
                aria-pressed={showKey}
                onClick={() => setShowKey((v) => !v)}
              >
                {showKey ? <EyeOff className="h-4 w-4" aria-hidden="true" /> : <Eye className="h-4 w-4" aria-hidden="true" />}
              </Button>
            </div>
            <p id={`${ids}-key-help`} className="text-xs text-muted-foreground">
              저장 후에는 다시 표시되지 않습니다(끝 4자리만 마스킹 표시). 표시 버튼은 지금 입력한 값만 보여 줍니다.
            </p>
            {replacing && (
              <Button type="button" variant="ghost" size="sm" onClick={() => (setApiKey(""), setReplacing(false))}>
                키 교체 취소
              </Button>
            )}
          </>
        )}
      </div>

      {!connection && (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={enableNow} onChange={(e) => setEnableNow(e.target.checked)} className="h-4 w-4" />
          저장 후 바로 사용
        </label>
      )}

      {error && (
        <p role="alert" className="text-sm font-medium text-danger">
          {error}
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={saving}>
          {saving ? "저장 중…" : "저장"}
        </Button>
        <Button type="button" variant="outline" onClick={cancel} disabled={saving}>
          취소
        </Button>
      </div>
    </form>
  );
}

const CODE_KEY_AGAIN = "인증키를 다시 입력해야 합니다. 새 인증키를 입력한 뒤 저장하세요.";
