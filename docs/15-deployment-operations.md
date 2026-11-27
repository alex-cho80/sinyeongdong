# 15. 배포 · 운영

기준 커밋 `4ed0885`. 여기 적힌 절차 중 **실제로 실행해 확인한 것**과 **코드에서 도출했지만 실행하지 않은 것**을 구분해 표시한다(✔ 확인 / ⚠ 미검증).

## 1. 구성

| 파일 | 용도 |
|---|---|
| `docker-compose.yml` | 개발: `db`, `backend`(uvicorn `--reload`, 코드 바인드 마운트, 8000 호스트 공개), `frontend`(`node server.mjs` + next dev). 프로필 `e2e`: 별도 DB `${POSTGRES_DB}_e2e`, 공개 포트 없음 |
| `docker-compose.prod.yml` | 운영 override: 프론트 운영 빌드(`target: prod`, 바인드 마운트 없음, **유일한 공개 포트**), 백엔드 `INSTALL_DEV=0`(pytest 없음), `--reload` 없음, 비루트(uid 10001), 8000은 `expose`만, `APP_ENV=production`, 읽기 전용 루트 파일시스템 + tmpfs, 헬스체크, `restart: unless-stopped` |

✔ 운영 override로 스택을 띄워 확인한 내용(Final fix wave, 별도 프로젝트 `ffw-prod`): `/api/health` 200, `/` 200, `/openapi.json` 404, 백엔드 8000 미공개, 백엔드 uid 10001·`APP_ENV=production`·`--reload` 없음·pytest 없음·루트 FS 읽기 전용, 프론트 uid 1000·`NODE_ENV=production`, 세 서비스 healthy. ✔ item V(2026-11-28, 프로젝트 `opsvp`)에서 같은 항목과 CSP·보안 헤더·docs 404·두 컨테이너 읽기 전용 FS를 다시 확인했다(`docs/17` §V.2). HTTPS 프록시 뒤 배포는 자체 서명 Caddy로만 확인했다(`docs/15-https-reverse-proxy.md`).

compose는 서비스를 이름 있는 네트워크 `app`(`APP_SUBNET`, 기본 `10.89.30.0/24`)에 두고 Next 컨테이너에 고정 주소 `FRONTEND_IP`(기본 `10.89.30.10`)를 준다. 같은 호스트에 compose 프로젝트를 하나 더 띄우면 `APP_SUBNET`, `FRONTEND_IP`, `FRONTEND_E2E_IP` 세 값을 모두 다르게 지정한다(`scripts/security-checks.sh`는 기본으로 다른 값을 쓴다).

## 2. 최초 배포

```bash
cp .env.example .env     # 실제 값 입력 (§10). change-me… 값이면 백엔드가 기동을 거부한다.
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend alembic upgrade head
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.cli create-superadmin --email <관리자 이메일>
```

`create-superadmin`은 초기 비밀번호와 TOTP 등록 URI를 **한 번만** 출력한다. 첫 로그인 → MFA 등록 → 비밀번호 변경(강제)을 거친다. 기본 계정은 없다.

## 3. 마이그레이션

- 0001, 0002는 **FROZEN**(파일 상단 주석 + `tests/integration/test_migration.py::test_frozen_migrations_are_unchanged`가 SHA-256 고정). 스키마 변경은 새 리비전(0006…)으로만 한다.
- ✔ 빈 DB에서 0001→0005 업그레이드, 0005→0003 단계별 다운그레이드·재업그레이드, `alembic check` "No new upgrade operations detected."(Final fix wave, 스크래치 DB).
- ✔ (item V, 2026-11-28) 운영 compose의 빈 `POSTGRES_DB`에서 `alembic upgrade head`(당시 head 0013), `downgrade -1` → `upgrade head` 왕복(`docs/17` §V.2).
- **`alembic check` 판독 주의(V-D2):** `POSTGRES_DB`(이미지가 만든 운영 DB)에는 `postgis_tiger_geocoder`·`postgis_topology` 확장이 깔려 있고 `search_path`에 `tiger, topology`가 있어, `alembic check`가 그 표 36개의 `remove_table`/`remove_index`를 "차이"로 보고하고 실패한다. **`add_`·`modify_`·`remove_column` 항목이 없고 제거 대상이 tiger/topology 표뿐이면 앱 스키마는 일치**한다. `CREATE DATABASE`로 만든 DB(스크래치·e2e)에서는 깨끗하다. 이 DB에서 `alembic revision --autogenerate`를 하지 않는다.

### 3.1 0001이 개발 중 제자리 수정되었다 — 이전 0001로 만든 DB

0001은 FROZEN 전까지 여러 번 직접 수정되었다(`docs/07` §3). 같은 리비전 번호 `0001`이라 Alembic은 차이를 모른다. **최종 0001 이전 커밋으로 만든 DB**에는 아래 컬럼·제약이 없을 수 있다. 현재 알려진 개발 DB(`phase1-mvp`)는 Task 13 시점(모든 제자리 수정 이후)에 만들어졌으므로 해당하지 않는 것으로 보이지만, **배포 전에 반드시 확인**한다.

확인: `alembic upgrade head` 후 `docker compose exec backend alembic check` — 차이가 나오면 아래를 적용한다.

⚠ 아래 SQL은 diff에서 도출했으며 **실행해 보지 않았다**. 먼저 백업하고, 스크래치 복구본에서 시험한 뒤 적용한다.

```sql
-- Task 9B / 9: 공공데이터 연계
ALTER TABLE api_connections ADD COLUMN IF NOT EXISTS extra_params jsonb;
ALTER TABLE parcels         ADD COLUMN IF NOT EXISTS no_building_at timestamptz;
ALTER TABLE api_sync_logs   ADD COLUMN IF NOT EXISTS diff jsonb;
-- Task 5 / 7
ALTER TABLE sessions        ADD COLUMN IF NOT EXISTS mfa_verified_at timestamptz;
ALTER TABLE voter_unit_rows ADD COLUMN IF NOT EXISTS active boolean NOT NULL DEFAULT true;
-- Task 10
ALTER TABLE owners          ADD COLUMN IF NOT EXISTS external_key varchar(100);
ALTER TABLE owners          ADD CONSTRAINT uq_owners_external_key UNIQUE (external_key);
ALTER TABLE import_batches  ADD COLUMN IF NOT EXISTS parsed_rows jsonb,
                            ADD COLUMN IF NOT EXISTS undo jsonb,
                            ADD COLUMN IF NOT EXISTS approved_at timestamptz;
ALTER TABLE import_batches  DROP CONSTRAINT IF EXISTS ck_import_batches_status;
ALTER TABLE import_batches  ADD CONSTRAINT ck_import_batches_status
  CHECK (status IN ('PREVIEW','APPROVED','ROLLED_BACK','DISCARDED','EXPIRED'));
-- Task 7 (중복 소유권이 있으면 실패: 먼저 중복 정리)
ALTER TABLE ownerships ADD CONSTRAINT uq_ownerships_owner_id UNIQUE (owner_id, asset_type, asset_id);
-- Task 4 (초기): 기본값·도형 타입
ALTER TABLE consent_records ALTER COLUMN intent SET DEFAULT 'UNKNOWN';
ALTER TABLE parcels ALTER COLUMN geom TYPE geometry(MULTIPOLYGON, 4326) USING ST_Multi(geom);
ALTER TABLE district_boundaries ALTER COLUMN geom TYPE geometry(MULTIPOLYGON, 4326) USING ST_Multi(geom);
```

### 3.2 0002 사전 조건 — 경계 버전 중복

0002는 `district_boundaries(district_id, version)` UNIQUE를 만든다. 0001 시절 같은 구역에 같은 `version` 값이 둘 이상 있으면 **업그레이드가 실패한다**. 업그레이드 전 확인:

```sql
SELECT district_id, version, count(*) FROM district_boundaries
GROUP BY 1, 2 HAVING count(*) > 1;
```

결과가 있으면 ⚠(미검증) 생성 순서대로 번호를 다시 매긴다:

