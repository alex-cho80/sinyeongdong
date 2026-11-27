# 21. GitHub Pages 공개 화면 (정적 게시)

주민 조회 전용 공개 현황판을 **GitHub Pages**(정적 호스팅, 백엔드·DB 없음)로 게시하는 방법과 규칙이다.
저장소 `https://github.com/alex-cho80/sinyeongdong` 은 **공개 저장소**이므로, 이곳에 올라가는 것은
누구나 영구히 볼 수 있다(커밋 이력 포함). 그래서 올라가는 내용은 익명 공개 API
(`GET /api/public/summary`, docs/design-system/pages/two-rates-api.md)와 **같은 허용 목록의 집계뿐**이다.

## 1. 구조

```
[관리자 화면] 통계 및 보고서 > "공개 화면 갱신"
   │ ① 미리보기(dry run)  POST /api/admin/publish/preview   → 올라갈 JSON 전체·SHA-256·거부 사유
   │ ② 확인하고 공개      POST /api/admin/publish {generated_at, sha256}
   ▼
[백엔드] build_summary(min_cell = max(PUBLIC_MIN_CELL, 5)) → 봉투(envelope) → 정규 직렬화
   │ GitHub contents API (api.github.com 만, SSRF 가드·DNS 고정·리다이렉트 금지)
   ▼
[gh-pages 브랜치] public-data/summary.json   ← 데이터는 오직 이 경로, 오직 이 버튼으로만 바뀜
   ▲
   │ .github/workflows/pages.yml (main 의 frontend/** 변경 시): 정적 페이지만 빌드해 gh-pages 에 올림
   │ (public-data/ 는 그대로 둠, 데이터를 만들거나 올리지 않음)
   ▼
[GitHub Pages] https://alex-cho80.github.io/sinyeongdong/  → 브라우저가 같은 출처의 summary.json 을 읽어 표시
```

- **갱신 시점**: 관리자(ADMIN 또는 SUPER_ADMIN)가 버튼을 눌러 미리보기를 확인하고 "확인하고 공개"를 누를 때만.
  자동·주기 게시는 없다. 다른 역할(DATA_ENTRY, CONSENT_REVIEWER, READ_ONLY)은 버튼이 보이지 않고 API도 403.
- **세션 조건**: 다른 관리자 쓰기와 같다 — 비밀번호+TOTP(MFA) 완료 세션, 모든 POST 에 CSRF 헤더.
- **감사 기록**: `pages.preview`, `pages.publish`(성공·실패 모두, 실패는 오류 코드만), `pages.token`(저장/삭제 여부만).
  "마지막 공개" 시각은 최근 성공한 `pages.publish` 감사 행에서 읽는다.
- **미리보기 = 실제 게시 바이트**: JSON 은 정렬된 키·2칸 들여쓰기·UTF-8·끝 줄바꿈으로 직렬화한다. 확인 요청은
  미리보기의 `generated_at`(분 단위)과 `sha256` 을 그대로 돌려보내고, 서버는 같은 시각으로 다시 만들어 해시가
  다르면 `preview_stale`(409)로 거부한다(미리보기 뒤 자료가 바뀐 경우, 또는 15분이 지난 미리보기).
- 같은 내용이 이미 게시되어 있으면 커밋하지 않는다(`unchanged`).

## 2. 무엇이 공개되는가

`public-data/summary.json`:

```json
{
  "schema_version": 1,
  "generated_at": "2026-11-28T03:12:00+00:00",
  "policy": { "approved": false, "provisional": true },
  "mock_data": false,
  "summary": { "...": "GET /api/public/summary 와 같은 PublicSummary" }
}
```

- `summary` 는 공개 API 와 **같은 코드**(`app.api.public.build_summary`)와 같은 스키마(`PublicSummary`)로 만든다.
  소유자·연락처·동의서·호 단위 항목은 스키마에 없다(tests/security/test_public_schema.py, 누출 검사
  tests/leaks.py 로 tests/api/test_pages_publish.py 에서 확인).
- **소수 셀 가림(최소 5)**: 게시본은 `.env` 의 `PUBLIC_MIN_CELL` 과 관계없이 `max(PUBLIC_MIN_CELL, 5)` 로 만든다.
  개발 환경이 `PUBLIC_MIN_CELL=1`(가림 없음, 옵션 C)이어도 게시본은 5 미만을 "5 미만"으로 가리고, 그런 칸이 있으면
  비율·추이도 숨긴다. 7처럼 더 큰 값이면 그 값을 쓴다.
- **시험 데이터 금지**: `data_source` 가 `MOCK` 또는 `MIXED` 이거나 스냅숏 차단 사유에 `MOCK_DATA_PRESENT` 가 있으면
  게시를 거부한다(`mock_data_present`, 422). 산정 스냅숏이 없으면 `no_snapshot` 으로 거부한다. 정적 페이지도
  `mock_data: true` 이거나 `MOCK`/`MIXED` 인 파일은 표시하지 않는다(이중 방어).
