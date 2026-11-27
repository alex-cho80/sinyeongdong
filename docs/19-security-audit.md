# 19. 보안 점검 보고서 (Task 17A)

작성: 2026-11-26. 범위: 설계서 §3·§11·§14 보안 수용 기준(권한 없는 개인정보 조회·동의서 다운로드 차단, API 인증 우회 방지,
파일 업로드, 개인정보 마스킹, Secret 노출)을 **명시적·통합 회귀 스위트**로 증명하고, 실제 결함과 의존성/정적 점검 결과를 정직하게 기록한다.
실행하지 못한 도구는 "실행 불가"로 적고 결과를 만들어내지 않는다. 합성 데이터만 사용했다.

## 1. 실행 방법

모든 점검은 컨테이너 안에서, **별도 compose 프로젝트(`SEC_PROJECT`, 기본 `t17a`)** 로 실행한다. 개발 스택(`phase1-mvp`)은 건드리지 않는다.

```bash
scripts/security-checks.sh backend    # pytest tests (전체) — repo 전체 스캔 테스트는 REQUIRE_REPO_SCAN=1 로 강제
scripts/security-checks.sh frontend   # vitest (XSS 렌더링, sink grep, 프로덕션 CSP) + tsc
scripts/security-checks.sh build      # next build(프로덕션) + 번들/CSP/소스맵/환경값 sentinel 점검 + next start 블랙박스 점검
scripts/security-checks.sh audit      # pip-audit, bandit, ruff, npm audit (네트워크 필요, 보고 전용)
scripts/security-checks.sh all        # backend + frontend + build
```

보안 테스트만: `docker compose -p t17a run --rm backend pytest tests/security -q`
(저장소 전체 스캔 3종 — tracked 파일 Secret 스캔, compose/.env.example, 프론트 소스 — 은 저장소를 마운트하지 않으면 **skip** 된다.
스크립트는 저장소를 마운트하고 `REQUIRE_REPO_SCAN=1` 로 skip 을 실패로 바꾼다. `tests/security/repo.py` 참고.)
Semgrep 은 `docker run --rm -v "$PWD:/src:ro" -w /src semgrep/semgrep semgrep scan --metrics=off --config p/python ...` 로 별도 실행했다.

## 2. 테스트가 증명하는 것