```sql
UPDATE district_boundaries b SET version = r.rn
FROM (SELECT id, row_number() OVER (PARTITION BY district_id ORDER BY created_at, id) AS rn
      FROM district_boundaries) r
WHERE b.id = r.id;
```

### 3.3 0003~0005 배포 후

0003은 기존 소수 비율을 `limit_denominator(1000)`으로 분수로 바꾼다(0.666667→2/3). 기존 `joint_agree_ratio`가 있던 행은 공유자 **인원 수가 아니라 비율에서 만든 수**가 들어간다(R5) — 공유 단위의 동의 인원/전체 인원을 다시 확인한다.

### 3.4 0006 (편입 필지 목록 출처·구청 확인 상태)

- `districts`에 `parcel_list_source`, `parcel_list_status`(기본 `UNCONFIRMED`), `parcel_list_confirmed_by/_at`, `parcel_list_confirm_note`와 CHECK 2개, users FK 1개를 추가한다. **기존 구역은 목록이 있어도 모두 `UNCONFIRMED`**가 된다(아무도 확인하지 않았으므로).
- 마이그레이션 직후 저장된 최신 스냅샷은 아직 예전 판정을 갖고 있다 → **`app.cli recalc`를 실행**해야 `OFFICIAL_LIST_UNCONFIRMED`가 반영된다(공개 화면이 잠정으로 바뀜). 구청 확인을 받았다면 SUPER_ADMIN이 공공데이터 연계 화면 01 카드에서 "구청 확인 표시"(근거 필수)를 한다.
- 목록 가져오기는 이제 **출처가 필수**다(양식 입력 또는 파일의 `출처` 열). 다른 열(법정동, 지번, 지목, 면적_m2, 구청확인 등)은 무시되고 미리보기에 이름이 표시된다. `면적_m2`를 편입 면적으로 쓰려면 열 이름 매핑으로 `included_area_m2`에 연결한다(자동 매핑 안 함).
- 왕복 검증: `alembic upgrade head` → `alembic check`("No new upgrade operations detected.") → `downgrade 0005` → `upgrade head`(스크래치 DB, 2026-11-27), `test_0006_existing_lists_become_unconfirmed_and_downgrade_is_clean`. 운영 DB에는 아직 적용 전.

### 3.5 0007 (건물명 출처)

- `buildings.name_source`(REGISTER/API_ADDRESS/MANUAL/IMPORT, CHECK) 추가. 이름이 있는 기존 행은 `source`에서 채운다(API/MOCK→REGISTER, MANUAL→MANUAL, IMPORT→IMPORT). 재계산 불필요.
- 구역 동기화가 이제 ① 집합 건축물의 호를 전유공용면적으로 가져오고(건축물대장 연결 사용, 필지당 호출 1회 + 페이지) ② 빈 건물명을 주소 API로 채운다(정확한 관리번호 일치만, `docs/04` §1 주의: 실데이터에서는 거의 일치하지 않을 수 있음). 건물명만 다시 채우려면 `POST /api/admin/connections/fill-building-names/{district_id}`(ADMIN/SUPER, 주소 연결만 사용).
- 호를 가져와도 대장 세대수는 바뀌지 않는다. 차이는 동기화 결과 "대장 세대수와 가져온 호 수가 다른 건축물"로 확인한다.

### 3.6 0008 (필지 도형 출처) · 필지 모양 가져오기

- `parcels.geom_source`(FILE / API_VWORLD_CBND, CHECK) 추가. 도형이 있는 기존 행은 FILE로 채운다(지금까지 도형은 파일 업로드뿐). 재계산 불필요(도형은 산정 입력이 아님).
- 공공데이터 연계 01 카드 또는 정비구역 지도의 "필지 모양 가져오기": 토지대장(V-World) 연결이 **연결 테스트 성공** 상태여야 하며, V-World 키에 **2D데이터 API** 사용이 켜져 있어야 한다(국가중점 API만으로는 안 됨). 먼저 "미리 확인 (저장 안 함)"으로 건수·경고를 보고 "가져와서 저장"한다.
- 공식 정비구역 경계가 없어도 필지 도형이 있으면 지도는 **필지 윤곽만**(공식 경계 아님) 표시한다.

### 3.6a 0009 (건물명 출처 API_ADDRESS_LOT)

- `buildings.name_source` CHECK에 `API_ADDRESS_LOT` 추가(제약만 교체, 데이터 변경 없음, 재계산 불필요). 소유자가 승인한 필지 기준 건물명 규칙(`docs/04` §1): 관리번호 일치가 없을 때, 필지의 유일한 건축물이고 같은 지번 결과의 건물명이 한 가지면 채우고 "API 추정(필지 기준)"으로 표시한다.
- 적용 후 "건물명 채우기"를 다시 실행하면 기존 빈 건물명에도 규칙이 적용된다(결과 화면: 정확 일치 / 필지 기준 추정 / 후보 여럿 / 미일치).
- 되돌리기: `downgrade 0008`은 `API_ADDRESS_LOT` 이름을 지우고(NULL) 예전 CHECK로 돌린다. 규칙만 되돌리려면 위 `UPDATE`만 실행한다.
- 검증: `test_0009_allows_api_address_lot_and_downgrade_clears_those_estimates`(스크래치 DB). 운영 DB에는 아직 적용 전.

### 3.6b 0010 (공유지연명 참고값, 건수만)

- `parcels`에 `parcel_co_owner_count`(정수 ≥ 0), `parcel_ownership_class`(등급 CHECK), `parcel_owner_ref_at`, `parcel_owner_ref_source`(`API_VWORLD_CNRDLN`) 추가 — 모두 NULL 허용, 시각·출처는 함께만, 값은 시각이 있을 때만(CHECK). 기존 행 변경 없음, 재계산 불필요(산정 입력 아님).
- 실행: 공공데이터 연계 04 토지대장 카드의 "공유지연명(참고)" → "공유지연명 미리 확인 (저장 안 함)" → "참고값 저장". 토지대장 연결이 연결 테스트 성공 상태여야 하며 V-World 키에 공유지연명정보 사용이 켜져 있어야 한다. 구역 동기화와 같은 잠금.
- 결과는 경고·힌트로만 쓰인다(데이터 검증 "공유자 수 불일치(공유지연명 참고)", "국·공유지인데 개인 소유자", 토지 목록 "소유구분(참고)" 열).
- 되돌리기: `downgrade 0009`(열 제거) 또는 `UPDATE parcels SET parcel_co_owner_count=NULL, parcel_ownership_class=NULL, parcel_owner_ref_at=NULL, parcel_owner_ref_source=NULL`. 검증 `test_0010_adds_co_owner_reference_columns_with_checks_and_downgrades`. 운영 DB에는 아직 적용 전.

### 3.6c 0011 (임시 소유자)

- `owners.is_provisional`(boolean, 기본 false, NOT NULL) + 부분 인덱스 `ix_owners_provisional`. 기존 행은 모두 false, 재계산 불필요.
- 세대 및 전유부 관리에서 소유자 없는 호의 동의를 고르면(확인 후) 임시 소유자가 생긴다(`docs/09` §3.3 Ruling). 임시 소유자가 있는 동안 공식 동의율은 나오지 않는다. 데이터 검증 "임시 소유자 — 명부 확보 후 확정"과 대시보드 숫자로 남은 수를 확인하고, 명부를 확보하면 이름 확정 또는 실제 소유자로 바꾼다.
- 되돌리기: `downgrade 0010`(열 제거, 임시 소유자 행 자체는 남음 — 지우려면 먼저 소유자 관리에서 정리). 검증 `test_0011_adds_is_provisional_default_false_and_downgrades`. 운영 DB에는 아직 적용 전.

### 3.6g 소유자 명부 가져오기 (item U, 마이그레이션 없음)

