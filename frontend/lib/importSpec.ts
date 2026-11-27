/**
 * Column guide per import kind. Mirrors SPEC / IDENTIFIER_COLS / validators in
 * backend/app/services/import_service.py (the backend stays authoritative; this is only help text).
 */
export type ImportKind = "parcels" | "buildings" | "owners" | "ownerships" | "consents";

export interface ColumnSpec {
  name: string;
  required: boolean;
  /** how to type the cell */
  type: string;
  note?: string;
  /** only ADMIN / SUPER_ADMIN may use the column */
  adminOnly?: boolean;
}

export interface KindSpec {
  kind: ImportKind;
  label: string;
  summary: string;
  /** whole kind only for ADMIN / SUPER_ADMIN */
  adminOnly?: boolean;
  columns: ColumnSpec[];
}

const TEXT = "텍스트(TEXT 서식)";
const BOOL = "예/아니오 (또는 true/false)";

export const IMPORT_SPECS: Record<ImportKind, KindSpec> = {
  parcels: {
    kind: "parcels",
    label: "토지",
    summary: "필지(PNU)별 주소·지목·면적을 올립니다. 이미 있는 PNU는 중복으로 건너뜁니다.",
    columns: [
      { name: "pnu", required: true, type: TEXT, note: "숫자 19자리. 숫자 서식이면 앞자리 0이 사라집니다." },
      { name: "address", required: false, type: "텍스트" },
      { name: "jimok", required: false, type: "텍스트" },
      { name: "area_m2", required: false, type: "숫자", note: "0 이상, 소수 둘째 자리까지" },
    ],
  },
  buildings: {
    kind: "buildings",
    label: "건축물",
    summary: "건축물대장 번호별 건축물 정보를 올립니다. 주택 유형(housing_type) 열은 허용되지 않으며, 유형은 '건물 유형 확정'에서만 정합니다.",
    columns: [
      { name: "register_id", required: true, type: TEXT, note: "건축물대장 번호(중복 불가)" },
      { name: "mgmt_bld_no", required: false, type: TEXT },
      { name: "name", required: false, type: "텍스트" },
      { name: "main_use_name", required: false, type: "텍스트" },
      { name: "etc_use_text", required: false, type: "텍스트" },
      { name: "floors", required: false, type: "정수", note: "0 이상" },
      { name: "total_floor_area_m2", required: false, type: "숫자", note: "0 이상, 소수 둘째 자리까지" },
      { name: "household_count", required: false, type: "정수", note: "대장상의 세대수(법적 동의 대상자 수가 아님)" },
      { name: "dwelling_count", required: false, type: "정수", note: "대장상의 가구수(법적 동의 대상자 수가 아님)" },
      { name: "name_hint_villa", required: false, type: BOOL, note: "건물명에 '빌라'가 있는지 표시(법적 유형 아님)" },
    ],
  },
  owners: {
    kind: "owners",
    label: "소유자",
    summary: "소유자를 올립니다. 같은 파일의 소유 정보(ownerships)는 owner_key로 소유자와 연결됩니다. 개인 식별번호 열은 없습니다.",
    columns: [
      { name: "owner_key", required: true, type: TEXT, note: "가져오기 안에서 소유자를 구분하는 키(최대 100자)" },
      { name: "kind", required: true, type: "PRIVATE 또는 PUBLIC" },
      { name: "display_name", required: true, type: "텍스트" },
      { name: "agency_id", required: false, type: TEXT, note: "kind가 PUBLIC이면 필수: 재산관리청 이름(예: 서울특별시). 같은 이름 = 한 곳(구분용 이름, 정식 코드 아님)" },
      { name: "rrn_absent_in_register", required: false, type: BOOL },
      { name: "address_mismatch", required: false, type: BOOL },
      { name: "whereabouts_unknown", required: false, type: BOOL },
      { name: "whereabouts_note", required: false, type: "텍스트" },
      { name: "contact", required: false, type: TEXT, adminOnly: true, note: "관리자만 사용. 전화번호는 반드시 텍스트로 입력(숫자 서식이면 앞의 0이 사라집니다)" },
    ],
  },
  ownerships: {
    kind: "ownerships",
    label: "소유 정보",
    summary: "소유자와 자산(토지·건축물·전유부)을 연결합니다. 소유자(owner_key)는 먼저 가져오거나 이미 등록되어 있어야 합니다.",
    columns: [
      { name: "owner_key", required: true, type: TEXT },
      { name: "asset_type", required: true, type: "LAND, BUILDING 또는 UNIT" },
      { name: "verified", required: true, type: BOOL, note: "등기·대장 등으로 확인했는지(명시 필수)" },
      { name: "pnu", required: false, type: TEXT, note: "LAND이면 필수(19자리)" },
      { name: "register_id", required: false, type: TEXT, note: "BUILDING·UNIT이면 필수" },
      { name: "dong", required: false, type: TEXT, note: "UNIT용. 0 이상의 정수 또는 텍스트" },
      { name: "ho", required: false, type: TEXT, note: "UNIT이면 필수" },
      { name: "share_num", required: false, type: "정수", note: "지분 분자. share_den과 함께 입력(생략하면 1/1)" },
      { name: "share_den", required: false, type: "정수", note: "지분 분모(0보다 크고 분자 이상)" },
    ],
  },
  consents: {
    kind: "consents",
    label: "동의 현황",
    summary: "동의 대상(voter_id)별 동의 상태를 올립니다. 관리자만 사용할 수 있고, 되돌리면 가져오기 이전 값으로 복원됩니다.",
    adminOnly: true,
    columns: [
      { name: "voter_id", required: true, type: TEXT, note: "동의 대상 식별자(최대 64자)" },
      { name: "intent", required: false, type: "AGREE, DISAGREE, PENDING 또는 UNKNOWN", note: "보류(PENDING)와 미확인(UNKNOWN)은 다릅니다" },
      { name: "document_submitted", required: false, type: BOOL },
      { name: "confirmed_on", required: false, type: "날짜 YYYY-MM-DD" },
      { name: "method", required: false, type: "텍스트" },
      { name: "note", required: false, type: "텍스트" },
    ],
  },
};

export const IMPORT_ORDER: ImportKind[] = ["parcels", "buildings", "owners", "ownerships", "consents"];

export function visibleKinds(isAdmin: boolean): ImportKind[] {
  return IMPORT_ORDER.filter((k) => isAdmin || !IMPORT_SPECS[k].adminOnly);
}

export function columnsFor(kind: ImportKind, isAdmin: boolean): ColumnSpec[] {
  return IMPORT_SPECS[kind].columns.filter((c) => isAdmin || !c.adminOnly);
}

/** Header-only CSV (no row, so nothing can be mistaken for real data). */
export function sampleCsv(kind: ImportKind, isAdmin: boolean): string {
  return columnsFor(kind, isAdmin).map((c) => c.name).join(",") + "\n";
}

export const sampleCsvHref = (kind: ImportKind, isAdmin: boolean) => `data:text/csv;charset=utf-8,${encodeURIComponent(sampleCsv(kind, isAdmin))}`;
