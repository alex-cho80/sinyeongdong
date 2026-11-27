# 12. 보안·개인정보 설계

상세 점검 결과와 남은 과제는 `docs/19-security-audit.md`. 이 문서는 설계와 구현 요약이다.

## 1. 인증

| 항목 | 구현 |
|---|---|
| 비밀번호 | argon2id(솔트), 최소 12자, 초기·재설정 비밀번호는 다른 사람이 정하므로 `must_change_password` → 변경 전까지 다른 API 403 |
| MFA | 모든 관리자 역할 TOTP(설계서 §14-7). 비밀값은 `APP_SECRET_KEY`에서 HKDF(`info=mfa-secret`) 파생 키로 Fernet 암호화. 사용한 시간 스텝(`last_totp_step`) 이하 코드는 거부(재사용 방지). 최초 등록은 첫 로그인 때(신뢰 기반 — 의심되면 MFA와 비밀번호를 함께 재설정) |
| 세션 | 불투명 토큰, DB에는 sha256만. 쿠키 `sid` HttpOnly·Secure·SameSite=Strict. MFA 대기 세션 5분, 전체 세션 60분(`SESSION_TTL_MINUTES`). MFA 완료 시 토큰 교체. 성공한 재로그인은 제시된 세션 삭제 |
| CSRF | 세션 토큰 해시의 HMAC(키는 `APP_SECRET_KEY`에서 HKDF `info=csrf-token`), 모든 변경 요청에 `X-CSRF-Token` |
| 잠금 | (이메일, 클라이언트 IP) 5회/15분 + 계정 10회/15분(IP 무관) → 429. TOTP 실패도 합산. 비밀번호 변경 실패는 별도 키 |
| 실패 응답 | 모든 경우 401 `invalid credentials`. 없는 이메일의 감사 대상은 `email-sha256:<16hex>` |

## 2. 권한 (RBAC)

역할 5종: SUPER_ADMIN, ADMIN, DATA_ENTRY, CONSENT_REVIEWER, READ_ONLY(+ 공개). 백엔드 `require_role`이 강제하고 라우트별 표(`docs/08`)는 테스트가 전수 확인한다.

| 역할 | 할 수 있는 일 |
|---|---|
| SUPER_ADMIN | 전부 + 사용자 관리, API 키·엔드포인트 입력, 정책 승인, 편입 필지 목록 구청 확인 기록/해제, 감사로그 |
| ADMIN | 업무 데이터 읽기·쓰기, 가져오기 승인·롤백, 구역·경계, 유형 확정, 정책 초안, 연결 테스트·동기화, 연락처 열람·입력, 소재불명 확정, 서류 검증 |
| DATA_ENTRY | 자산·소유자·소유권 등록, 동의 의사·제출 입력, 가져오기 미리보기(승인 불가). 서류 검증·연락처·소재불명 플래그 불가 |
| CONSENT_REVIEWER | 읽기 + `document_verified`만 |
| READ_ONLY | 관리자 데이터 읽기만(연락처 제외) |

## 3. 개인정보

