# 17. 검증 보고서 (Phase 1)

작성: 2026-11-27 · 코드 기준 커밋 `4ed0885`(이후 커밋은 문서·`.env.example` 주석만) · **사전 병합 수정 라운드(코드 변경 포함)의 항목·재실행 결과는 §9** — §1~§2의 수치는 그 이전 실행 · 실행 환경: WSL2 Linux 6.18, Docker 29.1.3, Compose 2.40.3, 백엔드 이미지 `python:3.12-slim`, 프론트 `node:22-alpine`, Playwright `v1.65.1-noble`.

모든 실행은 개발 스택(compose 프로젝트 `phase1-mvp`, 포트 3100)과 분리된 **자체 compose 프로젝트 `d17b`**(서브넷 `10.89.47.0/24`)에서 했고, 끝난 뒤 `down -v`로 지웠다. 개발 스택은 중지·초기화·마이그레이션하지 않았다. 합성 데이터만 사용했다.

## 1. 결과 요약

| 검사 | 이번 재실행 (17B, `4ed0885`) | 기록된 실행 (Final fix wave) |
|---|---|---|
| 백엔드 pytest(저장소 스캔 강제) | **945 passed, 0 skipped**, 1 warning, 130.96s | 945 passed, 1 warning, 147.45s |
| Vitest | **24 files / 309 tests passed** | 309 passed |
| `tsc --noEmit` | **오류 없음** | 오류 없음 |
| 빌드 점검: e2e 훅 양성 대조 | **PASS** | PASS |
| 빌드 점검: 운영 번들 스캔 | **16/16 passed** | 16/16 |
| 빌드 점검: `next start` 응답·에셋·프록시 | **56 PASS / 0 FAIL** (빌드 단계 전체 PASS 73 / FAIL 0) | "served checks 73 PASS / 0 FAIL" — 같은 실행 구조이므로 이 73은 빌드 단계 전체 PASS 수로 보인다 |
| `scripts/security-checks.sh all` 종료 코드 | **EXIT=0** | EXIT=0 |
| Playwright E2E | **43 passed, 1 skipped**, 3.6분 | 43 passed, 1 skipped, 3.8분 (첫 실행 1 failed → 수정 후) |
| Alembic 0001→0005 왕복 + `alembic check` | 재실행 안 함(백엔드 스위트의 `test_migration_creates_all_tables_and_postgis`, `test_downgrade_is_clean`, `test_frozen_migrations_are_unchanged`, `test_0003_converts_decimal_ratios_to_fractions_and_back`는 위 945에 포함되어 통과) | 단계별 왕복 성공, "No new upgrade operations detected." |
| 운영 compose 기동 점검 | 재실행 안 함 | 통과(§3) |
| 프록시 시간 제한·레이트리밋 실측 | 재실행 안 함 | §3 |

SKIP 1건: `e2e/public.spec.ts:76` "shows the 시험 데이터 banner and real rates on a MOCK-seeded database" — 기본 실행에서는 MOCK 시드를 하지 않으므로 **설계상 SKIP**(수동 시드 필요). 통과가 아니다.

> **0012 (소유자별 동의 · 건물/토지 두 동의율) 1단계(백엔드) 검증은 §13에 있다.**

## 2. 이번 재실행 원문 (발췌)

명령:

```bash
SEC_PROJECT=d17b APP_SUBNET=10.89.47.0/24 FRONTEND_IP=10.89.47.10 FRONTEND_E2E_IP=10.89.47.11 \
  scripts/security-checks.sh all
APP_SUBNET=10.89.47.0/24 FRONTEND_IP=10.89.47.10 FRONTEND_E2E_IP=10.89.47.11 \
  docker compose -p d17b --profile e2e run --rm --build e2e
docker compose -p d17b --profile e2e down -v
```

백엔드(저장소 마운트, `REQUIRE_REPO_SCAN=1`):

```
........................................................................ [ 99%]
.........                                                                [100%]
=============================== warnings summary ===============================
../usr/local/lib/python3.12/site-packages/fastapi/testclient.py:1
  /usr/local/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
945 passed, 1 warning in 130.96s (0:02:10)
```

(저장소 스캔이 건너뛰어질 때 출력되는 "repo-wide security scans SKIPPED" 배너는 나오지 않았다.)

이 문서들과 `README.md`·`.env.example` 수정을 스테이징한 뒤(저장소 Secret 스캔·`.env.example` 검사 대상에 포함) `scripts/security-checks.sh backend`를 한 번 더 실행했다: `945 passed, 1 warning in 133.35s (0:02:13)`, `EXIT=0`.

프론트엔드:

```
 Test Files  24 passed (24)
      Tests  309 passed (309)
   Duration  12.66s (tests 57%, environment 24%, import 8%, setup 6%, transform 5%)
```

빌드 점검(끝부분):

```
== 1/3 positive control: build WITH NEXT_PUBLIC_E2E=1, the scan must find the e2e hook
PASS  control: the e2e hook IS present in a build made with NEXT_PUBLIC_E2E=1  -- 1 chunk(s)
== 2/3 production build (NODE_ENV=production, NEXT_PUBLIC_E2E unset, sentinel server env) + bundle scan
NEXT_PUBLIC_E2E vars set: 0
PASS  static chunks scanned  -- 59 js files
PASS  no '__gisTest' in any built JS (client or server)
PASS  no 'NEXT_PUBLIC_E2E' in any built JS (client or server)
PASS  routes-manifest carries a Content-Security-Policy
PASS  CSP has no 'unsafe-eval'
PASS  CSP has no ws:/wss: sources
PASS  CSP has frame-ancestors 'none'
PASS  CSP has no wildcard or external origin
PASS  no browser source maps (.next/static/**/*.map)  -- 0
INFO  sentinel sentinel-bac... on server disk only  -- required-server-files.json, routes-manifest.json
...
16/16 checks passed
== 3/3 next start (production server): served headers, pages and assets
PASS  / (200) has CSP
...
PASS  assets free of sentinels, e2e hook and source maps
PASS  proxied /api/* has no Access-Control-Allow-Origin
PASS  proxied /api/health reached the stub backend (rewrite works)
PASS  proxy appends the real peer to X-Forwarded-For  -- 6.6.6.6, 127.0.0.1
PASS  proxy sets X-Forwarded-For to the peer when the client sent none  -- 127.0.0.1
INFO  proxied /api/* response headers added by Next: csp=false nosniff=false
EXIT=0
```

Playwright E2E:

```
Running 44 tests using 1 worker
  ✓   1 [chromium] › e2e/assets.spec.ts:16:1 › create a parcel, a building and an owner through the UI, add a 1/1 verified ownership and see the consent summary refresh (10.7s)
  ...
  ✓  11 [chromium] › e2e/consent-entry.spec.ts:116:1 › admin sets 동의 inline and the top summary updates without a navigation (20.7s)
  ✓  12 [chromium] › e2e/consent-entry.spec.ts:148:1 › a second admin session's stale edit shows the conflict message (3.1s)
  ...
  ✓  20 [chromium] › e2e/import.spec.ts:14:1 › create a district, import a synthetic 편입 필지 CSV through the wizard, sync report, rollback (27.3s)
  ✓  23 [chromium] › e2e/login.spec.ts:39:1 › password then TOTP reaches /admin (29.1s)
  ✓  26 [chromium] › e2e/map.spec.ts:162:3 › with an imported boundary › click a parcel on the canvas opens the panel (1.6s)
  ...
  ✓  33 [chromium] › e2e/map.spec.ts:330:3 › with an imported boundary › zero external network requests while on the map page (1.7s)
  -  38 [chromium] › e2e/public.spec.ts:76:1 › shows the 시험 데이터 banner and real rates on a MOCK-seeded database
  ✓  42 [chromium] › e2e/settings.spec.ts:66:1 › policy: typed draft, explicit approval, public summary stays 잠정 until assets are verified (4.4s)
  ✓  44 [chromium] › e2e/settings.spec.ts:182:1 › users: create with a generated password, the user enrols MFA, MFA reset ends their session (2.8s)

  1 skipped
  43 passed (3.6m)
EXIT=0
```

지도 E2E 10건은 컨테이너의 소프트웨어 WebGL(SwiftShader)로 실제 렌더링했다(실제 GPU 아님).

## 3. 기록된 실행 (Final fix wave 보고서에서 그대로 인용, 이번에 재실행하지 않음)

**마이그레이션 왕복**(스크래치 DB):

```
Running upgrade  -> 0001 … 0001 -> 0002 … 0002 -> 0003 … 0003 -> 0004 … 0004 -> 0005
0005 (head)
round trip at 0005: downgrade 0005 -> 0004 / 0004 / upgrade 0004 -> 0005
round trip at 0004: downgrade 0004 -> 0003 / 0003 / upgrade 0003 -> 0004
round trip at 0003: downgrade 0003 -> 0002 / 0002 / upgrade 0002 -> 0003
back to head: 0005 (head)
alembic check: "No new upgrade operations detected."
```

**운영 compose 기동**(프로젝트 `ffw-prod`, 포트 3192, 임시 비밀값): 첫 시도에서 프론트가 재시작 반복(`EROFS … Failed to install TypeScript … next.config.ts`) → `cfb9152`로 수정. 이후 `GET :3192/api/health` → `HTTP/1.1 200 OK {"status":"ok"}`, `/` 200, `/openapi.json` 404, `docker port ffw-prod-backend-1: []`(8000 미공개), 백엔드 `uid=10001(app)`·`APP_ENV=production`·`--reload` 없음·`No module named 'pytest'`·`touch /app/x: Read-only file system`, 프론트 `uid=1000(node)`·`node server.mjs`·`NODE_ENV=production`, 세 서비스 healthy.

**프록시 경유 클라이언트별 한도**(백엔드 `PUBLIC_CACHE_SECONDS=0`, `PUBLIC_RATE_LIMIT=3`, `FORWARDED_ALLOW_IPS=Next 컨테이너`):

