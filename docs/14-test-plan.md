# 14. 테스트 계획

설계서 §10: Pytest(엔진 단위), Vitest, Playwright(E2E), 보안 테스트. 테스트하지 않은 기능은 완료로 표시하지 않는다. 결과는 `docs/17`, 요구사항별 추적은 `docs/18`.

## 1. 계층

| 계층 | 위치 | 실행 | 데이터 |
|---|---|---|---|
| 엔진 단위(TDD) | `backend/tests/engine/` | pytest, `@pytest.mark.provisional_policy` | 순수 입력 |
| 도메인 | `backend/tests/domain/` | pytest | 건축물대장 용도 텍스트 |
| API | `backend/tests/api/` | pytest + TestClient, 실제 PostgreSQL/PostGIS(`consent_test` DB) | 합성 |
| 통합 | `backend/tests/integration/` | 마이그레이션 왕복, 어댑터(httpx MockTransport + 합성 fixture), GIS, 원자성·동시성 | 합성 |
| 보안 | `backend/tests/security/` | 라우트×역할 전수, CSRF, 세션, PII/Secret 스캔, 업로드·주입, 프록시·한도 | 합성 |
| 프론트 단위 | `frontend/tests/*.test.ts(x)` 24파일 | Vitest + jsdom, `tsc --noEmit` | 모의 응답 |
| E2E | `frontend/e2e/*.spec.ts` 9파일 | Playwright(공식 이미지 v1.65.1), 별도 DB `${POSTGRES_DB}_e2e` | 스펙별 시드/정리 |
| 빌드·배포 점검 | `scripts/security-checks.sh build` | 운영 `next build` 번들 스캔 + `next start` 블랙박스 | sentinel 값 |

## 2. 명령

```bash
make security                         # 릴리스 게이트 = scripts/security-checks.sh all (backend + frontend + build)
docker compose run --rm backend pytest -q              # 일반 실행: 저장소 전체 스캔 10개는 SKIP(끝에 경고)
docker compose run --rm --no-deps frontend npm test    # Vitest
docker compose --profile e2e run --rm --build e2e      # E2E
```

일반 `pytest`는 저장소를 마운트하지 않아 저장소 스캔 테스트(Secret·.env·compose·프론트 소스 등)를 **건너뛰며, 이것은 통과가 아니다**. 릴리스 판단에는 `scripts/security-checks.sh all`(저장소 마운트 + `REQUIRE_REPO_SCAN=1`)만 쓴다. 이 스크립트와 E2E는 자체 compose 프로젝트(`SEC_PROJECT`, `-p`)와 별도 서브넷(`APP_SUBNET`/`FRONTEND_IP`/`FRONTEND_E2E_IP`)으로 돌려 개발 스택을 건드리지 않는다.

## 3. 원칙

- 실제 공공 API를 호출하지 않는다. 어댑터 fixture는 공식 문서 형태를 본뜬 합성 응답이다(실데이터 미검증).
- RED 우선: 수정·기능은 실패하는 테스트로 시작했고, 핵심 테스트는 변이(코드를 일부러 되돌림)로 실패를 확인했다(`docs/19` §3, Final fix wave 보고서).
- E2E의 MOCK 시드 시나리오(`public.spec.ts` "MOCK-seeded database")는 기본 실행에서 설계상 SKIP(수동 시드 필요).
- 지도 E2E는 컨테이너의 소프트웨어 WebGL(SwiftShader)로 실제 렌더링 픽셀을 검사한다. 실제 GPU는 검증하지 않았다.

## 3.1 편입 필지 목록 출처·구청 확인 (0006)

`backend/tests/api/test_parcel_list_status.py`(기본 상태, 차단 사유 유무, 스냅샷·대시보드·공개·검증·내보내기 필드, 확인 RBAC 5역할·CSRF·메모 1~500, 감사, 재계산, 가져오기 출처 필수·파일 출처 대체·재가져오기 초기화·되돌리기 복원, 사용자 초안 CSV 형식), `tests/integration/test_migration.py::test_0006_*`, `tests/security/route_policy.py` 2행, `frontend/tests/parcel-list.test.tsx`. 변이 검사: 차단 사유 추가 줄을 지우면 5개 테스트가 실패함을 확인했다.

## 3.2 호(전유부)·건물명·세대별 동의 (0007)

`backend/tests/integration/test_bld_hub.py`(전유공용면적 어댑터: 필드·전유/공용·빈 결과 봉투·표제부 집합/동명칭), `tests/integration/test_sync_units_names.py`(집합 필지 호 가져오기·멱등·동 매핑·세대수 보고·단계 실패, 건물명 정확 번호 일치·불일치·관리자 이름 보호·names 단계만 실행), `tests/integration/test_migration.py::test_0007_*`, `tests/api/test_admin_assets.py`(이름 출처·주소), `tests/api/test_admin_dashboard.py::test_fill_building_names_endpoint_*`, `tests/api/test_unit_owner_consent.py`, `frontend/tests/units-consent.test.tsx`, `e2e/units-owner-consent.spec.ts`(호에 소유자 지정 후 동의).