| 파일 | 증명 내용 |
|---|---|
| `backend/tests/security/route_policy.py` + `test_route_policy.py` | 앱의 **모든 라우트**(재귀 walk, OpenAPI와 교차 검증)가 정책표에 분류되어 있음(미분류/삭제된 항목은 실패). 익명·MFA 대기 세션·5개 역할 × 모든 라우트 매트릭스: 역할 밖은 403, 익명/MFA 대기는 401, 허용 역할은 401/403 아님. 인증된 모든 변경(POST/PUT/PATCH/DELETE) 라우트는 `X-CSRF-Token` 없음/오값/다른 세션 값 → 403. 검증보다 인가가 먼저(빈 본문도 403). 공개 API는 GET 전용(405). `/docs`·`/openapi.json` 은 dev/test 에서만. |
| `test_pii_exposure.py`, `test_pii_audit.py` | 소유자 연락처가 (소유자·소유권·동의·이력·검증·GIS·내보내기(csv/xlsx)·가져오기 미리보기/errors.csv·감사로그·대시보드·공개 요약) **모든 엔드포인트 × 5개 역할** 응답에 없음(원문 + 숫자만 + 구분자 변형 스캔). 허용: 소유자 목록/상세에서 ADMIN/SUPER_ADMIN 만(양성 대조 포함). 연락처 검색·정렬 불가(오라클 차단), DB 전 테이블에 평문 연락처 없음(암호문만). 소유자 이름은 문서화된 응답에서만, 이름 포함 내보내기는 ADMIN/SUPER 만. 공개 API 스키마·실응답에 owner/name/phone/contact/document/voter_id/unit/ho/dong 류 필드 없음, 그 외 모든 GET 은 익명 401. 주민등록번호: DB 컬럼·모델·요청 스키마·마이그레이션·백엔드/프론트 소스·저장값 패턴 스캔(허용: `rrn_absent_in_register` 불리언과 "저장하지 않는다" 안내문). 로그(caplog DEBUG)·감사로그에 연락처/비밀번호/TOTP/세션토큰/CSRF/API키 없음. 연락처 조회(`owner.view_pii`)·내보내기가 감사됨, 거부된 내보내기는 성공으로 기록되지 않음. |
| `test_secret_exposure.py` | tracked 파일에 개인키 헤더/알려진 키 형식/Fernet 형태/고엔트로피 토큰 없음(스캐너 자체 시험 포함), `.env`·키 파일 미추적·`.gitignore`, compose 의 리터럴 비밀번호는 e2e 프로파일 서비스에만(DB명 `_e2e`), `.env.example` 은 placeholder 만이며 Settings·compose 변수 전부 문서화, placeholder 비밀값으로는 기동 거부. API 키: 저장·교체·테스트·동기화(성공/실패, 업스트림 오류에 키가 섞여도)·로그 후 **모든 엔드포인트 × 5개 역할 응답, DB 전 행, 앱 로그, 감사로그**에서 평문/URL인코딩/base64/hex/Basic 형태 없음. 응답 스키마에 api_key/secret/password 필드 없음. `NEXT_PUBLIC_*` 는 허용 목록만, 프론트에 하드코딩 키 없음. |
| `test_uploads_and_injection.py` | 경로조작·이중확장자·잘못된 매직바이트 파일명/내용, zip bomb(고압축비·중첩·엔트리 과다·`../` 엔트리), XXE/DOCTYPE(UTF-8/UTF-16/대소문자/엔티티만) → 거부 또는 미해석(파일 내용이 DB/응답에 없음), Content-Length 없는 청크 초과 업로드가 한도에서 끊김(imports 5MB, gis 10MB), 모든 리포트(csv/xlsx)·errors.csv 수식 무력화, **모든 목록/상세 GET 의 모든 쿼리 파라미터 × 18개 SQLi 페이로드** 500 없음·정렬 화이트리스트 422·결과 확대 없음·테이블 무손상, 저장형 XSS 가 JSON 문자열로만 왕복, 4xx 가 입력을 반사하지 않음, 다운로드는 attachment+nosniff. |
| `test_input_robustness.py` | 위 스윕에서 발견된 500 3종의 회귀 테스트(§4). |
| `test_sessions_and_csrf.py` | 쿠키 플래그(HttpOnly·Secure·SameSite=Strict·Path=/·host-only·Max-Age) 로그인/MFA/로그아웃, 쿠키만이 자격(헤더/쿼리 불가), 세션 토큰 해시 저장, MFA 완료 시 토큰 교체·구 토큰 폐기, 세션 고정(공격자 쿠키 미채택), 로그아웃 서버측 무효화(재생 불가), 만료·비활성 사용자 거부, 로그인 실패 응답이 모든 경우 동일(401 `invalid credentials`, 쿠키 없음), 5회 실패 → 429(+TOTP 실패 합산, 창 만료 후 해제, 계정별), argon2id·솔트, 비밀번호 정책, 공개 API 30/분 → 429, CORS 헤더 전무(preflight 포함), API 응답 보안 헤더. |
| `frontend/tests/security-xss.test.tsx` | 동의 표·소유자·필지·건축물·정책 화면이 XSS 페이로드를 텍스트로만 렌더링(요소/이벤트 속성/`javascript:` 링크 미생성), `isHttpUrl` 우회 시도, 소스에 `dangerouslySetInnerHTML`/`innerHTML`/`eval`/`document.write`/`window.open`/`localStorage` 등 없음(grep), `_blank` 링크 `noopener`. |
| `frontend/tests/security-headers.test.ts` | 프로덕션 CSP: `unsafe-eval`·`ws:`·와일드카드·외부 오리진 없음, `frame-ancestors 'none'`, `object-src 'none'` 등, CORS 헤더 없음, `X-Powered-By` 없음, BACKEND_URL 비노출. |
| `scripts/security-checks.sh build` | 프로덕션 `next build`(NODE_ENV=production, `NEXT_PUBLIC_E2E` 미설정, sentinel 서버 환경값) 산출물에 e2e 훅(`__gisTest`, `NEXT_PUBLIC_E2E`) 없음(**양성 대조: `NEXT_PUBLIC_E2E=1` 빌드에서는 훅이 발견됨**), CSP 에 unsafe-eval/ws 없음, 브라우저 소스맵 없음, sentinel 환경값이 브라우저에 보이는 모든 산출물·`next start` 응답·정적 에셋에 없음, 응답 보안 헤더·CORS 없음. |

