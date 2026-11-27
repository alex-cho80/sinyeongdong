"use client";

import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { FormError, TextField } from "@/components/admin/form-bits";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { apiFetch } from "@/lib/api";
import { adminErrorMessage, useDebounced, type Page } from "@/lib/assets";
import type { Owner } from "@/lib/people";

/**
 * Pick an existing owner or register a minimal one (typed name; no personal ID number), then an
 * ownership of this asset (UNIT 호 / BUILDING 건물 / LAND 토지). ``replace`` swaps the asset's
 * provisional owner for the picked one (the consent target is re-created). ``suggestions`` offers
 * e.g. the lot's owner ("필지 소유자와 같은 소유자") so one person stays ONE voter unit.
 * (P) De-duplication: picking an already registered owner is the first, recommended path; a typed new
 * name that matches an existing owner (spaces removed, case-folded) asks "같은 사람인가요?" first.
 */
export function AssignOwnerDialog({
  label,
  assetType,
  assetId,
  assetWord = "호",
  description,
  replace = false,
  replaceFn,
  suggestions = [],
  suggestionsLabel = "필지 소유자와 같은 소유자",
  hint,
  showContact,
  onClose,
  onDone,
}: {
  label: string;
  assetType: "UNIT" | "BUILDING" | "LAND";
  assetId: string;
  /** "호" / "건물" / "토지" in the texts */
  assetWord?: string;
  description?: string;
  replace?: boolean;
  replaceFn?: (ownerId: string, verified: boolean) => Promise<{ consent_reentry_required: boolean }>;
  suggestions?: { owner_id: string; display_name: string }[];
  suggestionsLabel?: string;
  /** e.g. 국·공유지: "PUBLIC 소유자로 지정" */
  hint?: string | null;
  showContact: boolean;
  onClose: () => void;
  onDone: (consentReentry: boolean) => void;
}) {
  const ids = useId();
  const [mode, setMode] = useState<"existing" | "new">("existing");
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [contact, setContact] = useState("");
  const [verified, setVerified] = useState<"yes" | "no" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  /** (P) owners whose normalised name equals the typed new name; "different" = confirmed another person */
  const [same, setSame] = useState<Owner[] | null>(null);
  const [different, setDifferent] = useState(false);
  const [pickedName, setPickedName] = useState<string | null>(null);
  const term = useDebounced(q.trim());
  const search = useQuery({
    queryKey: ["admin", "owners", "assign-search", term] as const,
    enabled: mode === "existing" && term.length > 0,
    queryFn: () => apiFetch<Page<Owner>>(`/api/admin/people/owners?${new URLSearchParams({ q: term, page_size: "20" })}`),
  });

  async function submit() {
    setError(null);
    if (mode === "existing" && !picked) return setError("지정할 소유자를 선택하세요.");
    if (mode === "new" && !name.trim()) return setError("소유자 이름을 입력하세요.");
    if (verified === null) return setError("소유 정보 검증 여부를 선택하세요.");
    if (mode === "new" && !different) {
      let found: Owner[] = [];
      try {
        const params = new URLSearchParams({ same_name: name.trim(), page_size: "5" });
        found = (await apiFetch<Page<Owner>>(`/api/admin/people/owners?${params}`)).items;
      } catch {
        found = []; // a safeguard only: never blocks registering when the lookup fails
      }
      if (found.length > 0) return setSame(found);
    }
    setBusy(true);
    try {
      let ownerId = picked;
      if (mode === "new") {
        const body: Record<string, unknown> = { kind: "PRIVATE", display_name: name.trim() };
        if (showContact && contact.trim()) body.contact = contact.trim();
        ownerId = (await apiFetch<Owner>("/api/admin/people/owners", { method: "POST", body })).id;
      }
      if (replace && replaceFn) {
        const r = await replaceFn(ownerId!, verified === "yes");
        onDone(r.consent_reentry_required);
        return;
      }
      await apiFetch("/api/admin/people/ownerships", {
        method: "POST",
        body: { owner_id: ownerId, asset_type: assetType, asset_id: assetId, verified: verified === "yes" },
      });
      onDone(false);
    } catch (e) {
      setError(adminErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  function useExisting(o: Owner) {
    setMode("existing");
    setPicked(o.id);
    setPickedName(o.display_name);
    setSame(null);
  }

  function changeName(v: string) {
    setName(v);
    setSame(null);
    setDifferent(false);
  }

  const modeCard = (on: boolean) =>
    `flex min-h-11 cursor-pointer items-start gap-2 rounded-md border p-3 text-sm ${on ? "border-primary bg-primary/5" : "border-border"}`;

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{replace ? "실제 소유자로 바꾸기" : "소유자 지정"} — {label}</DialogTitle>
          <DialogDescription>
            {replace
              ? "임시 소유자를 실제 소유자로 바꿉니다. 개인 식별번호는 받지 않습니다."
              : (description ?? `이 ${assetWord}의 소유 정보를 등록합니다. 개인 식별번호는 받지 않습니다. 등록하면 동의 대상이 다시 계산됩니다.`)}
          </DialogDescription>
          {replace && (
            <p role="note" data-testid="replace-warning" className="rounded-md bg-consent-pending-soft px-3 py-2 text-sm text-consent-pending-text">
              동의 대상은 소유자 기준이라 이 {assetWord}의 동의 기록이 새로 만들어집니다(동의 대상 번호가 바뀜). 임시 소유자로 입력한 동의는 옮겨지지 않으니 다시 입력해야 합니다. 이전
              기록은 동의 대상자 관리의 &lsquo;재검토 필요&rsquo; 목록에 남습니다.
            </p>
          )}
          {hint && (
            <p role="note" data-testid="owner-hint" className="rounded-md bg-consent-pending-soft px-3 py-2 text-sm text-consent-pending-text">
              {hint}
            </p>
          )}
        </DialogHeader>
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">소유자</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            <label className={modeCard(mode === "existing")}>
              <input type="radio" className="mt-0.5" name={`${ids}-mode`} checked={mode === "existing"} onChange={() => setMode("existing")} />
              <span>
                <span className="font-semibold">이미 등록된 소유자 선택</span>
                <span className="block text-xs text-muted-foreground">권장 · 한 사람이 여러 {assetWord}을 가져도 소유자는 한 명입니다</span>
              </span>
            </label>
            <label className={modeCard(mode === "new")}>
              <input type="radio" className="mt-0.5" name={`${ids}-mode`} checked={mode === "new"} onChange={() => setMode("new")} />
              <span>새 소유자 등록</span>
            </label>
          </div>
        </fieldset>
        {mode === "existing" ? (
          <div className="space-y-2">
            {suggestions.length > 0 && (
              <div role="radiogroup" aria-label={suggestionsLabel} className="space-y-1 rounded-md border border-border p-2">
                <p className="text-xs font-semibold text-muted-foreground">{suggestionsLabel}</p>
                {suggestions.map((o) => (
                  <label key={o.owner_id} className="flex items-center gap-2 text-sm">
                    <input type="radio" name={`${ids}-owner`} checked={picked === o.owner_id} onChange={() => setPicked(o.owner_id)} />
                    {o.display_name}
                  </label>
                ))}
              </div>
            )}
            <label htmlFor={`${ids}-q`} className="text-sm font-medium">
              소유자 검색
            </label>
            <Input id={`${ids}-q`} value={q} maxLength={200} autoComplete="off" placeholder="이름으로 검색" onChange={(e) => setQ(e.target.value)} />
            {search.data && search.data.items.length === 0 && <p className="text-xs text-muted-foreground">검색 결과가 없습니다. 새 소유자로 등록하세요.</p>}
            <div role="radiogroup" aria-label="검색된 소유자" className="max-h-48 space-y-1 overflow-auto">
              {picked && !search.data?.items.some((o) => o.id === picked) && !suggestions.some((o) => o.owner_id === picked) && (
                <p className="text-sm font-medium">선택됨: {pickedName ?? "기존 소유자"}</p>
              )}
              {(search.data?.items ?? []).map((o) => (
                <label key={o.id} className="flex items-center gap-2 text-sm">
                  <input type="radio" name={`${ids}-owner`} checked={picked === o.id} onChange={() => setPicked(o.id)} />
                  {o.display_name}
                </label>
              ))}
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            <TextField label="소유자 이름 (필수)" value={name} onChange={changeName} maxLength={200} autoComplete="off" />
            {same && (
              <div role="alert" data-testid="same-owner-prompt" className="space-y-2 rounded-md border border-consent-pending bg-consent-pending-soft p-3 text-sm text-consent-pending-text">
                <p className="font-semibold">같은 사람인가요?</p>
                <p>
                  같은 이름의 소유자가 이미 등록되어 있습니다: {same.map((o) => o.display_name).join(", ")}. 같은 사람이면 기존 소유자를 사용해야 동의 대상이
                  한 명으로 계산됩니다.
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button type="button" onClick={() => useExisting(same[0]!)}>
                    기존 소유자 사용
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => {
                      setDifferent(true);
                      setSame(null);
                    }}
                  >
                    다른 사람입니다
                  </Button>
                </div>
              </div>
            )}
            {different && <p className="text-xs text-muted-foreground">다른 사람으로 확인했습니다. &lsquo;지정&rsquo;을 누르면 새 소유자로 등록합니다.</p>}
            {showContact && (
              <TextField
                label="연락처 (선택)"
                value={contact}
                onChange={setContact}
                maxLength={200}
                autoComplete="off"
                inputMode="tel"
                hint="관리자만 입력·열람할 수 있고 암호화해 저장합니다."
              />
            )}
            <p className="text-xs text-muted-foreground">국·공유(기관) 소유자나 소재불명 표시는 소유자 관리 화면에서 등록하세요.</p>
          </div>
        )}
        <fieldset className="space-y-1">
          <legend className="text-sm font-medium">소유 정보 검증</legend>
          <label className="mr-4 inline-flex items-center gap-2 text-sm">
            <input type="radio" name={`${ids}-verified`} checked={verified === "yes"} onChange={() => setVerified("yes")} />
            검증됨 (등기·대장으로 확인)
          </label>
          <label className="inline-flex items-center gap-2 text-sm">
            <input type="radio" name={`${ids}-verified`} checked={verified === "no"} onChange={() => setVerified("no")} />
            미검증 (확인 전 — 동의율은 잠정)
          </label>
        </fieldset>
        {error && <FormError>{error}</FormError>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>
            취소
          </Button>
          <Button type="button" disabled={busy} onClick={submit}>
            {busy ? "지정 중…" : "지정"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