## 3.3 필지 모양 (연속지적도, 0008)

`backend/tests/integration/test_cadastral.py`(OK FeatureCollection·다른 PNU·중복·NOT_FOUND·ERROR 코드 매핑·비JSON 일시 오류·알 수 없는 형태 진단·401·잘못된 PNU), `tests/integration/test_parcel_shapes.py`(미리 확인 무기록, 저장·출처·멱등, 속성 미저장, 면적 경고, 축 순서·자기교차·닫히지 않은 링, 파일 도형 유지, 연결 테스트 필요, Fatal 중단·차단기), `tests/api/test_fetch_parcel_shapes_api.py`(권한·CSRF·기본 미리 확인·404), `tests/integration/test_migration.py::test_0007_*`(0008 포함), `frontend/tests/parcel-shapes.test.tsx`, `frontend/tests/map.test.tsx` "(E) parcel outlines …".

## 3.3a 세대 화면 기본 목록 ((F), 전체 호)

`backend/tests/api/test_units_all.py`(건축물 표기·이름 없는 건축물 지번 표기·연락처 없음·소유자 미생성·요약 수, 소유자/동의/건축물 필터·검색·페이지·정렬, 잘못된 값 422, 로그인 필요), `tests/security/test_pii_exposure.py`(`assets.units.all`), `frontend/tests/units-all.test.tsx`(기본 목록·이름 가림·요약, 필터·정렬 서버 전달, 전체 목록에서 소유자 지정, 768px 미만 카드, `maskName`), `frontend/tests/consent-table.test.tsx` "(C) empty state …"(눈에 띄는 이동 버튼), `e2e/units-owner-consent.spec.ts` "(F) without picking a building …".

## 3.3b 공개 대시보드 디자인 ((H))

`frontend/tests/public.test.tsx`(41 — 기존 단언 유지: 동의·비동의·보류·미확인·공유자 확인 중 칸은 `ConsentComposition`으로 이동해 같은 단언; 새로: 구성 막대·비율, 빈 DB 상태·0% 없음, 동의 기준 표시 조건, 미확정 칩, 잠정 사유 목록, 제목 문구·읽는 법), `e2e/public.spec.ts`(빈 DB·MOCK 양쪽 상태에서 통과), `e2e/public-screens.spec.ts`(`SCREENSHOTS=1`일 때만: 375/768/1280 가로 스크롤 없음 + 스크린숏 → `docs/design-system/screens`).

## 3.3c 임시 소유자 ((G), 0011)

`backend/tests/api/test_provisional_owner.py`(9 — 이름·연락처 없음·미검증 소유 정보·동의 행 반환·같은 동작에서 동의 저장·감사 id만, 이름 없는 건축물은 지번, 역할(READ_ONLY·CONSENT_REVIEWER 403)·CSRF·409·404, 호마다 동의 대상(알려진 한계), 이름 확정 시 voter_id·동의 유지·다시 임시로 못 바꿈, 실제 소유자로 바꾸면 동의 대상 재생성·재검토 목록, 일괄은 관리자만·건너뜀·개수 제한, 소유자 필터·검증 경고·대시보드 숫자, **임시 소유자가 있으면 공식 동의율 없음**), `tests/integration/test_migration.py::test_0011_*`, `frontend/tests/units-provisional.test.tsx`(8), `units-consent`·`units-all`의 선택 가능 단언 갱신, `e2e/units-owner-consent.spec.ts` "(G) …".

## 3.3d 정직한 세대 지표 ((I))

`backend/tests/api/test_public.py`(0으로 적힌 건축물 수·전유부(호) 수와 대상 건축물 수, 호 없음 = null), `tests/api/test_admin_dashboard.py`(같은 묶음), `frontend/tests/public.test.tsx` "(I) …"(이름 '건축물대장 기준 세대수/가구수', ⓘ 안내, 전유부 카드, — 처리), `frontend/tests/dashboard.test.tsx` "(I) …", `frontend/tests/assets.test.tsx` "(I) per-building header …"(세대 및 전유부 관리의 건축물별 머리글: 대장 기준 세대수·가구수·전유부(호) 수, 주용도·지상 층수·연면적, 세대수 미기재 단독주택 안내·호 목록 없음 안내), `e2e/public.spec.ts`(API 값과 화면 일치), 공개 화면 스크린숏 재촬영.

## 3.3e 관리자 종합 대시보드 개편 ((J))

`backend/tests/api/test_admin_dashboard.py`(자료 확보·할 일 입력값·최근 작업 — 건수만, 파일 이름·오류 문구·이름 없음; 빈 DB), `frontend/tests/dashboard.test.tsx`(기존 단언 유지 + "(J) …" 6: 잠정 사유 한국어·수정 화면 링크, 해야 할 일 파생, 관리자 원자료 구성·산정 불가 시 비율 숨김, 자료 확보·최근 작업 표, 빈 상태, 오류 다시 시도), `e2e/admin-dashboard.spec.ts`(빈 DB·작업 상태, 375/1280 가로 스크롤 없음, 이름·연락처 없음; `SCREENSHOTS=1`이면 스크린숏).

