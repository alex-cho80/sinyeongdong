# 07. ERD

기준: `backend/app/models/*.py` + Alembic `0001`~`0005`(head `0005`). `alembic check` 결과 모델과 마이그레이션 차이 없음(Final fix wave 보고서, 기록된 실행). 모든 테이블은 `id uuid PK`, `created_at`, `updated_at`(timestamptz)을 가진다(아래 그림에서는 생략).

## 1. 다이어그램

```mermaid
erDiagram
    districts ||--o{ district_boundaries : "경계 버전"
    districts ||--o{ district_parcels : "편입 필지 목록"
    parcels ||--o{ district_parcels : "연결"
    parcels ||--o{ building_parcels : "연결"
    buildings ||--o{ building_parcels : "연결"
    buildings ||--o{ building_units : "연결"
    owners ||--o{ ownerships : "연결"
    ownerships }o..|| parcels : "asset_type=LAND (FK 없음)"
    ownerships }o..|| buildings : "asset_type=BUILDING (FK 없음)"
    ownerships }o..|| building_units : "asset_type=UNIT (FK 없음)"
    ownerships ||..o{ ownership_history : "ownership_id (FK 없음)"
    voter_unit_rows ||--o| consent_records : "voter_id"
    voter_unit_rows ||--o{ consent_histories : "voter_id"
    import_batches |o--o{ parcels : "import_batch_id"
    import_batches |o--o{ buildings : "import_batch_id"
    import_batches |o--o{ building_units : "import_batch_id"
    import_batches |o--o{ owners : "import_batch_id"
    import_batches |o--o{ ownerships : "import_batch_id"
    api_connections ||--o{ api_sync_logs : "연결"
    users ||--o{ sessions : "연결"
    users |o--o{ audit_logs : "actor_id"
    users |o--o{ consent_policies : "approved_by"
    users |o--o{ consent_records : "updated_by"
    users |o--o{ consent_histories : "changed_by"
    users |o--o{ ownership_history : "changed_by"
    users |o--o{ buildings : "housing_type_confirmed_by"
    users |o--o{ import_batches : "created_by"

    districts {
        string name
        text designation_notice
        text change_notice
        string boundary_status "서버 관리"
    }
    district_boundaries {
        uuid district_id FK
        geometry geom "MULTIPOLYGON 4326"
        int version "UK(district_id, version)"
        string version_label "UK(district_id, version_label)"
        text source_doc
    }
    parcels {
        string pnu UK "19자리"
        string address
        string jimok
        numeric area_m2
        geometry geom "MULTIPOLYGON 4326, null"
        timestamptz no_building_at "나대지 확인 시각"
        string source "MOCK IMPORT MANUAL API"
        uuid import_batch_id FK
    }
    district_parcels {
        uuid district_id FK
        uuid parcel_id FK
        numeric included_area_m2
    }
    buildings {
        string register_id UK
        string mgmt_bld_no
        string name
        string main_use_name
        text etc_use_text
        int floors
        numeric total_floor_area_m2
        int household_count "세대수, null=미확인"
        int dwelling_count "가구수, null=미확인"
        bool name_hint_villa
        string housing_type "8종, 기본 UNCLASSIFIED"
        string housing_type_suggested
        text housing_type_basis
        jsonb housing_type_warnings
        uuid housing_type_confirmed_by FK
        timestamptz housing_type_confirmed_at
        string source
        uuid import_batch_id FK
    }
    building_parcels {
        uuid building_id FK
        uuid parcel_id FK
    }
    building_units {
        uuid building_id FK
        string dong
        string ho
        string register_unit_id
        string source
        uuid import_batch_id FK
    }
    owners {
        string kind "PRIVATE PUBLIC"
        string agency_id "PUBLIC 필수(API 검증)"
        string display_name
        bool rrn_absent_in_register
        bool address_mismatch
        bool whereabouts_unknown
        text whereabouts_note "소재불명 시 필수(API 검증)"
        text contact_encrypted "Fernet"
        string external_key UK
        string source
        uuid import_batch_id FK
    }
    ownerships {
        uuid owner_id FK
        string asset_type "LAND BUILDING UNIT"
        uuid asset_id "다형 참조"
        int share_num
        int share_den
        bool verified
        string source
        uuid import_batch_id FK
    }
    ownership_history {
        uuid ownership_id
        jsonb before
        jsonb after
        uuid changed_by FK
        timestamptz changed_at
    }
    consent_policies {
        int version UK
        string rule_set "SINYOUNG_33_V0"
        bool approved
        uuid approved_by FK
        timestamptz approved_at
        int target_num "null=미입력"
        int target_den
        string target_op "GTE GT"
        int joint_num
        int joint_den
        bool area_requirement_applies
        jsonb law_refs
    }
    voter_unit_rows {
        string voter_id UK "V- + sha1 12자"
        jsonb owner_ids
        jsonb asset_ids
        bool excluded
        jsonb reasons
        int policy_version
        bool active "비활성 보존, 삭제 안 함"
    }
    consent_records {
        string voter_id FK "UK"
        string intent "AGREE DISAGREE PENDING UNKNOWN, 기본 UNKNOWN"
        bool document_submitted
        bool document_verified
        date confirmed_on
        string method
        text note
        date agreed_on
        int joint_agree_count
        int joint_total_count
        int version "낙관적 잠금"
        uuid updated_by FK
    }
    consent_histories {
        string voter_id FK
        jsonb before
        jsonb after
        uuid changed_by FK
        timestamptz changed_at
    }
    calculation_snapshots {
        timestamptz as_of
        int policy_version
        string input_hash
        jsonb result
    }
    users {
        string email UK
        string password_hash "argon2id"
        string role
        text mfa_secret_encrypted
        bool mfa_enrolled
        bool active
        bool must_change_password
        bigint last_totp_step
    }
    sessions {
        string token_hash UK "sha256"
        uuid user_id FK
        timestamptz expires_at
        timestamptz mfa_verified_at "null=MFA 대기"
    }
    audit_logs {
        uuid actor_id FK
        string action
        string target
        jsonb detail
        timestamptz at
    }
    import_batches {
        string kind
        string filename
        string status "PREVIEW APPROVED ROLLED_BACK DISCARDED EXPIRED"
        jsonb summary
        jsonb parsed_rows
        jsonb undo
        timestamptz approved_at
        uuid created_by FK
    }
    api_connections {
        string service_kind "ADDRESS BUILDING_REGISTER LAND_REGISTER CUSTOM MOCK"
        string provider
        string service_name
        string dataset_ref
        string endpoint
        text key_encrypted "Fernet"
        jsonb extra_params "domain 등 비밀 아닌 값"
        string status
        timestamptz last_test_at
        bool last_test_ok
        text last_test_message
        bool enabled
    }
    api_sync_logs {
        uuid connection_id FK
        timestamptz started_at
        timestamptz finished_at
        bool ok
        int fetched
        text error
        jsonb diff
    }
```

