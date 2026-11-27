# 08. API 명세 (요약)

원본: FastAPI 라우터 `backend/app/api/*.py`. 역할 표는 `backend/tests/security/route_policy.py`(모든 라우트를 분류하지 않으면 테스트가 실패)를 그대로 옮겼다. `/docs`·`/openapi.json`은 `APP_ENV`가 정확히 `dev`/`test`일 때만 열린다.

공통:
- 인증: `sid` 쿠키(HttpOnly, Secure, SameSite=Strict). 변경 요청(POST/PUT/PATCH/DELETE)은 `X-CSRF-Token` 필수(없거나 틀리면 403).
- 익명 → 401, MFA 대기 세션 → 401(MFA 흐름 제외), 역할 밖 → 403, `must_change_password` 중 → 403 `password_change_required`.
- 목록: `q`, `sort`(화이트리스트), `page`, `page_size`(기본 50, 최대 200) → `{items, total}`.
- `/api/admin|super|auth` 응답은 `Cache-Control: no-store`, `nosniff` 등 보안 헤더.

역할 집합: ALL5 = SA·AD·DE·CR·RO, DATA_WRITE = SA·AD·DE, EDIT = SA·AD·DE·CR, ADMIN_SET = SA·AD, SUPER = SA.

## 공개·인증

| 메서드 | 경로 | 접근 |
|---|---|---|
| GET | `/api/health`, `/api/health/db` | 공개 |
| GET | `/api/public/summary` | 공개(캐시·클라이언트별 한도). 다른 메서드는 405 |
| POST | `/api/auth/login` | 공개 |
| POST | `/api/auth/mfa/enroll`, `/api/auth/mfa/verify`, `/api/auth/logout` | 대기 또는 전체 세션 + CSRF |
| POST | `/api/auth/change-password` | ALL5 + CSRF |
| GET | `/api/auth/me` | ALL5 |

## Super Admin

| 메서드 | 경로 |
|---|---|
| GET/POST | `/api/super/users` |
| PATCH | `/api/super/users/{user_id}` (역할·활성; 본인·마지막 활성 SA 보호) |
| POST | `/api/super/users/{user_id}/reset-mfa`, `/reset-password` (모든 세션 폐기) |
| GET | `/api/super/audit-logs` |

## 자산·사람

| 메서드 | 경로 | 역할 |
|---|---|---|
| GET | `/api/admin/assets/parcels[/{id}]`, `/buildings[/{id}]`, `/buildings/{id}/units`, `/units/{unit_id}` | ALL5 |
| POST/PUT | 위 자산 생성·수정 | DATA_WRITE |
| GET | `/api/admin/housing/unconfirmed` | ALL5 |
| PUT | `/api/admin/buildings/{id}/housing-type` | ADMIN_SET |
| GET | `/api/admin/people/owners[/{id}]` | ALL5 (연락처는 SA·AD만, 조회 시 `owner.view_pii` 감사) |
| POST/PUT | `/api/admin/people/owners[/{id}]` | DATA_WRITE (연락처·소재불명 플래그는 SA·AD만) |
| POST/PUT/DELETE | `/api/admin/people/ownerships[/{id}]` | DATA_WRITE |

## 동의·정책

| 메서드 | 경로 | 역할 |
|---|---|---|
| GET | `/api/admin/consents`, `/consents/superseded`, `/consents/{voter_id}/explain` | ALL5 |
| PUT | `/api/admin/consents/{voter_id}` | EDIT. `document_verified`는 CR·AD·SA, 그 외 필드는 DE·AD·SA. `version` 불일치 → 409 `stale_version` |
| GET | `/api/admin/policies` | ALL5 |
| PUT | `/api/admin/policies` | ADMIN_SET (초안; `approved=true`는 SA만). 비율은 `"2/3"` 같은 문자열, JSON 숫자 거부 |
| POST | `/api/admin/policies/{version}/approve` | SA. 면적 요건 정책 → 422 `AREA_RULE_NOT_IMPLEMENTED` |

## 대시보드·검증·이력·내보내기

| 메서드 | 경로 | 역할 |
|---|---|---|
| GET | `/api/admin/dashboard` | ALL5 |
| GET | `/api/admin/validation/summary`, `/validation/{check}` | ALL5 |
| GET | `/api/admin/history/consents`, `/history/ownerships` | ALL5 |
| GET | `/api/admin/exports/{report}?format=xlsx` (또는 `csv`) | ALL5; `voter_units`·`consents`(이름 포함)는 SA·AD만. report: `parcels`, `buildings`, `voter_units`, `consents`, `calculation`, `data_gaps` |

## 구역·GIS (`FEATURE_MAP=false`면 `/api/admin/gis/*` 전부 404)

| 메서드 | 경로 | 역할 |
|---|---|---|
| GET | `/api/admin/districts` | ALL5 |
| POST/PUT | `/api/admin/districts[/{id}]` | ADMIN_SET |
| GET | `/api/admin/gis/status`, `/parcels.geojson`, `/boundary.geojson`, `/parcels/{pnu}` | ALL5 |
| POST | `/api/admin/gis/boundary`, `/parcels-geojson`, `/identify` | ADMIN_SET (본문 최대 10MB) |

## 가져오기

| 메서드 | 경로 | 역할 |
|---|---|---|
| GET | `/api/admin/imports[/{batch_id}]`, `/{batch_id}/errors.csv` | ALL5 |
| POST | `/api/admin/imports` (multipart, 최대 5MB) | DATA_WRITE |
| POST | `/{batch_id}/approve`, `/{batch_id}/rollback` | ADMIN_SET |
| POST | `/{batch_id}/discard` | DATA_WRITE |

kind: `parcels`, `buildings`, `owners`, `ownerships`, `consents`, `district_parcels`.

## 공공데이터 연결

| 메서드 | 경로 | 역할 |
|---|---|---|
| GET | `/api/admin/connections`, `/templates`, `/{id}/logs` | ALL5 (키는 `****끝4자리`만) |
| POST/PUT | `/api/admin/connections[/{id}]` | SA (키·엔드포인트·extra_params) |
| PATCH | `/{id}/enabled` | ADMIN_SET |
| POST | `/{id}/test`, `/{id}/sync`, `/sync-district/{district_id}` | ADMIN_SET |

## 공개 응답 `PublicSummary` 필드

`as_of`, `updated_at`(분 절사), `parcels`, `buildings`, `households`/`dwellings`(null 가능), `households_unknown_buildings`, `dwellings_unknown_buildings`, `voter_units`(null 가능), `counts{agree,disagree,pending,unknown}`(정수 또는 `{"suppressed":true,"lt":5}`), `intent_rate`, `official_rate`, `official_status`(OFFICIAL/PROVISIONAL/UNAVAILABLE), `target_ratio`, `additional_needed`, `trend[]`(Item S 후속: `{date, rate, basis}` — `basis` `ALL` = 그날의 `rate_all`, `OWNER_KNOWN` = item S 이전 스냅숏의 의사 확인 기준, `two-rates-api.md` §6b), `by_housing_type[]`, `data_source`(MOCK/REAL/MIXED), `basis_note`. 개인·세대별 필드는 스키마에 없다(`backend/app/schemas/public.py`).