## 3.3f 동/호 표기 (접미사 중복 없음)

`backend/tests/test_unit_labels.py`(실제 모양 값 11종), `tests/api/test_provisional_owner.py::test_provisional_name_never_doubles_a_suffix_with_real_register_values`, `tests/api/test_cli_fix_unit_labels.py`(미리 확인·적용·멱등·입력 이름 보존·감사 건수만), `frontend/tests/units-labels.test.ts`.

## 3.3g 지번 검색

`backend/tests/api/test_lot_search.py`(건축물·선택기·전체 호·토지 목록: '214-23', '214 23', '214-23번지', '신영동 214-23', '종로구 신영동 214-23번지', 본번만 '214'(214·214-* 만, 2140 제외), '213-2' vs '213-20', '구기동 27-10' vs '신영동 27-10', '산5', 이름·대장 번호, 여러 필지에 걸친 건축물 중복 없음, 전체 PNU), `frontend/tests/units-all.test.tsx` "지번 search texts", `e2e/units-owner-consent.spec.ts` "지번 search …". 규칙: 지번으로 읽히는 검색어는 PNU의 본번·부번 숫자로 정확히 맞추고(부분 문자열 아님), 동 이름은 필지 주소로 거른다(`api/_listing.py::parse_lot`, `lot_condition`).

## 3.3h 공개 화면 가독성 ((K))

`frontend/tests/public.test.tsx` "(K) …"(사용자 사례 '일부 집계 비공개'·보이는 동의 45건·숨긴 칸 유지·0% 없음, 목표 행·표시선은 목표가 있을 때만, `rateStates` 4가지) + 기존 단언 4건을 세 상태 문구로 갱신(의도 유지), `frontend/tests/dashboard.test.tsx`(관리자 정책 안내 문구), `e2e/public.spec.ts`(빈 DB '아직 자료 없음'·목표 행 없음), `e2e/public-screens.spec.ts`(suppressed 상태 추가, 4상태 × 375/768/1280).

## 3.3i 단독·건물·토지만 있는 필지 ((L))

`backend/tests/api/test_standalone.py`(11 — 목록·필터·건수·필지 소유자 제안·연락처 없음, 토지 '대' 기본·도로 토글, 건물 임시 소유자 = 건물 + 소유자 없는 필지 → 동의 대상 정확히 +1, 소유자 있는 필지 미변경, 권한·CSRF·409·404, 토지 임시 소유자, 일괄 관리자만, 실제 소유자로 바꾸기, 대시보드 할 일 건수, 공식 동의율 없음), `frontend/tests/standalone.test.tsx`(6), `tests/admin-nav.test.tsx`(13 메뉴), `e2e/standalone-owner-consent.spec.ts`(빈 DB, 단독주택 동의 → 저장, 동의 대상 +1; `SCREENSHOTS=1`이면 스크린숏).

## 3.3j 공개 화면 한 개의 히어로 ((M))

`backend/tests/api/test_public.py` "(M) …"(승인 정책 목표는 상태와 무관하게 `target`으로, 미승인·목표 없음·스냅샷 없음은 null, `target_ratio`·`additional_needed`는 공식일 때만 그대로; 하한 기본 꺼짐, 사용자 사례 45%, 숨김 없음·동의 숨김·UNAVAILABLE은 null; 작은 칸 전수 조합으로 하한 = 공개 칸만의 함수·실제 비율 이하·"5 미만" 표시 기준 이하·5의 배수, 사용자 사례 화면의 숨긴 칸 모호성 유지). `frontend/tests/public.test.tsx` "(M) …"(달성 동의율 = 의사 확인 기준·잠정 / 공식은 OFFICIAL+숫자만, 잠정 공식 수치 미표시, 목표 '4분의 3 이상'·75%·초과, 목표 없음 → 한 줄 안내, 표시선은 목표+수치일 때만, '목표까지 n%p'·도달은 공식만, 잠정은 판정 없음, 하한 '45% 이상'은 비공개 상태에서만, `<details>` '자세한 현황 보기'가 히어로 뒤에 있고 모바일 접힘·데스크톱 펼침·토글 유지) — 기존 단언은 같은 의도로 히어로 기준으로 갱신(두 카드 → 한 히어로). `e2e/public.spec.ts`(375px 접힘·44px 요약·Enter로 열림·가로 스크롤 없음, 1280px 펼침, MOCK 시드의 승인 목표 3/4 표시선·판정 없음), `e2e/public-screens.spec.ts`(empty / provisional / official-target / no-target / suppressed / suppressed-band × 375/768/1280).