- 기존 규칙 그대로: 미확인은 0% 가 아니다(산정 불가는 null), 건물·토지 동의율은 합치지 않는다, `MIXED` 는
  `MOCK`·`REAL` 어느 쪽으로도 뭉개지 않는다.
- 커밋 작성자·커미터는 고정된 일반 이름(`consent-publisher`)이며 관리자 이름·이메일은 들어가지 않는다.
  커밋 메시지는 `공개 화면 갱신 <generated_at> (sha256 <앞 12자>)`.

**주의(되돌릴 수 없음)**: 공개 저장소의 커밋 이력은 남는다. 게시할 때마다의 집계가 이력으로 비교 가능하므로,
짧은 간격으로 반복 게시하면 한 사람의 변화가 드러날 수 있다(docs/12 D1 과 같은 위험). 의미 있는 변화가 쌓였을
때 게시하는 것을 운영 원칙으로 한다.

## 3. GitHub 토큰 (비밀 관리)

- 토큰은 저장소·화면·로그·채팅 어디에도 두지 않는다.
- 권장: **fine-grained personal access token**, Repository access = 이 저장소 하나, 권한 = **Contents: Read and write**
  만. 만료일을 둔다.
- 등록: 관리자 화면 > 통계 및 보고서 > 공개 화면 갱신 > "새 토큰"(SUPER_ADMIN 만 보임) → 저장. 서버는
  `CONNECTION_ENC_KEY` 로 Fernet 암호화해 `api_connections`(종류 `GITHUB_PAGES`, migration 0015)에 저장하고,
  어떤 API 도 토큰을 돌려주지 않는다(`token_configured`, `token_source` = `STORED`/`ENV` 만). 이 행은 공공데이터 연계
  목록·대시보드·테스트·동기화에 나타나지 않는다.
- 대안: 서버 환경변수 `GITHUB_PAGES_TOKEN`(저장된 토큰이 없을 때만 사용). `.env` 는 git 에 올리지 않는다.
- 오류 문구는 고정 코드(`github_unauthorized`, `github_not_found`, `network_error`, `circuit_open` 등)뿐이며 토큰·응답 본문을
  담지 않는다. 연속 3회 실패하면 10분간 호출을 멈춘다(circuit breaker, 프로세스 단위).
- 키 교체: 새 토큰을 저장하면 덮어쓴다. `CONNECTION_ENC_KEY` 를 바꾸면 기존 재암호화 절차(docs/15)를 따르거나 토큰을
  다시 등록한다(`stored_token_unreadable`).
- 대상 설정(비밀 아님, 기본값): `PAGES_REPO=alex-cho80/sinyeongdong`, `PAGES_BRANCH=gh-pages`,
  `PAGES_PATH=public-data/summary.json`.

## 4. 정적 페이지 빌드

```bash
cd frontend
npm run build:pages            # → frontend/pages-site/out
PAGES_BASE_PATH=/다른이름 npm run build:pages   # 저장소 이름이 다를 때
```

- `frontend/pages-site/` 는 별도의 Next 프로젝트(`output: "export"`, `basePath: /sinyeongdong`, `trailingSlash`)이며
  `app/` 에는 공개 레이아웃과 페이지 **두 파일만** 있다. 관리자 화면·`/api` 프록시·robots.ts 는 구조적으로 포함될 수
  없다. 컴포넌트·lib 은 본 앱과 공유한다(`experimental.externalDir`).
- 페이지는 런타임에 같은 출처의 `/sinyeongdong/public-data/summary.json` 만 읽는다(5분마다 다시 읽음). 파일이 없으면
  "아직 공개된 현황이 없습니다"를 표시한다(0% 로 보이지 않음). 헤더에 "공개 시점"(`generated_at`)이 나온다.
- GitHub Pages 는 응답 헤더를 정할 수 없으므로 CSP 를 `<meta http-equiv>` 로 넣는다(`default-src 'self'`,
  `connect-src 'self'` 등). `frame-ancestors`·`X-Frame-Options` 는 meta 로 줄 수 없다(남는 위험).
- `scripts/check-pages-export.mjs` 가 결과물을 검사한다: index/404 외 페이지 없음, admin·api 경로 없음,
  `/api/admin`·`/api/auth`·`/api/super` 참조 없음, e2e 훅 없음, source map 없음, **summary.json 없음**
  (데이터는 빌드에 절대 포함하지 않음), CSP meta·noindex 존재, 페이지가 `public-data/summary.json` 을 읽음.

## 5. GitHub Pages 켜기 (최초 1회)