```
client A (10.89.41.50) via Next, a different spoofed X-Forwarded-For each time: 200 200 200 429(Retry-After=60)
client B (10.89.41.51) via Next:                                        200 200
client A again:                                                         429(Retry-After=59)
client C (10.89.41.52) DIRECT to backend, spoofing XFF (untrusted peer): 200 200 200 429(Retry-After=60)
what Next forwards upstream (stub echo): no header -> "10.89.41.53";  X-Forwarded-For: 6.6.6.6 -> "6.6.6.6, 10.89.41.53"
```

**프록시 시간 제한**(40초 지연 상류, 실제 Next 서버): 기본값(1,800,000ms) → `status 200 … elapsed 40.0 s`; 대조 `NEXT_PROXY_TIMEOUT_MS=30000` → `HTTPError 500 … elapsed 30.0 s`.

**백업·복구**: 스크래치 DB로의 `backup.sh` → `restore.sh` 왕복 성공(운영 DB 덮어쓰기는 시험 안 함).

**변이 검증**: C1/C2/C3 핵심 테스트가 수정을 되돌리면 실패함을 확인(예: C2 훅 제거 시 `6 failed, 1 passed`). 상세는 Final fix wave 보고서와 `docs/19` §3.

## 4. 실패·주의 이력 (숨기지 않음)

- Final fix wave의 첫 E2E 실행은 `1 failed, 1 skipped, 35 passed` — `map.spec.ts:162`가 MapLibre 캔버스에 포커스가 남는 문제로 실패, `4ed0885`로 수정 후 통과. 이번 재실행에서도 통과.
- Final fix wave의 운영 compose 첫 기동 실패(읽기 전용 FS에서 TypeScript 설치 시도) → `cfb9152`로 수정.
- 일반 `pytest`(저장소 미마운트)는 저장소 스캔 10건을 SKIP한다. 그 상태의 "935 passed, 10 skipped"는 통과로 보지 않는다. 위 945는 스캔을 강제한 결과다.
- 경고 1건(`StarletteDeprecationWarning`, 테스트 클라이언트의 httpx 사용) — 동작 영향 없음, 미조치.
- 실행 중 E2E의 TOTP 재사용 방지 때문에 같은 사용자의 연속 로그인은 다음 30초 스텝을 기다린다(테스트 시간이 늘어남).

## 5. 개발 완료 vs 운영 준비 완료

### 개발 완료 (테스트 증빙 있음)

Phase 1 범위의 화면·API·엔진·권한·가져오기/내보내기·지도·연결 설정이 구현되어 위 실행에서 통과했다. 요구사항별 결과는 `docs/18-rtm.md`(PASS 38, NOT VERIFIED 1, PARTIAL 1, DEFERRED 7).

### 운영 준비 완료 — **아직 아님**

| # | 미완료 항목 | 왜 필요한가 | 현재 상태 |
|---|---|---|---|
| 1 | **실제 공공데이터 인증키**로 주소·건축HUB·V-World 호출 | 어댑터가 실제 응답 형식과 맞는지 | 한 번도 호출 안 함. 합성 fixture만. V-World 성공 응답·건축HUB 성공 코드·numOfRows 최대값·주소 API 한도는 공식 문서로도 미확인(`docs/04`) |
| 2 | **공식 정비구역 경계·편입 필지 목록** | 산정 범위의 출발점 | 미적재. 없으면 모든 결과가 `OFFICIAL_LIST_MISSING`으로 잠정 |
| 3 | **소유자 명부**(적법한 확보 경로 포함) | 동의 대상 단위의 입력 | 미적재. 확보 경로·처리 근거는 위원회 확인 필요 |
| 4 | **행정기관의 잠정 정책 v0 확인** | 대표 1인·전이적 병합·PUBLIC/PRIVATE 분리·소유권 미확인 규칙·공유자 인원/지분 기준·시행령 제33조 적용 여부 | 미확인(`docs/03`, `docs/09` §7). 목표 비율 미입력 |
| 5 | **HTTPS/TLS 프록시 배포** | Secure 쿠키(로그인), XFF 신뢰 모델 | **부분 검증**(item V, §V.3): 자체 서명 Caddy로 TLS·HSTS·Secure 쿠키·XFF 신뢰(음성 대조 포함)·Next 포트 비공개 확인. 공인 인증서·실제 도메인·LAN/인터넷 클라이언트·긴 요청은 미검증(`docs/15-https-reverse-proxy.md`) |
| 6 | 실제 GPU에서 지도 | 실사용 브라우저 | SwiftShader만 검증 |
| 7 | **운영 DB로의 백업 복구** | 장애 복구 | 스크래치 DB만 검증(item V §V.1: 모든 표 행 수·스냅샷·`alembic current`·연락처 복호화 동일, 잘린 덤프 실패 시험). `restore.sh`는 이제 단일 트랜잭션(실패 시 대상 불변). 실데이터 운영 DB 복구·정기 복구 훈련은 아직 없음 |
| 8 | 공개 범위·공개 주기 위원회 결정 | 개인 추정 위험 | 미결정(D1, `docs/03` §3) |
| 9 | 기존 동의 데이터가 있는 DB의 recalc 계획 | voter_id 변경으로 동의 기록 초기화 | 운영 데이터 없음. 실행 전 확인 필요(`docs/15` §8) |
| 10 | **편입 필지 목록 구청 확인** · **법령 적용 확인**(목표 동의율·판정 방식·토지 목표) | 공식 동의율의 전제 | 미확인(pending). 정책은 SUPER_ADMIN이 근거와 함께 직접 입력·승인 |
| 11 | `PUBLIC_MIN_CELL` 운영 값 결정 | 작은 집단 식별 위험 | 개발은 1(운영자 결정), 코드 기본 5. 운영 배포 전 결정(`docs/15` §14.2) |
| 12 | 모니터링·알림·로그 보존 | 장애·침해 인지 | 헬스체크만 있음(compose). 외부 감시·알림·로그 수집 미구성. 접근 로그에 검색어(이름 가능) 포함(§V.5 V-D4) |
| 13 | 접근성 수정 A11Y-1~3 | 키보드·확대 사용자 | 보고만(`docs/20`), 수정 미적용 |
| 14 | 운영 DB에서 `alembic check` 판독 | 배포 확인 단계 | tiger/topology 표 때문에 항상 차이(§V.2 V-D2) — 판독법만 문서화 |

#### 운영 준비 체크리스트 (item V 기준, 2026-11-28)

| 항목 | 상태 |
|---|---|
| 운영 compose: 백엔드 비공개·비루트·읽기 전용 FS·`APP_ENV=production`·docs 꺼짐·CSP/보안 헤더 | ✔ 준비됨(§V.2 실측) |
| 빈 DB에 마이그레이션 head 적용·한 단계 다운/업 왕복 | ✔(§V.2, 당시 head 0013) |
| 백업 → 다른 DB 복구 → 동일성 비교, 손상 덤프 시 대상 불변 | ✔(§V.1, 스크래치 DB) |
| TLS 프록시 예시(Caddy)·XFF 신뢰·Secure 쿠키 | ✔ 자체 서명으로만(§V.3). 공인 인증서·실도메인 ✘ |
| 첫 배포 절차·키 보관·업그레이드·사고 대응 문서 | ✔ 문서화(`docs/15` §14) — 실제 운영에서 실행된 적 없음 |
| 실제 공공데이터 인증키·실데이터 | ✘ 미검증 |
| 구청 확인(편입 필지 목록)·법령 적용 확인 | ✘ pending |
| 정기 백업 스케줄·서버 밖 암호화 사본·복구 훈련 | ✘ 운영자가 구성해야 함(절차만 있음) |
| 모니터링·알림 | ✘ 없음 |
| 접근성 수정 | ✘ 보고만 |

## 6. 미결 소유자 결정 (D1–D7)

보수적 기본값으로 구현해 두었고 결정이 필요하다(Final fix wave 보고서).

| # | 결정 사항 | 현재 기본값 | 결정 안 하면 |
|---|---|---|---|
| D1 | 공개 갱신 주기(실시간 vs 일 단위·반올림) | 캐시 60초 + `updated_at` 분 절사 | 포털을 지켜보는 사람이 단일 변경을 1분 안팎으로 알아챌 수 있음 |
| D2 | 면적 지표 / 지상권자 / 필지 분할·합병 모델링 범위 | 면적 지표(합계)만, 면적 기준 동의율·지상권자·분할합병 없음 | 해당 규칙이 필요한 경우 산정이 불완전 |
| D3 | 배경지도(외부 타일 미사용) | 단색 배경 | 지도에 지형·도로 정보 없음 |
| D4 | 공유자 동의 기준이 인원인지 지분인지 | 인원 수 비교 | 지분 기준이면 공유 단위 판정이 틀림 |
| D5 | 경계에 걸친 건축물의 범위 | 필지 하나라도 편입이면 범위 안 | 범위 밖 소유자가 분모에 들어갈 수 있음 |
| D6 | CLI로 만든 슈퍼관리자의 비밀번호 변경 강제 | 강제 | 첫 로그인에 한 단계 추가 |
| D7 | 주소 연결만 없을 때 동기화 상태 | `ok`(건축물·토지 연결이 없을 때만 `partial`) | 주소 미보정 필지가 있어도 성공으로 보임 |

## 7. 남은 경미 사항

### 7.1 Final fix wave 재검토에서 이월 (R1–R13)