> 사용자 결정 2026-12-02: '자세한 현황 보기'(`<details>`) 섹션은 공개 화면에서 제거됨(관리자 대시보드는 변경 없음). 위의 접힘·펼침·토글 유지, 375px 요약 44px·Enter, 1280px 펼침 검증은 "섹션 없음" 검증으로 대체: `public.test.tsx` "(user decision 2026-12-02) no '자세한 현황 보기' section …"(details/summary·구성·대상 규모·추이·'전체 필지'·'건축물대장 기준 세대수' 없음), `e2e/public.spec.ts`(375px 가로 스크롤 없음 + 섹션 없음, 1280px 섹션 없음, API 숫자 대조는 히어로 수치만). 구성·KPI 수치를 보던 단위 테스트는 히어로 기준으로 바꾸거나 부정 단언으로 대체; `KpiCards`·`TrendChart`·`ConsentComposition` 컴포넌트 단위 테스트는 그대로. 스크린샷은 재생성하지 않음.

## 3.3k 목표 동의율 설정/수정 (N)

`backend/tests/api/test_policy_target_edit.py`(수정 = 새 버전·이전 버전 불변, 변경 사유 감사 기록·목록 표시·공백/501자 거부·500자 보존, `expected_latest_version` 불일치 409·아무것도 안 만듦, 없는 `based_on_version` 422, 면적 요건 승인 불가 유지, 초안 역할(ADMIN 가능)·승인 SUPER_ADMIN만·CSRF, 사유 없는 기존 계약 불변), 기존 `test_policy_approve.py`·`test_admin_consents.py` 그대로 통과. `frontend/tests/target-rate.test.tsx`(퍼센트 표시 '= 75%'/'≈ 66.67%', 정수 퍼센트만 분수 변환·33.3 거부, 이상/초과 예시, 빈 상태·미리 채움 없음, 필수 항목 검증, 면적 요건 경고·승인 버튼 비활성, 저장 후 승인 두 번째 확인·요청 본문, 이전 버전 값 표시·차이 강조·변경 안내, 409, 대기 중 초안 승인, 대시보드 요약·역할별 링크). `e2e/settings.spec.ts` "목표 동의율 (N) …"(대화상자로 수정·승인 → 버전 2, `/api/public/summary`의 `target_ratio` 0.75, 대시보드 요약, 375px 넘침 없음). 화면: `docs/design-system/screens/settings-target-*.png`.

## 3.3l 세대·건물 소유자/동의 한 메뉴 + 중복 소유자 방지 ((P))

`backend/tests/api/test_owner_dedup.py`(경고 `duplicate_owner_names` — 공백·대소문자 무시 묶음, 가린 이름, 대시보드 `work.duplicate_owner_names`; `same_name` 조회 정규화·빈 값은 필터 없음), `tests/api/test_validation.py`(항상 있는 검사 목록에 추가). `frontend/tests/owners-consent-tabs.test.tsx`(요약 줄 건수·URL 탭·탭 전환이 URL 기록·기본 탭), `tests/owner-dedup.test.tsx`(등록된 소유자 선택이 첫 번째·선택됨·이름 검색, 같은 이름이면 묻기 → 기존 소유자 사용 = 새 소유자 없음, 다른 사람입니다 → 등록, 일치 없으면 바로 등록), `tests/owner-duplicates.test.tsx`(검증 열·링크, 대시보드 할 일), `tests/admin-nav.test.tsx`(12 메뉴), `tests/standalone.test.tsx`(탭 안의 표). `e2e/standalone-owner-consent.spec.ts`(`/admin/standalone` → `/admin/units?tab=buildings`·`?tab=land` 이동, 탭 전환 URL, 요약 줄), `e2e/owner-dedup.spec.ts`(실제 스택에서 '같은 사람인가요?' → 기존 소유자 사용, 소유자 수 불변), `e2e/login.spec.ts`(메뉴 12). 화면: `docs/design-system/screens/admin-owners-tabs-*.png`, `admin-owner-dedup-prompt-*.png`, `admin-standalone-*.png`(375/1280). 소유자 합치기 시험은 item Q 이후.

## 3.3m 소유자 명부 가져오기 (item U)

