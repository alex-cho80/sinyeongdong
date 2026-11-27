# 09. 동의 산정 규칙 — 잠정 정책 v0

> **이 문서의 모든 규칙은 "잠정 정책 v0"이다.** 시행령 제33조제1항제1호(주거환경개선사업)를 이 구역에 그대로 적용해도 되는지, 아래 해석이 맞는지는 **행정기관 확인 필요**다(`docs/03` §2). 이 시스템의 동의율은 추진 현황 지표이며 법적 해제 가능 여부를 판정하지 않는다.

코드: 엔진 `backend/app/engine/{types,units,rates}.py`(순수 Python, DB 비의존, `Fraction`만 사용), 데이터 연결 `backend/app/services/{consent_service,data_checks,scope}.py`. 엔진 테스트는 `@pytest.mark.provisional_policy`로 표시(`backend/tests/engine/`).

## 1. 산정 범위 (편입 필지 목록)

`services/scope.py`의 한 정의를 재구성·잠정 판정·검증 화면·내보내기·공개 집계가 공유한다.

- 필지: `district_parcels`에 있으면 범위 안.
- 건축물: 필지 중 **하나라도** 범위 안이면 범위 안(D5, 확인 필요).
- 전유부: 건축물을 따라감. 소유권: 자산이 범위 안이면 범위 안.
- 범위 밖 자산의 소유권은 동의 대상 단위를 만들지 않는다(검증 목록 `ownerships_outside_scope`, 사유 `OUTSIDE_DISTRICT`).
- **편입 필지 목록이 아예 없으면** 저장된 모든 데이터를 범위로 보되 결과를 `OFFICIAL_LIST_MISSING`으로 잠정 처리한다.
- **목록의 출처와 구청 확인**(마이그레이션 0006): 각 정비구역(`districts`)은 목록 출처(`parcel_list_source`)와 상태(`parcel_list_status`: `UNCONFIRMED` 기본 / `CONFIRMED`)를 가진다. 목록이 있는 구역 중 **하나라도 구청 확인 전이면 차단 사유 `OFFICIAL_LIST_UNCONFIRMED`** — 결과는 잠정(공식 동의율 `null`, 목표 판정 없음), 의사 확인 기준 동의율은 그대로 보인다. 목록 가져오기를 승인하면 상태가 `UNCONFIRMED`로 돌아가고 기존 확인 기록은 지워진다(바뀐 목록은 다시 확인). 확인 기록은 SUPER_ADMIN만, 근거 메모(1~500자, 예: 구청 공문 번호·일자) 필수(`PUT /api/admin/districts/{id}/parcel-list/confirm`, `/unconfirm`). 공개 화면은 "편입 필지 목록 미확인 (잠정)"이라고 말로 밝히고, 어떤 숫자도 공식으로 바꾸지 않는다.
  > **Ruling:** 확인 상태는 별도 목록 레코드가 아니라 `districts` 행에 둔다 — 목록은 이미 구역별 `district_parcels` 행으로만 존재하고(단일 구역 시스템), 상태는 "그 구역의 현재 목록"에 대한 것이기 때문이다. 목록 버전 이력은 없다(가져오기 배치·감사로그가 이력 역할).
- 주소 검색·반경 검색으로 구역 필지를 정하지 않는다(설계서 §16-3).

## 2. 동의 대상 단위 생성 (`engine/units.py::build_voter_units`)

| 규칙 | 구현 | 사유 코드 |
|---|---|---|
| 소유권이 하나도 없는 소유자 | 단위를 만들지 않음(분모를 늘리지 않음) | — |
| 한 소유자가 여러 자산 소유(다물권자) | 1개 단위 | — |
| 이름이 같은 다른 소유자 | 다른 단위(이름으로 병합하지 않음) | — |
| 같은 자산을 공유하는 사유(PRIVATE) 소유자 | 1개 단위로 병합. **자산 공유를 통해 전이적으로 연결된 소유자 전부**가 한 단위(union-find) | `CO_OWNERSHIP_MERGED` |
| 국·공유(PUBLIC) 소유자 | `agency_id`(재산관리청)별 1개 단위. 다른 기관끼리는 같은 필지를 공유해도 병합하지 않음 | — |
| PUBLIC과 PRIVATE가 같은 자산 공유 | 병합하지 않고 각자 단위 유지, 양쪽 표시 | `PUBLIC_PRIVATE_SHARED_ASSET` |
| 소재불명 | 단위 **구성원 전원**이 `whereabouts_unknown`일 때만 단위 제외(분모에서 빠짐, 출력에는 남음). 일부만 소재불명이면 제외하지 않음 | `WHEREABOUTS_UNKNOWN` |

`voter_id = "V-" + sha1(정규 JSON ["P", 정렬된 owner_id] 또는 ["G", 정렬된 agency_id])[:12]`. 입력 순서와 무관하며 구분자 충돌이 없다. 구성원이 바뀌면 `voter_id`도 바뀐다 → 이전 단위는 `active=false`로 보존되고 새 단위는 `intent=UNKNOWN`으로 시작한다(§7 주의).