## 3. 변이(mutation) 검증 — 핵심 테스트가 실제로 실패함

변이는 임시로 적용 후 되돌렸고 커밋하지 않았다.

1. **라우트 정책 매트릭스** — `admin_districts.WRITE` 에 `Role.READ_ONLY` 추가:
   `test_role_matrix[READ_ONLY]` 실패 — `[('POST','/api/admin/districts',422,'disallowed role was not 403'), ('PUT','/api/admin/districts/{district_id}',404,'disallowed role was not 403')]`,
   `test_denial_happens_before_validation[READ_ONLY]`, `test_valid_body_does_not_bypass_role_gate` 도 실패 (3 failed, 25 passed).
2. **CSRF 누락** — `_check_csrf` 의 검사 무력화(`if False and ...`): `test_csrf_missing_is_403_on_every_authenticated_unsafe_route`, `..._wrong_token_...`, `test_csrf_token_from_another_session_is_rejected` 실패 (3 failed).
3. **연락처 노출** — `_can_see_contact` 가 항상 `True`: `test_contact_absent_from_every_endpoint_except_owner_register_for_admins[DATA_ENTRY|CONSENT_REVIEWER|READ_ONLY]`
   (`('owners.list', 200, ['010-1200-3400', ..., 'digits:01012003400', ...])`), 양성 대조, 비-admin 쓰기, 감사 테스트 실패 (6 failed).
4. **Secret 스캔** — tracked 파일에 가짜 `AKIA…` 삽입 + 연결 응답이 마스킹 대신 평문 키 반환:
   `test_no_secrets_in_git_tracked_files` → `['frontend/lib/utils.ts: known secret format AKIAABCD...']`,
   `test_key_is_masked_in_connection_responses`, `test_key_absent_from_every_endpoint_for_every_role[*]` → `[('connections', ['TEST-KEY-ROTATED-m+n/o=p&q r#7Wt3'])]` (7 failed).
5. **프로덕션 훅** — 수정 전 첫 프로덕션 빌드에서 **실제로 실패**(변이가 아닌 실제 결함, §4 F7):
   `FAIL no '__gisTest' in any built JS -- static/chunks/6784.2a655318ef0b98f6.js`, `FAIL no 'NEXT_PUBLIC_E2E' in any built JS`. `next.config.ts` 수정 후 16/16 통과.
6. **XSS 렌더링/ sink grep** — `ParcelsView` 주소 셀을 `dangerouslySetInnerHTML` 로 변경: `parcels and buildings tables`, `no dangerouslySetInnerHTML` 실패 (2 failed).

## 4. 발견 사항

심각도는 이 시스템(관리자 소수·개인정보 취급·합성 데이터 개발단계) 기준의 판단이다.

### 수정함 (회귀 테스트 포함)