`backend/tests/api/test_owner_roster.py`(합성 이름만): 동/호 정규화(`2층302호`=`302`, `가동`=`가`), 지번 해석(동·산·본번·부번·PNU), 상태별 일치(호/건물/토지, 후보 여러 개 — 신영동/구기동, 편입 필지 밖, 찾지 못함 — `214`는 `214-x`·`2140`과 불일치, 주소 없는 목록 필지는 법정동 코드로 동 판단), 후보 고르기, 소유자 없는 자산 여러 개 = 새 소유자 1명(두 모집단 + 동의 반영·재계산), 기존 이름 → 선택 전 승인 409 → 기존 소유자 사용 / 새 소유자로 등록, 소유자 식별 키 일치, **임시 소유자 이름 확정**(같은 id·동의 의사·버전·이력 수·동의 대상 불변, 검증 '예' 반영), **여러 임시 소유자 = 합치지 않음**(각자 이름 확정, 동의 그대로, 같은 이름 2명 안내·`same_name` 조회 2), 공유 + 임시 소유자 → 고를 때까지 건너뜀, 기록된 동의와 다른 명부 의사 미반영, 다른 실제 소유자 → '공유자로 추가', 확인 필요 행은 건너뛰기 동의 필요 + 미리보기 후 데이터 변경 시 409 `roster_changed`·재계산, **되돌리기 전부 복원**(임시 이름·표시, 동의, 소유 정보 검증, 새 소유자·소유 정보·대지권 삭제, 동의 대상·두 동의율 원래대로, 감사에 이름 없음), 이후 수정 시 되돌리기 거부(일부 되돌리기 없음), 개인 식별번호·생년월일 열/값 거부·미저장, 확인 필요 CSV 수식 무력화·이름 없음, 역할(DATA_ENTRY 미리보기·가린 이름·선택 가능·승인 403, READ_ONLY 선택 403, CSRF), 연락처 암호화·미노출, 크기·형식 제한, 소재불명 사유·권한, 기존 종류 동작, 견본 CSV 무오류. `tests/security/route_policy.py`(새 경로 2개), `tests/api/test_recalc_hook.py`(선택 저장은 미리보기만), `test_pii_exposure.py`(주민번호형 열은 이제 거부 — 건너뛰기 승인만 가능). Vitest `frontend/tests/roster-wizard.test.tsx`(열 안내·머리글만 견본, 확인 문구, 상태 건수·행 처리·필터·후보/소유자 선택 POST, 승인 확인 창 → `skip_error_rows: true`, 결과 건수, 되돌리기 안내, 선택 남으면 승인 비활성, `roster_changed` 재계산, 일부 되돌리기 버튼 없음, 비관리자 가린 이름·승인 없음). e2e `frontend/e2e/owner-roster.spec.ts`(임시 소유자 + 동의 → 명부 업로드 → 확인 필요 필터·CSV 링크 → 확인 문구 → 승인 → 같은 id·이름 확정·동의 버전 그대로 → 되돌리기 → 임시 이름 복귀·동의 유지).

## 3.4 공유지연명 참고값 (D′, 0010)

`backend/tests/integration/test_co_owner.py`(문서 출력표 모양의 손 fixture: 일련번호 중복 제거·문서화된 요청 변수, 전체 페이지 읽기, 다른 PNU 무시·MIXED, 자료 없음 3종, 소유구분 이름→등급 16종, 오류 코드 매핑·키 제거, 비JSON·503 일시 오류·알 수 없는 형태 진단, 401·잘못된 PNU), `tests/integration/test_co_owner_ref.py`(미리 확인 무기록·감사, 저장·멱등·소유자 미생성·감사에 PNU·일련번호 없음, **추가 필드 미저장**, UNKNOWN 원 코드 보고, 연결 테스트 필요, 재시도·Fatal 중단·차단기), `tests/api/test_co_owner_ref_api.py`(권한·CSRF·기본 미리 확인·404·토지 API 필드), `tests/api/test_co_owner_checks.py`(불일치 경고·동의율 불변·입력 전체 인원 불일치·자료 없음 무경고·국공유지 개인 소유자), `tests/integration/test_migration.py::test_0010_*`, `frontend/tests/co-owner-ref.test.tsx`(실행 화면, 힌트·경고 로직, 검증 목록 열, 토지 목록 열·대화상자, 소유 정보 대화상자 힌트), `frontend/tests/consent-table.test.tsx` "(D′) …".

## 3.5 소유자별 동의 · 건물/토지 두 동의율 (0012)