`whereabouts_unknown`은 관리자 확정값이며 설정할 때 근거 메모(1~500자)가 필수, 설정·변경은 ADMIN/SUPER_ADMIN만 가능하다. `rrn_absent_in_register`, `address_mismatch`는 참고 표시일 뿐 자동 제외에 쓰이지 않는다.

## 3. 동의율 (`engine/rates.py::compute_rates`)

- **분모** = 제외되지 않은 활성 단위 수. 0도 허용(비율은 `null`).
- **공유 단위 기준**(`engine/rates.py::joint_status`): 구성원이 2명 이상인 단위는 아래를 모두 만족할 때만 동의로 센다. 이 조건은 **의사 확인 기준 동의 수에도 적용**된다.
  - 공유자 동의 수가 입력돼 있다 — 없으면 `JOINT_COUNTS_MISSING`.
  - `joint_total_count`가 **단위의 현재 소유자 수(인원)와 같다** — 다르면 `JOINT_COUNT_STALE`(입력 오류이거나, 재구성으로 구성원이 바뀐 뒤 남은 옛 값). 입력 시에는 API가 422 `joint_total_count_mismatch`(+`expected_total`)로 거부하고(R6), 이미 저장된 값이 나중에 어긋나면 조용히 세지 않고 "공유자 동의 확인 중"으로 분류해 검증 목록에 올린다.
  - `joint_agree_count / joint_total_count ≥ 정책 공유자 비율`(기본 3/4, 정확한 분수 비교) — 못 미치면 `JOINT_BELOW_THRESHOLD`.
  - 인원 기준인지 지분 기준인지는 확인 필요(**D4**, 미결) — 현재는 인원(소유자 수) 기준이다.
- **공유자 동의 확인 중**(`agree_incomplete_joint`): 위 조건을 못 채운 "동의" 공유 단위 수(사유별 `incomplete_joint_by_reason`). 두 동의율 어디에도 들어가지 않으며, 아래 §3.1처럼 따로 센다.
- **의사 확인 기준 동의 수** = AGREE + 공유 기준 충족.
- **공식 동의 수** = 위 + `document_verified=true`.
- **잠정(provisional)** 조건 — 하나라도 해당하면 공식 동의율은 `null`:
  - 승인 정책 없음 또는 목표 비율 없음 (`PROVISIONAL_POLICY_UNAPPROVED`)
  - 소유권 미확인 > 0 (`UNVERIFIED_ASSETS`, §5)
  - 데이터 차단 사유: `OFFICIAL_LIST_MISSING`, `MOCK_DATA_PRESENT`(범위 안 MOCK 행), `AREA_RULE_NOT_IMPLEMENTED`(면적 요건 정책이 승인돼 있는 경우)
- **목표 판정·추가 필요 수**(승인 정책이고 잠정이 아닐 때만): 이상(GTE) `ceil(목표×분모)`, 초과(GT) `floor(목표×분모)+1`에서 공식 동의 수를 뺀 값(0 이상). 잠정이면 `target_reached`·`additional_needed`는 `null`("달성"으로 보이지 않게).
- 목표 비율과 이상/초과 여부는 코드에 없다. Super Admin이 정책에 입력·승인한 값만 쓴다(기본값 없음). 승인 정책이 없을 때 엔진은 목표 없는 `PROVISIONAL_POLICY`(공유자 3/4)를 쓴다.

공개 상태: 스냅샷 없음 또는 분모 0 → `UNAVAILABLE`, 잠정 → `PROVISIONAL`, 그 외 `OFFICIAL`(`api/public.py`). 차단 사유 키(`blockers`)가 없는 **이전 버전 스냅샷은 잠정으로 읽는다**(공식 동의율 `null`, 사유 `SNAPSHOT_OUTDATED`, R3 — `consent_service.effective_result`).

### 3.1 집계 칸과 동의율의 일치 (사전 병합 수정 3)

> **Ruling:** 공개 `counts.agree`는 의사 확인 기준 동의율의 분자(`intent_agree`)와 같다. "동의"로 입력됐지만 공유자 동의가 성립하지 않은 공유 단위는 `counts.agree`에 넣지 않고 별도 칸 `counts.agree_incomplete_joint`("공유자 동의 확인 중 n건")로 보인다. 상태를 합치지 않는다 — 미회신 ≠ 비동의, 보류 ≠ 미확인이고, 이 칸은 비동의·미확인으로 옮기지 않으며 0%로 대신하지도 않는다. 검증되지 않은 것은 공식 동의율에 절대 들어가지 않는다. 다섯 칸(동의, 공유자 동의 확인 중, 비동의, 보류, 미확인)의 합은 언제나 분모다.