- 새 가져오기 종류 `owner_roster`(가져오기 → 소유자 명부, 사용 안내 `docs/16-owner-roster-import.md`). 스키마 변경 없음(기존 `import_batches`의 `summary`/`parsed_rows`/`undo` JSONB 사용) — 배포 후 재계산 불필요.
- 새 API: `GET /api/admin/imports/{id}/roster-rows`(모든 관리 역할, 이름은 ADMIN/SUPER만 원문), `POST /api/admin/imports/{id}/roster-decisions`(ADMIN·DATA_ENTRY·SUPER, CSRF, 만든 사람 또는 관리자). 승인·되돌리기는 기존 경로(ADMIN/SUPER).
- **동작 변경(모든 가져오기 종류):** 머리글이 주민등록번호·생년월일류('주민', '생년', '생일', 'birth', 'resident' …)인 열이 있으면 이전에는 무시했지만 이제 **모든 행이 오류**다. 그런 파일은 열을 지우고 다시 올린다.
- 운영 절차: 명부 업로드 → '확인 필요' 행 정리(후보 고르기, 기존/새 소유자 선택) → 확인 문구 확인 후 승인 → 데이터 검증의 '이름이 같은 소유자'·'임시 소유자' 경고 확인. 잘못 올렸으면 같은 화면(또는 가져오기 기록)에서 되돌리기 — 이후 수정된 항목이 있으면 거부되므로 승인 직후 확인한다.

### 3.6e 0012 (소유자별 동의 · 건물/토지 두 동의율) — **배포 순서 필수**

`docs/09` §0. 개발 DB에는 사용자가 입력한 실제 동의 기록이 있다. **반드시 백업 후** 적용한다(이 변경은 스크래치 DB에서만 시험했고, 개발 DB에는 적용하지 않았다).

1. 백업: `scripts/backup.sh` (복구 시험은 `TARGET_DB=consent_restore_check scripts/restore.sh …`).
2. 적용 전 건수 확인(기록용):
   `SELECT count(*) FROM consent_records; SELECT count(*) FROM consent_histories; SELECT count(*) FROM voter_unit_rows WHERE active;`
   그리고 이전할 수 없는 공유 기록 수: `SELECT count(*) FROM voter_unit_rows u JOIN consent_records r USING (voter_id) WHERE u.active AND jsonb_array_length(u.owner_ids) > 1 AND (r.intent <> 'UNKNOWN' OR r.joint_agree_count IS NOT NULL);`
3. `alembic upgrade head` (0012). 데이터 이전 규칙:
   - **활성** 레거시 단위의 기록 중 소유자 1명 단위, 또는 PUBLIC(같은 재산관리청) 단위 → 그 단위의 **모든 소유자**에게 `owner_consents` 행을 만들고 의사·제출·검증·확인일·방법·메모·동의일·수정자를 그대로 복사(version 1). 레거시 기록에는 `migrated_to_owners = true`, 소유자마다 이력 한 줄(`owner_id` + 레거시 `voter_id`, `after.migrated_from_voter_id`, `system: true`).
   - **PRIVATE 공유 단위(소유자 2명 이상)의 기록은 복사하지 않는다** — "n명 중 m명 동의"만 있어 누가 동의했는지 알 수 없다. 그 소유자들은 재계산 때 `미확인`으로 시작하고, 레거시 기록(의사·공유자 수 그대로)은 데이터 검증 **'이전 방식 공유 동의 기록 — 소유자별 재입력 필요'**(`legacy_joint_consents`)와 동의 대상자 관리의 재검토 목록(`GET /api/admin/consents/superseded`)에 남는다. **공유자 각자의 동의를 다시 입력해야 한다.**
   - 비활성(이미 대체된) 단위의 기록, 소유자가 지워진 단위의 기록은 옮기지 않고 그대로 둔다. 레거시 기록·이력은 **하나도 지우지 않는다.**
   - 정책 `land_target_*`은 모두 NULL(토지 목표는 시드하지 않음), `land_count_each_coowner = false`.
4. 적용 후 확인: `SELECT count(*) FROM owner_consents;` = 이전된 소유자 수, `consent_records` 수는 그대로, `consent_histories` 수 = 이전 + 이전된 소유자 수.
5. **`python -m app.cli recalc`** (개발 스택 `make recalc`): 레거시 `V-` 단위를 모두 비활성으로 하고 `B-`/`L-` 단위를 만들며, 단위가 생긴 소유자에게 동의 기록(UNKNOWN)을 만들고, `building_rate`/`land_rate`가 있는 스냅샷을 쓴다. 그 전까지 공개·대시보드는 두 동의율 모두 "재계산 전 이전 결과 (잠정)"·산정 불가로 보인다(이전의 합친 동의율을 다른 이름으로 보이지 않음).
6. 슈퍼관리자가 시스템 설정 → 목표 동의율에서 **토지 목표(예: 30% 이상)를 직접 입력·승인**한다. 그 전까지 토지 동의율은 `LAND_TARGET_NOT_SET`으로 잠정.
7. 기존 호 소유자에게는 대지권(토지 소유권)이 자동으로 생기지 않는다(자동 생성은 0012 이후 호 소유자 지정·임시 소유자 생성 때만). 기존 다세대의 대지 소유는 소유 정보 화면 또는 가져오기로 입력해야 토지 동의율에 들어간다.

- 이전 방식 동의 가져오기 배치(`voter_id` 기준)는 0012 이후 **되돌릴 수 없다**(409, 그 기록은 더 이상 동의율을 움직이지 않음). 새 동의 가져오기는 `owner_key`(가져온 소유자의 외부 키) 또는 `owner_id` 열을 쓴다.
- 되돌리기: `alembic downgrade 0011` — `owner_consents`와 소유자별 이력(이전 복사본 포함)을 **지운다**(0012 이후 입력한 동의 손실, 백업 필수), `B-`/`L-` 단위 행을 지우고 열을 되돌린다. 레거시 기록·이력은 업그레이드 전과 같다. 그 뒤 이전 버전에서 `recalc`. 검증 `tests/integration/test_migration_0012.py`(실제 모양의 0011 행, 건수 전·후·다운그레이드 비교, 재업그레이드).

### 3.6f 0013 (토지 동의율 = 건물이 없는 토지의 소유자) — 백업 후 적용

`docs/09` §0.1. 스키마만 바뀐다(데이터 행 변화 없음). 스크래치 DB에서만 시험했다(`tests/integration/test_migration_0013.py`: 0012→0013→0012→0013, 모든 표의 행 수 동일, 기존 정책 버전 모두 `false`).

1. 백업: `scripts/backup.sh`.
2. 적용 전 기록: `SELECT count(*) FROM voter_unit_rows WHERE active AND population = 'LAND';` 그리고 최신 스냅샷의 토지 분모 `SELECT result->'land_rate'->>'denominator' FROM calculation_snapshots ORDER BY created_at DESC LIMIT 1;`
   건물이 없는 필지의 토지 소유 수(새 분모의 상한): `SELECT count(DISTINCT o.owner_id) FROM ownerships o WHERE o.asset_type = 'LAND' AND NOT EXISTS (SELECT 1 FROM building_parcels bp WHERE bp.parcel_id = o.asset_id);`
3. `alembic upgrade head` (0013): `consent_policies.land_include_building_lots` 추가(기존 버전 모두 `false`, NOT NULL, 기본값 false).
4. **`python -m app.cli recalc`** (`make recalc`): 건물 필지만 가진 토지 단위를 비활성으로 하고(지우지 않음, 소유자별 동의는 그대로) `land_basis = "BUILDINGLESS"` 스냅샷을 쓴다. 그 전까지 화면은 이전 스냅샷을 '건물이 서 있는 필지의 토지 소유자 포함'으로 표시한다(실제로 그렇게 계산된 결과).
5. 확인: 토지 분모 = '토지만 있는 필지' 탭(전체 지목 보기)에서 소유자가 있는 필지들의 토지 단위 수. 소유자가 하나도 없으면 토지 동의율은 '산정 불가'.
6. 이전 동작이 필요하면 슈퍼관리자가 목표 동의율 대화상자에서 '건물이 서 있는 필지의 토지 소유자도 토지 동의율에 포함 (법적 해석 확인 후 선택)'을 체크해 새 정책 버전을 승인한다(승인 = 재구성·재계산).

- 되돌리기: `alembic downgrade 0012` — 열을 지운다(엔진은 다시 모든 필지를 센다), 그 뒤 이전 버전에서 `recalc`.

### 3.6g 0014 (국·공유지 소유자 산정 제외 정책 옵션) — 백업 후 적용