| # | 내용 | 영향 |
|---|---|---|
| R1 | ~~동의 가져오기 `_apply_consents`의 잠금 순서가 advisory lock과 다름~~ **수정됨(§9)** — 승인·롤백이 맨 앞에서 `acquire_lock` | 실제 연결 2개로 Postgres `deadlock detected`를 재현한 뒤 수정: `b/integration/test_import_lock_order.py` 2건 |
| R2 | 원장(`progress.md`)의 이월 목록에 R1, R3–R13만 있고 R2는 없다. 다른 기록에서도 찾지 못함 — 확인 필요 | — |
| R3 | ~~이전 버전 스냅샷(`blockers` 키 없음)은 recalc 전까지 OFFICIAL로 취급~~ **수정됨(§9)** — 잠정으로 읽음(`SNAPSHOT_OUTDATED`) | `b/api/test_legacy_snapshot.py` 4건. 배포 후 recalc는 여전히 필요(최신 기준 결과) |
| R4 | 동기화 경로가 `after_data_change` 전에 커밋 | 동기화 중 오류 시 데이터와 스냅샷이 잠시 어긋날 수 있음 |
| R5 | 마이그레이션 0003이 기존 비율에서 공유자 인원 수를 만들어 냄 | 기존 공유 단위의 인원 수가 실제와 다를 수 있음 → 재확인 |
| R6 | ~~`joint_total_count`를 단위의 실제 소유자 수와 대조하지 않음~~ **수정됨(§9)** — 입력 422, 어긋난 저장값은 `JOINT_COUNT_STALE`(미반영) | `b/api/test_joint_counts.py`. 인원/지분 기준(D4)은 여전히 미결 |
| R7 | 공개 `_housing`(유형별)·`_data_source`가 산정 범위를 따르지 않음 | 편입 목록 밖 건물이 유형 집계·시험 데이터 배너에 영향 |
| R8 | 관리자 대시보드의 `unclassified_buildings`·`unmatched_parcels`·`counts_by_source`가 범위 미적용 | 대시보드 수치가 산정 범위와 다를 수 있음 |
| R9 | TOTP 재사용 경쟁(`mfa_verify`에 행 잠금 없음) | 같은 코드 동시 2회 사용 가능(좁은 창) |
| R10 | 계정별 잠금으로 피해자 잠금 가능, 복구 = 백엔드 재시작 | `docs/15` §5, `docs/19` §7 |
| R11 | `restore.sh`에 `--single-transaction` 없음 | 실패 시 부분 복구 상태 |
| R12 | 공개 `_trend`가 캐시 미스마다 90일 스냅샷을 모두 읽음 | 스냅샷이 많아지면 공개 응답이 느려짐 |
| R13 | 한도기 정리(sweep)가 키 1만 개 초과 시 요청마다 O(N) | 대량 접속 시 지연 |

재검토의 범위 밖 지적: GIS 지도·관리자 대시보드 합계가 산정 범위를 따르지 않음, `APP_ENV=test`가 비밀값 검사를 건너뜀, 슈퍼관리자 잠금 전에 요청자 역할을 읽음(`docs/19` §7.2).
### 7.2 원래 작업 원장의 `minor (deferred)` 항목

원장(`.superpowers/sdd/2026-11-26-phase1-mvp/progress.md`)의 이월 항목 중 Final fix wave 보고서가 해결했다고 기록한 것은 "해결"로, 나머지는 원장 기록 그대로 "미해결"로 적었다. 미해결 항목을 이번에 하나씩 코드로 재확인하지는 않았다(일부만 확인, 표시함).

| 출처 | 항목 | 상태 | 영향 |
|---|---|---|---|
| T1 | `/api/health/db`가 DB 장애 시 500, `postgis` 값이 사실상 항상 true | 미해결(코드 확인) | 헬스체크 정보가 부정확 |
| T1 | `config.py` `database_url` 기본값에 `consent:consent` | 미해결(코드 확인) | `.env` 누락 시 기본 자격으로 접속 시도 |
| T1 | placeholder 비밀값 허용 / Dockerfile root | 해결(17A F3, fix wave I7) | — |
| T1 | 의존성 버전 범위 고정 안 됨 | 미해결(코드 확인: `pyproject.toml` 버전 미지정) | 재빌드 시 버전 변동 |
| T3 | 경계값 테스트(GTE 3/4 분모 8, GT 2/3 분모 9) 추가 | 미해결(원장) | 엔진 경계 회귀 방지 약함 |
| T4 | `boundary_status`·`consent_records.method` 자유 문자열, 일부 FK 인덱스 없음, `asset_id` 다형 참조 | 미해결(설계) | 데이터 품질은 API 검증에 의존 |
| T5 | 감사 민감키 필터가 `code` 같은 부분 문자열도 가림, CLI 이메일 정규식 미검증, 잘못된 JSON 본문 422 회귀 테스트 없음 | 미해결(원장) | 감사 상세가 과하게 가려질 수 있음 |
| T6 | 소유자 엔드포인트 `response_model` 없음, 무변경 소유권 수정도 이력 기록, 전유부 `dong+ho` 중복 허용 | 미해결(원장) | OpenAPI 정보 부족, 이력 잡음, 중복 전유부 가능 |
| T7 | 재검토(superseded) 목록 무제한, 변경마다 전체 재구성 O(N) | 미해결(원장) | 규모가 커지면 느려짐 |
| T8 | 공개 스키마 개인 필드 검사가 복수형·붙여쓴 이름을 놓칠 수 있음, 시간 경과 비교로 숨긴 셀 일부 추정 가능 | 미해결(원장) | — |
| T8 | 레이트리밋 peer IP·키 정리·Retry-After, 스냅샷 없을 때 `voter_units` null | 해결(fix wave C3, 코드 확인) | — |
| T9 | 페이지 롤백 시 diff 카운터 미복원, 커밋 전 집계, 주소별 타임아웃 × N, `dataset_ref` 변경을 목적지 변경으로 보지 않음, DNS 고정은 MockTransport로만 검증 | 미해결(원장) | 동기화 로그 수치 부정확 가능, 실제 TLS에서 IP 고정 미검증 |
| T9 | 제공자 변경 시 상태 초기화, 인코딩된 키 제거, 443 외 포트 | 해결(테스트 존재) | — |
| T9A | 재확정 시 `confirmed_at` 갱신, 일부 분류 테스트 누락 | 미해결(원장) | — |
| T9B | 주소 부번 파싱, 부속지번만 구역에 있을 때 나대지 오표시, 대상 필지 무조건 연결, 연결별 ERROR 과민, 구역·연결 잠금 독립, 요청 내 동기 실행(1800초), 첫 실행 diff 이중 계산, punycode 호스트 거부, 차단기 공격적 | 미해결(원장) | 실데이터에서 일치 실패·오표시 가능(미검증) |
| T9B | 모든 연결 없음 → `partial`, 성공 응답 크기 제한 | 해결(fix wave) | — |
| T10 | DOCTYPE 검사 앞 64KB만, `ignored_columns`가 헤더 문자열 반환, 승인 시 행마다 flush(5만 행 성능), 미리보기 정리·사용자 상한 직렬화 안 됨, 유니코드 공백 일부 미처리 | 미해결(원장) | 대용량 가져오기 성능, 경계 사례 |
| T10 | 연락처 숫자 셀, 청크 413, 롤백 FK 409 | 해결(테스트 존재) | — |
| T11 | 단위 연결 전체 로드, `parcels.geojson` 절단 표시 `>=`, 10MB JSON을 이벤트 루프에서 파싱, FEATURE_MAP 꺼짐에도 업로드 413 먼저, 5174/5181 정확도 약 1m | 미해결(원장) | 성능·오류 코드 차이 |
| T12 | 딥링크 역할 가드 없음(백엔드가 막음), 429·드로어 테스트 없음, MFA 중 새로고침 시 조용히 처음으로 | 미해결(원장) | UX |
| T12 | 세션 CSRF 유지, 로그아웃 실패 표시, XFF, 운영 이미지 | 해결(fix wave) | — |
| T13 | 추이 차트 범주축, 빈 상태 문구, 0.0%/100.0% 반올림, 이중 setOption | 미해결(원장) | 아주 작은/큰 비율이 0.0%·100.0%로 보일 수 있음 |
| T13 | "공식" 배지 + 산정 불가 | 해결(I12) | — |
| T14 | 요약 일시 이중 계산, 열 memo 비효율, 툴팁 닫기, 필터 중 행 잔류, 재시도 병합, 동일 버전 재조회 덮어쓰기, 공유 `isPending` | 미해결(원장) | 순간적인 표시 불일치 |
| T14 | cancelQueries, revert 덮어쓰기, 409 재조회 범위 | 해결(I11) | — |
| flake | 낙관적 delta 순간 −1 가능, 진행 중 비율은 서버값 | 미해결(원장) | 순간 표시 |
| T15A | 타일 05 연결 선택과 백엔드 선택 불일치, FEATURE_MAP 꺼짐 시 잘못된 사유, 유형 확정이 선택 즉시 실행(메모 유실·되돌리기 없음), 보고서 문구, 포커스 복귀, 대시보드 오류 시 무한 "확인 중" | 미해결(원장) | UX |
| T15B | 읽기 전용/검토자 가져오기 안내 문구 오류, tablist roving tabindex, 가져오기 안내가 SPEC 수작업 복사, 빈 페이지 pager, 연락처 마스킹 `02-1234-5678` → `021-****-5678`(앞자리 오류·한 자리 노출), 전유부 검색 한계 | 마스킹 결함은 **해결(§9, `f/owners.test.tsx` "maskContact(…)")**, 나머지 미해결(원장) | — |
| T15C | 역할 변경 확인 대화상자 없음, 감사로그 길이 미절단, 이력 작성자 필터 없음, 이력 `verification_reset` 키 | 미해결(원장) | 실수로 역할 승격 가능 |
| T15C | 비밀번호 변경 강제, 강등 교착, MFA TOFU 문구, nav, (추정) | 해결(fix wave) | — |
| T16 | 디바운스 최대 대기 없음, 툴팁 재렌더, 상세 재조회 실패 시 409, 연결 없음 채우기 대비 낮음 | 미해결(원장) | UX |
| T16 | 탭 정지점·NavigationControl·포커스 복귀·상세 무효화·운영 훅 제거 | 해결(fix wave, 빌드 점검) | — |
| T17A | 핸들러 수준 역할 검사는 정책표 밖, 빌드 sentinel 양성 대조 약함, maplibre/next 메이저 업그레이드 | 미해결 | `docs/19` §7 |
| T17A | 매트릭스 5xx, mfa CSRF 테스트, DataError 범위, pipefail, xfail 2건 | 해결(fix wave) | — |
| 최종 검토 | 면적 기준 동의율, 지상권자, 분할·합병, 동의서 관리, PDF, 구역 선택 UI, 배경지도 | DEFERRED | `docs/18` §7 |

