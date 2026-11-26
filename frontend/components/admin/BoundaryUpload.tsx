"use client";

import { useId, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiFetch } from "@/lib/api";
import { CRS_OPTIONS, gisErrorMessage } from "@/lib/districts";

const MAX_BYTES = 10 * 1024 * 1024;

/** GeoJSON boundary upload. The file is parsed in the browser and sent as JSON; its content is never logged. */
export function BoundaryUpload({ districtId, onDone, onCancel }: { districtId: string; onDone: () => void; onCancel: () => void }) {
  const ids = useId();
  const [file, setFile] = useState<File | null>(null);
  const [epsg, setEpsg] = useState(4326);
  const [sourceDoc, setSourceDoc] = useState("");
  const [version, setVersion] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (!file) return setError("GeoJSON 파일을 선택하세요.");
    if (file.size > MAX_BYTES) return setError("파일이 너무 큽니다. (최대 10 MB)");
    if (!sourceDoc.trim()) return setError("출처 문서(고시명·번호 등)를 입력하세요.");
    if (!version.trim()) return setError("버전 이름을 입력하세요.");
    setError(null);
    setBusy(true);
    try {
      let geojson: unknown;
      try {
        geojson = JSON.parse(await file.text());
      } catch {
        setError("JSON 형식이 올바르지 않습니다. GeoJSON 파일인지 확인하세요.");
        return;
      }
      await apiFetch("/api/admin/gis/boundary", {
        method: "POST",
        body: { district_id: districtId, geojson, source_doc: sourceDoc.trim(), version: version.trim(), declared_epsg: epsg },
      });
      toast.success("정비구역 경계를 저장했습니다.");
      onDone();
    } catch (err) {
      setError(gisErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-3 rounded-md border border-border bg-muted/40 p-4">
      <div className="space-y-1.5">
        <Label htmlFor={`${ids}-file`}>경계 파일 (GeoJSON)</Label>
        <Input id={`${ids}-file`} type="file" accept=".geojson,.json,application/geo+json,application/json" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`${ids}-crs`}>좌표계 (CRS)</Label>
        <select
          id={`${ids}-crs`}
          value={epsg}
          onChange={(e) => setEpsg(Number(e.target.value))}
          aria-describedby={`${ids}-crs-help`}
          className="h-10 w-full rounded-md border border-input bg-surface px-3 text-sm"
        >
          {CRS_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <p id={`${ids}-crs-help`} className="text-xs text-muted-foreground">
          5186·5174·5181은 북쪽(Y) 좌표가 먼저 오는 순서입니다. 동부 지역 파일은 5179 또는 4326을 사용하세요. 좌표계가 틀리면 저장되지 않습니다.
        </p>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`${ids}-src`}>출처 문서</Label>
        <Input id={`${ids}-src`} value={sourceDoc} maxLength={500} onChange={(e) => setSourceDoc(e.target.value)} />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`${ids}-ver`}>버전 이름</Label>
        <Input id={`${ids}-ver`} value={version} maxLength={100} onChange={(e) => setVersion(e.target.value)} />
      </div>
      {error && (
        <p role="alert" className="text-sm font-medium text-danger">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>
          {busy ? "업로드 중…" : "경계 저장"}
        </Button>
        <Button type="button" variant="outline" onClick={onCancel} disabled={busy}>
          취소
        </Button>
      </div>
    </form>
  );
}