| # | 심각도 | 내용 | 수정 |
|---|---|---|---|
| F1 | 중 | `/docs`, `/redoc`, `/openapi.json` 이 환경과 무관하게 공개(전체 내부 라우트 노출). 라우트 walk 중 발견. | `app/main.py: docs_kwargs` — `APP_ENV` 가 dev/test 가 아니면 비활성. `test_docs_disabled_outside_dev`(실제 `APP_ENV=prod` 서브프로세스 포함). |
| F2 | 중 | 소유자 연락처를 반환하는 조회(소유자 목록/상세, ADMIN/SUPER)가 감사로그에 남지 않음(설계서 §11 "개인정보 조회·다운로드 감사로그"; 내보내기만 기록). | `admin_people._audit_pii_view` — 연락처가 실제로 포함된 요청당 1행 `owner.view_pii`(대상, 건수만, 값 없음). `test_pii_audit.py`. |
| F3 | 중 | `.env.example` 의 `change-me…` placeholder 값으로도 기동됨(세션/CSRF 키, 암호화 키가 추측 가능한 값이 될 수 있음). | `config.py` — `APP_ENV=test` 외에는 placeholder 거부, dev/test 외에는 `APP_SECRET_KEY` 32자 이상. `.env.example` 에 생성 방법·선택 변수 문서화. `test_placeholder_secrets_are_refused_at_startup`. |
| F4 | 저 | SUPER 감사로그를 **존재하지 않는 actor 이메일**로 필터하면 500 (`func.false()` 가 PostgreSQL 에서 `false()` 로 렌더링). 주입 스윕 중 발견. | `sqlalchemy.false()` 로 교체. `test_audit_log_filter_by_unknown_actor_is_empty_not_500`. |
| F5 | 저 | 텍스트 필터(`q`, `action`, `target`…)에 NUL 바이트, 또는 bigint 를 넘는 `page` → psycopg `DataError` → 500(스택). | `errors.py` — `DataError` → 422 `invalid input value`(입력 미반사). `test_input_robustness.py`. |
| F6 | 저~중 | API 응답에 `nosniff`/`X-Frame-Options`/CSP/`Cache-Control: no-store`(개인정보 영역) 없음(내보내기만 일부). | `app/security/headers.py` `SecurityHeaders` ASGI 미들웨어(기존 헤더 미덮어씀, 413·오류 응답 포함). `test_security_headers_on_every_kind_of_api_response`. |
| F7 | 저 | 프로덕션 번들에 e2e 검사 훅(`window.__gisTest`)이 **죽은 코드로 포함**됨(`process.env.NEXT_PUBLIC_E2E` 가 미설정 시 인라인되지 않아 런타임 조회로 남음). 활성화는 불가하나 계획된 "프로덕션에 없음"을 위반. 빌드 점검에서 발견. | `next.config.ts` `env: { NEXT_PUBLIC_E2E: … ?? "" }` 로 빌드 시 상수화 → 최소화기가 제거. `security-scan-build.mjs`(양성 대조 포함). |
| F8 | 정보 | `.env.example` 에 선택 변수(`IMPORT_PREVIEW_TTL_DAYS`, `FEATURE_MAP`, `FRONTEND_PORT`, `NEXT_PUBLIC_SITE_TITLE`) 누락. | 문서화. 테스트가 Settings/compose 변수 전부 문서화됐는지 확인. |

### 미수정 — 관리자가 일정 조정 필요