`docs/09` §0.3. 스키마만(`consent_policies.exclude_public_owners`, 기존 버전 모두 `false`, NOT NULL 기본 false). 데이터 행 변화 없음, 재계산 불필요(현재 결과가 이미 `false`와 같음). 스크래치 DB에서만 시험(`tests/integration/test_migration_0014.py`).

1. 백업 → `alembic upgrade head` (0014).
2. 실제 데이터: '서울특별시' 소유자가 PRIVATE로 입력되어 있으면 먼저 소유자 관리 → 수정에서 종류 PUBLIC + 재산관리청 이름(예: `서울특별시`; 정식 코드가 아닌 구분용 이름)으로 바꾼다(감사 기록, 재계산).
3. 슈퍼관리자가 목표 동의율 대화상자 6번 '동의율 산정 대상'에서 체크해 새 정책 버전을 승인(= 재구성·재계산). 대시보드 표의 '산정 제외(국·공유지 소유자) n'으로 확인.
- 되돌리기: 체크를 해제한 새 버전을 승인(법령 기본), 또는 `alembic downgrade 0013`(열 삭제).

### 3.6d 동/호 표기 '호호'·'동동' 수정 (데이터 복구 CLI)

- 건축HUB 전유부 값에는 이미 접미사가 붙어 있다(`다동`, `2층302호`). 예전 코드가 '동'/'호'를 한 번 더 붙여 임시 소유자 이름이 `… 다동동 2층302호호 소유자(미확인)`처럼 저장될 수 있었다. 이제 백엔드 `app/services/unit_labels.py`, 프런트 `lib/units.ts` 한 곳에서만 붙이며 이미 끝나면 붙이지 않는다.
- 이미 저장된 이름 복구(한 번, 멱등): `docker compose exec backend python -m app.cli fix-unit-labels`(미리 확인, 건수만 출력) → `… fix-unit-labels --apply`. 임시 소유자 또는 생성 이름 형식(` 소유자(미확인)`으로 끝남)만 고치고, 사람이 입력한 이름은 건드리지 않는다. 감사 `owners.fix_unit_labels`(건수만). 재계산 불필요(이름은 산정 입력이 아님).

### 3.7 공유지연명정보 — 상시 경고 (연계 보류 → 건수만 사용, 3.6b)

> **Ruling(사전 병합 보고서 (D)):** 사용자는 공유지연명정보 API로 소유자·지분을 받겠다고 결정했고, 그 법적 근거(행정기관·법률 확인)와 개인정보 처리 책임을 스스로 지겠다고 했다. 그러나 공식 명세(V-World apiNum=77 `cnrdlnList`, 컬럼정의서 AL_D005)에는 **소유자 성명·주소·지분이 없다** — 공유인 일련번호와 소유구분(개인/법인/국·공유 등)뿐이다. 이 자료로 소유자를 만들면 이름 없는 자리표시 소유자가 되므로 연계를 구현하지 않았다. 다른 출처(등기부, 구청 자료)를 쓰게 되면 법적 근거 확인이 먼저이며, 소유자 개인정보는 관리자 전용·암호화·감사(건수만) 규칙을 따른다.

## 4. 클라이언트 IP 신뢰 모델 (X-Forwarded-For)

공개 API 한도, 로그인 잠금 키, 감사 IP는 클라이언트 IP에 의존한다.

1. 브라우저는 Next 서버(`frontend/server.mjs`)에만 연결한다. Next의 rewrite 프록시는 클라이언트 주소를 붙이지 않으므로, `server.mjs`가 **실제 연결 상대(peer) 주소를 `X-Forwarded-For` 끝에 덧붙인다**(`"<클라이언트가 보낸 값>, <peer>"`).
2. 백엔드 uvicorn은 `--proxy-headers --forwarded-allow-ips "$FORWARDED_ALLOW_IPS"`로 실행되며 compose가 이 값을 `FRONTEND_IP`로 넣는다. 신뢰 주소에서 온 요청에 대해서만 XFF를 쓰고, 가장 오른쪽의 신뢰되지 않은 주소를 클라이언트로 본다. 클라이언트가 왼쪽에 써 넣은 값은 무시된다.
3. `FORWARDED_ALLOW_IPS='*'`는 설정 단계에서 거부된다.

✔ 실측(Final fix wave, 한도 3): 서로 다른 클라이언트는 별도 버킷, XFF를 위조해도 같은 클라이언트로 집계, 신뢰되지 않은 주체가 백엔드에 직접 XFF를 보내도 무시. 릴리스 게이트에서도 `proxy appends the real peer to X-Forwarded-For -- 6.6.6.6, 127.0.0.1` PASS(이번 재실행 포함).

**TLS 리버스 프록시를 앞에 둘 때** — 상세·예시는 `docs/15-https-reverse-proxy.md`. 아래 모델은 item V에서 자체 서명 Caddy(프록시 = compose 네트워크 고정 IP)로 ✔ 확인했다(서로 다른 클라이언트 IP, 위조 무시, 프록시 주소를 빼면 한 IP로 보임 — `docs/17` §V.3). 호스트 nginx(게이트웨이 주소)·실제 도메인은 ⚠ 미검증.

- 경로: 브라우저 → TLS 프록시(XFF에 브라우저 IP) → Next(`server.mjs`가 프록시 주소를 덧붙임) → 백엔드.
- 이때 XFF 맨 오른쪽은 **Next가 본 프록시 주소**다. 이 주소를 `FORWARDED_ALLOW_IPS`에 **추가하지 않으면** 모든 방문자가 프록시 주소 하나로 보여 공개 한도가 다시 한 버킷이 된다(오류 없이 조용히 발생).
- Next가 보는 프록시 주소는 배치에 따라 다르다(호스트 포트 포워딩이면 보통 `APP_SUBNET`의 게이트웨이). 운영에서 백엔드 접근 로그로 **실측해서** 넣는다.
- 그 주소를 신뢰하면, 같은 경로로 들어오는 다른 연결도 XFF를 위조할 수 있다 → 프론트 포트를 TLS 프록시만 접근 가능하게 묶는다(예: `127.0.0.1:` 바인드 또는 방화벽).
- 현재 compose 변수는 `FORWARDED_ALLOW_IPS: ${FRONTEND_IP}` 하나만 넣는다. 프록시 주소를 추가하려면 backend `environment`의 `FORWARDED_ALLOW_IPS`를 쉼표 목록으로 바꾼다(예: `10.89.30.10,10.89.30.1`).

## 5. 단일 워커 · 메모리 한도

- 백엔드는 uvicorn **단일 프로세스**다(`--workers` 없음). 공개 캐시, 공개 한도, 로그인 잠금 카운터, 비밀번호 변경 한도는 **프로세스 메모리**에 있다. 워커/인스턴스를 늘리면 한도가 워커 수만큼 느슨해지고 캐시도 따로 논다 → 늘리기 전에 공유 저장소(예: Redis)로 옮겨야 한다.
- 재시작하면 모든 카운터와 캐시가 초기화된다.
- **계정 잠금 피해 복구**: 계정별 잠금(10회/15분, IP 무관)은 이메일만 아는 사람이 계속 실패시켜 정상 사용자를 막을 수 있다(victim lockout, 의도한 트레이드오프 — `docs/19` 후속 과제). 15분을 기다리거나, 급하면 **백엔드를 재시작**한다: `docker compose -f docker-compose.yml -f docker-compose.prod.yml restart backend`. 감사로그에서 실패 출처를 확인한다. 이 복구 절차는 코드에서 도출했으며 운영에서 실행해 보지는 않았다.
- 구역 동기화는 요청 안에서 최대 1800초 동기로 돈다. 그동안 그 워커를 점유한다.

## 6. 키 교체 (`CONNECTION_ENC_KEY`는 재암호화 CLI 있음, `APP_SECRET_KEY`는 도구 없음)