| 원칙 | 구현 |
|---|---|
| 주민등록번호 미수집 | 컬럼·스키마 없음, 요청에 RRN 형태 필드가 오면 거부, 저장값 패턴 스캔 테스트 |
| 소유자 연락처 | `CONNECTION_ENC_KEY` Fernet 암호화 저장. ADMIN/SUPER_ADMIN만 소유자 목록·상세에서 볼 수 있고(화면은 마스킹 후 행별 보기), 그 조회는 `owner.view_pii`로 감사(페이지당 1행). 현재 키로 복호화할 수 없는 연락처는 값 없이 `contact_unreadable: true`("연락처를 복호화할 수 없음 — 암호키 확인")로 내려가고 `owner.contact_unreadable`(건수만)로 감사. 화면 마스킹은 지역·통신사 번호 + 끝 4자리(`02-****-5678`, `010-****-5678`). 검색·정렬 불가, 내보내기 제외 |
| 소유자 이름 | 관리자 화면·이름 포함 보고서(ADMIN/SUPER만)에만. 세대 목록(`GET /api/admin/assets/buildings/{id}/units`)도 호마다 소유자 이름을 보여 준다(모든 관리 역할, 연락처 없음 — `test_pii_exposure`의 허용 목록에 `assets.units` 추가). 건축물을 고르지 않은 전체 호 목록(`GET /api/admin/assets/units`, (F))도 같은 권한·같은 행 모양(이름만, 연락처 없음 — 허용 목록 `assets.units.all`)이며 화면은 이름을 가려 보여 준다(`김*유`). 목록 조회는 소유자를 만들지 않는다 |
| 연속지적도(2D 데이터 API) 응답 | 도형과 PNU만 사용. 주소·공시지가 등 속성은 저장·감사·보고에 넣지 않음(테스트 `test_apply_stores_validated_geometry_with_its_source_and_is_idempotent`) |
| 공유지연명정보(V-World cnrdlnList) | **건수만** 사용(사용자 승인 D′). 공식 명세에도 성명·주소·지분이 없다(`docs/04` §3a). 필지별 공유인 수와 소유구분 등급만 저장(0010), 공유인일련번호·법정동·지번·기준일은 읽지도 저장하지도 않음, 소유자 행을 만들지 않음. 실행은 ADMIN/SUPER만(CSRF, 기본 미리 확인), 감사 `connections.co_owner_ref.fetch`는 건수만(PNU·코드 없음). 테스트 `test_apply_stores_only_counts_and_class_and_is_idempotent`, `test_no_extra_fields_are_stored_anywhere` |
| 세대 화면의 소유자 지정 | 이름은 사람이 입력(주민등록번호 칸 없음), 연락처는 ADMIN/SUPER만 선택 입력(암호화), 검증 여부는 명시적으로 선택. 자동·익명 소유자 생성 없음. 예외(사용자 Ruling (G)): 소유자 없는 호에서 동의를 고르면 확인 후 그 호의 **임시 소유자**("… 소유자(미확인)", 개인정보 없음 — 건물·동·호로 만든 자리표시 이름, 연락처 없음, 소유 정보 미검증)를 만든다. 감사는 id만. 전체 호 목록은 실명은 가리지만 임시 소유자 이름은 자리표시라 그대로 보인다 |
| 단독·건물/토지 목록 ((L)) | 세대 목록과 같은 권한·이름만(연락처 없음, 실명은 가림 표시, 임시 소유자 이름은 자리표시), 감사 id·건수만. 허용 목록 `assets.units.standalone`, `assets.units.land_only` |
| 공개 API | 집계 DTO만, 개인 필드 이름이 스키마에 없음, 작은 셀 숨김(화면은 5 미만 구간이 있으면 비율 대신 '일부 집계 비공개'라고 쓰고 보이는 건수만 표시 — 숨긴 칸을 되살리지 않음, (K)). (I) 세대 지표는 건축물대장 표제부 합계(실제 세대수 아님, 0으로 적힌 건축물 수 함께)와 가져온 전유부(호) 수·대상 건축물 수 — 모두 동의 정보가 아닌 건물 집계라 작은 셀 숨김 대상이 아니며 개인 식별 정보가 없다 |
| 공공 API 소유자 필드 | 어댑터가 폐기(저장 안 함) |
| 감사 | 로그인, 사용자 변경, 데이터 변경, 연락처 조회, 내보내기(거부는 성공으로 기록 안 함), recalc |
| 로그 | 비밀번호·TOTP·세션 토큰·CSRF·API 키·연락처가 앱 로그/감사에 남지 않음(테스트) |
| 백업 | 덤프에 소유자 이름과 암호화된 연락처가 들어 있음 → 암호화 보관(`docs/15` §7) |
| 보존 | 가져오기 미리보기 파싱 데이터 7일 후 만료·폐기(`IMPORT_PREVIEW_TTL_DAYS`). 그 외 보존 기간 정책은 **없음(확인 필요)** |

소유자 명부 확보 경로와 처리 근거(정보주체 동의 등)는 위원회 확인 항목이다(`docs/03` #4).

## 4. 비밀값

- `APP_SECRET_KEY`(세션 CSRF·MFA 키 파생), `CONNECTION_ENC_KEY`(API 키·연락처), DB 비밀번호는 `.env`(git 미추적)에만. `.env.example`은 placeholder이며 `change-me…` 값으로는 기동 거부. 운영(`APP_ENV`가 dev/test가 아님)에서는 `APP_SECRET_KEY` 32자 이상.
- API 키는 응답·로그·DB 어디에도 평문 없음(`****` + 끝 4자리만). 키 입력란은 SUPER_ADMIN에게만 렌더링, 저장 후 다시 표시하지 않음. 엔드포인트·제공자·종류를 바꾸면 키 재입력 필요(키가 새 호스트로 새는 것 방지).
- 키 교체 영향은 `docs/15` §6.

## 5. 네트워크·웹

- 외부 호출 SSRF 방지: https:443만, 사설·링크로컬 주소 차단, 검증 IP 고정, 리다이렉트 미추적.
- CSP: `default-src 'self'`, `script-src 'self' 'unsafe-inline'`(Next 인라인 하이드레이션 — nonce는 후속 과제), `frame-ancestors 'none'`, 운영에 `unsafe-eval`/`ws:` 없음. CORS 헤더 없음.
- 업로드: 5MB(가져오기)/10MB(GIS), 매직바이트, zip bomb, XXE 차단. 내보내기 수식 무력화.
- 공개 API: 캐시 60초, 캐시 미스만 클라이언트별 60회/60초, 429에 `Retry-After`.
- 클라이언트 IP 신뢰 모델: `docs/15` §4.