- 엔진 `backend/tests/engine/test_rates.py`: 기존 단언(0 분모 → null, 미검증 동의서 공식 제외, 이상/초과 계산, 잠정이면 판정 없음 …)은 같은 의도로 **소유자별 입력**으로 옮김. 추가: 파생 결과 표(동의/도달 가능 미확인/보류/도달 불가 비동의, 정확한 분수 3/4), 정책 공유 비율 사용, 공유 단위 공식 = 검증된 구성원 수 기준, 같은 기관 여러 기록 = 전원 동의, 네 칸 합 = 분모, 대지 공유 호 소유자 5명 = 건물 5 + 토지 1, 한 번 입력한 동의가 두 동의율에, `land_count_each_coowner`, 토지 목표 없음 → 토지만 잠정(`LAND_TARGET_NOT_SET`), 토지 목표의 이상/초과, 차단 사유는 두 동의율 모두, 무작위 성질 시험(칸 합·공식 ≤ 의사, 동의 추가 시 단조).
- API: `test_admin_consents.py`(소유자별 PUT·낙관적 잠금·이력·검증 규칙·역할, 목록의 `population`/`members`/`result`/필터, 이전 PUT 없음, 정책 토지 목표·스위치·짝 검증·토지 목표 없는 승인 허용), `test_joint_counts.py`(공유 파생·기관 기록·`joint_partial` 검증/대시보드/내보내기·공개 칸·이전 스냅샷 미표시·소유자별 가져오기), `test_unit_owner_consent.py`(호 소유자 지정 → 미검증 대지권, 호 2명 = 건물 2·토지 1, 이미 가진 필지 중복 없음), `test_standalone.py`·`test_provisional_owner.py`(임시 소유자 + 대지권, 교체 시 대지권 이동·이전 동의 이력 종료), `test_public.py`(블록별 숨김 독립, 블록별 목표, 토지 목표 없음 사유), `test_legacy_snapshot.py`(0012 이전 스냅샷 → 두 동의율 모두 산정 불가, 레거시 공유 기록 재입력 목록), `test_imports.py`(owner_id/owner_key 가져오기, 0012 이전 배치 되돌리기 409).
- 마이그레이션 `backend/tests/integration/test_migration_0012.py`: **스크래치 DB**(`consent_migration_test`)에 실제 모양의 0011 행(사용자, 소유자 8, 필지·건물·호·소유권, 레거시 단위 8개와 기록 8·이력 7, 승인 정책, 레거시 스냅샷) → 0012: 기록·단위·소유자·소유권·스냅샷·정책 수 **불변**, 이력 = 7 + 이전된 소유자 6, 단일·기관 단위 값 그대로 복사, 공유 단위 미복사·기록 그대로, 비활성·소유자 없는 단위 미복사, 토지 목표 NULL, 제약(소유자당 1행, 이력 주체, 토지 목표+연산자) → 다운그레이드 후 건수·이력 행이 업그레이드 전과 **동일** → 재업그레이드 동일. 이어서 앱 재구성으로 레거시 단위 비활성·두 모집단 생성·공유 소유자 UNKNOWN 시작 확인.

## 3.5a 동의 입력 화면 — 소유자별 (0012 UI)

- Vitest `tests/units-consent.test.tsx`(공유 호: 공유자마다 선택 상자 '<이름> 동의', 파생 문구 '공유자 3명 중 1명 동의 · 대표 기준 4분의 3 이상 미달 → 미확인', 공유자 수 입력칸 없음, 한 공유자만 PUT, READ_ONLY·CONSENT_REVIEWER 비활성, 409 stale_version 되돌림), `tests/units-all.test.tsx`(마스킹된 이름으로 라벨, 실제 이름은 라벨에 없음, 칩 '건물'·'토지'와 '한 번 입력한 동의가 건물·토지 동의율에 함께 반영됩니다.'), `tests/consent-table.test.tsx`(동의 대상자 관리: 파생 문구 미달/충족, 칩, 읽기 실패 시 모집단 주장 없음, 768px 미만 카드에 같은 소유자별 컨트롤, 토지 탭 빈 상태 → 토지만 탭), `tests/owner-consent.test.tsx`(소유자 관리 동의 패널: 칩·단위별 결과·한 번 PUT·409 OWNER_NOT_IN_ANY_UNIT 되돌림·역할·빈/오류 상태, 목록 칸, 소유 정보의 산정 동의율 칩, 토지만 탭의 건물·토지 소유자), `tests/owners-consent-tabs.test.tsx`(요약 줄: 탭마다 동의, 건물·토지 단위를 더하지 않음).
- E2E `e2e/owner-populations.spec.ts`: (a) 호·단독·토지만 소유자 지정, 단독 소유자를 토지만 필지에도 지정 → 그 사람의 동의를 **한 번** 입력 → 두 단위 모두 동의, 건물·토지 집계 각 +1, 단독·건물 탭과 동의 대상자 관리 건물/토지 탭에 같은 값; (b) 공유자 3명 호: 1/3·2/3 미달 → 미확인, 3/3 충족 → 동의(서버 결과와 같음). 화면 375/1280 → `docs/design-system/screens/admin-owner-consent-*`, `admin-consents-land-tab-*`. 기존 `units-owner-consent`, `standalone-owner-consent`, `consent-entry`, `owner-dedup`은 라벨('<소유자> 동의')과 문구만 바뀜.

## 3.5b 소유자 미지정과 최소 동의율 (Item S)

- `tests/api/test_unassigned_assets.py`: 소유자 있는/없는 호, 단독, 건물 없는 대·도로 고정 자료에서 스냅숏 `unassigned_assets`·`denominator_all`·`rate_all`(정확한 분수, 하한 ≤ 의사 확인 기준), 세대·단독·토지만 탭 요약과의 일치, 공개·관리자 응답, 작은 셀(5 미만·`rate_all` null), 아무것도 없으면 `null`(0% 아님), 소유자 없는 대만 있으면 0/2.
- Vitest `public.test.tsx`(최소 수치 머리 숫자·캡션·둘째 줄, 소유자 미지정만 있으면 '산정 불가'+수, 공개 화면에 사유 상자·"잠정 수치라" 문장 없음), `dashboard.test.tsx`(막대=최소 수치, '소유자 미지정' 행).
- e2e `public.spec.ts`(MOCK 시드의 최소 수치 캡션, 사유 상자 없음), `admin-dashboard.spec.ts`(합성 응답: 47.3% 막대, "소유자가 확인된 137곳 기준 84.7%"), `public-screens.spec.ts` 'unassigned-lower-bound' 스크린숏.