| 키 | 쓰는 곳 | 교체하면 |
|---|---|---|
| `CONNECTION_ENC_KEY` | 공공 API 인증키(`api_connections.key_encrypted`), **소유자 연락처**(`owners.contact_encrypted`), 가져오기 미리보기의 암호화 연락처 | 단일 Fernet 키다(MultiFernet 없음). 재암호화 없이 바꾸면 기존 암호문을 읽을 수 없다. 그래도 화면이 500으로 끝나지 않는다: API 키는 목록에서 `****`, 시험·동기화는 `stored_key_unreadable`(화면에서 "키 교체"로 다시 입력), **소유자 연락처는 `contact: null` + `contact_unreadable: true`로 내려가 화면에 "연락처를 복호화할 수 없음 — 암호키 확인"으로 표시**되고 암호문은 응답에 넣지 않으며, 조회는 감사 `owner.contact_unreadable`(건수만)로 남는다(테스트 `test_owner_contact_unreadable_after_key_change_never_500s`, `test_connection_key_under_old_enc_key_never_500s`). **교체 절차는 아래 재암호화 CLI를 쓴다.** |
| `APP_SECRET_KEY` | MFA 비밀값 암호화 키(HKDF `mfa-secret`), CSRF HMAC 키(HKDF `csrf-token`) | 모든 사용자의 **MFA 등록이 무효**(비밀값 복호화 불가)가 되고 기존 세션의 CSRF 토큰도 맞지 않는다. 슈퍼관리자도 로그인할 수 없으므로, 교체와 함께 DB에서 MFA를 초기화해야 한다 — 화면의 "MFA 재설정"과 같은 동작: `UPDATE users SET mfa_secret_encrypted = NULL, mfa_enrolled = false; DELETE FROM sessions;` 그러면 각 사용자가 다음 로그인 때 다시 등록한다(신뢰 기반 등록이므로 비밀번호도 함께 재설정 권장). 운영(`APP_ENV`≠dev/test)에서는 32자 이상이어야 기동한다. |
| DB 비밀번호 | `POSTGRES_PASSWORD`, `DATABASE_URL` | 일반 PostgreSQL 절차. 기존 볼륨은 `POSTGRES_PASSWORD` 변경만으로 바뀌지 않는다(`ALTER USER` 필요). |

### 6.1 `CONNECTION_ENC_KEY` 교체 — `reencrypt-secrets`

```bash
# 0) 백업(§7). 1) .env의 CONNECTION_ENC_KEY를 새 키로 바꾸고 backend 재기동.
# 2) 미리보기(dry run, 기본값): 바꿀 건수만 출력, 아무것도 쓰지 않음
docker compose exec -e REENCRYPT_OLD_KEY='<이전 키>' -e REENCRYPT_NEW_KEY='<새 키>' backend \
  python -m app.cli reencrypt-secrets
# 3) 적용(한 트랜잭션, 감사 secrets.reencrypt — 건수만 기록)
docker compose exec -e REENCRYPT_OLD_KEY='<이전 키>' -e REENCRYPT_NEW_KEY='<새 키>' backend \
  python -m app.cli reencrypt-secrets --apply
```

- 대상: `owners.contact_encrypted`, `api_connections.key_encrypted`. 새 키로 이미 읽히는 값은 건드리지 않는다(재실행 안전).
- 두 키 어느 쪽으로도 읽히지 않는 값이 하나라도 있으면 `--apply`는 **아무것도 바꾸지 않고** 종료 코드 2로 끝난다. 그 값을 지우거나 다시 입력한 뒤 재실행하거나, `--allow-unreadable`로 그 값만 그대로 두고 나머지를 바꾼다.
- 키는 `--old-key/--new-key` 인자로도 줄 수 있지만 셸 기록·프로세스 목록에 남으므로 환경변수(`REENCRYPT_OLD_KEY`/`REENCRYPT_NEW_KEY`)를 권장한다. 인자로 줄 때는 반드시 `--old-key=<키>` 형식을 쓴다(Fernet 키는 `-`로 시작할 수 있어 `--old-key <키>`는 실패할 수 있음). 값·키는 출력·감사에 남지 않는다.
- **범위 밖**: 승인 대기 중인 가져오기 미리보기(`import_batches.parsed_rows`의 암호화 연락처)는 바꾸지 않는다. 교체 전에 대기 중인 소유자 가져오기를 승인하거나 폐기하고, 교체 후에는 미리보기를 다시 만든다(옛 미리보기를 승인하면 그 연락처는 "복호화할 수 없음"으로 보인다). MFA 비밀값은 `APP_SECRET_KEY`로 암호화되므로 이 도구와 무관하다.
- 검증: `backend/tests/api/test_cli_reencrypt.py`(dry run 무변경, 적용·감사, 읽을 수 없는 값이 있으면 전부 거부, 잘못된/같은 키 거부, 환경변수 입력). 운영 DB에서의 실행은 아직 없다.

## 7. 백업 · 복구

```bash
COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml" scripts/backup.sh
#  -> ./backups/consent-<db>-<UTC>.dump  (pg_dump -Fc, 디렉터리 700, 파일 umask 077, pg_restore --list로 확인)
COMPOSE_FILES="..." TARGET_DB=consent_restore_check scripts/restore.sh backups/<파일>.dump   # 다른 DB로 시험 복구
```

- 덤프에는 **소유자 이름과 암호화된 연락처**가 들어 있다. 암호화해서 서버 밖에도 보관한다. 연락처를 다시 읽으려면 같은 `CONNECTION_ENC_KEY`가 필요하다 → 키는 덤프와 **따로** 안전하게 보관한다.
- 운영 DB로 복구: 백엔드를 먼저 멈추고(`stop backend`), 대상 DB 이름을 입력해 확인(또는 `CONFIRM=<db>`), 복구 후 `alembic upgrade head`(덤프가 오래됐으면)와 `python -m app.cli recalc`.
- `restore.sh`는 `pg_restore --clean --if-exists --exit-on-error --single-transaction`이다(item V에서 `--single-transaction` 추가, R11 해소). 덤프가 잘렸거나 손상되면 **대상 DB는 복구 전 그대로** 남고(새 DB면 빈 DB) 종료 코드 1. ✔ 시험: 데이터 구간에서 잘린 덤프 → 기존 DB 변화 없음, 새 DB 표 0개(`docs/17` §V.1). 수정 전에는 같은 덤프가 기존 DB를 지우고 PK/FK/인덱스 없는 `alembic_version = head` DB를 남겼다. 그래도 운영 DB로 복구하기 전에는 새 백업을 하나 더 떠 둔다.
- 복구 중에는 대상 DB 객체에 배타 잠금이 걸린다 → 백엔드를 멈추고 복구한다(위 절차).
- ✔ 검증 범위: 스크래치 DB로의 백업→복구 왕복(item V: 모든 표 행 수·`alembic current`·스냅샷 md5·두 동의율·연락처 복호화 동일, 복구본에서 `recalc` 결과 동일). 운영 DB(실데이터) 덮어쓰기 복구는 시험하지 않았다. 스케줄·서버 밖 사본·복구 훈련은 §14.4.