## 8. 이 보고서 작성 중 발견한 사항 (코드 수정 안 함)

- ~~`CONNECTION_ENC_KEY`는 API 키뿐 아니라 **소유자 연락처**도 암호화한다. `api/admin_people.py`의 연락처 복호화는 키 불일치(`InvalidToken`)를 처리하지 않으므로, 키를 바꾸면 ADMIN/SUPER_ADMIN의 소유자 목록·상세 조회가 오류로 끝날 가능성이 있다.~~ **확인 후 수정됨(§9)**: 테스트로 500(`InvalidToken`)을 재현했고, 이제 `contact_unreadable`로 표시되며 재암호화 CLI가 있다(`docs/15` §6.1).
- compose의 backend `environment: FORWARDED_ALLOW_IPS: ${FRONTEND_IP}`가 `.env`의 같은 변수보다 우선하므로, TLS 프록시 주소를 추가하려면 `.env`가 아니라 compose 파일을 바꿔야 한다(`docs/15` §4).
- 원 요구서의 docs 01~17 목록·엔티티 23종 원문이 저장소에 없어 대조하지 못했다(`docs/01` §2, `docs/02` §9).


## 9. 사전 병합 수정 라운드 (2026-11-27, `8332232` 이후)

병합 전 6개 항목만 고쳤다(그 밖의 지적은 고치지 않음). 각 항목은 실패하는 테스트를 먼저 쓰고 실패를 확인한 뒤 수정했다. 실행은 개발 스택(`phase1-mvp`, 포트 3100)과 분리된 자체 프로젝트 `pmf`(단위 실행, `10.89.61.0/24`)·`pmfsec`(릴리스 게이트·E2E, `10.89.62.0/24`)에서 했고 끝난 뒤 `down -v`로 지웠다. 새 마이그레이션은 없다(0001/0002 동결 유지, 0006 불필요).

| # | 항목 | 수정 전 확인 | 수정 | 테스트 |
|---|---|---|---|---|
| 1 | `CONNECTION_ENC_KEY` 불일치 시 소유자 목록·상세 500 | 실행으로 확인: `InvalidToken` → 500. API 키 경로는 이미 처리됨(회귀 테스트 추가) | `contact: null` + `contact_unreadable: true`(암호문 미노출), 감사 `owner.contact_unreadable`(건수만), 화면 "연락처를 복호화할 수 없음 — 암호키 확인". 재암호화 CLI `reencrypt-secrets`(dry run 기본, `--apply` 한 트랜잭션, 둘 다 못 읽는 값이 있으면 전부 거부) | `b/api/test_admin_people.py::test_owner_contact_unreadable_after_key_change_never_500s`, `::test_owner_with_unreadable_contact_can_be_given_a_new_one`, `b/api/test_connections.py::test_connection_key_under_old_enc_key_never_500s`, `b/api/test_cli_reencrypt.py`(5), `f/owners.test.tsx` "pre-merge fix 1: …" |
| 2 | `maskContact("02-1234-5678")` → `021-****-5678` | Vitest로 실패 확인 | 지역·통신사 번호(서울 `02`, 그 외 3자리) + `****` + 끝 4자리. 0으로 시작하지 않는 9~11자리는 끝 4자리만. 이전보다 많이 보이는 경우 없음 | `f/owners.test.tsx` "maskContact(%s) -> %s" 12건, "maskContact never shows more digits than area code + last 4" |
| 3 | 공유자 수 없는 "동의" 공유 단위가 두 동의율 어디에도 없는데 공개 `counts.agree`에는 포함 | 코드·테스트로 확인 | 공개 `counts.agree` = 의사 확인 기준 분자, 별도 칸 `agree_incomplete_joint`("공유자 동의 확인 중", 같은 소규모 칸 숨김), 관리자 요약·대시보드·산정 내보내기·검증 목록 `agree_incomplete_joint`. 상태 합치기·가짜 0% 없음(`docs/09` §3.1 Ruling) | `b/engine/test_rates.py::test_agree_without_joint_counts_is_in_neither_rate_but_reported_separately`, `b/api/test_joint_counts.py::test_public_counts_agree_matches_rate_numerator`, `::test_public_incomplete_joint_cell_is_small_cell_suppressed`, `::test_public_legacy_snapshot_derives_incomplete_from_raw_counts`, `::test_agree_without_counts_is_separate_everywhere`, `::test_validation_lists_below_threshold_too`, `f/public.test.tsx`·`f/dashboard.test.tsx`·`f/consent-table.test.tsx`·`f/history-validation.test.tsx` "pre-merge fix 3…" |
| 4 (R1) | 가져오기 승인/롤백의 잠금 순서 역전 | 실제 연결 2개로 Postgres `deadlock detected` 재현(승인·롤백 모두) | `approve_batch`·`rollback_batch` 맨 앞에서 `acquire_lock`(advisory → 배치 → 레코드) | `b/integration/test_import_lock_order.py::test_approve_takes_advisory_lock_before_consent_row_lock`, `::test_rollback_takes_advisory_lock_before_consent_row_lock` |
| 5 (R3) | `blockers` 키 없는 옛 OFFICIAL 스냅샷을 그대로 공개 | 테스트로 실패 확인 | `consent_service.effective_result`: 키 없으면 잠정, 공식 동의율·목표 판정 `null`, 사유 `SNAPSHOT_OUTDATED`(공개·대시보드·요약·내보내기 공통) | `b/api/test_legacy_snapshot.py`(4), `f/dashboard.test.tsx` "R3: …" |
| 6 (R6) | 3인 공유 단위에 "1/1" 입력 통과 | 테스트로 실패 확인 | 입력 시 `joint_total_count` = 단위 소유자 수(422 `joint_total_count_mismatch` + `expected_total`), 행에 `owner_count`, 화면에 "전체 n명"·숫자만 입력하면 분모 기본값, 재구성 후 어긋난 저장값은 `JOINT_COUNT_STALE`(미반영 → 항목 3으로 분류, 검증 목록). 인원/지분(D4)은 미결 | `b/api/test_joint_counts.py::test_joint_total_must_equal_owner_count`, `::test_rows_carry_owner_count`, `::test_owner_set_change_makes_stored_total_stale`, `::test_consent_import_cannot_set_joint_counts`, `::test_import_apply_path_enforces_owner_count`, `b/engine/test_rates.py::test_joint_total_not_matching_owner_count_is_stale_and_never_counts`, `f/consent-table.test.tsx` "R6: …" 4건 |

### 9.1 이번 라운드 실행 결과 (원문 발췌)

```bash
SEC_PROJECT=pmfsec APP_SUBNET=10.89.62.0/24 FRONTEND_IP=10.89.62.10 FRONTEND_E2E_IP=10.89.62.11 FRONTEND_PORT=3962 \
  scripts/security-checks.sh all          # EXIT=0
APP_SUBNET=10.89.62.0/24 FRONTEND_IP=10.89.62.10 FRONTEND_E2E_IP=10.89.62.11 FRONTEND_PORT=3962 \
  docker compose -p pmfsec --profile e2e run --rm --build e2e
```

백엔드(저장소 마운트, `REQUIRE_REPO_SCAN=1`, "SKIPPED" 배너 없음):

```
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
972 passed, 1 warning in 158.14s (0:02:38)
```

프론트엔드(Vitest + `tsc --noEmit`, tsc 오류 없음):

```
 Test Files  24 passed (24)
      Tests  335 passed (335)
```

빌드 점검: 양성 대조 PASS, `16/16 checks passed`, 빌드 단계 PASS 73 / FAIL 0, `EXIT=0`.

E2E(건너뜀 1건은 기존과 같은 `public.spec.ts:76` MOCK 시드 전용, 설계상):

```
  1 skipped
  43 passed (3.7m)
EXIT=0
```

수치 변화: 백엔드 945 → 972(+27, 새 테스트), Vitest 309 → 335(+26).

## 10. 편입 필지 목록 출처·구청 확인 상태 (2026-11-27, 마이그레이션 0006)

사용자가 네이버 지적도 + 토지대장 API로 직접 만든 목록(구청 미확인)을 올리게 되어, 목록에 **출처**와 **구청 확인 상태**를 두고 확인 전에는 어떤 수치도 공식이 되지 않게 했다(`docs/09` §1, `docs/15` §3.4).

| 항목 | 구현 | 테스트 |
|---|---|---|
| 데이터 | `districts.parcel_list_*` 5열 + CHECK 2 + FK(0006). 기존 구역 전부 `UNCONFIRMED` | `test_migration.py::test_0006_*`, `alembic check` 무변경, 0006→0005→0006 왕복 |
| 산정 | 차단 사유 `OFFICIAL_LIST_UNCONFIRMED`(목록이 있는 구역 중 하나라도 미확인). 스냅샷 `data_source.official_list = {present, source, status, confirmed_at}` | `test_parcel_list_status.py`: 미확인→잠정·공식 null·목표 null, 확인→OFFICIAL, 목록 없음은 MISSING, 둘째 구역 미확인도 차단. 변이 검사: 차단 줄 제거 시 5개 실패 |
| 표시 | 대시보드 차단 문구 "구청 확인 전 편입 필지 목록 — 공식 수치 아님", 공개 `provisional_reasons` "편입 필지 목록 미확인 (잠정)", 검증 화면 blocker `official_list_unconfirmed`, 산정 내보내기 `official_list.*` | 같은 파일 + `f/parcel-list.test.tsx` |
| 확인 | `PUT /api/admin/districts/{id}/parcel-list/confirm` {note 1~500}·`/unconfirm`: SUPER_ADMIN만, CSRF, 감사, 재계산, 빈 목록·중복 409 | 5역할 매트릭스, CSRF, 메모 6가지 422, 감사·재계산, route_policy 2행 |
| 가져오기 | 출처 필수(양식 우선, 없으면 파일 `출처` 열), 승인 시 상태 초기화, 되돌리기 시 이전 상태 복원(그 사이 확인됐으면 미확인 유지), 무시된 열 이름 표시(이전에는 개수만 보내 화면에 안 보였음) | 사용자 초안 형식(pnu,법정동,지번,지목,면적_m2,출처,구청확인; 신영동·구기동 PNU) 미리보기·승인·Parcel 생성·편입면적 비움 |