| # | 심각도 | 내용 | 상태 |
|---|---|---|---|
| N1 | 중 | 로그인 잠금 키가 `(이메일, 클라이언트 IP)`: IP 를 바꾸며 시도하면 IP당 5회씩 추측 가능, 한 IP 에서 여러 계정에 동일 비밀번호 대입(스프레이)은 제한 없음. 보완 통제: TOTP(MFA). | `xfail(strict)` `test_account_lockout_is_independent_of_source_ip` — 계정 단위 카운터(또는 IP+계정 이중 카운터) 필요. |
| N2 | 저 | TOTP 코드가 유효 창(±1 스텝) 안에서 재사용 가능(사용 코드 기록 없음). | `xfail(strict)` `test_totp_code_cannot_be_replayed`. |
| N3 | 중 | **리버스 프록시 뒤에서 `request.client.host` 는 프론트(Next) 컨테이너 주소**. uvicorn 이 신뢰 프록시를 모르면 공개 API 한도(30/분)가 **모든 방문자가 공유하는 단일 버킷**이 되고(포털 가용성), 로그인 키의 IP 도 고정된다. *코드 열람으로 판단, 실서버에서 라이브 검증하지는 않음.* | 미수정(배포 결정: `--proxy-headers`/`--forwarded-allow-ips`, 프록시가 덧붙인 `X-Forwarded-For` 사용). 테스트 없음(인프라). 17B 문서에 배포 전 확인 항목으로 기재 권고. |
| N4 | 저~중 | "API rate limiting"(§11)은 로그인(5/15분)과 공개 요약(30/분)에만 적용. 인증된 관리자 API 에는 한도 없음(대용량 내보내기 반복 등). | 미수정. |
| N5 | 정보 | 한도 카운터는 프로세스 메모리(단일 워커 가정). 다중 워커/인스턴스면 분산됨. | 미수정(규모 확인 후). |
| N6 | 저 | CSP `script-src 'self' 'unsafe-inline'`(Next 하이드레이션 인라인 스크립트; nonce 는 이후 강화 과제, `next.config.ts` 에 문서화). 프로덕션 CSP 에 `unsafe-eval`/`ws:` 는 없음(검증됨). | 미수정(문서화된 한계). |
| N7 | 정보 | Next 의 rewrite 프록시는 `/api/*` 응답에 Next 의 헤더 세트를 붙이지 않음(빌드 점검에서 확인) → `/api/*` 보안 헤더는 백엔드 `SecurityHeaders`(F6)에 의존. | 설계상 수용, 테스트로 고정. |
| N8 | 정보 | `docker-compose.yml` 은 개발용: 백엔드 `8000` 호스트 공개(프론트 우회), 프론트는 `next dev`. 운영 배포 구성(프로덕션 빌드, 백엔드 비공개)은 별도 필요. | 17B 문서 범위. |
| N9 | 정보 | 로그인엔 CSRF 토큰이 없음(세션 이전). SameSite=Strict 쿠키가 보완. | 수용. |
| N10 | 정보 | `/api/health/db` 는 익명 접근 가능(DB/PostGIS 정상 여부만 반환). | 수용(정책표에 PUBLIC 으로 명시). |
| N11 | 정보 | Phase 1 에는 **동의서 파일 업로드/다운로드 엔드포인트가 없다**(동의서 화면은 자리표시). "권한 없는 동의서 다운로드 차단"은 현재 존재하는 다운로드(내보내기 csv/xlsx, 가져오기 errors.csv)로 증명했고, 새 라우트는 정책표 미분류로 즉시 실패한다. | 해당 기능 도입 시 정책표에 등록. |
| N12 | 정보 | 빌드 시점에 `BACKEND_URL` 이 `.next/routes-manifest.json`·`required-server-files.json`(서버 디스크)에 고정된다(브라우저 노출 없음). 운영 빌드는 올바른 `BACKEND_URL` 로 해야 함. | 배포 문서 항목. |

## 5. 의존성 / 정적 점검 결과 (보고 전용, 자동 업그레이드 안 함)

실행 환경: 백엔드 이미지 `python:3.12-slim`(Python 3.12.16), 프론트 `node:22-alpine`(Node 22.23.5, npm 10.9.9). 도구는 컨테이너에서 실행했다.

