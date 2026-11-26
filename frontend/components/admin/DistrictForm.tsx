"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiFetch } from "@/lib/api";
import type { District } from "@/lib/districts";
import { errorMessage } from "@/lib/errors";

/**
 * 정비구역 정보. The notice texts are typed by the operator from the official documents: nothing is
 * prefilled or suggested here (a made-up notice number would look like an official fact).
 */
export function DistrictForm({ district, onSaved, onCancel }: { district?: District; onSaved: () => void; onCancel: () => void }) {
  const ids = useId();
  const [name, setName] = useState(district?.name ?? "");
  const [designation, setDesignation] = useState(district?.designation_notice ?? "");
  const [change, setChange] = useState(district?.change_notice ?? "");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const first = useRef<HTMLInputElement>(null);

  useEffect(() => first.current?.focus(), []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!name.trim()) return setError("구역 이름을 입력하세요.");
    setError(null);
    setSaving(true);
    const body = {
      name: name.trim(),
      designation_notice: designation.trim() || null,
      change_notice: change.trim() || null,
    };
    try {
      await apiFetch(district ? `/api/admin/districts/${district.id}` : "/api/admin/districts", {
        method: district ? "PUT" : "POST",
        body,
      });
      toast.success("구역 정보를 저장했습니다.");
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-3 rounded-md border border-border bg-muted/40 p-4">
      <div className="space-y-1.5">
        <Label htmlFor={`${ids}-name`}>구역 이름</Label>
        <Input id={`${ids}-name`} ref={first} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`${ids}-des`}>지정 고시</Label>
        <textarea
          id={`${ids}-des`}
          value={designation}
          maxLength={4000}
          rows={2}
          onChange={(e) => setDesignation(e.target.value)}
          className="w-full rounded-md border border-input bg-surface px-3 py-2 text-sm"
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`${ids}-chg`}>변경 고시</Label>
        <textarea
          id={`${ids}-chg`}
          value={change}
          maxLength={4000}
          rows={2}
          onChange={(e) => setChange(e.target.value)}
          className="w-full rounded-md border border-input bg-surface px-3 py-2 text-sm"
        />
      </div>
      <p className="text-xs text-muted-foreground">고시 번호·일자 등은 공식 문서를 확인해 직접 입력하세요. 시스템이 임의로 채우지 않습니다.</p>
      {error && (
        <p role="alert" className="text-sm font-medium text-danger">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={saving}>
          {saving ? "저장 중…" : "저장"}
        </Button>
        <Button type="button" variant="outline" onClick={onCancel} disabled={saving}>
          취소
        </Button>
      </div>
    </form>
  );
}