실행(자체 프로젝트 `plsec`, `10.89.63.0/24`, 끝난 뒤 `down -v`):

```
1059 passed, 1 warning in 163.18s (0:02:43)
 Test Files  25 passed (25)
      Tests  363 passed (363)
16/16 checks passed
GATE_EXIT=0
  1 skipped
  43 passed (3.8m)
E2E_EXIT=0
```

(빌드 단계 PASS 73 / FAIL 0, tsc 오류 없음, 저장소 스캔 강제. E2E 건너뜀 1건은 기존 MOCK 시드 전용.) `e2e/settings.spec.ts`는 이제 목록을 구청 확인으로 기록한 뒤에야 OFFICIAL을 기대한다. **미검증**: 실제 구청 확인 문서 형식, 개발 DB 적용(조정자가 실행 예정 — 적용 후 `recalc` 필요).

## 11. 호·건물명·세대별 동의·필지 도형 라운드 (A–E, 2026-11-27, 마이그레이션 0007·0008)

| 항목 | 상태 | 근거 |
|---|---|---|
| (A) 빈 건물명 주소 API로 채우기 | 구현. **실데이터에서는 거의 일치하지 않을 것**: `mgmt_bld_no`(건축물대장 PK)와 `bdMgtSn`(도로명 건물관리번호)은 다른 체계(`docs/04` §1) | `test_sync_units_names.py`, `test_admin_assets.py`, `test_admin_dashboard.py::test_fill_building_names_*` |
| (B) 집합건축물 호(전유공용면적) | 구현. 코드값(집합/전유)·빈 결과 봉투 미검증 | `test_bld_hub.py` 전유공용면적, `test_sync_units_names.py` |
| (C) 세대별 소유자 지정·동의 입력 | 구현(자동 소유자 생성 없음) | `test_unit_owner_consent.py`, `f/units-consent.test.tsx`, `e2e/units-owner-consent.spec.ts` |
| (D) 공유지연명정보로 소유자·지분 | **구현 보류**: 공식 명세(apiNum=77, 컬럼정의서 AL_D005)에 성명·주소·지분 없음 | `docs/04` §3a, `docs/15` §3.7 |
| (E) 연속지적도 필지 도형 | 구현(관리자 실행, 기본 미리 확인). OK 봉투만 실측(조정자) | `test_cadastral.py`, `test_parcel_shapes.py`, `test_fetch_parcel_shapes_api.py`, `f/parcel-shapes.test.tsx`, `f/map.test.tsx` (E) |

실행(자체 프로젝트 `fgsec`, `10.89.65.0/24`, 끝난 뒤 `down -v`; 개발 스택 미접촉):

```
SEC_PROJECT=fgsec ... scripts/security-checks.sh all
1112 passed, 1 warning in 172.41s (0:02:52)
 Test Files  27 passed (27)
      Tests  377 passed (377)
16/16 checks passed
GATE_EXIT=0
```

(빌드 단계 PASS 73 / FAIL 0, tsc 오류 없음, 저장소 스캔 강제·건너뜀 배너 없음.) 바로 앞 실행은 `test_cli_reencrypt.py` 1건이 실패했다 — 무작위 Fernet 키가 `-`로 시작하면(약 1/64) `--old-key <키>`가 argparse에서 값 없음으로 읽히는 잠복 결함; `--old-key=<키>` 형식으로 고치고 `docs/15` §6.1에 적은 뒤 위 실행이 통과했다.

Playwright E2E(같은 앱 코드, `fgsec`): `44 passed, 1 skipped`(기존 MOCK 시드 전용 건너뜀), 새 `units-owner-consent.spec.ts` 포함.

Alembic(스크래치 DB): `upgrade head` → `alembic check` "No new upgrade operations detected." → `downgrade 0006` → `upgrade head` 성공.

### 11.1 후속 수정 — 일시 오류 분류·재시도·차단기 (실측 반영)

실제 건축HUB 키로 개발 DB를 동기화하던 중 503 다음 200 HTML 응답이 나와 두 필지 만에 차단기가 열렸다(호 42개·건축물 5동만 반영). JSON이 아닌 200은 일시 오류로 재시도하고, 재시도는 2초 기준 지터 백오프·`Retry-After`(60초 상한)를 따르며, 차단기는 재시도를 다 쓴 논리적 호출만 센다. 건축HUB 최소 간격 1.0초. 결과에 `parcels_skipped`·`rerun_resumes`. 테스트 `backend/tests/integration/test_sync_resilience.py`(9). 백엔드 전체(저장소 스캔 강제, 프로젝트 `pmf`): `1121 passed, 1 warning in 157.70s`. 프런트 변경 없음.

## 12. 건물명 지번 판정 수정 · 공유지연명 참고값 (D′, 2026-11-28, 마이그레이션 0009·0010)

| 항목 | 결과 |
|---|---|
| 필지 기준 건물명 규칙(0009, `API_ADDRESS_LOT`) | 소유자 승인 규칙 구현. 정확한 관리번호 우선, 필지의 유일한 건축물 + 같은 지번 결과의 건물명 1개일 때만, 2개 이상이면 비워 둠(`ambiguous`). 변이 검사: 단일 건축물 조건 제거 → 4건 실패 |
| 주소 API 지번 판정 버그(실측) | 실제 `jibunAddr`는 지번 뒤에 건물명이 붙어(`… 214-15 부영빌라`) 이름 있는 필지만 빠졌다(실행 결과 미일치 99). `lnbrMnnm`/`lnbrSlno`, 첫 지번 토큰, `bdMgtSn[:19]`(산 구분 일치 시)로 판정. 옛 판정으로 되돌리면 4건 실패. 필지 단위 집계 4종 추가 |
| 공유지연명 참고값(0010) | 필지별 공유인 수·소유구분 등급만 저장, 소유자 미생성, 산정 입력 아님(동의율 불변 테스트). 경고 `co_owner_count_mismatch`·`public_land_private_owner`, 토지 목록 열, 소유 정보 대화상자 힌트, 동의 표 참고 문구. 성공 봉투는 **실데이터 미검증** |

게이트(자체 프로젝트 `pmf`, 개발 스택·DB 손대지 않음): `scripts/security-checks.sh all` → `GATE_EXIT=0` — 백엔드(저장소 스캔 강제) `1182 passed, 1 warning in 170.09s`, Vitest `Test Files 28 passed (28)`·`Tests 389 passed (389)`, tsc 통과, 빌드 점검 `73 PASS / 0 FAIL`. 마이그레이션 왕복(head 0010, 단계별 downgrade/upgrade) 후 `alembic check` "No new upgrade operations detected." Playwright e2e는 이번 라운드에서 실행하지 않음(백엔드·단위 테스트로 검증).

### 12.1 세대 화면 기본 목록 ((F), 전체 호)

건축물을 고르지 않아도 `/admin/units`가 모든 호를 보여 준다(`GET /api/admin/assets/units`: 건물·동·호·소유자 상태·동의 상태, 필터·정렬·페이지, 요약 "호 N · 소유자 미지정 N · 동의 N", 이름 가림, 768px 미만 카드). 건축물을 고르면 예전 건축물별 화면. 동의 대상자 관리의 빈 상태는 눈에 띄는 이동 버튼. 전유면적 칸은 모델에 저장값이 없어 넣지 않았다.

게이트(`pmf`): `scripts/security-checks.sh all` → `GATE_EXIT=0` — 백엔드 `1189 passed, 1 warning in 170.56s`, Vitest `Test Files 29 passed (29)`·`Tests 394 passed (394)`, tsc 통과, 빌드 점검 `73 PASS / 0 FAIL`. Playwright: `Running 46 tests` → `39 passed, 1 failed, 1 skipped, 5 did not run`. 실패는 `map.spec.ts` "one unit differing makes the parcel MIXED" 의 캔버스 픽셀(빗금) 검사로, **이번 변경 전 커밋 `ff88458`에서도 같은 단계에서 실패**한다(별도 프로젝트 `pmf2`, 같은 결과) — 이번 라운드의 회귀가 아니다(원인 미조사). 그 테스트 때문에 돌지 않은 지도 테스트 5개는 이 테스트를 뺀 실행에서 `9 passed`. 새 e2e "(F) without picking a building …" 통과.

### 12.2 지도 e2e "MIXED" 실패 — 원인과 수정 (테스트만, 앱 코드 변경 없음)

