# 신영동 너와나우리마을 주거환경개선지구 해제 동의현황 관리 시스템

Backend: FastAPI + PostgreSQL/PostGIS (`backend/`). Frontend: Next.js 15 + TypeScript + Tailwind (`frontend/`).
문서: `docs/01-overview.md`(문서 목록) · 배포/운영 `docs/15-deployment-operations.md`(운영 런북 §14) · HTTPS 프록시 `docs/15-https-reverse-proxy.md` · 검증 결과 `docs/17-verification-report.md` · 요구사항 추적 `docs/18-rtm.md` · 접근성 점검 `docs/20-accessibility-audit.md`.

> **상태: 개발 완료, 운영 준비 미완료.** 실제 공공데이터 인증키·공식 경계/편입 필지 자료·소유자 명부·행정기관의 산정 기준 확인이 아직 없고, 모든 동의율 규칙은 "잠정 정책 v0"이다(`docs/09`, `docs/17` §5).

## 실행 방법 (개발 스택)

```bash
cp .env.example .env            # 값을 채운다 (APP_SECRET_KEY, CONNECTION_ENC_KEY 등; change-me… 값이면 기동 거부)
docker compose up -d --build    # db + backend(:8000) + frontend(:3000)
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.cli create-superadmin --email you@example.org
```

`create-superadmin`이 출력하는 초기 비밀번호와 TOTP 주소(otpauth URI)는 한 번만 표시됩니다.
첫 로그인 때 화면에 QR 코드와 수동 입력 키가 나오므로 인증 앱으로 등록하세요. 초기 비밀번호는 첫 로그인 직후 반드시 바꿔야 합니다(그 전에는 다른 기능이 막힘). 기본 계정은 없습니다.

- 관리자: <http://localhost:3000/admin> (미인증 시 `/admin/login`으로 이동)
- 주민 조회 화면(로그인 없음, 조회 전용): <http://localhost:3000/> — 표시명은 `NEXT_PUBLIC_SITE_TITLE`(비밀 아님)로 바꿀 수 있습니다.
- 브라우저는 3000번 포트만 사용합니다. `/api/*`는 Next가 `BACKEND_URL`(기본 `http://backend:8000`)로 프록시합니다.
- 호스트의 3000번 포트가 사용 중이면 `FRONTEND_PORT=3100 docker compose up -d frontend`.
- 개발 compose의 백엔드는 호스트 8000번을 고정으로 씁니다(변수 없음). 같은 호스트에 두 번째 compose 프로젝트를 띄울 때는 `backend`를 `up`하지 말고 `docker compose -p <이름> run --rm backend …`(포트 공개 안 함)나 운영 override(백엔드 미공개)를 쓰세요.
- 세션 쿠키는 `Secure`입니다. `http://localhost` 밖(LAN IP, 도메인)에서는 HTTPS 없이는 로그인되지 않습니다(`docs/15` §9).
- API 문서(`/docs`)는 `APP_ENV=dev`일 때만 열립니다(compose 개발 스택 기본값).

## 테스트

```bash
docker compose run --rm backend pytest -q                         # 백엔드 (저장소 전체 스캔 10개는 SKIP — 통과 아님)
docker compose run --rm --no-deps frontend npm test               # Vitest
docker compose run --rm --no-deps frontend npm run typecheck
docker compose --profile e2e run --rm --build e2e                 # Playwright E2E (별도 DB)
docker compose --profile e2e down                                 # 정리
```

## 보안 점검 (릴리스 게이트)

```bash
make security          # = scripts/security-checks.sh all
```

백엔드 전체 테스트(저장소 전체 스캔 강제: 일반 `pytest`에서는 이 스캔들이 SKIP되고 실행 끝에 경고가 출력됩니다), 프런트엔드 Vitest + 타입 검사, 운영 `next build` 번들·CSP·헤더·`X-Forwarded-For` 점검을 자체 compose 프로젝트(`SEC_PROJECT`, 기본 `t17a`, 별도 서브넷)에서 실행합니다. 릴리스 전에 반드시 통과해야 합니다. 의존성 감사는 `make audit`(보고 전용, 네트워크 필요). 같은 호스트에서 다른 스택과 겹치지 않게 하려면 `SEC_PROJECT=<이름> APP_SUBNET=… FRONTEND_IP=… FRONTEND_E2E_IP=… scripts/security-checks.sh all`.

## 운영 배포 (요약 — 상세는 docs/15)