## 2. 제약·설계 메모

- **CHECK**: `intent` 4종, `source` 4종, `housing_type` 8종, `asset_type`, `kind`, `service_kind`, `import_batches.status`, `0 ≤ share_num ≤ share_den`, `share_den > 0`, 정책 분수(`0 < target_num ≤ target_den`, 둘 다 null 허용; `0 < joint_num ≤ joint_den`), `target_op IN ('GTE','GT')`, 공유자 수(`0 ≤ joint_agree_count ≤ joint_total_count`, 둘 다 null 허용).
- **UNIQUE**: `ownerships(owner_id, asset_type, asset_id)`, `consent_records(voter_id)`, `district_parcels(district_id, parcel_id)`, `building_parcels(building_id, parcel_id)`.
- **다형 참조**: `ownerships.asset_id`는 FK가 없다. 자산 존재는 API에서 검증한다(Task 4 기록).
- **삭제하지 않는 행**: `voter_unit_rows`는 재구성 시 `active=false`로만 바뀐다(동의 기록·이력이 참조).
- **주민등록번호 컬럼 없음**(보안 테스트 `test_no_rrn_columns_in_database_schema`).
- 이력 테이블 이름은 `consent_histories`(복수형)와 `ownership_history`로 불일치(그대로 유지).

## 3. 마이그레이션 이력

| Rev | 내용 |
|---|---|
| 0001 | 초기 스키마 + PostGIS 확장. **개발 중 제자리 수정됨**(아래 표) — 이후 FROZEN, SHA-256 고정 테스트 |
| 0002 | `district_boundaries.version_label` + UNIQUE 2종. FROZEN |
| 0003 | 정책 비율을 정수 분수로(`target_num/den`, `joint_num/den`), `consent_records.joint_agree_ratio` → `joint_agree_count/joint_total_count`(데이터 변환 포함) |
| 0004 | `users.must_change_password`, `users.last_totp_step` |
| 0005 | `consent_records.withdrawn` 삭제 |

0001 제자리 수정 내역(`git diff 7140fc6 b844793 -- backend/alembic/versions/0001_initial.py`): `intent` 기본값 PENDING→UNKNOWN, geometry POLYGON→MULTIPOLYGON, `sessions.mfa_verified_at`, `voter_unit_rows.active`, `api_sync_logs.diff`, `api_connections.extra_params`, `parcels.no_building_at`, `owners.external_key`(+UNIQUE), `import_batches.parsed_rows/undo/approved_at` + status 2종 추가, `ownerships` UNIQUE. 이전 0001로 만든 DB의 처리는 `docs/15` §3.

## 4. 없는 것 (Phase 2/3)

동의서 첨부 파일 테이블, 필지 분할·합병 이력, 지상권(지상권자) 모델, 정기 동기화 작업 테이블.