## 8. 재산정 CLI (`recalc`)

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.cli recalc
# 개발 스택: make recalc
```

동의 대상 단위를 다시 만들고 새 스냅샷을 저장한다(한 트랜잭션, 감사 `calc.recalc`, 활성/신규/비활성 단위 수·분모·잠정 사유 출력). 엔진·범위가 바뀐 버전을 배포한 뒤 한 번 실행한다.

> **경고 — 기존 동의 기록이 초기화된다.** 이번 브랜치에서 `voter_id` 생성 방식이 바뀌었고(I6, 정규 JSON 키) 산정 범위도 편입 필지 목록으로 좁혀졌다(C1). 이전 버전에서 동의를 입력해 둔 DB에서 `recalc`를 실행하면 **모든 기존 단위가 비활성(superseded)이 되고, 새 `voter_id`의 단위가 `intent=UNKNOWN`으로 새로 생긴다. 기존 동의 의사·서류 상태는 자동으로 옮겨지지 않는다**(의도된 설계). 이전 기록은 지우지 않고 "재검토 필요" 목록에 남으므로, 관리자가 보고 다시 입력해야 한다. 그 사이 공개 포털의 의사 확인 기준 동의율은 **0%로 표시될 수 있다**(재입력 전 상태가 실제 값처럼 보임).
>
> 실행 전 확인: `SELECT intent, count(*) FROM consent_records GROUP BY intent;` — UNKNOWN 외 값이 있으면 위원회와 일정을 정하고 먼저 백업한다.

> **참고 — 옛 스냅샷은 recalc 전까지 잠정으로 보인다(R3 수정).** 이전 버전이 만든 스냅샷(차단 사유 `blockers` 키 없음)은 편입 필지 목록 누락·MOCK 데이터 같은 차단 조건을 모른 채 `provisional`을 정했으므로, 공개 화면·관리자 대시보드·동의 요약은 이를 **잠정**(공식 동의율 `null`, 목표 판정 없음, 사유 `SNAPSHOT_OUTDATED`)으로 읽는다(`consent_service.effective_result`, 테스트 `backend/tests/api/test_legacy_snapshot.py`). 배포 직후 recalc를 실행해야 최신 기준의 결과가 나온다.

## 9. HTTPS · Secure 쿠키

세션 쿠키는 항상 `Secure`다. 브라우저는 `http://localhost`에서는 예외로 저장하지만(Chromium/Firefox), **LAN IP·도메인으로 http 접속하면 쿠키를 저장하지 않아 로그인할 수 없다**(Safari는 localhost도 다를 수 있음). localhost 밖에서 쓰려면 TLS 리버스 프록시가 필수이며, 그 주소를 §4대로 `FORWARDED_ALLOW_IPS`에 넣는다. 구성 가이드: `docs/15-https-reverse-proxy.md` — Caddy 예시를 자체 서명 인증서로 ✔ 시험(HTTPS에서 `Secure` 쿠키 발급, HSTS, CSP 불변), 공인 인증서·실제 도메인은 ⚠ 미검증.

## 10. 빌드 시점에 고정되는 값

- **`BACKEND_URL`은 운영 이미지 빌드 인자**다(`docker-compose.prod.yml` `build.args`, 기본 `http://backend:8000`). Next가 빌드 때 rewrite 대상을 `.next/routes-manifest.json`(서버 디스크)에 굳히므로 **컨테이너 환경변수로 바꿔도 반영되지 않는다** → 바꾸면 이미지를 다시 빌드한다. 브라우저 번들에는 나타나지 않는다(빌드 점검 sentinel PASS).
- `NEXT_PUBLIC_SITE_TITLE`도 빌드 인자(비밀 아님).
- `NEXT_PROXY_TIMEOUT_MS`(기본 1,800,000ms = 구역 동기화 최대 시간)는 `next.config.ts`에서 읽는다. 운영 override는 이 값을 넘기지 않으므로 기본값이 적용된다. ✔ 측정: 40초 걸리는 상류에 대해 기본값은 200, 30,000ms로 두면 30초에 500(Final fix wave). 운영 이미지에서 이 값을 바꿀 때 빌드 시 고정인지 시작 시 읽는지는 확인하지 않았다(⚠).
- `NEXT_PUBLIC_E2E`는 e2e 프로필에서만 설정한다. 운영 빌드에서는 상수 ""로 인라인되어 점검 훅이 제거된다(빌드 점검 PASS).

## 11. 환경변수

| 변수 | 기본 | 설명 |
|---|---|---|
| `APP_ENV` | 코드 기본 `production`(compose 개발은 `dev`) | 정확히 `dev`/`test`일 때만 `/docs`·`/openapi.json`. **`test`는 비밀값 검사를 건너뛰므로 운영에 절대 쓰지 않는다.** |
| `DATABASE_URL`, `POSTGRES_USER/PASSWORD/DB` | — | DB |
| `APP_SECRET_KEY` | 없음(필수) | 운영 32자 이상, `change-me…` 거부 |
| `CONNECTION_ENC_KEY` | 없음(필수) | Fernet 키(urlsafe base64 32바이트) |
| `PUBLIC_MIN_CELL` | 5 | 작은 집계 임계. 1 = 숨김 없음(공개 = 관리자 수치; 개발 환경 운영자 결정, 작은 집단 식별 위험 — `docs/12` §3a). **운영 배포 시 반드시 재검토** |
| `PUBLIC_CACHE_SECONDS` | 60 | 공개 요약 캐시 |
| `PUBLIC_RATE_LIMIT` / `PUBLIC_RATE_WINDOW_S` | 60 / 60 | 캐시 미스만 클라이언트별 계산 |
| `PUBLIC_RATE_BAND_ENABLED` | false | 작은 셀로 비율을 숨길 때 공개 칸만으로 계산한 하한 "n% 이상"(5%p 단위)을 공개 (`docs/12` §3a) |
| `FORWARDED_ALLOW_IPS` | 코드 `127.0.0.1`, compose는 `FRONTEND_IP` | `*` 금지 |
| `SESSION_TTL_MINUTES` / `PENDING_SESSION_TTL_MINUTES` | 60 / 5 | 세션 |
| `IMPORT_PREVIEW_TTL_DAYS` | 7 | 미리보기 보존 |
| `FEATURE_MAP` | true | false면 `/api/admin/gis/*` 404 |
| `APP_SUBNET` / `FRONTEND_IP` / `FRONTEND_E2E_IP` | `10.89.30.0/24` / `.10` / `.11` | compose 네트워크 |
| `FRONTEND_PORT` | 3000 | 개발 프론트 호스트 포트 |
| `NEXT_PROXY_TIMEOUT_MS` | 1800000 | `/api/*` 프록시 제한 |
| `NEXT_PUBLIC_SITE_TITLE` | 빈 값 | 공개 화면 제목(빌드 시) |
| `BACKUP_DIR` | `./backups` | 백업 위치 |

## 12. 배포 체크리스트

1. `.env` 실제 값, `APP_ENV`는 `production`(override가 고정).
2. 0001 이전 DB면 §3.1, 경계 버전 중복 §3.2 확인 → `alembic upgrade head` → `alembic check`.
3. 동의 기록 상태 확인 후 `app.cli recalc`(§8 경고). 0006 이후 편입 필지 목록은 구청 확인 전까지 잠정(§3.4).
4. TLS 프록시 + `FORWARDED_ALLOW_IPS`(§4) + 프론트 포트 접근 제한.
5. 백엔드 접근 로그에서 서로 다른 클라이언트 IP가 찍히는지 확인(한 IP만 보이면 §4 설정 오류).
6. `scripts/security-checks.sh all` 통과(`docs/17`).
7. 백업 일정 + 스크래치 복구 시험 + 키 별도 보관.

상세 런북(첫 배포·키 보관·정책 승인·백업/복구 훈련·업그레이드·모니터링·개인정보 보존·사고 대응)은 §14.

## 13. 메뉴 통합 ((P)) 운영 메모

- '세대 및 전유부 관리'와 '단독·건물 소유자/동의'는 한 메뉴 **'세대·건물 소유자/동의'**(`/admin/units`, 탭 `?tab=units|buildings|land`)가 되었다. 예전 주소 `/admin/standalone`(및 `?tab=land`)은 해당 탭으로 이동하므로 북마크를 바꿀 필요가 없다. 마이그레이션 없음.
- 데이터 검증에 경고 `duplicate_owner_names`가 추가되었다(잠정 사유 아님). 건수가 있으면 같은 사람인지 확인하고, 같은 사람이면 소유 정보를 한쪽 소유자로 옮긴다. 소유자 합치기 기능은 item Q 이후 제공.

## 14. 운영 런북 (item V, 2026-11-28)

표시는 문서 첫머리와 같다(✔ 실행 확인 / ⚠ 미검증). 이 절의 ✔는 모두 **스크래치 compose 프로젝트**에서의 확인이며(`docs/17` §V) 실제 운영 서버에서 실행된 적은 없다. 아래에서 `DC`는 운영 compose 명령이다:

```bash
DC="docker compose -f docker-compose.yml -f docker-compose.prod.yml"          # HTTPS 프록시를 쓰면 -f docker-compose.https.yml 추가
```

### 14.1 첫 배포 체크리스트

