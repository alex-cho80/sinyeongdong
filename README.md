# 신영동 너와나우리마을 정비구역 해제 동의현황 관리 시스템

Backend: FastAPI + PostgreSQL/PostGIS (`backend/`). Frontend: Next.js 15 + TypeScript + Tailwind (`frontend/`).
(상세 문서는 `docs/`에 단계적으로 추가됩니다.)

## 실행 방법

```bash
cp .env.example .env            # 값을 채운다 (APP_SECRET_KEY, CONNECTION_ENC_KEY 등)
docker compose up -d --build    # db + backend(:8000) + frontend(:3000)
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.cli create-superadmin --email you@example.org
```

`create-superadmin`이 출력하는 초기 비밀번호와 TOTP 주소(otpauth URI)는 한 번만 표시됩니다.
첫 로그인 때 화면에 QR 코드와 수동 입력 키가 나오므로 인증 앱으로 등록하세요.

- 관리자: <http://localhost:3000/admin> (미인증 시 `/admin/login`으로 이동)
- 주민 조회 화면(로그인 없음, 조회 전용): <http://localhost:3000/> — 표시명은 `NEXT_PUBLIC_SITE_TITLE`(비밀 아님)로 바꿀 수 있습니다.
- 브라우저는 3000번 포트만 사용합니다. `/api/*`는 Next가 `BACKEND_URL`(기본 `http://backend:8000`)로 프록시합니다.
- 호스트의 3000번 포트가 사용 중이면 `FRONTEND_PORT=3100 docker compose up -d frontend`.

## 프런트엔드 테스트

```bash
docker compose run --rm --no-deps frontend npm test            # Vitest
docker compose run --rm --no-deps frontend npm run typecheck
```

### E2E (Playwright)

별도 데이터베이스(`${POSTGRES_DB}_e2e`)와 별도 backend/frontend 컨테이너를 쓰므로 개발 데이터는 건드리지 않습니다.
`backend-e2e`가 시작할 때 `frontend/e2e/seed_e2e.py`로 DB 생성, 마이그레이션, 테스트 전용 SUPER_ADMIN(비밀번호/TOTP 비밀키 고정)을 만듭니다.

```bash
docker compose --profile e2e run --rm --build e2e   # 공식 playwright 이미지(v1.65.1) 사용
docker compose --profile e2e down                   # 정리
```

동의 입력 스펙(`consent-entry.spec.ts`)은 `e2e-seeder` 서비스(`frontend/e2e/seeder.py`)를 통해 beforeAll에서 합성 데이터(테스트빌라, 소유자 A/B/C)와 역할별 테스트 사용자(DATA_ENTRY/CONSENT_REVIEWER/READ_ONLY)를 만들고 afterAll에서 모두 지웁니다. 스택 시작 시에는 아무것도 시드하지 않으므로 공개 화면의 빈 DB 테스트는 기본 실행에서도 항상 실행됩니다.

Playwright 이미지 태그는 `frontend/package.json`의 `@playwright/test` 버전과 같아야 합니다.