```bash
# .env: APP_SECRET_KEY(32자 이상)·CONNECTION_ENC_KEY 실제 값, APP_ENV는 override가 production으로 고정
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend alembic upgrade head
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.cli recalc
```

- `docker-compose.prod.yml`: Next 운영 빌드(`node server.mjs`, 바인드 마운트 없음), 백엔드는 개발 도구·`--reload` 없이 비루트 사용자로 실행하고 8000번은 외부에 **공개하지 않습니다**(프런트엔드 포트만 공개). 읽기 전용 루트 파일시스템, 헬스체크, 재시작 정책 포함.
- `BACKEND_URL`은 운영 이미지 **빌드 인자**입니다. 바꾸면 이미지를 다시 빌드해야 합니다.
- 클라이언트 IP: Next 서버(`frontend/server.mjs`)가 실제 접속 주소를 `X-Forwarded-For`에 덧붙이고, 백엔드 uvicorn은 `--proxy-headers --forwarded-allow-ips=$FORWARDED_ALLOW_IPS`(compose가 Next 컨테이너 고정 주소 `FRONTEND_IP`로 설정, `*` 금지)로 그 값만 믿습니다. 같은 호스트에서 compose 프로젝트를 하나 더 띄우면 `APP_SUBNET`/`FRONTEND_IP`/`FRONTEND_E2E_IP`를 다르게 지정하세요.
- HTTPS 리버스 프록시를 앞에 두면 Next가 보는 그 프록시 주소도 `FORWARDED_ALLOW_IPS`에 추가합니다(빠뜨리면 모든 방문자가 한 IP로 보임, `docs/15` §4). `/api/*` 프록시 시간 제한은 `NEXT_PROXY_TIMEOUT_MS`(기본 1,800,000ms = 30분, 구역 동기화 최대 시간).
- 백엔드는 단일 워커이며 공개 캐시·레이트리밋·로그인 잠금은 프로세스 메모리에 있습니다(재시작하면 초기화).
- HTTPS: `docs/15-https-reverse-proxy.md`(Caddy 예시 — 자체 서명 인증서로 시험함, 공인 인증서·실제 도메인은 미검증). 첫 배포 체크리스트·키 보관·백업 스케줄·복구 훈련·업그레이드·사고 대응은 `docs/15` §14.
- GitHub Pages 공개 화면: `docs/21-github-pages-publish.md`(관리자가 "공개 화면 갱신"을 누를 때만 집계 JSON을 `gh-pages`에 올림, 게시본은 항상 5 미만 가림·시험 데이터 거부, 정적 빌드 `cd frontend && npm run build:pages`, 워크플로 `.github/workflows/pages.yml`, 마이그레이션 0015).
- 운영 DB(`POSTGRES_DB`)에서 `alembic check`는 PostGIS tiger/topology 확장 표 때문에 항상 차이를 보고합니다. 제거 대상이 그 표들뿐이고 `add_`/`modify_` 항목이 없으면 정상입니다(`docs/15` §3).

### 마이그레이션 0006~0008 이후

`alembic upgrade head` 뒤 `docs/15` §3.4~3.7을 확인하세요: 0006 편입 필지 목록 구청 확인 상태(적용 후 `recalc`), 0007 건물명 출처(구역 동기화가 집합건축물의 호와 빈 건물명을 채움), 0008 필지 도형 출처(필지 모양 가져오기 — V-World 키에 2D데이터 API 필요). 공유지연명정보 연계는 보류(§3.7).

### 마이그레이션 0012 (소유자별 동의 · 건물/토지 두 동의율)

**백업 후** `alembic upgrade head` → `python -m app.cli recalc` → 시스템 설정에서 토지 목표 동의율 입력·승인. 단일 소유자·기관 단위의 기존 동의는 소유자별로 옮겨지고, 공유 단위 동의는 옮기지 않아 공유자별 재입력이 필요하다(데이터 검증 '이전 방식 공유 동의 기록'). 상세와 건수 확인 SQL은 `docs/15` §3.6e, 규칙은 `docs/09` §0.

### 재산정 (`recalc`)

`python -m app.cli recalc`(또는 개발 스택 `make recalc`): 동의 대상 단위를 다시 만들고 동의율을 재산정합니다(감사 로그 기록). 산정 엔진이 바뀐 버전을 배포한 뒤 한 번 실행하세요. 더 이상 만들어지지 않는 단위는 지우지 않고 비활성으로 남겨 재검토 목록에 표시합니다.