- 증상: `map.spec.ts` "one unit differing makes the parcel MIXED"의 픽셀(빗금) 검사가 실패(이번 라운드 이전 커밋 `ff88458`에서도 같음).
- 증거: 실패한 실행의 스크린숏에서 빗금은 정상으로 그려져 있었다. 페이지가 424px 스크롤되어 필지 4의 중심(y=20)이 고정 상단 헤더(흰색) 밑에 있었고, 표본 169픽셀이 모두 `255,255,255`. 스크롤 이벤트 기록: 실패한 실행에서만 170ms에 `scrollY 424`, 그때 포커스는 Select의 `option` — 선택 목록이 위치를 잡기 전에 옵션에 포커스가 가면 브라우저가 페이지를 스크롤한다(약 3회 중 1회). 지도 아래 영역((E)의 "필지 모양 가져오기")으로 페이지가 뷰포트보다 길어져 스크롤이 가능해졌다.
- 두 번째 원인(가드로 드러남): "shared building …" 테스트는 지도가 필지 6에 맞춰진 상태에서 필지 3의 중심(y=595.2)을 표본했는데 캔버스 아래 끝(592) 밖이었다 — 지도가 아닌 화면 내용을 읽고 있었다.
- 수정(단언은 그대로): `at()`이 캔버스를 화면 가운데로 즉시 스크롤하고, 카메라 이동(검색 시 `flyTo`)이 멈출 때까지(두 프레임 사이 투영 동일) 기다린 뒤, 점이 캔버스 안·헤더 아래에 있는지 **단언**한다. 필지 3은 검색으로 지도를 맞춘 뒤 표본한다. 음성 대조: 실패 때의 스크롤(424px)을 강제해도 통과.
- 결과(`pmf`): MIXED 묶음 5회 연속 `5 passed`, 지도 spec 전체 3회 연속 `10 passed`, 전체 e2e `45 passed, 1 skipped`(`E2E_EXIT=0`).

### 12.3 공개 대시보드 디자인 개편 ((H))

`ui-ux-pro-max`로 디자인 시스템 생성·보관(`docs/design-system/MASTER.md`, `pages/public-dashboard.md`, 스크린숏 9장 `screens/`). 공개 화면만 변경(관리 화면 그대로): 머리말(구역 이름·"링크로만 공개되는 현황"·기준일/갱신), 히어로(의사 확인 기준 동의율 큰 숫자 + 막대 + 정책 목표가 있을 때만 동의 기준 표시, 동의·공유자 확인 중·비동의·보류·미확인 구성 막대(색+무늬+글자)와 범례), 공식(잠정) 카드(잠정/공식/미확정 칩, 사유 목록), 규모 카드 6개, 추이·유형별 차트(표 대체 유지), "현황 읽는 법". 빈 DB는 "아직 집계할 자료가 없습니다". 글꼴 Pretendard(저자 배포 부분집합 그대로, OFL 1.1, 자체 호스팅 — 외부 요청 없음). 제목 문구 "주거환경개선지구 해제 동의현황"(공개 화면·메타데이터·README). 데이터 규칙(0% 금지, 작은 셀 숨김, 미확인≠비동의 등)과 폴링은 그대로.

게이트(`pmf`): `security-checks.sh all` → `GATE_EXIT=0` — 백엔드 `1204 passed, 1 warning in 174.29s`, Vitest `Tests 400 passed (400)`, tsc 통과, 빌드 점검 `73 PASS / 0 FAIL`. 전체 e2e `45 passed, 4 skipped`(기존 1 + 스크린숏 spec 3, `SCREENSHOTS=1`일 때만 실행) `E2E_EXIT=0`. 공개 e2e는 MOCK 시드 상태에서도 별도 실행해 통과(평소 건너뛰는 "시험 데이터 배너" 포함).

### 12.4 임시 소유자 — 세대 동의 입력 ((G), 마이그레이션 0011)

사용자 Ruling에 따라 소유자 없는 호에서도 동의 선택이 동작한다(확인 후 그 호의 임시 소유자 "… 소유자(미확인)"를 만들고 같은 동작에서 동의 저장). 산정은 소유자 기준 그대로이며 임시 소유자의 소유 정보는 미검증이라 공식 동의율이 나오지 않는다(테스트). 이름 확정은 voter_id·동의 유지, 실제 소유자로 바꾸면 동의 대상이 새로 만들어져 다시 입력(자동 이월 없음 — 실제 소유자가 다른 자산도 가질 수 있음). 관리자 일괄 생성(개수 확인), 소유자 관리 필터·배지, 검증 경고, 대시보드 숫자. 동의서 검토자는 원래 동의 상태를 입력하지 못하므로 임시 소유자도 만들 수 없다. 알려진 한계: 같은 사람의 여러 호가 명부 확보 전까지 따로 잡힌다(`docs/09` §3.3). 이전 단언 중 "소유자 없으면 선택 비활성"을 가정한 것(단위 2·e2e 2)은 새 규칙으로 갱신.

게이트(`pmf`): `security-checks.sh all` → `GATE_EXIT=0` — 백엔드 `1214 passed, 1 warning in 184.21s`, Vitest `Tests 408 passed (408)`, tsc 통과, 빌드 점검 `73 PASS / 0 FAIL`; 전체 e2e `46 passed, 4 skipped`(`E2E_EXIT=0`); 마이그레이션 왕복 head `0011`, `alembic check` "No new upgrade operations detected."

### 12.5 정직한 세대 지표 ((I)) · 관리자 종합 대시보드 개편 ((J))

(I) 세대수·가구수는 "건축물대장 기준"으로 이름을 바꾸고 0으로 적힌 건축물 수와 안내를 붙였으며, 가져온 전유부(호) 수와 대상 건축물 수를 따로 보여 준다(실제 세대수로 표시하지 않음). 게이트 `GATE_EXIT=0`(백엔드 `1219 passed`, Vitest `411 passed`, 빌드 `73/0`), e2e `46 passed, 4 skipped`.

(J) `/admin` 개편(`docs/design-system/pages/admin-dashboard.md`): 두 동의율 + 잠정 사유(수정 화면 링크), 해야 할 일(실제 상태에서 파생), 관리자 원자료 구성 막대(산정 불가면 비율 숨김), 자료 확보 현황, (I) 세대 지표, 연결 상태 + 최근 작업(건수만, 파일 이름·오류 문구 없음), 빈·로딩·오류 상태. 게이트(`pmf`): `GATE_EXIT=0` — 백엔드 `1221 passed, 1 warning in 197.33s`, Vitest `Tests 417 passed (417)`, 빌드 점검 `73 PASS / 0 FAIL`; 전체 e2e `48 passed, 4 skipped`(`E2E_EXIT=0`).

### 12.6 동/호 표기 · 지번 검색 · 공개 화면 가독성 ((K))

동/호 접미사 중복 수정과 복구 CLI(`fix-unit-labels`), 지번 검색(PNU 본번·부번 정확 일치), 건축물별 머리글(대장 기준 세대수·가구수·전유부 수, 주용도·층수·연면적, 단독주택 안내), 공개 화면의 비율 없음 3상태('아직 자료 없음' / '일부 집계 비공개' / '산정 불가(검증 전)')와 목표 행 조건. 마지막 게이트(`pmf`): `security-checks.sh all` → `GATE_EXIT=0` — 백엔드 `1261 passed, 1 warning in 189.56s`, Vitest `Tests 433 passed (433)`, 빌드 점검 `73 PASS / 0 FAIL`; 전체 e2e `49 passed, 5 skipped`(`E2E_EXIT=0`, 건너뜀 = 기존 1 + 스크린숏 전용 4).

### 12.7 단독·건물·토지만 있는 필지의 소유자/동의 ((L))

새 화면 `/admin/standalone`(건물(호 목록 없음) / 토지만 있는 필지). 건물 임시 소유자는 건물 + 소유자 없는 필지를 함께 가져 동의 대상이 정확히 하나 늘어난다(e2e로 확인). 게이트(`pmf`): `security-checks.sh all` → `GATE_EXIT=0` — 백엔드 `1271 passed, 1 warning in 223.82s`, Vitest `Test Files 32 passed`·`Tests 439 passed (439)`, 빌드 점검 `73 PASS / 0 FAIL`. 전체 e2e `50 passed, 1 failed, 5 skipped` — 실패는 메뉴 개수 단언(12 → 13, 이번 메뉴 추가)이며 고친 뒤 login + (L) spec `5 passed`.

## V. 운영 준비 검증 (item V, 2026-11-28)

코드 기준 `3916ba2`(+ 이 절의 `restore.sh` 수정). 모두 **자체 compose 프로젝트**에서 실행하고 단계마다 `down -v`로 지웠다: `opsv`(백업·복구), `opsvp`(운영 compose·HTTPS), `opsva`(접근성). 서브넷 `10.89.93.0/24`, `FRONTEND_IP=10.89.93.10`, `FRONTEND_E2E_IP=10.89.93.11`, `FRONTEND_PORT=3193`, 프록시 `10.89.93.20`. 개발 스택(`phase1-mvp`, 3100)과 그 DB는 건드리지 않았다(그 백엔드가 호스트 8000을 쓰고 있어 개발 compose의 `backend`는 `up`하지 않고 `run --rm`만 사용). 합성 데이터만, 외부 API 호출 없음. Docker 29.1.3, Compose 2.40.3. 아래 출력은 실제 실행의 원문 발췌다(관계없는 줄은 생략, 접은 곳은 표시). 비밀값·세션 값은 `<redacted>`.

### V.1 백업 → 다른 DB로 복구 → 비교 (✔ 실측)

원본: 스크래치 DB `opsv_e2e` — `seed_e2e.py`(DB 생성·`alembic upgrade head`·e2e 관리자) → `seed_consents.py seed` → `seed-land` → `seed-gis` → `python -m app.cli recalc`, 그리고 소유자 A에 합성 연락처 1건을 `CONNECTION_ENC_KEY`로 암호화해 저장. (`seed_public_mock.py`는 `seed-gis`의 건물을 지우려다 FK 오류로 실패 — 두 시드는 함께 쓰는 용도가 아님, 이번 데이터에서 제외.)

```
$ COMPOSE_PROJECT=opsv BACKUP_DB=opsv_e2e scripts/backup.sh
backup written: ./backups/consent-opsv_e2e-20261127T145349Z.dump (72496 bytes)
exit=0
$ COMPOSE_PROJECT=opsv TARGET_DB=opsv_restore_e2e CONFIRM=opsv_restore_e2e scripts/restore.sh backups/consent-opsv_e2e-20261127T145349Z.dump
restored backups/consent-opsv_e2e-20261127T145349Z.dump into opsv_restore_e2e
exit=0
```