1. **호스트 준비**: Linux 호스트 권장(WSL2는 `docs/15-https-reverse-proxy.md` §9 참고). 디스크 암호화, 관리자 계정 최소화, 시간 동기화(NTP — TOTP가 시간에 의존).
2. **비밀값 생성**(서버에서, 화면·채팅·메일에 붙여넣지 않는다):
   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"                                  # APP_SECRET_KEY (32자 이상)
   python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"      # CONNECTION_ENC_KEY
   python3 -c "import secrets; print(secrets.token_hex(24))"                                       # POSTGRES_PASSWORD (DATABASE_URL에도 같은 값)
   ```
   `.env`는 `chmod 600`, 저장소에 커밋하지 않는다(`.gitignore`에 있음). `change-me…` 값이면 백엔드가 기동을 거부한다.
3. **키 보관**(누가·어디에): `CONNECTION_ENC_KEY`와 `APP_SECRET_KEY`는 `.env` 밖에 **한 부 더** 오프라인으로 보관한다(예: 위원회가 지정한 두 사람이 나눠 가진 암호 관리자 항목, 또는 봉인한 인쇄본). **덤프와 같은 곳에 두지 않는다**(덤프 + `CONNECTION_ENC_KEY` = 연락처 평문). 키를 잃으면: `CONNECTION_ENC_KEY` → 소유자 연락처·API 키를 읽을 수 없음(복구 불가, 재입력), `APP_SECRET_KEY` → 모든 사용자 MFA 재등록(§6).
4. **교체 주기**: 정기 교체는 필수가 아니다. 유출이 의심되거나 키를 아는 사람이 그만두면 교체한다 — `CONNECTION_ENC_KEY`는 `reencrypt-secrets`(§6.1), `APP_SECRET_KEY`는 MFA 초기화 동반(§6). 교체 전후 백업.
5. `.env`: `PUBLIC_MIN_CELL` 결정(§14.2), `NEXT_PUBLIC_SITE_TITLE`(빌드 인자). `APP_ENV`는 운영 override가 `production`으로 고정한다(✔).
6. 기동·마이그레이션:
   ```bash
   $DC up -d --build
   $DC exec backend alembic upgrade head
   $DC exec backend alembic current        # "(head)" 확인. alembic check 판독은 §3 주의 참고
   ```
7. **첫 슈퍼관리자**: `$DC exec backend python -m app.cli create-superadmin --email <실제 담당자 이메일>` — 초기 비밀번호와 TOTP URI가 **한 번만** 출력된다. 터미널 기록이 남지 않게 하고(`history -c` 또는 기록 끄기), 곧바로 첫 로그인 → MFA 등록 → **비밀번호 변경 강제**(`must_change_password`, 변경 전에는 다른 기능이 막힘 ✔ 테스트). 슈퍼관리자는 두 명 이상 두되(한 명이 잠기면 다른 사람이 MFA·비밀번호 재설정), 마지막 활성 슈퍼관리자는 서버가 보호한다.
8. 다른 사용자: 시스템 설정 → 사용자 관리(역할 최소 권한: 입력은 DATA_ENTRY, 서류 검토는 CONSENT_REVIEWER, 조회만은 READ_ONLY). 초기 비밀번호는 한 번만 표시되고 첫 로그인 때 변경 강제.
9. **TLS 프록시**: `docs/15-https-reverse-proxy.md`(Caddy 예시 ✔ 자체 서명). `FORWARDED_ALLOW_IPS`에 프록시 주소 추가, 프론트 포트 비공개.
10. **정책**: §14.3. 편입 필지 목록 가져오기 + 구청 확인 표시(근거 필수, §3.4). 그 전까지 공식 동의율은 잠정.
11. `$DC exec backend python -m app.cli recalc`.
12. **백업**: §14.4 스케줄 등록 + 첫 백업 + **첫 복구 훈련**(스크래치 DB).
13. 확인: `curl -sI https://<도메인>/`(HSTS·CSP), 두 기기에서 접속해 백엔드 로그의 클라이언트 IP가 다른지, 로그인 쿠키 `Secure`, `/docs` 404.
14. 릴리스 게이트 `make security`(`scripts/security-checks.sh all`)가 그 커밋에서 통과했는지 기록(`docs/17`).

### 14.2 `PUBLIC_MIN_CELL` — 운영자 결정 사항

- 코드 기본값 **5**: 공개 화면에서 5 미만 집계 칸은 숨기고, 숨긴 칸이 있으면 비율 대신 "일부 집계 비공개"를 쓴다.
- 개발 환경은 **1**(숨김 없음, 공개 = 관리자 수치)로 운영자가 결정했다(`docs/12` §3a, 선택지 C). 이 값은 작은 건물·필지 단위에서 특정 소유자의 동의 여부를 추정할 수 있게 한다.
- 운영 배포 전에 위원회가 **기록으로** 결정한다: 값(1 또는 5 이상), 이유, 결정일. 결정을 `.env`와 회의록에 남기고, 바꾸면 `$DC up -d backend`(재시작)로 반영된다(공개 캐시는 `PUBLIC_CACHE_SECONDS` 안에 갱신).
- `PUBLIC_RATE_BAND_ENABLED`(기본 false)도 같은 자리에서 결정한다.

### 14.3 산정 정책 워크플로 (초안 → SUPER_ADMIN 승인)

1. 법령·행정기관(구청) 확인 결과를 근거 문서로 준비한다. **시스템은 목표 비율을 제안하지 않는다**(값은 비어 있는 채로 시작).
2. 시스템 설정 → 목표 동의율 카드 "설정하기"/"목표 동의율 수정"(대화상자) 또는 산정 정책 "새 정책 버전 작성" → 건물 목표(분수, 이상/초과), 토지 목표, 공유자 기준, 근거 법령, **변경 사유**(개인정보 금지) → **초안 저장**. 저장할 때마다 새 버전이 생기며 이전 버전은 바뀌지 않는다.
3. 다른 SUPER_ADMIN(가능하면 작성자와 다른 사람 — 서버가 강제하지는 않음 ⚠)이 초안을 검토하고 **승인**한다. 승인은 SUPER_ADMIN만, 건물 목표가 없거나 면적 요건을 적용한 초안·더 새 승인 버전이 있으면 거부된다. 승인 = 재구성·재계산.
4. 감사 로그(`policy.create`, 승인)와 공개 화면의 목표 표시를 확인한다. 승인된 정책이 있어도 차단 사유(소유권 미확인, 목록 미확인 등)가 남아 있으면 계속 잠정이다.

### 14.4 백업 스케줄 · 서버 밖 암호화 사본 · 복구 훈련

- **스케줄**(⚠ 예시, 시험 안 함): 매일 1회 + 큰 작업(가져오기 승인, 정책 승인, 마이그레이션) 직전 수동 1회.
  ```cron
  # /etc/cron.d/consent-backup  (운영 서버 사용자 crontab도 가능)
  30 2 * * *  deploy  cd /srv/consent && COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml" BACKUP_DIR=/srv/backups scripts/backup.sh >> /var/log/consent-backup.log 2>&1
  ```
  `backup.sh`는 `pg_dump -Fc`, 디렉터리 700, 파일 600, `pg_restore --list` 점검(✔). 데이터 구간이 잘린 덤프는 `--list`를 통과할 수 있으므로(✔ `docs/17` §V.1) 복구 훈련이 진짜 확인이다.
- **서버 밖 사본**: 덤프에는 소유자 이름·암호화 연락처가 있다. 서버 밖으로 보낼 때는 **암호화한 뒤** 보낸다(⚠ 예: `age -r <수신자 공개키> -o x.dump.age x.dump` 또는 `gpg --encrypt --recipient …`). 복호화 키는 `CONNECTION_ENC_KEY`와 **다른 사람·다른 장소**에 둔다. 사본 위치(위원회 보관 매체 등)와 보존 기간(예: 일간 14개, 월간 6개)을 정해 기록한다.
- **복구 훈련**(분기 1회 권장, 첫 배포 직후 필수): 최신 덤프를 **스크래치 DB**로 복구해 비교한다(✔ 절차, `docs/17` §V.1).
  ```bash
  COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml" TARGET_DB=consent_restore_check CONFIRM=consent_restore_check \
    scripts/restore.sh /srv/backups/<파일>.dump
  # 비교: 두 DB에서 표별 행 수, alembic_version, 최신 스냅샷의 건물/토지 분모·동의 수 (docs/17 §V.1의 SQL)
  $DC exec db dropdb -U "$POSTGRES_USER" consent_restore_check        # 끝나면 지운다(개인정보 사본)
  ```