> **주의:** 이번 버전은 동의 대상 식별번호(`voter_id`) 생성 방식과 산정 범위가 바뀌었습니다. 이전 버전에서 동의를 입력한 DB에서 `recalc`를 실행하면 기존 단위가 모두 비활성이 되고 새 단위가 `미확인`으로 시작합니다 — **기존 동의 기록은 자동으로 옮겨지지 않습니다.** 이전 버전이 만든 스냅샷(`blockers` 키 없음)은 `recalc` 전까지 **잠정**으로 표시됩니다(공식 동의율 없음). 실행 전 `docs/15` §8을 읽으세요.

### 백업·복구

```bash
scripts/backup.sh                                   # pg_dump -Fc -> ./backups/consent-<db>-<UTC시각>.dump
COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml" scripts/backup.sh
TARGET_DB=consent_restore_check scripts/restore.sh backups/<파일>.dump   # 다른 DB로 복구 시험
```

백업 파일에는 개인정보(소유자 이름, 암호화된 연락처)가 들어 있습니다. 암호화해서 서버 밖에도 보관하고, 연락처를 읽는 데 필요한 `CONNECTION_ENC_KEY`는 덤프와 따로 보관하세요. 운영 DB로 복구할 때는 백엔드를 먼저 멈추고(대상 DB 이름 확인 입력), 복구 후 `alembic upgrade head`와 `app.cli recalc`를 실행합니다. `restore.sh`는 한 트랜잭션으로 복구하므로 덤프가 잘렸거나 손상되면 대상 DB가 그대로 남습니다(종료 코드 1). 검증된 것은 다른(스크래치) DB로의 백업→복구 왕복과 손상 덤프 시험뿐입니다(`docs/17` §V.1). 스케줄·서버 밖 암호화 사본·복구 훈련은 `docs/15` §14.4.

## 환경변수

전체 목록과 기본값은 `.env.example`과 `docs/15` §11. 필수: `POSTGRES_USER/PASSWORD/DB`, `DATABASE_URL`, `APP_SECRET_KEY`, `CONNECTION_ENC_KEY`. 주요 선택: `APP_ENV`, `PUBLIC_MIN_CELL`(기본 5; 1이면 작은 집계를 숨기지 않음 — 운영자 결정과 위험은 `docs/12` §3a, 운영 배포 시 재검토), `PUBLIC_CACHE_SECONDS`, `PUBLIC_RATE_LIMIT`, `PUBLIC_RATE_WINDOW_S`, `PUBLIC_RATE_BAND_ENABLED`(기본 꺼짐: 비율을 숨길 때 "n% 이상" 하한 공개, `docs/12` §3a), `FORWARDED_ALLOW_IPS`, `SESSION_TTL_MINUTES`, `PENDING_SESSION_TTL_MINUTES`, `IMPORT_PREVIEW_TTL_DAYS`, `FEATURE_MAP`, `APP_SUBNET`, `FRONTEND_IP`, `FRONTEND_E2E_IP`, `FRONTEND_PORT`, `NEXT_PROXY_TIMEOUT_MS`, `NEXT_PUBLIC_SITE_TITLE`, `BACKUP_DIR`. `APP_ENV=test`는 비밀값 검사를 건너뛰므로 테스트 외에는 쓰지 마세요. `CONNECTION_ENC_KEY`·`APP_SECRET_KEY` 교체 영향은 `docs/15` §6. `CONNECTION_ENC_KEY`를 바꿀 때는 `python -m app.cli reencrypt-secrets`(기본 dry run, `--apply`로 적용; 키는 `REENCRYPT_OLD_KEY`/`REENCRYPT_NEW_KEY` 환경변수)로 연락처·API 키를 재암호화합니다(`docs/15` §6.1).

## 프런트엔드 테스트 상세

### E2E (Playwright)

별도 데이터베이스(`${POSTGRES_DB}_e2e`)와 별도 backend/frontend 컨테이너를 쓰므로 개발 데이터는 건드리지 않습니다.
`backend-e2e`가 시작할 때 `frontend/e2e/seed_e2e.py`로 DB 생성, 마이그레이션, 테스트 전용 SUPER_ADMIN(비밀번호/TOTP 비밀키 고정)을 만듭니다.

동의 입력 스펙(`consent-entry.spec.ts`)은 `e2e-seeder` 서비스(`frontend/e2e/seeder.py`)를 통해 beforeAll에서 합성 데이터(테스트빌라, 소유자 A/B/C)와 역할별 테스트 사용자(DATA_ENTRY/CONSENT_REVIEWER/READ_ONLY)를 만들고 afterAll에서 모두 지웁니다. 스택 시작 시에는 아무것도 시드하지 않으므로 공개 화면의 빈 DB 테스트는 기본 실행에서도 항상 실행됩니다. MOCK 시드가 필요한 공개 화면 시나리오 1건은 기본 실행에서 SKIP됩니다.

