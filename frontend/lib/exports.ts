import { ApiError, handleUnauthorized } from "./api";
import { errorMessage } from "./errors";

export type ReportId = "parcels" | "buildings" | "voter_units" | "consents" | "calculation" | "data_gaps";
export type ExportFormat = "xlsx" | "csv";

export interface ReportSpec {
  id: ReportId;
  title: string;
  description: string;
  /** contains owner names: ADMIN / SUPER_ADMIN only (the backend answers 403 otherwise) */
  names: boolean;
}

export const REPORTS: ReportSpec[] = [
  { id: "parcels", title: "토지 목록", description: "등록된 필지(PNU, 주소, 지목, 면적, 출처) 전체.", names: false },
  { id: "buildings", title: "건축물 목록", description: "건축물 정보와 확정 유형('미분류' 포함), 세대·가구 수(대장 기준).", names: false },
  { id: "voter_units", title: "동의 대상 산정 명부", description: "법적 동의 대상 단위별 산정 결과와 제외 사유. 소유자 이름이 포함됩니다.", names: true },
  { id: "consents", title: "동의 현황", description: "동의 대상별 동의 상태·서류 제출·검증 현황. 소유자 이름이 포함됩니다.", names: true },
  { id: "calculation", title: "산정 결과", description: "동의율 산정 스냅샷(분모, 동의 건수, 의사 확인·공식 동의율, 목표 충족 여부).", names: false },
  { id: "data_gaps", title: "미확인 목록", description: "검증되지 않은 소유 정보, 소유 정보가 없는 필지, 유형이 미분류인 건축물 목록.", names: false },
];

export const PRIVACY_NOTICE = "개인정보가 포함된 자료입니다. 다운로드 이력이 기록됩니다.";
export const PDF_NOTICE = "PDF는 준비 중입니다. 지금은 엑셀(.xlsx)과 CSV만 받을 수 있습니다.";

export const exportUrl = (report: ReportId, format: ExportFormat) => `/api/admin/exports/${report}?format=${format}`;

export function exportErrorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 401) return "로그인이 만료되었습니다. 다시 로그인해 주세요.";
    if (e.status === 403) return "이 보고서를 내려받을 권한이 없습니다. 이름이 포함된 보고서는 관리자만 받을 수 있습니다.";
    if (e.status === 404) return "알 수 없는 보고서입니다.";
    if (e.status >= 500) return "서버에서 보고서를 만들지 못했습니다. 잠시 후 다시 시도해 주세요.";
  }
  if (e instanceof TypeError) return "서버에 연결하지 못했습니다. 네트워크를 확인한 뒤 다시 시도해 주세요.";
  return errorMessage(e);
}

export function filenameFrom(header: string | null, fallback: string): string {
  const m = header ? /filename="([^"]+)"/.exec(header) : null;
  const name = (m?.[1] ?? fallback).replace(/[\\/:*?"<>|\x00-\x1f]/g, "_");
  return name || fallback;
}

/**
 * Authenticated GET (session cookie) -> blob -> save. The file only ever lives in the browser's
 * download; nothing is cached or kept in app state.
 */
export async function downloadReport(report: ReportId, format: ExportFormat): Promise<string> {
  const res = await fetch(exportUrl(report, format), { credentials: "same-origin", headers: { Accept: "*/*" } });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    if (res.status === 401) handleUnauthorized();
    throw new ApiError(res.status, typeof (body as { detail?: unknown } | null)?.detail === "string" ? ((body as { detail: string }).detail) : `http_${res.status}`, body);
  }
  const blob = await res.blob();
  const filename = filenameFrom(res.headers.get("content-disposition"), `${report}.${format}`);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return filename;
}