비교 SQL(모든 `public` 표의 정확한 행 수 `count(*)`, `alembic_version`, 최신 스냅샷의 두 동의율, 모든 스냅샷 `result`의 md5, 소유자별 동의 의사 분포, 암호화 연락처 수, PostGIS 버전)을 두 DB에 실행해 출력 파일을 `diff` → **`diff_exit=0`(완전히 같음)**. 원본 출력(표 행 수는 지면상 세 개씩 접었다; 실제 출력은 한 줄에 한 표):

```
 alembic_version       |    1   api_connections       |    0   api_sync_logs         |    0
 audit_logs            |    1   building_parcels      |    5   building_units        |    3
 buildings             |    4   calculation_snapshots |    4   consent_histories     |    0
 consent_policies      |    1   consent_records       |    0   district_boundaries   |    0
 district_parcels      |    0   districts             |    1   import_batches        |    0
 owner_consents        |   13   owners                |   13   ownership_history     |    0
 ownerships            |   16   parcels               |   11   sessions              |    0
 spatial_ref_sys       | 8500   users                 |    5   voter_unit_rows       |   14
 alembic_version | 0013
 latest_snapshot | 2026-11-27 14:53:02.337565+00 |              1 | cc7e948fbf07fa360b3f05237ddf82e58401634b13319453adb039b52cf2de53 | true
 building_rate | 6   | {"den": 6, "num": 1} | {"den": 6, "num": 1}  |          | {"AGREE": 1, "PENDING": 0, "UNKNOWN": 4, "DISAGREE": 1}
 land_rate     | 8   | {"den": 8, "num": 3} | {"den": 11, "num": 3} |          | {"AGREE": 3, "PENDING": 1, "UNKNOWN": 3, "DISAGREE": 1}
 snapshots_md5 | 4 | 025e0790212ab755639be691bd743e2e
 owner_consents_by_intent | AGREE    |     4
 owner_consents_by_intent | DISAGREE |     2
 owner_consents_by_intent | PENDING  |     1
 owner_consents_by_intent | UNKNOWN  |     6
 owners_with_contact |     1
 postgis | 3.4.3
```

(동의율 열: 분모 · `intent_rate` · `rate_all` · `official_rate`(잠정이라 비어 있음) · `counts_by_result`.) 애플리케이션 수준 확인(두 DB 각각, 백엔드 이미지에서 `alembic current; alembic check;` 연락처 복호화):

```
== opsv_e2e
0013 (head)
No new upgrade operations detected.
decrypted contact: 010-0000-0000 (synthetic)
== opsv_restore_e2e
0013 (head)
No new upgrade operations detected.
decrypted contact: 010-0000-0000 (synthetic)
```

복구본에서 `python -m app.cli recalc`를 다시 돌려도 원본과 같다(양쪽 출력 동일):

```
active voter units: 14 (new: 0, superseded: 0, inactive total: 0)
building denominator: 6  land denominator: 8  provisional: True
reasons: UNVERIFIED_ASSETS, OFFICIAL_LIST_MISSING, LAND_TARGET_NOT_SET
cc7e948fbf07fa360b3f05237ddf82e58401634b13319453adb039b52cf2de53|{"den": 6, "num": 1}|{"den": 8, "num": 3}
```

**실패 경우 (수정 전 `restore.sh`, `--single-transaction` 없음):**

```
# TOC 안에서 잘린 덤프(36,000 / 72,496 B)
pg_restore --list < trunc.dump  -> pg_restore: error: could not read from input file: end of file ; list_exit=1  (backup.sh의 점검이 잡는 경우)
restore.sh trunc.dump -> 새 DB opsv_trunc_e2e: exit=1, public 표 0개 (빈 DB만 생김)
# 데이터 구간에서 잘린 덤프(70,000 / 72,496 B) — pg_restore --list 는 통과(list_exit=0)
restore.sh t70000.dump -> 새 DB opsv_trunc2_e2e: exit=1
   표는 모두 생김, alembic_version 0013, users 0, voter_unit_rows 0 (다른 표는 원본과 같은 행 수)
   opsv_e2e:        indexes=54 constraints=c:32,f:26,p:24,u:14
   opsv_trunc2_e2e: indexes=1 constraints=c:32,p:1
restore.sh t70000.dump -> 데이터가 있는 기존 DB opsv_restore_e2e (--clean): exit=1
   indexes=1 constraints=c:32,p:1, users 0, voter_unit_rows 0, alembic_version 0013   -> 기존 내용 파괴
# 덤프가 아닌 파일(무작위 4 KB) -> 기존 DB
pg_restore: error: input file does not appear to be a valid archive ; exit=1 ; 원본과 diff 0 (변화 없음)
```

데이터 구간이 잘린 덤프는 **기존 DB를 지운 뒤 일부만 채우고, PK/FK/인덱스 없이 `alembic_version = head`인 DB**를 남겼다 — 앱은 이를 정상 스키마로 보고 기동할 수 있다. 같은 파일로 `pg_restore … --single-transaction`을 수동 실행하면 `exit=1`이면서 원본과 `diff 0`(롤백), 정상 덤프는 `exit=0`·`diff 0`. 그래서 `restore.sh`에 `--single-transaction`을 추가했다(커밋 `fix(ops): restore.sh runs pg_restore in a single transaction`). 수정 후 스크립트로 재시험:

```
== (g) patched restore.sh: truncated (70000 B) -> EXISTING DB opsv_restore_e2e
pg_restore: error: could not read from input file: end of file
exit=1
diff_vs_source=0
== (h) patched: truncated -> NEW DB opsv_trunc3_e2e
pg_restore: error: could not read from input file: end of file
exit=1
public tables: 0
== (i) patched: good dump -> NEW DB opsv_restore2_e2e
restored backups/consent-opsv_e2e-20261127T145349Z.dump into opsv_restore2_e2e
exit=0
diff_vs_source=0
== (j) patched: good dump -> EXISTING DB (overwrite)
restored backups/consent-opsv_e2e-20261127T145349Z.dump into opsv_restore2_e2e
exit=0
diff_vs_source=0
```

남은 한계: 복구 전체가 한 트랜잭션이라 대상 DB 객체에 배타 잠금이 걸린다(백엔드를 멈추고 복구하는 기존 절차 그대로). 큰 DB에서의 시간·WAL 증가는 이 데이터 규모로는 측정할 수 없다. 운영 DB(실데이터)로의 복구는 여전히 시험하지 않았다.

### V.2 운영 compose 기동 점검 (✔ 실측, 프로젝트 `opsvp`, 빈 DB)

`docker compose -p opsvp -f docker-compose.yml -f docker-compose.prod.yml up -d`(빌드 포함):

```
SERVICE    STATUS                                     PORTS
backend    Up 5 seconds (healthy)                     8000/tcp
db         Up 11 seconds (healthy)                    5432/tcp
frontend   Up Less than a second (health: starting)   0.0.0.0:3193->3000/tcp, [::]:3193->3000/tcp
== published ports
opsvp-backend-1:
opsvp-frontend-1: 3000/tcp -> 0.0.0.0:3193 3000/tcp -> [::]:3193
opsvp-db-1:
== user / read-only / APP_ENV
/opsvp-backend-1 User=app ReadonlyRootfs=true Tmpfs=map[/tmp:] Restart=unless-stopped
/opsvp-frontend-1 User=node ReadonlyRootfs=true Tmpfs=map[/app/.next/cache:uid=1000,gid=1000 /tmp:] Restart=unless-stopped
uid=10001(app) gid=999(app) groups=999(app)
APP_ENV=production FORWARDED_ALLOW_IPS=10.89.93.10
touch: cannot touch '/app/x': Read-only file system
tmp-writable
ModuleNotFoundError: No module named 'pytest'
/usr/local/bin/python3.12 /usr/local/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips 10.89.93.10
uid=1000(node) gid=1000(node) groups=1000(node)
NODE_ENV=production
touch: /app/x: Read-only file system
cache-writable
node server.mjs
== backend /docs, /openapi.json from inside the network (frontend container)
/docs 404
/openapi.json 404
/redoc 404
/api/health 200
```

HTTP(호스트 → `:3193`):

```
== GET /api/health via :3193
HTTP/1.1 200 OK
server: uvicorn
x-content-type-options: nosniff
x-frame-options: DENY
referrer-policy: no-referrer
content-security-policy: default-src 'none'; frame-ancestors 'none'
permissions-policy: camera=(), microphone=(), geolocation=()
{"status":"ok"}
== GET / headers
HTTP/1.1 200 OK
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: same-origin
Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()
Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; worker-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'
== /admin/login X-Robots-Tag
HTTP/1.1 200 OK
X-Robots-Tag: noindex, nofollow
== docs off
/api/docs -> 404
/docs -> 404
/openapi.json -> 404
/api/openapi.json -> 404
# X-Forwarded-For: 6.6.6.6 위조 → 백엔드 로그
INFO:     10.89.93.1:0 - "GET /api/health?spoof=1 HTTP/1.1" 200 OK
```

(운영 CSP에 `'unsafe-eval'`·`ws:` 없음, `X-Powered-By` 없음. 호스트에서 게시 포트로 들어온 연결은 compose 게이트웨이 `10.89.93.1`로 보인다.)

마이그레이션(빈 DB, 운영 백엔드 컨테이너 안):

```
---upgrade
INFO  [alembic.runtime.migration] Running upgrade  -> 0001, initial
INFO  [alembic.runtime.migration] Running upgrade 0001 -> 0002, district boundary version labels and uniqueness
… (0002 → 0012 순서대로)
INFO  [alembic.runtime.migration] Running upgrade 0012 -> 0013, 토지 동의율 population: parcels without a building (policy flag land_include_building_lots)
---current
0013 (head)
---heads
0013 (head)
INFO  [alembic.runtime.migration] Running downgrade 0013 -> 0012, 토지 동의율 population: parcels without a building (policy flag land_include_building_lots)
0012
INFO  [alembic.runtime.migration] Running upgrade 0012 -> 0013, 토지 동의율 population: parcels without a building (policy flag land_include_building_lots)
0013 (head)
```