연계/가져오기/건물 유형 스펙(`connections`, `import`, `housing`)도 같은 방식으로 시드하며, ADMIN 역할 테스트 사용자(`e2e-adminrole@example.org`)가 추가되었습니다. 이 스펙들은 합성 데이터와 가짜 인증키 문자열만 사용하고 외부 공공데이터 API를 호출하지 않습니다.

Playwright 이미지 태그는 `frontend/package.json`의 `@playwright/test` 버전과 같아야 합니다.

## 화면 안내

### 공공데이터 연계 화면에서 인증키 입력하기 (최고관리자)

`/admin/public-data` → 02 주소 API / 03 건축물대장 조회 / 04 토지대장 타일의 "연결 설정" → 서비스 이름, 엔드포인트("제안 주소 사용"으로 채울 수 있음), 인증키(붙여넣기), (토지대장만) V-World 등록 도메인 입력 → 저장 → "연결 테스트". 인증키는 저장 후 다시 표시되지 않고 끝 4자리(`****abcd`)만 보입니다. 접속 주소를 바꾸면 인증키를 다시 입력해야 합니다. 키 없이 흐름만 보려면 "시험용(MOCK) 연결 추가"(가상 데이터, 주민 화면에는 '시험 데이터'로 표시). 실제 공공 API로는 아직 한 번도 검증되지 않았습니다.

### 시스템 설정 · 데이터 검증 · 변경 이력

- `/admin/settings` (최고관리자만): 산정 정책 버전 작성(목표 동의율·판정 방식은 비어 있는 채로 시작하며 법령·행정기관 확인 후 직접 입력, 분수 `2/3` 형태) → 초안 저장 → "승인". 승인된 정책이 없으면 공식 동의율은 잠정입니다. 면적 요건을 적용하는 정책은 승인할 수 없습니다(미구현). 사용자 관리에서 사용자 추가(초기 비밀번호는 무작위 생성 또는 12자 이상 직접 입력, 한 번만 표시, 첫 로그인 때 변경 강제), 역할 변경, 활성/비활성, MFA·비밀번호 재설정(해당 사용자의 모든 세션 종료). 본인 계정과 마지막 활성 최고관리자는 서버에서 보호됩니다.
- `/admin/validation`: 데이터 공백 점검. 차단(blocker) 항목 — 편입 필지 목록 없음, 시험(MOCK) 데이터 포함, 검증 안 된 소유 정보, 소유자 없는 토지, 전유부 없는 건축물 중 건물 소유 정보가 없는 것, 소유자 없는 전유부 — 이 하나라도 있으면 동의율은 잠정입니다(잠정 규칙 v0, 행정기관 확인 필요).
- `/admin/reports/history`: 동의·소유권 변경 이력, 최고관리자는 감사 로그도 봅니다. 통계 및 보고서 화면과 동의 대상자 관리 화면에서 링크합니다.

### 정비구역 지도 (`/admin/map`)

MapLibre GL JS(5.24.1 고정)로 그립니다. **외부 지도/타일/글꼴/스프라이트 요청은 전혀 하지 않습니다**(열람 구역이 외부 타일 서버에 노출되지 않도록). 배경은 코드에 정의된 단색이고 경계·필지는 `/api/admin/gis/*` 데이터로만 그립니다. 배경지도는 2단계에서 검토합니다. 공식 경계(`GET /api/admin/gis/boundary.geojson`)가 없으면 지도 대신 "정비구역 경계 미확보" 안내와 업로드 링크만 보입니다(`FEATURE_MAP=false`면 "지도 기능이 비활성화되어 있습니다"). 혼합 상태(MIXED)는 단일 색이 아닌 사선 무늬로 표시합니다. WebGL을 쓸 수 없으면 필지 목록(처음 200건)과 검색으로 대체됩니다.

지도 E2E(`map.spec.ts`)는 합성 3×3 필지로 실제 WebGL 렌더링(SwiftShader)을 검사합니다. 컨테이너에 WebGL이 없으면 렌더링 테스트는 "skipped"로 표시됩니다. `window.__gisTest` 점검 훅은 e2e 프로필(`NEXT_PUBLIC_E2E=1`)에서만 생기며 운영 빌드에는 없습니다.
