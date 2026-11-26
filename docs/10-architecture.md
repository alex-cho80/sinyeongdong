# 10. 아키텍처

설계서 §4 A안(모듈형 모놀리스) + §14-9 단순 기본값(큐·Redis 없음, 동기 재집계)으로 구현했다.

```mermaid
flowchart LR
    subgraph Browser
      P[공개 포털 /]
      A[관리자 /admin]
    end
    subgraph frontend[frontend 컨테이너 Next.js 15]
      S[server.mjs: X-Forwarded-For에 peer 추가]
      R["/api/* rewrite 프록시 (proxyTimeout)"]
    end
    subgraph backend[backend 컨테이너 FastAPI uvicorn 단일 워커]
      API[라우터 public / admin / super / auth]
      SEC[security: 세션 MFA RBAC CSRF 레이트리밋 Fernet]
      SVC[services: consent scope data_checks import export gis sync hooks]
      ENG[engine: units rates 순수 Python]
      INT[integrations: juso bld_hub land_register mock safe_get]
    end
    DB[(PostgreSQL 16 + PostGIS 3.4)]
    EXT[(공공 API: 주소 / 건축HUB / V-World)]
    P --> S
    A --> S
    S --> R --> API
    API --> SEC
    API --> SVC --> ENG
    SVC --> DB
    INT --> EXT
    SVC --> INT
```

## 구성 요소

| 구성 | 기술 | 비고 |
|---|---|---|
| Frontend | Next.js 15(App Router), TypeScript, Tailwind, shadcn/ui(Radix), TanStack Query·Table, ECharts 6, MapLibre GL 5.24.1 | 브라우저는 3000번만 사용. `/api/*`는 Next가 `BACKEND_URL`로 프록시(같은 출처 → CORS 없음). `server.mjs`가 실제 접속 주소를 XFF에 덧붙임. |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, GeoAlchemy2/Shapely/pyproj, argon2-cffi, pyotp, cryptography(Fernet), openpyxl, defusedxml, httpx | 라우터를 `public`/`admin`/`super`/`auth`로 분리, 응답은 별도 Pydantic 스키마(ORM 객체 직접 반환 안 함). |
| DB | `postgis/postgis:16-3.4` | 스키마는 Alembic 0001~0005. |
| 산정 엔진 | `app/engine` | DB·웹 import 없음, `Fraction`만, TDD. |
| 재집계 | `services/hooks.after_data_change` | 모든 데이터 변경 요청에서 커밋 **전** 동기 실행(전체 재구성 O(N)). advisory lock으로 직렬화. 소규모 구역 가정. |
| 공개 캐시·한도 | 프로세스 메모리 | 단일 워커 전제(`docs/15` §5). |
| 외부 호출 | `integrations/http.safe_get` | https·443만, 사설/링크로컬 주소 차단, 검증된 IP에 고정 연결(DNS rebinding 방지), 리다이렉트 미추적, 프록시 환경변수 무시, 응답 20MB 제한. |
| 파일 저장 | 없음 | 동의서 첨부는 Phase 3. 가져오기 파일은 파싱 결과만 DB(`import_batches.parsed_rows`, 연락처는 암호화)에 7일. |

## 설계서 대비 결정

| 설계서 | 구현 | 사유 |
|---|---|---|
| Redis 큐, 워커 | 없음(동기) | §14-9, 규모 미확정 |
| S3 호환 스토리지 | 없음 | 동의서 첨부가 Phase 3 |
| SSE/폴링 | TanStack Query 무효화 + 공개 포털 주기 갱신 | 빌더 재량(§12) |
| 세션/JWT | 서버 세션(불투명 토큰, DB에는 sha256) | 빌더 재량 |
| 지도 배경 | 외부 타일 없음 | D3(정보 노출 방지), Phase 2 검토 |

구역 동기화는 HTTP 요청 안에서 최대 1800초 동기로 돈다(백그라운드 작업 아님). 운영 규모가 커지면 작업 큐로 옮겨야 한다(Task 9B 기록).
