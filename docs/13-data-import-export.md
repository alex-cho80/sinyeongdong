# 13. 데이터 가져오기 · 내보내기

코드: `backend/app/services/import_service.py`, `export_service.py`, 화면 `frontend/components/admin/ImportWizard.tsx`. 개발·테스트에는 합성 데이터만 쓴다.

## 1. 가져오기 흐름

업로드(DE/AD/SA) → **미리보기**(업무 테이블 변경 없음, 행별 오류·중복·충돌) → **승인**(AD/SA) → 필요 시 **롤백**(AD/SA). 미리보기는 폐기(DISCARDED)하거나 7일 뒤 만료(EXPIRED, 파싱 데이터 삭제)된다. 사용자당 미리보기 최대 5개. 승인 시 행에 `source='IMPORT'`, `import_batch_id`가 붙고 재구성·재집계가 1회 실행된다. 오류 행이 있으면 승인이 거부되고, "오류 행 제외"를 선택하면 나머지만 반영된다. 롤백은 그 사이 수정되었거나 다른 배치가 참조하는 행을 조용히 지우지 않고 409 충돌로 보고한다.

## 2. 파일 제한

| 항목 | 값 |
|---|---|
| 형식 | `.xlsx`, `.csv`(UTF-8 또는 CP949), 매직바이트 검사(xlsx는 `[Content_Types].xml`이 있는 zip) |
| 크기 | 5MB(Content-Length 없는 청크 업로드도 한도에서 차단) |
| 행·열 | 최대 50,000행, 100열 |
| xlsx 안전 | zip 엔트리 200개, 압축 해제 50MB, 압축비 100 이하, DOCTYPE/엔티티 거부, 수식은 값으로 읽지 않음 |
| 식별자 셀 | `pnu`, `register_id`, `mgmt_bld_no`, `owner_key`, `voter_id`, `agency_id`, `contact`는 **숫자 셀이면 행 오류**(앞자리 0·정밀도 손실 방지). `dong`, `ho`만 작은 정수 허용 |
| PNU | 정확히 19자리 숫자 |

## 3. 종류별 열 (`SPEC`)

| kind | 필수 | 선택 |
|---|---|---|
| `district_parcels` | `pnu` | `included_area_m2` (구역은 업로드 폼에서 선택) |
| `parcels` | `pnu` | `address`, `jimok`, `area_m2` |
| `buildings` | `register_id` | `mgmt_bld_no`, `name`, `main_use_name`, `etc_use_text`, `floors`, `total_floor_area_m2`, `household_count`, `dwelling_count`, `name_hint_villa` |
| `owners` | `owner_key`, `kind`, `display_name` | `agency_id`(PUBLIC 필수), `rrn_absent_in_register`, `address_mismatch`, `whereabouts_unknown`(+`whereabouts_note` 필수, AD/SA만), `whereabouts_note`, `contact`(AD/SA만) |
| `ownerships` | `owner_key`, `asset_type`, `verified` | `pnu`, `register_id`, `dong`, `ho`, `share_num`, `share_den` |
| `consents` | `voter_id` | `intent`, `document_submitted`, `confirmed_on`, `method`, `note` |

항상 거부하는 열: `housing_type*`(유형은 제안→확정 경로로만), `document_verified`(검토자가 화면에서), `withdrawn`(삭제된 개념 — 조용히 무시하지 않고 오류). 공유자 동의 인원(`joint_*`)은 가져오기로 넣을 수 없고 화면에서 입력한다. 불리언은 `true/false`, `예/아니오`, `o/x`.

가져온 편입 필지 목록이 공공 자료(토지대장·연속지적도·주소 API·건축물대장)와 맞는지는 `docs/22`의 교차 검증으로
확인한다(읽기 전용, 수정은 별도 확인 단계).

## 4. 내보내기

`GET /api/admin/exports/{report}?format=xlsx`(또는 `csv`). PDF는 Phase 3(화면에서 비활성).

| report | 내용 | 권한 |
|---|---|---|
| `parcels`, `buildings` | 자산 + `in_scope` 열 | 전체 관리자 역할 |
| `calculation` | 최신 산정 결과, 차단 사유, 면적 지표 | 전체 |
| `data_gaps` | 잠정 사유(소유권 미확인 등) 목록 | 전체 |
| `voter_units`, `consents` | 소유자 이름 포함 | **AD/SA만** |

- 모든 다운로드는 감사로그 `export`(보고서·형식·행 수). 권한 거부는 성공으로 기록되지 않는다.
- 셀이 `= + - @`(앞 공백·제어문자 제거 후)로 시작하면 `'`를 붙여 수식 실행을 막는다.
- 연락처는 어떤 보고서에도 포함되지 않는다.
- 응답은 `Content-Disposition: attachment` + `nosniff`.
