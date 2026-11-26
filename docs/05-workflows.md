# 05. 업무 흐름 (워크플로 10종)

코드 기준(커밋 `4ed0885`). 경로는 `backend/app/...`, `frontend/...`. 역할 약어: SA=SUPER_ADMIN, AD=ADMIN, DE=DATA_ENTRY, CR=CONSENT_REVIEWER, RO=READ_ONLY.

공통 규칙: 데이터를 바꾸는 모든 관리자 요청은 커밋 전에 `services/hooks.after_data_change`(동의 대상 단위 재구성 + 재집계 스냅샷)를 호출하거나, 산정에 영향이 없다는 사유로 허용 목록에 있다(`tests/api/test_recalc_hook.py::test_every_mutating_route_calls_the_hook_or_is_allow_listed`). 재구성·재집계는 하나의 PostgreSQL advisory lock으로 직렬화된다.

## 1. 관리자 로그인 · MFA · 비밀번호 변경

```mermaid
sequenceDiagram
    actor U as 관리자
    participant N as Next(server.mjs)
    participant B as FastAPI /api/auth
    U->>N: POST /api/auth/login (email, password)
    N->>B: 프록시 (+X-Forwarded-For)
    alt 잠금 (email+IP 5회/15분 또는 계정 10회/15분)
        B-->>U: 429 Retry-After
    else 비밀번호 불일치
        B-->>U: 401 invalid credentials (모든 실패 동일 응답)
    else 일치
        B-->>U: 대기 세션 쿠키 sid (TTL 5분) + csrf_token, enrollment_required, must_change_password
        opt 최초 등록 (enrollment_required)
            U->>B: POST /mfa/enroll (X-CSRF-Token)
            B-->>U: secret + otpauth URI (QR)
        end
        U->>B: POST /mfa/verify (TOTP)
        alt 코드 오류 또는 이미 쓴 시간 스텝(last_totp_step)
            B-->>U: 401 (실패도 잠금 카운트)
        else 성공
            B-->>U: 세션 토큰 교체, 전체 세션 (TTL 60분)
            opt must_change_password
                U->>B: POST /change-password
                Note over B: 그 전까지 change-password, me, logout 외 403 password_change_required
            end
        end
    end
```

## 2. 정비구역 · 경계 · 편입 필지 목록 등록

```mermaid
flowchart TD
    A[AD/SA: 정비구역 생성 POST /api/admin/districts] --> B{경계 파일 확보?}
    B -- 아니오 --> C[지도: '정비구역 경계 미확보' 안내만]
    B -- 예 --> D[POST /api/admin/gis/boundary GeoJSON, EPSG 4326/5186/5179/5174/5181]
    D --> E{좌표계·축 순서·유효성 검사}
    E -- 실패 --> F[422 거부, 저장 안 함]
    E -- 통과 --> G[새 버전으로 저장, 이전 버전 보존]
    A --> H[편입 필지 목록 Import kind=district_parcels: PNU, 편입면적]
    H --> I[미리보기 -> AD/SA 승인]
    I --> J[DistrictParcel 링크 + 없는 필지는 Parcel 스텁 source=IMPORT]
    J --> K[after_data_change: 산정 범위 = 편입 필지 목록]
    H -. 목록이 없으면 .-> L[모든 저장 데이터가 범위, 결과는 OFFICIAL_LIST_MISSING으로 잠정]
```

## 3. 공공데이터 연결 설정 · 구역 동기화