- **운영 DB로 복구**(장애 시): `$DC stop backend frontend` → 현재 DB를 먼저 한 번 더 백업 → `scripts/restore.sh <파일>`(대상 이름 입력 확인) → `$DC up -d backend` → `alembic upgrade head`(덤프가 오래됐으면) → `python -m app.cli recalc` → `$DC up -d frontend`. `restore.sh`는 한 트랜잭션이라 **실패하면 대상 DB가 그대로 남는다**(✔ 스크래치 DB에서 시험). 운영 DB 덮어쓰기 자체는 시험하지 않았다(⚠).

### 14.5 업그레이드 절차 (새 버전 배포)

1. 릴리스 노트(`docs/17` 최신 절)와 새 마이그레이션의 `docs/15` §3.x를 읽는다. "배포 순서 필수"·"백업 후 적용" 표시를 확인.
2. 릴리스 게이트 통과 확인(`make security`).
3. 공지(관리자에게 작업 시간), `$DC stop frontend`(관리자 입력 중단) → **백업**(§14.4).
4. `git pull`(또는 배포본 교체) → `$DC build` → `$DC up -d backend` → `$DC exec backend alembic upgrade head` → `alembic current`가 head인지.
5. 해당 리비전 절의 "적용 후 확인" SQL·건수 비교.
6. `$DC exec backend python -m app.cli recalc`(엔진·범위가 바뀐 버전이면 필수, 아니면 해도 무해 — 출력의 분모·잠정 사유를 기록).
7. `$DC up -d frontend` → 화면 확인(공개 화면, 대시보드, 데이터 검증).
8. 문제 시 되돌리기: 이전 이미지 + `alembic downgrade <이전 리비전>`(그 리비전 절의 되돌리기 설명 — 일부는 데이터 손실) 또는 §14.4 복구. 되돌리기 전에도 백업.

### 14.6 모니터링 · 로그 보존 (개인정보 없이)

- **헬스**: 백엔드 `/api/health`(프로세스), `/api/health/db`(DB 연결), 프론트 `/robots.txt`. compose 헬스체크가 이미 확인하지만(✔ healthy) **알림은 없다** → 외부에서 `https://<도메인>/api/health/db`를 5분마다 확인하는 감시(예: 기관의 모니터링 도구, 단순 cron + 메일)를 둔다(⚠ 미구성).
- **디스크**: DB 볼륨·백업 디렉터리 사용량(백업이 디스크를 채우면 DB도 멈춘다).
- **로그에 남는 것**: 앱 로그·감사에는 비밀번호·TOTP·토큰·API 키·연락처가 남지 않는다(테스트). 그러나 **접근 로그(uvicorn, 프록시)는 URL 전체를 남기고**(✔ `docs/17` §V.3), 관리자 검색 `q=`에는 소유자 이름·지번이 들어갈 수 있다. 클라이언트 IP도 개인정보다. → 접근 로그 보존 **30일 이내**, 서버 관리자만 열람, 외부 로그 서비스로 보낼 때는 쿼리 문자열 제거. Docker 로그 크기 제한 예(⚠): `/etc/docker/daemon.json`에 `{"log-driver":"local","log-opts":{"max-size":"20m","max-file":"5"}}`.
- **감사 로그**(`audit_logs`, DB 안): 데이터 변경·로그인·연락처 조회·내보내기. 정기적으로(월 1회) 슈퍼관리자가 '변경 이력'에서 이상 조회(대량 연락처 조회, 낯선 시간대 로그인)를 확인한다. 감사 로그 보존 기간은 위원회 결정(개인정보 처리 기록이므로 사업 종료 후 일정 기간 보관 → 삭제).
- 백엔드는 단일 프로세스이고 레이트리밋·잠금 카운터가 메모리에 있다(§5) — 재시작하면 초기화되므로 재시작 자체를 기록해 둔다.

### 14.7 소유자 개인정보 보관 · 보존 · 삭제

- **무엇이 어디에**: 소유자 이름(`owners.display_name`), 암호화 연락처(`owners.contact_encrypted`), 소재 불명 메모(`whereabouts_note`, 자유 텍스트), 동의 메모·서류 상태(`owner_consents`, 이력 `consent_histories`), 가져오기 미리보기(`import_batches.parsed_rows`, 7일 후 폐기). 덤프·서버 밖 사본에도 같은 내용.
- **수집 근거·보존 기간은 위원회 결정 사항**이다(`docs/12` §3 "보존 정책 없음(확인 필요)", `docs/03` #4). 결정 전에는 사업(해제 동의 절차) 종료 시점을 기준으로 정하는 것을 권장한다.
- **삭제 기능은 없다**(소유자 삭제 API 없음, 소유 정보 삭제만 있음). 사업 종료 후 파기는 DB 작업이 필요하다 — ⚠ 아래는 시험하지 않은 예시이며, 반드시 백업 후 **스크래치 복구본에서 먼저** 실행해 결과를 확인한다:
  ```sql
  -- 연락처·자유 메모부터 파기(산정에 쓰이지 않음)
  UPDATE owners SET contact_encrypted = NULL, whereabouts_note = NULL;
  -- 이름 가명 처리(동의 집계는 owner id로 남음)
  UPDATE owners SET display_name = '파기된 소유자 ' || left(id::text, 8);
  ```
  그다음 보존 기간이 지난 **모든 백업·서버 밖 사본도 파기**하고(덤프에는 원래 이름이 남아 있다) 파기 일시·범위를 기록한다.
- 정보주체의 열람·정정 요청: 관리자 화면에서 이름·연락처 정정(감사 기록). 삭제 요청은 위 파기 절차를 개인 단위로 적용(⚠).

### 14.8 사고 대응 (한 장 요약)

| 단계 | 할 일 |
|---|---|
| 0. 감지 | 감시 알림, 사용자 신고("내가 하지 않은 변경"), 감사 로그 이상, 대량 `429`/로그인 실패 |
| 1. 격리 (분 단위) | 의심 계정 비활성(시스템 설정 → 사용자 관리) 또는 MFA·비밀번호 재설정(해당 사용자의 모든 세션 종료). 확산 의심이면 `$DC stop frontend`(외부 접근 차단, DB·백엔드는 보존) |
| 2. 증거 보존 | 즉시 백업(§14.4), `$DC logs --no-color backend frontend > incident-<시각>.log`(이 파일도 개인정보), 감사 로그 기간 조회. 서버를 재시작하기 전에(메모리 카운터 사라짐) |
| 3. 범위 판단 | 감사 로그로 어떤 소유자의 이름·연락처가 조회/내보내기 되었는지, 어떤 동의 기록이 바뀌었는지(변경 이력) |
| 4. 키·비밀 교체 | DB 덤프·`.env` 유출 의심 → `CONNECTION_ENC_KEY` 교체(§6.1), `APP_SECRET_KEY` 교체(MFA 재등록, §6), DB 비밀번호 변경, 공공데이터 인증키 재발급 |
| 5. 복구 | 잘못된 데이터 변경은 변경 이력·가져오기 되돌리기로 복원하거나, 마지막 정상 백업을 스크래치 DB로 복구해 비교 후 필요한 행만 되돌린다. 전체 복구는 §14.4 |
| 6. 통지 | 개인정보 유출이면 위원회(개인정보 처리 책임자)에 즉시 보고. 법정 신고·정보주체 통지 의무와 기한은 개인정보 보호법에 따라 위원회가 판단(⚠ 이 문서는 법률 판단을 하지 않음) |
| 7. 사후 | 원인·조치·재발 방지 기록, 이 런북 갱신 |

연락처(역할·이름·전화)는 운영 시작 전에 이 표 아래에 적어 둔다: 서버 관리자 / 슈퍼관리자 2인 / 위원회 개인정보 담당.