실행 시점의 head는 0013이었다. 리비전이 추가되면(0014…) 같은 절차(`upgrade head` → `check` → `downgrade -1` → `upgrade head`)를 다시 실행한다 — 운영 문서는 번호가 아니라 **head**를 기준으로 한다.

**`alembic check` — 결함 V-D2:** `POSTGRES_DB` 자체(이미지 init 스크립트가 만든 DB, 운영 DB가 바로 이것)에서는 깨끗하지 않다.

```
---check  (DB opsv = POSTGRES_DB)
ERROR [alembic.util.messaging] New upgrade operations detected: [('remove_table', Table('geocode_settings', MetaData(), … (tiger/topology 표·인덱스 목록)
check_exit=255
remove_table=72 remove_index=56 add_=0 modify_=0 remove_column=0    (출력에 같은 목록이 두 번 찍혀 표는 36개 = tiger 34 + topology 2)
tiger|34
topology|2
# psql -d opsv
fuzzystrmatch 1.2 / plpgsql 1.0 / postgis 3.4.3 / postgis_tiger_geocoder 3.4.3 / postgis_topology 3.4.3
search_path: "$user", public, topology, tiger
# 비교: template1에서 만든 DB + CREATE EXTENSION postgis, 같은 이미지
Running upgrade 0012 -> 0013 …
No new upgrade operations detected.
```

원인: `postgis/postgis` 이미지는 `POSTGRES_DB`에 tiger·topology 확장을 설치하고 `search_path`에 `topology, tiger`를 넣는다. `alembic/env.py`의 비교가 그 표들을 "모델에 없는 표"로 본다. **앱 스키마 차이는 없다**(add/modify 0). 지금까지 문서의 "`alembic check` 깨끗함" 기록은 모두 `CREATE DATABASE`로 만든 스크래치 DB였다. 영향: 운영 DB에서 `alembic check`는 항상 실패처럼 보이고, 그 DB로 `alembic revision --autogenerate`를 하면 tiger/topology 표 삭제가 생성된다. 권장(미적용): `env.py`에 `include_name`으로 `public` 외 스키마 제외(작은 변경, 다른 작업이 0014/0015를 추가 중이라 손대지 않음), 또는 쓰지 않는 확장 `postgis_tiger_geocoder`·`postgis_topology` 제거(관리자 결정). 그때까지 `docs/15`의 판독법: remove_table/remove_index가 tiger·topology 표뿐이고 add_/modify_가 0이면 정상.

### V.3 HTTPS 리버스 프록시 (✔ 자체 서명으로 실측, Caddy 2.8.4)

구성과 파일은 `docs/15-https-reverse-proxy.md` §3. 운영 compose 위에 세 번째 override(`docker-compose.https.yml`, 스크래치 위치 — 내용은 그 문서와 같음)로 Caddy(`10.89.93.20`, 호스트 `127.0.0.1:8443→443`, `tls internal`)를 붙이고 Next의 호스트 포트를 없앴으며 백엔드 `FORWARDED_ALLOW_IPS=10.89.93.10,10.89.93.20`.

```
SERVICE    STATUS                    PORTS
backend    Up 11 seconds (healthy)   8000/tcp
caddy      Up Less than a second     80/tcp, 2019/tcp, 443/udp, 127.0.0.1:8443->443/tcp
db         Up 3 minutes (healthy)    5432/tcp
frontend   Up 5 seconds (healthy)    3000/tcp
== 1. TLS with Caddy's local root (no -k)
200 0 2
   issuer=CN=Caddy Local Authority - ECC Intermediate
== 2. headers of / over https
HTTP/2 200
content-security-policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; worker-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'
permissions-policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()
referrer-policy: same-origin
strict-transport-security: max-age=31536000
x-content-type-options: nosniff
x-frame-options: DENY
== 3. plain http to the TLS port
400
== 4. Next frontend port no longer published
(none)
000
exit=7
FORWARDED_ALLOW_IPS=10.89.93.10,10.89.93.20
== login over https (wrong then right password)
401
HTTP/2 200
set-cookie: sid=<redacted>; HttpOnly; Max-Age=3600; Path=/; SameSite=strict; Secure
```

클라이언트 IP(백엔드 접근 로그; 컨테이너 클라이언트는 같은 네트워크의 `10.89.93.50/.51`에서 Caddy에 HTTPS로 접속):

```
INFO:     10.89.93.1:0 - "GET /api/health?from=host HTTP/1.1" 200 OK
INFO:     10.89.93.1:0 - "GET /api/health?from=host-spoofed HTTP/1.1" 200 OK
INFO:     10.89.93.50:0 - "GET /api/health?from=container-50 HTTP/1.1" 200 OK
INFO:     10.89.93.51:0 - "GET /api/health?from=container-51-spoofed HTTP/1.1" 200 OK
# 음성 대조: 백엔드를 두 파일(prod)만으로 다시 만듦 → FORWARDED_ALLOW_IPS=10.89.93.10
INFO:     10.89.93.20:0 - "GET /api/health?neg=host HTTP/1.1" 200 OK
INFO:     10.89.93.20:0 - "GET /api/health?neg=container-50 HTTP/1.1" 200 OK
```

(`host-spoofed`는 `X-Forwarded-For: 6.6.6.6`, `container-51-spoofed`는 `7.7.7.7`을 보냈다 — 무시됨. 프록시 주소를 빼면 모든 클라이언트가 `10.89.93.20` 하나로 보인다.)

루프백 바인드: `FRONTEND_PORT=127.0.0.1:3193`(운영 두 파일) → `3000/tcp -> 127.0.0.1:3193`, `127.0.0.1:3193 -> 200`, 호스트의 다른 주소 `172.22.194.148:3193 -> 000`(exit 7).

업로드 크기(`/api/admin/imports`, 미인증 — 본문 크기 검사가 인증보다 먼저 동작):

```
# Next 직접(같은 네트워크의 컨테이너 → frontend:3000)
5600000 413 b'{"detail":"file too large (max 5 MB)"}'
7000000 413 b'{"detail":"file too large (max 5 MB)"}'
20000000 URLError <urlopen error [Errno 104] Connection reset by peer>
# Caddy 경유(HTTPS)
big56 -> 413 {"detail":"file too large (max 5 MB)"}
1 big7 --http1.1 -> 413 {"detail":"file too large (max 5 MB)"}
1 big7 --http2 -> 413 {"detail":"file too large (max 5 MB)"}
1 big20 --http1.1 -> 413 {"detail":"file too large (max 5 MB)"}
1 big20 --http2 -> 500 Internal Server Error
2 big7 --http1.1 -> 502
2 big7 --http2 -> 413 {"detail":"file too large (max 5 MB)"}
2 big20 --http1.1 -> 502
2 big20 --http2 -> 413
3 big7 --http1.1 -> 500 Internal Server Error
3 big7 --http2 -> 413 {"detail":"file too large (max 5 MB)"}
3 big20 --http1.1 -> 502
3 big20 --http2 -> 500 Internal Server Error
# frontend 로그
Failed to proxy http://backend:8000/api/admin/imports [Error: write EPIPE] { errno: -32, code: 'EPIPE', syscall: 'write' }
```

결함 V-D3(경미, 미수정): 5 MB를 넘는 업로드는 항상 거절되지만(저장 없음) 프록시를 거치면 상태가 `413`/`500`/`502`로 일정하지 않다 — 백엔드가 5 MB에서 연결을 끊으면 Next rewrite 프록시가 `EPIPE`로 `500`을 낸다. 화면에 "파일이 너무 큼" 대신 일반 오류가 나올 수 있다. Caddy `request_body max_size 6MB`는 이 경우 먼저 동작하지 않았다. 시험 안 함: 공인 인증서, 80→443 리디렉트, 실제 LAN/인터넷 클라이언트, 30분 긴 요청.

### V.4 접근성 점검 (✔ 실측, 보고 전용)

`docs/20-accessibility-audit.md`. axe-core 4.10.2 × 32회(빈 DB·시드 상태 × 16 화면/폭): 자동 위반은 `heading-order` 1건(공공데이터 연계, 두 상태). 보충 스크립트로 serious 1(목표 동의율 대화상자를 닫으면 포커스가 `<body>`), moderate 1(320px 리플로에서 목록 검색 폼 22px 넘침). critical 0. 양성 대조로 하네스 검출 확인. 수정은 적용하지 않음. e2e 프로필의 `next dev`에서 실행(운영 빌드 아님).

### V.5 이번 절에서 찾은 결함

| # | 내용 | 조치 |
|---|---|---|
| V-D1 | `restore.sh`가 데이터 구간이 잘린 덤프로 기존 DB를 파괴하고 PK/FK/인덱스 없는 `head` DB를 남김 | **수정**(`--single-transaction`, V.1 재시험) |
| V-D2 | `POSTGRES_DB`(운영 DB)에서 `alembic check`가 tiger/topology 표 때문에 항상 차이 보고 | 미수정(V.2 권장안), `docs/15`에 판독법 |
| V-D3 | 5 MB 초과 업로드가 프록시 경유 시 413/500/502로 일정하지 않음 | 미수정(V.3) |
| V-D4 | 접근 로그(백엔드 uvicorn, 프록시)에 URL 쿼리 문자열이 그대로 남음(✔ `?from=host`가 기록됨) — 관리자 검색 `q=`에 소유자 이름·주소가 들어갈 수 있음 | 미수정, 운영 문서에 로그 보존·접근 제한 지침(`docs/15` §14.6) |
| V-D5 | 접근성 A11Y-1(serious)·A11Y-2·A11Y-3(moderate) | 미수정(`docs/20`) |
| V-D6 | `seed_public_mock.py`를 `seed-gis` 뒤에 실행하면 FK 오류(시드 스크립트끼리 충돌, 테스트 도구만) | 미수정(e2e 기본 실행에는 영향 없음) |