- (S-4) `tests/api/test_building_composition.py`: 다물권자(호 2개, 호+단독), 공유 호, 소재불명 호, 소유자 없는 호·단독 고정 자료에서 `building_rate.composition` 전 항목과 항등식 `assets_total − not_counted_assets − merged_by_multi_owner = denominator_all`; 제외 없는 자료에서 `assets_total − merged_by_multi_owner = denominator_all`; 편입 필지 목록 범위; 국공유·사유 공유 호 → `merged_by_multi_owner` null(음수 아님); 빈 자료 0; 관리자 대시보드에 있고 공개 요약에는 없음; 이전 스냅숏(키 없음) → null. Vitest `dashboard.test.tsx`(`compositionLine`: 사용자 수치 문장, '−0' 생략, 소재불명 단계, null·불일치면 '→' 없음; 표 아래 줄; 토지·이전 스냅숏 없음; '참고(대장 기재값)' 한 칸, `stat-units` 없음), e2e `admin-dashboard.spec.ts` 합성 (S) 응답에 구성 줄·참고 칸 단언.

## 3.5c 국·공유지 소유자 산정 제외 옵션 (0014)

- `tests/api/test_public_owner_exclusion.py`: 옵션 꺼짐 = 법령 기본(재산관리청 기관마다 1단위, 미검증 행은 잠정 사유) + 스냅숏에 새 키 없음(바이트 동일); 옵션 켜짐 = 두 모집단에서 PUBLIC 단위 없음, `excluded_public_units`(건물 1·토지 2), PRIVATE 공유 단위·사유 그대로, 제외된 소유자의 미검증 행은 잠정 사유 아님, 미지정 0; 다시 끄면 법령 결과; 정책 API(ADMIN 초안, SUPER_ADMIN만 승인, DATA_ENTRY 403, 잘못된 값 422), 공개 `public_agency_excluded`; 소유자 종류 PRIVATE→PUBLIC(기관 ID 필수 422, 감사, 재계산, READ_ONLY 403).
- `tests/integration/test_migration_0014.py`: 0013→0014→0013→0014(스크래치 DB, 모든 버전 false, 행 수 동일).
- Vitest: 대화상자 체크박스(기본 해제, 문구, 확인 창, 전송, 수정 시 비교표), 카드 표시, 대시보드 '산정 제외(국·공유지 소유자)' 행(옵션 꺼지면 없음), 소유자 목록 '산정 제외(공공)'(옵션 켜졌을 때만), 종류 변경 시 기관 ID 함께 전송, 공개 현황 읽는 법 문장(옵션 켜졌을 때만).
- e2e `owner-populations.spec.ts` (0014): 건물 없는 대지의 PUBLIC 소유자 — 기본 산정, 옵션 켜면 제외(토지만 목록 배지, 대시보드 행), 끄면 다시 산정.

## 3.5d 재산관리청 이름 입력 (소유자 관리)

- API `test_public_owner_exclusion.py::test_korean_agency_names_are_accepted_normalised_and_suggested`: 한글 이름 허용, 앞뒤 공백 제거·연속 공백 축소, 기존 영문/코드 값 유효, 제어 문자·65자·공백만은 422, PRIVATE→PUBLIC 수정도 같은 정규화, `GET /people/agencies` 목록(READ_ONLY 포함). `…same_agency_name_is_one_unit…`: 공백만 다른 같은 이름 = 한 단위, 다른 이름 = 다른 단위.
- Vitest `owners.test.tsx`: 라벨 '재산관리청 이름 (예: 서울특별시, 종로구, 국토교통부)'과 도움말(접근성 설명), '기관 ID' 문구 없음, 기관처럼 보이는 표시명(서울특별시)이면 종류를 공공으로 바꿀 때 미리 채움(수정 가능), 사람 이름(김민구)은 채우지 않음, 저장 시 공백 정리, 이미 쓰인 이름 자동 완성(datalist).

## 3.5e 화면 전체 같은 기준(full basis)·추이·공개 화면 정리 (Item S 후속)