| 도구 | 버전 | 결과 |
|---|---|---|
| pip-audit | 2.10.1 | 설치 환경 전체 감사(`pip-audit`, `-l --skip-editable`). **프로젝트 의존성(fastapi 0.165.0, starlette 1.10.0, pydantic 2.14.4, SQLAlchemy 2.1.9, psycopg 3.3.9, cryptography 50.0.2, openpyxl 3.1.5, defusedxml 0.7.1, python-multipart 0.0.34, argon2-cffi 25.1.0, PyOTP 2.12.1 등)에서 알려진 취약점 0건.** 이미지에 포함된 **pip 25.0.1 에 12건**(PYSEC-2026-1795/1796/196/2875/2876/3721; 수정 pip ≥ 25.3~26.2) — 실행 시 앱이 쓰는 패키지가 아니라 패키징 도구(저). 편집 설치된 `consent-backend` 자체는 PyPI 패키지가 아니라 감사 대상에서 제외. |
| npm audit `--omit=dev` | npm 10.9.9 | 총 3건: **critical 1 / high 1 / moderate 1** (low 0, info 0). 의존성 prod 173 / 전체 354. |
| bandit | 1.9.4 | 4건(High 1, Medium 1, Low 2) — 아래 참고. |
| ruff | 0.17.6 | 저장소에 ruff 설정이 없음. `--select E,F,S`: E501 353(줄 길이), F401 1(`app/models/assets.py` 의 미사용 `CheckConstraint`), S101 2, S324 1, S608 1. 보안 관련은 bandit 과 동일 항목뿐. |
| Semgrep | 1.186.0 (`semgrep/semgrep` 이미지) | 규칙 `p/python p/typescript p/react p/security-audit p/secrets`, 178개 경로, 오류 0, **2건**(아래). |

**npm audit 상세 (보고 전용)**

- `maplibre-gl` 5.24.1 — **critical** GHSA-jrc7-96c5-q579: `DOM.sanitize()` XSS 우회(범위 ≤ 6.4.0, 수정 6.19.0 = 메이저). **도달 불가로 판단**: 앱은 `Popup.setHTML`·attribution·`setText` 를 쓰지 않으며 `attributionControl: false`, 원격 타일/스타일 없음(코드 열람). 그래도 지도 라이브러리 메이저 업그레이드 일정 권고.
- `next` 15.5.29 / `postcss`(next 내부 8.4.31) — **high/moderate**: PostCSS `sourceMappingURL`(GHSA-6g55-p6wh-862q, GHSA-r28c-9q8g-f849, GHSA-fxqj-rqcc-2cmp), `</style>` stringify XSS(GHSA-qx2v-qp2m-jg93). 수정은 `next` 16.4.6(메이저). 빌드 타임 CSS 처리 경로라 런타임 노출 가능성은 낮다고 판단(공격자가 CSS 입력을 통제해야 함). 업그레이드 시점은 컨트롤러 결정.

**bandit / semgrep 항목**

- B324/`insecure-hash-algorithm-sha1` `app/engine/units.py:30` — `voter_id` 유도에 SHA-1. 보안 용도가 아닌 안정 ID 이므로 위험 낮음; `usedforsecurity=False` 표기 권고(저장된 ID 가 바뀌지 않는지 확인 필요하므로 알고리즘은 변경하지 않음).
- B608/S608, semgrep `avoid-sqlalchemy-text` `app/services/gis_service.py:626` — f-string 이 **상수 SQL 조각만** 조립하고 모든 값은 바인드 파라미터(`:limit`, `:bid`, `:x1`…). **오탐**; 주입 스윕(`bbox`, `simplify`, `limit`)도 통과.
- B101 `app/db.py:22`, `app/engine/rates.py:103` — `assert` 사용(최적화 모드에서 제거됨). 보안 검사에는 쓰이지 않음(저).

## 6. 수용 기준 대응

| 수용 기준 | 증명 |
|---|---|
| 권한 없는 개인정보 조회 차단 | 라우트 매트릭스 + 연락처 스캔(모든 엔드포인트×역할) + 감사 |
| 권한 없는 동의서 다운로드 차단 | 이름 포함 내보내기 ADMIN 한정(403), 거부는 감사에 성공으로 안 남음; 동의서 파일 엔드포인트는 Phase 1 에 없음(N11) |
| API 인증 우회 방지 | 익명/MFA 대기/쿠키 위조/만료/비활성/세션 고정/CSRF 전수 |
| 파일 업로드 취약점 | §2 업로드 행 |
| 개인정보 마스킹 | 연락처·이름·RRN·공개 스키마·로그 스캔 |
| Secret 노출 | 저장소/compose/.env.example/API 키 흐름/프론트 번들 |
| SQLi / XSS / CSRF / rate limit / CORS / 보안 헤더 | §2 각 행 (한계: N1–N6) |