- 공개: 이 칸도 다른 칸과 같은 소규모 칸 숨김(`PUBLIC_MIN_CELL`, 보완 숨김 포함)을 따른다. 0이면 카드를 표시하지 않는다.
- 관리자: `counts_by_intent`는 입력된 의사 그대로(AGREE에 이 단위 포함)이고, 동의 요약·대시보드 스냅샷·산정 내보내기에 `agree_incomplete_joint`를 따로 보인다. 데이터 검증 화면 `agree_incomplete_joint` 목록이 단위별 사유(미입력/인원 불일치/기준 미달)를 보여 준다.
- 이 키가 없는 이전 스냅샷은 `AGREE − intent_agree`로 계산한다(정확히 같은 값).

## 4. 산정 근거(explain)

`GET /api/admin/consents/{voter_id}/explain`: `EXCLUDED_WHEREABOUTS_UNKNOWN`, `JOINT_COUNTS_MISSING` / `JOINT_COUNT_STALE` / `JOINT_BELOW_THRESHOLD`, `INTENT_ONLY` + `DOCUMENT_NOT_VERIFIED`, `INCLUDED`와 단위 사유(`CO_OWNERSHIP_MERGED` 등).

## 5. 소유권 미확인 (잠정 규칙 v0, `services/data_checks.py`)

범위 안 자산만 센다. 합계가 0보다 크면 잠정.

1. `verified=false`인 소유권
2. 토지 소유권이 없는 필지
3. 전유부가 **없는** 건축물 중 건물 소유권이 없는 것
4. 전유부 소유권이 없는 전유부

전유부가 있는 건축물은 전유부로만 판단한다(이중 계산 방지). **과보수 주의**: 건물 전체를 한 사람이 소유한 것으로만 등록하고 전유부별 소유권을 넣지 않으면, 전유부가 계속 "미확인"이라 결과가 잠정에 머문다. 행정기관 확인 전까지 의도적으로 보수적인 방향이다.

## 6. 엔진 밖 지표

- 공개 세대수/가구수: 범위 안 건축물 중 하나라도 값이 없으면 `null` + 미확인 건수(부분 합을 총계로 보이지 않음). 세대·가구 수는 동의 대상 수로 환산하지 않는다.
- 전체 토지면적·편입 면적: 값이 하나라도 없으면 `null` + 누락 건수(관리자 대시보드, 산정 내보내기).
- **면적 기준 동의율: 미구현(Phase 2)**. 면적 요건 정책은 승인 단계에서 422로 거부된다.

## 7. 알려진 한계와 확인 필요 (잠정 정책 v0 경고)

| # | 항목 | 현재 동작 | 필요한 확인/작업 |
|---|---|---|---|
| 1 | 전이적 병합 | A–B(p1), B–C(p2) → A·B·C 한 단위 | 행정기관 해석 확인. 대표 1인 규정이 자산별인지 연결 전체인지. |
| 2 | PUBLIC/PRIVATE 분리 | 같은 자산을 공유해도 별도 단위 | 행정기관 확인. |
| 3 | 시행령 제33조 적용 여부 | 이 구역 사업 유형에 그대로 적용 | 행정기관 확인(설계서 §11-3). |
| 4 | 과보수 | 전유부 있는 건축물은 전유부 소유권 필요 | 건물 전체 소유 인정 방식 확인. |
| 5 | 공유자 동의 기준 | 인원 수 비교. `joint_total_count`는 단위의 소유자 수와 같아야 한다(R6 수정: 입력 422, 어긋난 저장값은 `JOINT_COUNT_STALE`로 미반영) | 인원/지분 기준 확인(D4, 미결). |
| 6 | **지상권자 대표 1인** | **모델링 안 됨**(지상권 데이터 구조 없음) | Phase 2/3 또는 확인 후 설계(D2). |
| 7 | **필지 분할·합병 이력** | 모델링 안 됨. 분할·합병은 필지 수정/추가로만 반영, 이력 없음 | Phase 3(D2). |
| 8 | 면적 기준 동의율 | 미구현, 승인 거부 | Phase 2. |
| 9 | 경계 좌표계 | GeoJSON만(SHP 미지원). 허용 EPSG 4326/5186/5179/5174/5181. 5186·5174·5181은 축 뒤바뀜 방지를 위해 좌표계 적용 범위 ±0.2°로 검사하며, 이 범위가 대략 동경 125.8°~128.2°(중부원점대)라 **그 동쪽 자료는 거부**된다(서울 지역은 해당 없음). 동쪽 자료는 5179 또는 4326으로 변환해 올릴 것. 5174/5181 변환은 약 1m 수준으로만 확인. | 공식 경계 파일 확보 시 좌표계 확인. |
| 10 | voter_id 변경 | 구성원이 바뀌면 새 voter_id, 기존 동의 기록은 이월되지 않음 | `docs/15` §8 경고. |
| 11 | 다가구 가구수 | 동의 대상으로 환산 안 함(의도) | — |

## 8. 제외된 규칙

동의 철회 30일 기간, 국·공유지 30일 간주 동의는 사용자 지시로 구현하지 않는다. 철회는 일반 의사 변경이며 이력에 남는다. 의사·공유자 수·제출 여부가 바뀌면 서류 검증은 자동 해제된다.