1. 이 브랜치를 main 에 병합하고 push 한다(이 작업에서는 push 하지 않았다).
2. Actions 탭에서 `pages` 워크플로가 성공하면 `gh-pages` 브랜치가 생긴다(수동 실행: Actions > pages > Run workflow).
3. Settings > Pages > Build and deployment > Source = **Deploy from a branch**, Branch = **gh-pages / (root)** > Save.
4. SUPER_ADMIN 이 토큰을 등록하고(3장), 관리자가 "공개 화면 갱신"으로 첫 게시를 한다.
5. 1~2분 뒤 `https://alex-cho80.github.io/sinyeongdong/` 에서 확인한다.

워크플로(`.github/workflows/pages.yml`)는 `GITHUB_TOKEN`(contents: write) 외의 비밀을 쓰지 않으며, 액션은 커밋 SHA 로
고정했다(actions/checkout v4.2.2, actions/setup-node v4.4.0). 빌드 결과를 gh-pages 에 올릴 때 `public-data/` 는 지우지 않는다.
관리자 게시와 겹치면 rebase 후 다시 push 한다(서로 다른 경로라 충돌하지 않음).

## 6. 되돌리기 (rollback)

- **잘못된 집계를 게시한 경우**: 자료를 고친 뒤 다시 "공개 화면 갱신"을 하면 덮어쓴다. 급하면 gh-pages 브랜치에서
  `public-data/summary.json` 의 직전 커밋으로 되돌린다:
  `git checkout gh-pages && git revert <잘못된 커밋> && git push` (GitHub 웹에서 해당 커밋 Revert 도 가능).
  단, 공개 저장소이므로 **이전 커밋은 계속 열람 가능**하다. 개인을 식별할 수 있는 내용이 올라갔다면 revert 만으로는
  부족하다: 저장소를 비공개로 돌리거나 gh-pages 브랜치 이력을 재작성(force push)하고, GitHub 지원에 캐시 삭제를
  요청해야 한다. (현재 설계상 집계·가림 규칙 외의 값은 올라가지 않는다.)
- **공개를 멈추기**: Settings > Pages 에서 Unpublish(또는 Source 해제). 토큰은 관리자 화면에서 "토큰 삭제", GitHub 에서도
  토큰을 폐기한다.
- **사이트 코드 롤백**: main 에서 해당 커밋을 revert 하면 워크플로가 이전 페이지를 다시 올린다(데이터는 그대로).
- **DB 롤백**: migration 0015 downgrade 는 `GITHUB_PAGES` 행(저장된 토큰)을 지운다. 다시 올린 뒤 토큰을 재등록한다.

## 7. 테스트

- 백엔드 `tests/api/test_pages_publish.py`: 공개 API 와 동일한 summary, 개인정보·키 누출 없음(tests/leaks.py),
  `PUBLIC_MIN_CELL=1` 이어도 게시본은 5, MOCK/MIXED 거부(GitHub 호출 없음), 미리보기 후 자료 변경 시 거부,
  미리보기 바이트 = 커밋 바이트, 토큰 암호화·미반환(응답·감사·로그), 역할·CSRF, GitHub 401 → 코드만 +
  circuit breaker, SSRF 가드(사설 주소 거부), 경로·저장소 이름 검증. GitHub 는 `httpx.MockTransport` 가짜이며 실제
  외부 호출은 없다. `tests/integration/test_migration_0015.py`: 0015 up/down.
- 프런트 `tests/publish-pages.test.tsx`: 정적 소스는 `public-data/summary.json` 만 읽음, 404·mock 파일 처리,
  미리보기 → 확인 흐름, 거부 시 확인 버튼 비활성, 역할별 표시, 토큰 입력 비노출.

## 소수 셀 가림 설정 (PAGES_MIN_CELL)

- 기본(`PAGES_MIN_CELL=0`)은 위의 안전 규칙입니다: 게시본은 `max(PUBLIC_MIN_CELL, 5)`.
- **운영자가 명시적으로 `PAGES_MIN_CELL=1`(또는 더 큰 값)을 설정하면** 그 값을 그대로 씁니다. `1`은 5 미만 칸도 가리지 않고 모든 숫자를 공개한다는 뜻입니다(사용자 결정, 2026-11-28: "공개 화면이 개발 화면처럼 보이게").
- 위험: 보류 4건, 토지 동의 2명처럼 작은 숫자가 공개되면 이웃끼리 개인의 의사를 추정할 수 있습니다. 그래서 관리자 카드가 가림이 5 미만일 때 경고 문구를 보여 주고, 미리보기에서 공개될 숫자를 확인한 뒤 공개하도록 합니다. 공개 기록은 GitHub에 영구히 남습니다.
- 되돌리기: `PAGES_MIN_CELL=0`으로 바꾸고 다시 "공개 화면 갱신". 이미 공개된 이전 숫자는 기록에 남습니다.
