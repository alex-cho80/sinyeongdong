import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { apiFetch } from "./api";

export type HousingType = "DETACHED" | "MULTI_HOUSEHOLD" | "MULTI_UNIT" | "ROW_HOUSE" | "APARTMENT" | "NON_RESIDENTIAL" | "OTHER" | "UNCLASSIFIED";

export const HOUSING_TYPE_LABELS: Record<HousingType, string> = {
  DETACHED: "단독주택",
  MULTI_HOUSEHOLD: "다가구주택",
  MULTI_UNIT: "다세대주택",
  ROW_HOUSE: "연립주택",
  APARTMENT: "아파트",
  NON_RESIDENTIAL: "비주거",
  OTHER: "기타",
  UNCLASSIFIED: "미분류",
};

/** Types an operator can confirm. 미분류 is the "not confirmed" state, so it is not an option. */
export const CONFIRMABLE_TYPES: HousingType[] = ["DETACHED", "MULTI_HOUSEHOLD", "MULTI_UNIT", "ROW_HOUSE", "APARTMENT", "NON_RESIDENTIAL", "OTHER"];

export const WARNING_LABELS: Record<string, string> = {
  NAME_CONFLICT: "건물명이 가리키는 유형과 대장 기준 제안이 서로 다릅니다",
  USE_TEXT_CONFLICT: "주용도와 기타용도 표기가 서로 다르거나 여러 유형이 섞여 있습니다",
  MULTI_HOUSEHOLD_EXCEEDS_LIMITS: "다가구주택 요건(층수·세대수·연면적)을 넘습니다",
  ROW_VS_MULTI_UNIT_AREA_MISMATCH: "연면적이 연립·다세대 구분 기준과 맞지 않습니다",
  APARTMENT_FLOORS_BELOW_5: "아파트인데 5층 미만입니다",
  ROW_OR_MULTI_UNIT_FLOORS_ABOVE_4: "연립·다세대인데 4층을 넘습니다",
  NO_USE_TEXT: "대장에 용도 정보가 없습니다",
};

export const UNKNOWN_WARNING = "확인이 필요한 경고가 있습니다";

export const VILLA_HINT = "건물명에 '빌라'가 있으나 법적 유형이 아닙니다 — 대장 표기로 판단";

export interface HousingRow {
  id: string;
  name: string | null;
  pnus: string[];
  main_use_name: string | null;
  etc_use_text: string | null;
  floors: number | null;
  total_floor_area_m2: number | null;
  household_count: number | null;
  housing_type: string;
  suggested_type: string | null;
  basis: string | null;
  warnings: string[];
  name_hint_villa: boolean;
  confirmed_at: string | null;
}

export interface HousingPage {
  items: HousingRow[];
  total: number;
}

export const HOUSING_KEY = ["admin", "housing", "unconfirmed"] as const;

export const typeLabel = (t: string | null | undefined): string => (t && t in HOUSING_TYPE_LABELS ? HOUSING_TYPE_LABELS[t as HousingType] : "미분류");

export const useUnconfirmed = (page: number) =>
  useQuery({
    queryKey: [...HOUSING_KEY, page] as const,
    queryFn: () => apiFetch<HousingPage>(`/api/admin/housing/unconfirmed?page=${page}&page_size=50`),
    placeholderData: keepPreviousData,
  });