## 7. 후속 과제 (Task 17B 추가, 2026-11-27)

위 §1~§6은 Task 17A 시점 기록이며 수정하지 않았다. 이후 Final fix wave(커밋 `3f3c7d6..4ed0885`)에서 바뀐 상태와 남은 과제를 여기에 덧붙인다. 근거: `.superpowers/sdd/2026-11-26-phase1-mvp/final-fix-wave-report.md`, 코드(`4ed0885`).

### 7.1 §4 미수정 항목의 현재 상태

| # | 현재 상태 |
|---|---|
| N1 로그인 잠금 키 | **수정됨.** (이메일, IP) 5회/15분 + 계정별 10회/15분(IP 무관). xfail → 통과(`test_account_lockout_is_independent_of_source_ip`, `test_account_limit_is_ten_and_ip_limit_stays_five`). 대신 아래 7.2-4 트레이드오프가 생김. |
| N2 TOTP 재사용 | **수정됨.** `users.last_totp_step`(0004), 같은/이전 스텝 코드 거부. xfail → 통과(`test_totp_code_cannot_be_replayed`). 단 경쟁 조건 남음(7.2-8). |
| N3 프록시 뒤 단일 버킷 | **수정됨.** `frontend/server.mjs` + uvicorn `--proxy-headers --forwarded-allow-ips`(7.2-5). 실제 프록시로 측정(Final fix wave). 공개 한도는 이제 캐시 미스만 60회/60초(§2의 "30/분"은 당시 값). |
| N4 관리자 API 한도 | 미수정(7.2-3). |
| N5 메모리 한도 | 미수정, `docs/15` §5에 운영 제약으로 기재. |
| N6 nonce CSP | 미수정(7.2-2). |
| N8 개발용 compose | `docker-compose.prod.yml` 추가로 해소(`docs/15` §1). |
| N12 BACKEND_URL 빌드 고정 | `docs/15` §10에 기재. |

### 7.2 남은 과제

