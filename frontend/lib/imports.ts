import { ApiError } from "./api";
import { detailCode } from "./connections";
import { errorMessage } from "./errors";

export const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
export const PREVIEW_TTL_DAYS = 7;

export interface ImportErrorRow {
  row: number;
  field: string;
  message: string;
}

export interface ImportSummary {
  rows: number;
  valid: number;
  error_rows: number;
  errors: ImportErrorRow[];
  errors_truncated: boolean;
  duplicates: number;
  conflicts: number;
  ignored_columns?: string[];
  columns?: string[];
  /** district_parcels: the list source used and where it came from */
  parcel_list_source?: string;
  parcel_list_source_from?: "form" | "file";
  applied?: Record<string, number | string>;
  rollback?: { removed: number; conflict_count: number; forced: boolean };
}

export interface ImportBatch {
  id: string;
  kind: string;
  filename: string;
  status: "PREVIEW" | "APPROVED" | "ROLLED_BACK" | "DISCARDED" | "EXPIRED";
  summary: ImportSummary | null;
  created_at: string | null;
  approved_at: string | null;
}

export interface RollbackConflict {
  table: string;
  id: string;
  reason: string;
  pnu?: string;
  register_id?: string;
}

export const CONFLICT_REASONS: Record<string, string> = {
  edited_since_import: "가져온 뒤 수정됨",
  referenced_by_other_rows: "다른 데이터가 참조 중",
  has_consent_history: "동의 이력이 있음",
  owner_has_consent_history: "소유자의 동의 이력이 있음",
};
/** Rollback 409 with a conflict list -> the list, otherwise null. */
export function rollbackConflicts(e: unknown): { count: number; items: RollbackConflict[] } | null {
  if (!(e instanceof ApiError) || e.status !== 409) return null;
  const d = (e.body as { detail?: unknown } | null)?.detail as { message?: string; conflicts?: RollbackConflict[]; conflict_count?: number } | undefined;
  if (!d || typeof d !== "object" || d.message !== "rollback conflicts" || !Array.isArray(d.conflicts)) return null;
  return { count: d.conflict_count ?? d.conflicts.length, items: d.conflicts };
}

const FIXED: Record<string, string> = {
  "not a valid .xlsx file": "올바른 .xlsx 파일이 아닙니다. 파일이 손상되었거나 다른 형식일 수 있습니다.",
  "only .xlsx and .csv files are accepted": "엑셀(.xlsx) 또는 CSV(.csv) 파일만 올릴 수 있습니다.",
  "empty file": "빈 파일입니다.",
  "file has no data rows": "데이터 행이 없습니다. 머리글 아래에 내용이 있는지 확인하세요.",
  "unsupported text encoding (use UTF-8 or CP949)": "문자 인코딩을 읽을 수 없습니다. UTF-8 또는 CP949(한글 엑셀 CSV)로 저장해 주세요.",
  "file is not a text CSV": "텍스트 CSV 파일이 아닙니다.",
  "malformed CSV": "CSV 형식이 올바르지 않습니다.",
  "column_map refers to an unknown column": "열 이름 매핑이 파일에 없는 열을 가리킵니다.",
  "workbook archive has too many entries": "엑셀 파일 구조가 올바르지 않습니다.",
  "workbook archive is too large when unpacked": "엑셀 파일이 압축을 풀었을 때 너무 큽니다.",
  "workbook contains a DTD declaration": "허용되지 않는 엑셀 파일입니다.",
  "workbook could not be read": "엑셀 파일을 읽을 수 없습니다.",
  "district not found": "정비구역을 찾을 수 없습니다. 구역 정보를 먼저 저장하세요.",
  "district_id is required for this kind": "정비구역을 먼저 저장해야 합니다.",
  "district no longer exists": "정비구역이 더 이상 없습니다. 구역 정보를 다시 확인하세요.",
  parcel_list_source_required: "목록 출처를 입력하세요. 파일에 '출처' 열이 있으면 그 값을 씁니다.",
  "parcel_list_source is too long (max 500)": "목록 출처는 500자 이하로 입력하세요.",
  preview_expired: `미리보기가 만료되었습니다(${PREVIEW_TTL_DAYS}일 경과). 파일을 다시 올려 주세요.`,
  rollback_conflict: "되돌리는 동안 데이터가 변경되었습니다. 다시 시도해 주세요.",
  "batch is not in PREVIEW state": "이미 처리된 미리보기입니다. 화면을 새로고침해 주세요.",
  "only a PREVIEW batch can be discarded": "미리보기 상태에서만 폐기할 수 있습니다.",
  "only an APPROVED batch can be rolled back": "승인된 가져오기만 되돌릴 수 있습니다.",
  "data changed since preview; run the preview again": "미리보기 이후 데이터가 바뀌었습니다. 파일을 다시 올려 주세요.",
  "import not found": "가져오기 기록을 찾을 수 없습니다. 미리보기는 7일 후 삭제됩니다.",
  roster_changed: "미리보기 이후 자산·소유자 정보가 바뀌어 미리보기를 다시 계산했습니다. 바뀐 내용을 확인한 뒤 다시 승인하세요.",
  roster_decisions_required: "같은 이름의 기존 소유자가 있는 행이 있습니다. '기존 소유자 사용' 또는 '새 소유자로 등록'을 고른 뒤 승인하세요.",
  "decisions are only valid for owner_roster": "명부 가져오기에서만 선택할 수 있습니다.",
  "not an owner_roster import": "명부 가져오기가 아닙니다.",
  too_many_previews:"미리보기가 너무 많습니다. 열려 있는 미리보기(최대 5개)를 승인하거나 폐기한 뒤 다시 시도하세요.",
};

export function importErrorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 413) return "파일이 너무 큽니다. 최대 5 MB까지 올릴 수 있습니다.";
    const detail = (e.body as { detail?: { message?: string; error_rows?: number } } | null)?.detail;
    if (typeof detail === "object" && detail && typeof detail.message === "string" && detail.message.startsWith("batch has error rows")) {
      return `오류 행이 ${detail.error_rows ?? "여러"}개 있습니다. 파일을 수정해 다시 올리거나 '오류 행 제외하고 승인'을 선택하세요.`;
    }
    const code = detailCode(e);
    if (code) {
      if (FIXED[code]) return FIXED[code]!;
      let m = /^missing required column\(s\): (.+)$/.exec(code);
      if (m) return `필수 열이 없습니다: ${m[1]}. 머리글 이름을 확인하거나 열 이름 매핑을 사용하세요.`;
      m = /^too many (rows|columns) \(max (\d+)\)$/.exec(code);
      if (m) return `${m[1] === "rows" ? "행" : "열"}이 너무 많습니다. 최대 ${m[2]}개까지 가능합니다.`;
      m = /^column '(.+)' is given more than once$/.exec(code);
      if (m) return `'${m[1]}' 열이 두 번 이상 지정되었습니다.`;
    }
  }
  return errorMessage(e);
}