```mermaid
sequenceDiagram
    actor SA as Super Admin
    actor AD as Admin
    participant API as /api/admin/connections
    participant S as sync_service
    participant EXT as 공공 API (주소/건축HUB/V-World)
    SA->>API: POST 연결 (종류, 엔드포인트 https, 인증키, V-World domain)
    Note over API: 키는 Fernet 암호화 저장, 응답엔 ****끝4자리만
    AD->>API: POST /{id}/test
    API->>EXT: safe_get (https:443, 사설 IP 차단, IP 고정, 리다이렉트 미추적)
    EXT-->>API: 결과 -> last_test_ok
    AD->>API: POST /sync-district/{district_id}
    alt 편입 필지 목록 없음
        API-->>AD: no_target_parcels (외부 호출 0건)
    else
        loop PNU 순서대로 (최대 1800초)
            S->>EXT: 토지대장 (지목·면적·지번주소, 소유자 필드 폐기)
            S->>EXT: 건축HUB 표제부 + 부속지번
            S->>EXT: 주소 (주소가 비어 있을 때만, 정확히 1건 일치)
        end
        S->>S: 필지/건축물 upsert source=API, 유형 제안값 갱신(확정값 보존)
        S->>S: after_data_change 1회
        S-->>AD: 보고서 (unmatched, 오류, partial 여부)
    end
```

Next 프록시 시간 제한은 `NEXT_PROXY_TIMEOUT_MS`(기본 1,800,000ms). 실제 공공 API로는 한 번도 실행되지 않았다(`docs/17`).

## 4. 건축물 유형 제안 → 확정

```mermaid
flowchart LR
    A[대장 주용도/기타용도 텍스트] --> B[classify_from_register: 법령 용어 정확 일치만]
    N[건물명 '빌라'] --> W[name_hint_villa 기록, 유형 결정 안 함]
    B --> C[housing_type_suggested + 근거 + 경고]
    C --> D{AD/SA 확정 PUT /buildings/id/housing-type}
    D -- 확정 --> E[housing_type 반영, 확정자/시각, 감사, 재집계]
    D -- 미확정 --> F[공개 통계 '미분류']
    E --> G[재동기화는 제안값만 갱신, 확정값 유지]
```

## 5. 소유자 · 소유권 등록 → 동의 대상 단위 재구성

```mermaid
flowchart TD
    A[DE/AD/SA: 소유자 등록 PUBLIC이면 agency_id 필수] --> B[소유권 등록 LAND/BUILDING/UNIT + 지분 + verified]
    B --> C[OwnershipHistory + 감사]
    C --> D[after_data_change]
    D --> E[범위 안 소유권만 엔진 입력]
    E --> F[build_voter_units: 자산 공유 소유자 병합, 기관별 PUBLIC, 소유권 없는 소유자 제외]
    F --> G[새 voter_id: ConsentRecord intent=UNKNOWN 생성]
    F --> H[더 이상 안 나오는 voter_id: active=false 보존, 재검토 목록]
    G --> I[recalculate: 스냅샷]
```

## 6. 동의 의사 입력 (목록 인라인)

```mermaid
sequenceDiagram
    actor U as DE/AD/SA
    participant UI as ConsentTable (TanStack Query)
    participant B as PUT /api/admin/consents/{voter_id}
    U->>UI: 드롭다운 동의/미동의/보류/미확인
    UI->>UI: 낙관적 반영 (행 + 요약 delta)
    UI->>B: {intent, version}
    B->>B: advisory lock -> 행 잠금 -> version 비교
    alt version 불일치
        B-->>UI: 409 stale_version
        UI->>UI: "다른 관리자가 먼저 수정했습니다", 목록+요약 재조회
    else 오류
        B-->>UI: 4xx/5xx
        UI->>UI: 이전 값으로 복원 + 토스트
    else 성공
        B->>B: 기록 갱신(AGREE 이탈 시 agreed_on 삭제, 서류 검증 자동 해제)
        B->>B: ConsentHistory + 감사 + recalculate (한 트랜잭션)
        B-->>UI: {row, summary}
    end
```

## 7. 동의서 제출·검증 → 공식 동의율