| # | 심각도 | 과제 | 내용·근거 |
|---|---|---|---|
| 1 | 중(일정) | **maplibre-gl, next/postcss 메이저 업그레이드** | `maplibre-gl` 5.24.1 critical(GHSA-jrc7-96c5-q579, 수정 6.19.0, 도달 불가 판단), `next` 15.5.29 내부 postcss high/moderate(수정 next 16.x). 둘 다 메이저 업그레이드라 회귀 테스트(지도 e2e 10건 포함)와 함께 별도 작업으로 한다. |
| 2 | 저 | **nonce 기반 CSP** | 현재 `script-src 'self' 'unsafe-inline'`. nonce는 미들웨어 + 동적 렌더링이 필요(`next.config.ts` 주석). |
| 3 | 저~중 | **관리자 API 레이트리밋** | 로그인·비밀번호 변경·공개 요약에만 한도가 있다. 인증된 관리자의 대량 내보내기·동기화 반복 등은 제한 없음. 내보내기는 감사로 추적만 된다. |
| 4 | 저~중 | **피해자 계정 잠금(victim lockout) 트레이드오프** | 계정별 카운터 때문에 이메일만 아는 사람이 15분마다 10회 실패를 반복해 정상 관리자를 계속 막을 수 있다. 완화: MFA(비밀번호를 알아도 못 들어옴), 감사로그, 15분 창. 복구: 기다리거나 백엔드 재시작(메모리 카운터 초기화, `docs/15` §5). 근본 대책(CAPTCHA, 관리자 IP 허용 목록 등)은 미정. |
| 5 | 중(운영) | **X-Forwarded-For 신뢰 모델** | 백엔드는 `FORWARDED_ALLOW_IPS`(= Next 컨테이너 고정 주소)에서 온 XFF만 믿고, Next `server.mjs`가 실제 peer를 덧붙인다. TLS 프록시를 앞에 두면 **Next가 보는 그 프록시 주소를 추가해야** 하며, 빠뜨리면 오류 없이 모든 방문자가 한 버킷이 된다. 그 주소를 신뢰하면 같은 경로의 다른 연결이 XFF를 위조할 수 있으므로 프론트 포트를 프록시 전용으로 묶어야 한다. 시작 시 자체 점검은 없다. 상세 `docs/15` §4. TLS 구성은 미검증. |
| 6 | 정보 | **`APP_ENV=test`는 비밀값 검사를 건너뜀** | `config.py`의 `_require_secrets`는 `app_env != "test"`일 때만 필수·placeholder·길이 검사를 한다. `/docs`도 `test`에서 열린다. 운영에서 `test`를 쓰면 placeholder 키로 기동된다 → 운영 override는 `production`을 고정하며, 문서(`docs/15` §11)에 금지로 기재. 코드 가드는 없다. |
| 7 | 저 | **슈퍼관리자 잠금 전에 요청자 역할을 읽음** | `PATCH /api/super/users/{id}`는 의존성(`require_role(SUPER_ADMIN)`)에서 요청자 역할을 확인한 **뒤에** 활성 SUPER_ADMIN 행을 `ORDER BY id`로 잠근다(I10 교착 수정). 그래서 방금 강등된 요청자의 동시 요청이 역할 검사를 통과할 수 있는 짧은 창이 있다. "활성 슈퍼관리자 0명"은 잠금 안의 검사가 막는다. |
| 8 | 저 | **TOTP 재사용 경쟁 조건** | `mfa_verify`는 `last_totp_step`을 읽고 쓸 때 사용자 행을 잠그지 않는다(`SELECT … FOR UPDATE` 없음, R9). 같은 코드로 두 요청이 거의 동시에 오면 둘 다 통과할 수 있다. 공격자가 비밀번호와 실시간 코드를 모두 가져야 하는 상황에 한정. |
| 9 | 정보 | 키 교체 | `CONNECTION_ENC_KEY`: 단일 Fernet(MultiFernet 없음). **사전 병합 수정으로** 재암호화 CLI `python -m app.cli reencrypt-secrets`(dry run 기본, `--apply`는 한 트랜잭션, 감사는 건수만)가 생겼고, 키가 맞지 않는 연락처는 500 대신 `contact_unreadable`로 표시된다(`docs/15` §6.1, `docs/17` §9). 승인 대기 중인 가져오기 미리보기의 암호화 연락처는 재암호화 대상이 아니다. `APP_SECRET_KEY` 교체 시 전원 MFA 재등록(도구 없음). |
| 10 | 정보 | 백업 파일 | 개인정보 포함, `restore.sh`는 단일 트랜잭션 아님. `docs/15` §7. |
| 11 | 정보 | `/api/health/db` | DB 장애 시 예외 응답(500) 그대로, `postgis` 값은 쿼리 성공 시 항상 true(Task 1 기록). 익명 공개. |
| 12 | 정보 | 공개 집계 시간 추론(D1) | 캐시 60초 + 분 단위 `updated_at`이지만, 페이지를 지켜보면 단일 변경을 1분 안팎으로 알 수 있다. 일 단위 공개 모드 없음. |

### 7.3 이번(17B) 재실행 결과

`SEC_PROJECT=d17b scripts/security-checks.sh all` → `EXIT=0`(백엔드 945 passed, Vitest 309 passed + tsc, 빌드 점검 16/16, served 점검 포함 PASS 73 / FAIL 0). 원문 출력은 `docs/17-verification-report.md` §2.