- 백엔드 `tests/api/test_public.py`: `test_trend_uses_rate_all_and_marks_old_snapshots`(S 이후 스냅숏은 `rate_all`·`basis: ALL`, 이전 스냅숏은 `intent_rate`·`OWNER_KNOWN`), `test_trend_day_with_withheld_rate_all_is_dropped_not_replaced`(소유자 미지정 3 = 작은 칸 → 그날 점 없음, 소유자 확인 기준으로 대체하지 않음), `test_trend_min_cell_one_hides_nothing`, `test_trend_zero_denominator_day_is_never_zero_percent`; 기존 추이 단언은 `{date, rate, basis}`로.
- Vitest `tests/full-basis.test.ts`(`fullBasisCounts`: 245/109/47.3·6.5·1.6·44.5%, 토지 2/11, 합 100.0 ± 반올림, '0.1% 미만', 0 합계 → 비율 없음, OFFICIAL·0·null·`{lt}`·`rate_all` 없음 → 그대로, 숨김 칸 → 합계 없음; `populationFigures`, `dashFullBasis`), `public.test.tsx`(자세한 현황·KPI 245/11, 미확인 109, 설명 문장 없음, 숨김 `{lt}`·OFFICIAL은 그대로, 추이 이전 방식 표시·한 점, 머리 숫자 아래 기준 줄·'승인된 정책 기준'·현황 읽는 법 없음, 막대 접근 이름에 기준 유지), `dashboard.test.tsx`(표 245 · '소유자 확인 137 · 미지정 108', 미확인 109 '(소유자 미지정 108 포함)', 84.7%·11.7% 없음, 0이면 이전 표, 주민 화면 미리보기 = 최소 수치).
- e2e `admin-dashboard.spec.ts`(합성 (S): 표·구성 막대 전체 같은 기준, 토지 2/11 = 18.2%), `public-screens.spec.ts`(같은 기준 + 이전 방식 추이 점, 스크린숏 재촬영), `public.spec.ts`(기준 줄·현황 읽는 법 없음, 숫자 테스트가 최소 수치와 같은 기준의 동의 대상을 따름; MOCK 시드 상태도 실행).

## 3.5f 건물 동의율 1차(중간) 목표 (0017)

- 엔진 `tests/engine/test_interim_target.py`: 공식 결과는 1차·2차 판정 모두(이상/초과 = 건물 `target_op`), 잠정(미검증 자산·미승인 정책)은 1차 표시선만 있고 판정·추가 필요 수 `None`, 토지 모집단에는 없음, 1차 목표가 없으면 예전과 같음, 분모 0 판정 없음.
- API `tests/api/test_policy_interim_target.py`: `PolicyIn` 거부(최종과 같음·큼, 최종 목표 없음, 0, 1 초과, 형식 오류 → 422, 행 없음), 선택·기본값 없음, 정확한 분수 저장·목록(`51/100`), DB 제약(같은 값 IntegrityError), 승인 흐름 → 스냅숏 `policy.interim_target_ratio`·`building_rate.interim_*`(공식 0건 → 미도달·1 필요)·토지 없음·관리자 대시보드·계산 내보내기 행, 1차 목표 없으면 정책 JSON·rate에 새 키 없음(입력 해시 동일), 잠정 보기에서 판정 지움, 공개 `building.interim_target`(판정 필드 없음, 잠정이어도 표시선, 1차 없음·미승인 → `null`, 토지 `null`), 공개 스키마 허용 목록(`interim_target`만), Pages 게시 문서에 포함.
- `tests/integration/test_migration_0017.py`: 0016→0017→0016→0017(스크래치 DB): 새 열 NULL 허용, 기존 정책 행·전체 행 수 그대로, 유효한 1차 목표(51/100 < 3/4)·큰 분수(bigint) 허용, 같은 값·큰 값·분모 없음·0·최종 없음은 제약 위반, 내리면 열 없음.
- Vitest `tests/interim-target.test.tsx`: 공개 히어로 표시선 두 개('1차 51%' 위, '2차 75%' 아래, 위치 = 데이터), 목표 칸 '1차 목표 51% · 2차 목표 75%', 막대 낭독 값, 다른 값(1/2·2/3 초과)도 데이터대로, 1차 없음·키 없음·최종 이상인 1차 → 예전 그대로('목표 75%' 하나), 공식 판정 줄 '2차 목표까지', 토지 없음; 관리자 `RateBar` 두 번째 표시선, 대시보드 카드(잠정: 두 목표 이름, 공식: 두 판정); 대화상자(빈 칸 기본, 최종 이상이면 오류·전송 없음, 유효하면 `interim_target_ratio` 전송, 없으면 키 없음, 수정 시 이전 버전 값 복사·비교표 행), 카드·요약 표시, 도우미(`interimError`, `rowBuildingTargets`).
- e2e `public.spec.ts` '(0017) two building targets': 합성 요약(page.route)으로 375/768/1280에서 두 표시선 글자·목표 칸·낭독 값, 두 글자 상자가 화면 안이고 겹치지 않음, 가로 스크롤 없음, 토지에는 없음. 기존 단언('목표 75%' 하나)은 1차 목표 없는 시드에서 그대로 통과.

## 4. 검증하지 않은 것

실제 공공 API 키·응답, HTTPS/TLS 프록시 뒤 배포, 실제 GPU, 운영 DB로의 백업 복구, 다중 워커, 실제 사용자 규모 부하, 자동 접근성 검사(axe), 실제 Safari/모바일 기기.