```mermaid
flowchart TD
    A[DE/AD/SA: document_submitted=true] --> B[CR/AD/SA: document_verified=true]
    B --> C{제출 안 됨?}
    C -- 예 --> X[422]
    C -- 아니오 --> D[검증됨]
    D --> E{intent=AGREE 이고 공유 단위면 동의 인원/전체가 정책 비율 이상?}
    E -- 아니오 --> F[공식 동의 수 제외]
    E -- 예 --> G[공식 동의 수 포함]
    G --> H{승인 정책 + 소유권 미확인 0 + 차단 사유 없음?}
    H -- 아니오 --> I[공식 동의율 null, 잠정]
    H -- 예 --> J[공식 동의율 표시 OFFICIAL]
    K[이후 의사/공유자 수/제출 여부 변경] --> L[document_verified 자동 해제]
```

동의서 파일 업로드·전자문서는 Phase 3(미구현). 제출·검증 여부만 입력한다.

## 8. Excel/CSV 가져오기 · 내보내기

```mermaid
flowchart TD
    A[DE/AD/SA: POST /api/admin/imports file, kind] --> B{5MB 이하, .xlsx/.csv, 매직바이트, zip bomb/XXE 없음}
    B -- 아니오 --> R[413/422]
    B -- 예 --> C[PREVIEW: 행별 오류·중복·충돌, 업무 테이블 미변경]
    C --> D{AD/SA 승인}
    D -- 오류 행 있음 --> E[승인 거부, '오류 행 제외' 선택 시 가능]
    D -- 승인 --> F[source=IMPORT, import_batch_id, after_data_change 1회]
    C -- 7일 경과 --> X[EXPIRED, 파싱 데이터 폐기]
    C -- 폐기 --> Y[DISCARDED]
    F --> G{AD/SA 롤백}
    G -- 이후 수정/참조됨 --> H[409 충돌 보고, 조용히 지우지 않음]
    G -- 가능 --> I[ROLLED_BACK, 이전 값 복원]
    Z[GET /api/admin/exports/report] --> Z1{이름 포함 보고서는 AD/SA만}
    Z1 --> Z2[수식 무력화 + 감사 export]
```

## 9. 산정 정책 작성 · 승인

```mermaid
flowchart TD
    A[AD/SA: PUT /api/admin/policies 초안] --> B[목표 비율 num/den, 이상 GTE/초과 GT, 공유자 비율, 법령 참조]
    B --> C{면적 요건 적용?}
    C -- 예 --> D[승인 불가 422 AREA_RULE_NOT_IMPLEMENTED]
    C -- 아니오 --> E[SA: POST /policies/version/approve]
    E --> F{목표 비율 있음, 더 새 승인 정책 없음}
    F -- 예 --> G[승인 정책 불변, after_data_change]
    G --> H[공식 동의율 산정 가능 단, 데이터 차단 사유 없을 때]
```

정책 입력 칸은 비어 있는 채 시작하며 기본값을 채우지 않는다. 승인 정책이 없으면 엔진은 `PROVISIONAL_POLICY`(목표 없음, 공유자 3/4)를 쓴다.

## 10. 공개 포털 조회

```mermaid
sequenceDiagram
    actor P as 주민(익명)
    participant N as Next server.mjs
    participant B as GET /api/public/summary
    P->>N: GET /
    N->>B: /api/public/summary (X-Forwarded-For에 실제 peer 추가)
    alt 프로세스 캐시 적중 (PUBLIC_CACHE_SECONDS=60)
        B-->>N: 캐시 응답 (한도 미소모)
    else 캐시 미스
        B->>B: 클라이언트별 한도 (PUBLIC_RATE_LIMIT/PUBLIC_RATE_WINDOW_S, 기본 60/60초)
        alt 초과
            B-->>N: 429 Retry-After
        else
            B->>B: 최신 스냅샷 + 범위 내 집계, 5 미만 셀 숨김(+차분 방지), updated_at 분 절사
            B-->>N: 집계 DTO
        end
    end
    N-->>P: KPI, 두 동의율(산정 불가/잠정 표시), 추이, 유형별, '시험 데이터' 배너
```
