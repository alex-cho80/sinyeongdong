# 18. 요구사항 추적 매트릭스 (RTM)

요구사항 ID는 `docs/02-requirements.md`에서 정의했다(설계서에는 번호가 없음). 결과 기준:

- **PASS** — 아래 실행 중 하나 이상에서 통과한 테스트가 있음: (a) 이번 17B 재실행 `scripts/security-checks.sh all`(백엔드 945 passed / 0 skipped, Vitest 309 passed, 빌드 점검), (b) 이번 17B 재실행 Playwright E2E(43 passed / 1 skipped), (c) Final fix wave 기록 실행(같은 수치), (d) 사전 병합 수정 라운드 재실행(`docs/17` §9 — 아래 "사전 병합" 표시 테스트는 이 실행에서만 존재). 원문 출력은 `docs/17` §2, §9.
- **NOT VERIFIED** — 코드는 있으나 실제 외부 조건(실 API 키·실 데이터·HTTPS·실 GPU 등)으로 검증하지 않음. 합성 테스트가 통과했더라도 이 표시를 쓴다.
- **PARTIAL** — 일부만 구현·검증.
- **DEFERRED** — 구현하지 않음(사유 기재).
- **N/A** — 사용자 지시로 범위 제외.

테스트 경로 약어: `b/` = `backend/tests/`, `f/` = `frontend/tests/`, `e2e/` = `frontend/e2e/`.

## 1. 데이터·도메인

| ID | 설계서 | 코드 | 테스트 | 결과 |
|---|---|---|---|---|
| REQ-001 | §2, §6 | `backend/app/models/{assets,people,consent}.py`, `api/admin_assets.py`, `api/admin_people.py` | `b/api/test_admin_assets.py::test_building_with_two_parcels_and_many_units`, `b/api/test_admin_people.py::test_one_owner_on_many_assets_creates_single_owner_row`, `b/integration/test_migration.py::test_migration_creates_all_tables_and_postgis`, `e2e/assets.spec.ts` "create a parcel, a building and an owner…" | PASS |
| REQ-002 | §6 | `models/assets.py`(pnu UNIQUE), `engine/units.py` | `b/api/test_admin_assets.py::test_create_parcel_requires_valid_pnu`, `::test_duplicate_pnu_rejected`, `b/engine/test_units.py::test_same_name_different_owner_ids_are_separate_units`, `b/api/test_validation.py::test_same_name_owners_are_listed_not_merged` | PASS |
| REQ-003 | §3, §14-3 | `models/people.py`(RRN 컬럼 없음), `api/admin_people.py` | `b/security/test_pii_exposure.py::test_no_rrn_columns_in_database_schema`, `::test_no_rrn_values_stored_anywhere`, `::test_requests_carrying_rrn_style_fields_are_rejected`, `b/api/test_whereabouts.py::test_admin_sets_whereabouts_unknown_only_with_a_note`, `::test_data_entry_cannot_set_or_change_the_flag` | PASS |
| REQ-004 | §2, §6 | `models/consent.py`, `engine/rates.py` | `b/api/test_admin_consents.py::test_default_intent_is_unknown_and_not_disagree`, `b/integration/test_consent_defaults.py::test_consent_intent_server_default_is_unknown`, `b/engine/test_rates.py::test_unknown_and_pending_remain_in_denominator` | PASS |
| REQ-005 | §14-4 | `services/consent_service.py`(`_VERIFICATION_INPUTS`) | `b/api/test_admin_consents.py::test_data_entry_intent_flip_resets_verification`, `::test_document_submitted_change_resets_verification`, `::test_change_away_from_agree_is_plain_recorded_change`, `b/api/test_consent_lifecycle.py::test_withdrawn_column_is_gone` | PASS |
| REQ-006 | §2, §5, §6 | `services/consent_service.py`, `audit.py`, `api/admin_history.py` | `b/api/test_admin_consents.py::test_set_agree_updates_summary_and_history`, `b/api/test_admin_people.py::test_ownership_change_writes_history_and_audit`, `b/integration/test_consent_atomicity.py::test_input_hash_is_deterministic_and_input_sensitive`, `b/api/test_history.py::test_consent_history_rows_diffs_and_emails`, `e2e/settings.spec.ts` "history shows the consent change…" | PASS |
| REQ-007 | §16-4 | `domain/housing.py`, `api/admin_housing.py` | `b/domain/test_housing.py::test_villa_in_name_never_decides_type`, `::test_rules_table_values`, `b/api/test_housing_confirm.py::test_unconfirmed_building_not_counted_in_public_type_stats`, `b/integration/test_sync_service.py::test_resync_keeps_confirmed_housing_type`, `e2e/housing.spec.ts` | PASS |
| REQ-008 | §2, §16-4 | `engine/units.py`(세대 입력 없음), `api/public.py` | `b/api/test_public.py::test_households_unknown_when_any_building_lacks_the_value` (가구수는 엔진 입력이 아님: 구조적 보장, 별도 음성 테스트 없음) | PASS |

## 2. 산정 엔진

| ID | 설계서 | 코드 | 테스트 | 결과 |
|---|---|---|---|---|
| REQ-010 | §7, §14-1 | `engine/units.py` | `b/engine/test_units.py`(23개, `provisional_policy` 표시): `test_co_owners_of_one_asset_merge_into_one_unit`, `test_owners_connected_through_shared_assets_merge_transitively`, `test_public_owners_group_by_agency`, `test_public_owners_of_different_agencies_on_one_asset_stay_separate`, `test_whereabouts_unknown_owner_is_excluded_with_reason`, `test_partial_whereabouts_unknown_does_not_exclude_the_unit`, `test_owner_without_ownerships_creates_no_unit` | PASS(코드) / **법적 해석 NOT VERIFIED**(행정기관 확인 필요, `docs/09` §7) |
| REQ-011 | §1, §7 | 없음 | 없음 | **DEFERRED** — 지상권 데이터 모델 없음(D2) |
| REQ-012 | §7 | `engine/rates.py`, `api/public.py`, `components/public/RateBar.tsx` | `b/engine/test_rates.py::test_zero_denominator_gives_none_not_zero`, `::test_unverified_assets_make_official_rate_none_and_provisional`, `b/api/test_public.py::test_zero_denominator_shows_unavailable_not_zero`, `b/api/test_provisional_rule.py::test_zero_denominator_stays_unavailable_even_with_gaps`, `f/public.test.tsx`, `f/summary-null.test.tsx`, `e2e/public.spec.ts` "shows 산정 불가 …", `e2e/consent-entry.spec.ts` "a late summary shows — (never 0)…" | PASS |
| REQ-013 | §2, §7 | `engine/rates.py`(`joint_status`), `components/public/PublicDashboard.tsx`, `components/public/KpiCards.tsx` | `b/engine/test_rates.py::test_official_counts_only_verified_agree`, `b/api/test_admin_consents.py::test_agree_without_verified_document_counts_in_intent_only`, `f/public.test.tsx`; 사전 병합(공유자 동의 확인 중 = 어느 동의율에도, 공개 `counts.agree`에도 넣지 않는 별도 수): `b/engine/test_rates.py::test_agree_without_joint_counts_is_in_neither_rate_but_reported_separately`, `::test_joint_total_not_matching_owner_count_is_stale_and_never_counts`, `::test_incomplete_joint_ignores_non_agree_and_excluded_units`, `b/api/test_joint_counts.py::test_public_counts_agree_matches_rate_numerator`, `::test_public_legacy_snapshot_derives_incomplete_from_raw_counts`, `::test_agree_without_counts_is_separate_everywhere`, `f/public.test.tsx` "pre-merge fix 3: …" 2건 | PASS |
| REQ-014 | §3, §6, §14-1 | `api/admin_consents.py`(policies), `services/consent_service.py::current_policy` | `b/engine/test_rates.py::test_unapproved_policy_has_no_official_rate`, `::test_majority_means_more_than_half`, `::test_gte_policy_ceil`, `b/api/test_policy_approve.py::test_only_super_admin_approves`, `b/api/test_exact_ratios.py::test_two_thirds_target_reached_with_two_of_three`, `e2e/settings.spec.ts` "policy: typed draft, explicit approval…" | PASS |
| REQ-015 | §7 | `engine/rates.py::explain_unit`, `api/admin_consents.py` explain | `b/engine/test_rates.py::test_explain_unit_codes`, `b/api/test_admin_consents.py::test_explain_unknown_voter_404`, `f/consent-table.test.tsx`; 사전 병합: `b/engine/test_rates.py::test_joint_unit_at_threshold_counts_and_none_does_not`(`JOINT_COUNTS_MISSING`), `b/api/test_joint_counts.py::test_owner_set_change_makes_stored_total_stale`(`JOINT_COUNT_STALE`), `f/consent-table.test.tsx` "pre-merge fix 3/6: missing and stale co-owner counts are explained" | PASS |
| REQ-016 | §7, §14-2 | `api/public.py`, `services/data_checks.py::area_metrics`, `api/admin_dashboard.py` | `b/api/test_public.py::test_counts_of_assets`, `b/api/test_mock_and_area.py::test_area_metrics_unknown_until_every_value_is_known`, `b/api/test_admin_dashboard.py::test_dashboard_reports_connection_status_and_counts` | PASS(면적 기준 동의율 제외 → REQ-017) |
| REQ-017 | §14-2 | `api/admin_consents.py`(승인 거부), `consent_service`(`AREA_RULE_NOT_IMPLEMENTED`) | `b/api/test_mock_and_area.py::test_policy_with_area_rule_cannot_be_approved`, `::test_an_approved_area_policy_keeps_results_provisional` | **DEFERRED** — 면적 기준 동의율 미구현(Phase 2). 거부 동작만 PASS |
| REQ-018 | §16-3 | `services/scope.py`, `services/sync_service.py`, `services/data_checks.py`(`OFFICIAL_LIST_UNCONFIRMED`), `api/admin_districts.py`(목록 구청 확인) | `b/api/test_scope.py`(10개: `test_no_official_list_forces_provisional_even_when_everything_is_verified`, `test_off_list_owner_does_not_change_the_denominator`, `test_public_counts_are_scoped_once_the_list_exists` …), `b/integration/test_sync_service.py::test_no_target_parcels_makes_zero_http_calls`, `e2e/import.spec.ts`; 목록 출처·구청 확인(0006): `b/api/test_parcel_list_status.py`(차단 사유·스냅샷·공개·검증·내보내기·가져오기·되돌리기), `b/integration/test_migration.py::test_0006_existing_lists_become_unconfirmed_and_downgrade_is_clean`, `f/parcel-list.test.tsx`, `e2e/settings.spec.ts`(확인 전 잠정 → 확인 후 OFFICIAL) | PASS(구청 실제 확인 절차·문서 형식은 NOT VERIFIED) |
| REQ-019 | §5 | `services/hooks.py`, `services/consent_service.py` | `b/api/test_recalc_hook.py::test_every_mutating_route_calls_the_hook_or_is_allow_listed`, `::test_hook_runs_before_commit_so_a_failure_commits_nothing`, `b/integration/test_consent_atomicity.py::test_failure_mid_transaction_leaves_no_history_or_snapshot`, `::test_concurrent_edit_loses_on_version`; 사전 병합(R1 잠금 순서, 실제 연결 2개로 교착 재현 후 수정): `b/integration/test_import_lock_order.py::test_approve_takes_advisory_lock_before_consent_row_lock`, `::test_rollback_takes_advisory_lock_before_consent_row_lock` | PASS |
| REQ-020 | §2, §3 | `services/data_checks.py`(`MOCK_DATA_PRESENT`), `integrations/runner.py` | `b/api/test_mock_and_area.py::test_mock_row_in_scope_keeps_the_result_provisional`, `b/integration/test_adapters.py::test_mock_run_never_overwrites_or_fills_non_mock_rows`, `b/api/test_public.py::test_summary_marks_mock_data` | PASS |

## 3. 화면

| ID | 설계서 | 코드 | 테스트 | 결과 |
|---|---|---|---|---|
| REQ-030 | §8, §15 | `app/(public)/page.tsx`, `api/public.py`, `schemas/public.py` | `b/api/test_public.py::test_public_works_without_cookie`, `::test_public_post_is_405`, `b/security/test_public_schema.py::test_public_schema_has_no_personal_fields`, `e2e/public.spec.ts` "public page has no inputs or mutating requests", "mobile 375px has no horizontal scroll" | PASS |
| REQ-031 | §14-5 | `api/public.py`(`rate_withheld`, 숨김) | `b/api/test_public.py::test_small_cell_suppressed`, `::test_suppression_not_recoverable_by_subtraction`, `::test_only_positive_cell_is_small_everything_derivable_is_withheld`, `::test_older_small_trend_days_dropped`, `f/public.test.tsx`; 사전 병합(새 칸 `agree_incomplete_joint`도 같은 숨김): `b/api/test_joint_counts.py::test_public_incomplete_joint_cell_is_small_cell_suppressed`, `b/api/test_public.py::test_intent_agree_differs_from_counts_agree_by_small_hides_intent` | PASS(시간에 따른 비교 추론은 막지 못함 — `docs/03` §3) |
| REQ-032 | §15 | `api/public.py`, `security/ratelimit.py`, `frontend/server.mjs` | `b/security/test_proxy_ratelimit.py`(15개: `test_two_forwarded_clients_get_separate_buckets`, `test_cache_hits_do_not_consume_the_limit`, `test_untrusted_peer_cannot_spoof_x_forwarded_for` …), 빌드 점검 "proxy appends the real peer to X-Forwarded-For" | PASS(TLS 프록시 뒤 구성은 NOT VERIFIED) |
| REQ-033 | 계획 | `components/public/PublicDashboard.tsx` | `f/public.test.tsx`(시험 데이터 배너), `b/api/test_public.py::test_data_source_variants`; `e2e/public.spec.ts` "shows the 시험 데이터 banner … MOCK-seeded" | PASS(단위·API). 해당 E2E 1건은 **SKIPPED**(기본 실행에서 수동 MOCK 시드 필요, 설계상) |
| REQ-034 | §8, §14-8 | `lib/nav.ts`, `components/AdminNav.tsx` | `f/admin-nav.test.tsx` | PASS |
| REQ-035 | §8 | `components/admin/ConsentTable.tsx`, `lib/consents.ts`, `api/admin_consents.py`, `services/consent_service.py::check_joint_total` | `f/consent-table.test.tsx`(36), `f/review-fixes.test.tsx`, `e2e/consent-entry.spec.ts`(7개: inline 변경·충돌 메시지·실패 복원·역할); 사전 병합(R6 공유자 전체 인원 = 단위 소유자 수, D4 미결): `b/api/test_joint_counts.py::test_joint_total_must_equal_owner_count`, `::test_rows_carry_owner_count`, `::test_owner_set_change_makes_stored_total_stale`, `::test_consent_import_cannot_set_joint_counts`, `::test_import_apply_path_enforces_owner_count`, `f/consent-table.test.tsx` "R6: …" 4건; 세대(호)별 입력(소유자 지정 후 같은 PUT): `b/api/test_unit_owner_consent.py`(4), `f/units-consent.test.tsx` "(C) …" 5건, `f/consent-table.test.tsx` "(C) empty state …", `e2e/units-owner-consent.spec.ts`; (F) 건축물 선택 없이 전체 호 목록·필터·요약·카드 보기: `b/api/test_units_all.py`(7), `f/units-all.test.tsx`(5), `e2e/units-owner-consent.spec.ts` "(F) …"; (D′) 공유지연명 참고 경고(산정 불변): `b/api/test_co_owner_checks.py`(4), `f/consent-table.test.tsx` "(D′) …" 2건, `f/co-owner-ref.test.tsx` | PASS |
| REQ-036 | §8, §14-6 | `app/admin/map`, `components/admin/MapView.tsx`, `api/admin_gis.py` | `b/integration/test_gis.py::test_status_unavailable_without_boundary`, `::test_map_feature_flag_off_returns_404`, `::test_parcel_with_two_units_different_intent_is_mixed`, `f/map.test.tsx`(30), `e2e/map.spec.ts`(10, SwiftShader WebGL) | PASS(소프트웨어 WebGL). 실제 GPU **NOT VERIFIED** |
| REQ-037 | §14-6 | — | — | **DEFERRED** — 의도적 편차 D3: 외부 타일 미사용(조회 구역 노출 방지), Phase 2 검토 |
| REQ-038 | §5 | `services/gis_service.py`, `services/parcel_shapes.py`, `integrations/cadastral.py`(연속지적도 2D 데이터 API) | `b/integration/test_gis.py::test_import_boundary_from_epsg5186_transforms_to_4326`, `::test_swapped_axes_in_projected_crs_rejected`, `::test_identify_parcels_excludes_outside_and_flags_partial`, `::test_no_fabricated_geometry_anywhere`; 필지 모양 API(0008): `b/integration/test_cadastral.py`(14), `b/integration/test_parcel_shapes.py`(9), `b/api/test_fetch_parcel_shapes_api.py`(4), `f/parcel-shapes.test.tsx`(3), `f/map.test.tsx` "(E) parcel outlines …" — 실키 실측은 조정자 1건(OK 봉투)뿐, NOT_FOUND/ERROR NOT VERIFIED | PARTIAL — GeoJSON만 PASS, **SHP 미지원**, 공식 경계 파일로는 NOT VERIFIED |
| REQ-039 | §16-5 | `api/admin_dashboard.py`, `components/admin/DashboardView.tsx` | `b/api/test_admin_dashboard.py::test_dashboard_reports_connection_status_and_counts`, `::test_dashboard_shows_not_configured_when_no_key`, `f/dashboard.test.tsx`, `e2e/connections.spec.ts` "SUPER_ADMIN adds a MOCK connection…"; 사전 병합(R3 옛 스냅샷은 잠정, 공유자 동의 확인 중 표시): `b/api/test_legacy_snapshot.py`(4개), `f/dashboard.test.tsx` "R3: an outdated (legacy) snapshot …", "pre-merge fix 3: …" | PASS(단, 대시보드의 `unclassified_buildings`·`unmatched_parcels`·`counts_by_source`는 산정 범위를 따르지 않음 — R8) |
| REQ-040 | §16-5 | `api/public.py` | `b/api/test_legacy_snapshot.py::test_public_serves_legacy_official_snapshot_as_provisional`(사전 병합, R3), `b/api/test_public.py::test_counts_of_assets`, `b/api/test_scope.py::test_public_counts_are_scoped_once_the_list_exists`, `b/integration/test_sync_service.py::test_sync_rows_have_source_api_and_public_summary_data_source_real` | PASS(유형별 집계·data_source는 범위 미적용 — R7) |
| REQ-041 | §8, §14-8 | `lib/theme.ts`, `tailwind.config.ts` | `f/map.test.tsx`(상태 색·MIXED), `f/consent-table.test.tsx` | PASS(팔레트 값 자체를 고정하는 전용 테스트는 없음) |

## 4. 접근통제·보안

| ID | 설계서 | 코드 | 테스트 | 결과 |
|---|---|---|---|---|
| REQ-050 | §2, §5 | `security/rbac.py`, `api/*` | `b/api/test_parcel_list_status.py::test_only_super_admin_can_confirm_or_unconfirm`(5역할), `::test_confirm_requires_csrf`, `b/security/test_route_policy.py::test_every_route_is_classified`, `::test_role_matrix`, `::test_denial_happens_before_validation`, `b/security/test_auth.py::test_every_admin_route_rejects_anonymous`, `e2e/consent-entry.spec.ts` 역할 3건, `e2e/connections.spec.ts` 역할 2건 | PASS |
| REQ-051 | §14-7 | `security/mfa.py`, `api/auth.py` | `b/security/test_auth.py::test_login_without_mfa_gives_no_admin_access`, `::test_enrollment_flow`, `b/security/test_sessions_and_csrf.py::test_totp_code_cannot_be_replayed`, `b/security/test_account_lifecycle.py::test_totp_step_is_recorded_and_older_or_equal_steps_are_refused`, `e2e/login.spec.ts`(3) | PASS(동시 요청 재사용 경쟁은 남음 — R9) |
| REQ-052 | §2, §5 | `api/admin_people.py`, `api/admin_connections.py`, `security/crypto.py` | `b/security/test_pii_exposure.py::test_contact_absent_from_every_endpoint_except_owner_register_for_admins`, `b/security/test_secret_exposure.py::test_key_absent_from_every_endpoint_for_every_role`, `::test_key_absent_from_database_rows_logs_and_audit`, 빌드 점검 sentinel 3종, `e2e/connections.spec.ts` "a saved API key is never shown again…"; 사전 병합(키 불일치 시 500 대신 `contact_unreadable`, 암호문 미노출; 마스킹 `02-****-5678`): `b/api/test_admin_people.py::test_owner_contact_unreadable_after_key_change_never_500s`, `::test_owner_with_unreadable_contact_can_be_given_a_new_one`, `b/api/test_connections.py::test_connection_key_under_old_enc_key_never_500s`, `f/owners.test.tsx` "maskContact(…)" 12건·"never shows more digits…"·"pre-merge fix 1: …"; 세대 목록의 소유자 이름(연락처 없음): `b/security/test_pii_exposure.py`(허용 목록 `assets.units`), `b/api/test_unit_owner_consent.py::test_read_only_sees_owner_names_but_never_contact` | PASS |
| REQ-053 | §5 | `audit.py`, `api/admin_people.py::_audit_pii_view`, `api/admin_exports.py` | `b/security/test_pii_audit.py::test_contact_views_are_audited`, `::test_exports_are_audited_and_denied_exports_are_not_logged_as_success`, `b/security/test_auth.py::test_audit_log_written_on_login_and_user_creation` | PASS |
| REQ-054 | §10 | `.gitignore`, `.env.example`, `config.py` | `b/security/test_secret_exposure.py::test_no_secrets_in_git_tracked_files`, `::test_env_files_are_not_tracked_and_are_ignored`, `::test_env_example_has_placeholders_only`, `::test_placeholder_secrets_are_refused_at_startup` (저장소 스캔: 릴리스 게이트에서만 실행, 이번 재실행 0 skipped) | PASS |
| REQ-055 | §8 | `services/import_service.py`, `services/export_service.py`, `upload_guard.py` | `b/security/test_uploads_and_injection.py`(21개), `b/api/test_imports.py::test_oversize_upload_rejected_413`, `::test_renamed_exe_as_xlsx_rejected`, `b/api/test_exports.py::test_export_escapes_formula_cells`, `e2e/assets.spec.ts` "parcels CSV export is an attachment…"; 편입 필지 목록 가져오기(출처 필수, 추가 열 무시·이름 표시, 구기동 PNU 포함 초안 형식): `b/api/test_parcel_list_status.py::test_users_draft_csv_imports_with_form_source_and_stubs`, `::test_source_is_required` | PASS |

## 5. 공공데이터 연계

| ID | 설계서 | 코드 | 테스트 | 결과 |
|---|---|---|---|---|
| REQ-060 | §6, §8, §13 | `api/admin_connections.py`, `security/crypto.py`, `components/admin/ConnectionEditor.tsx` | `b/api/test_connections.py`(22개: `test_key_is_encrypted_at_rest`, `test_admin_cannot_set_key_but_super_can`, `test_put_endpoint_provider_or_kind_change_requires_new_key` …), `f/connections.test.tsx`(32), `e2e/connections.spec.ts`(4) | PASS(MOCK·합성) |
| REQ-061 | §16-1 | `integrations/{juso,bld_hub,land_register}.py`, `services/sync_service.py` | `b/integration/test_juso.py`(11), `test_bld_hub.py`(20), `test_land_register.py`(9), `test_sync_service.py`(25) — httpx MockTransport + 합성 fixture; 전유공용면적·호 가져오기·건물명 채우기(0007): `test_bld_hub.py` 전유공용면적 4종, `b/integration/test_sync_units_names.py`(21; 필지 기준 규칙 `API_ADDRESS_LOT` 7종 — 유일 건축물+이름 1개→채움, 같은 필지 건축물 2개→안 채움, 이름 2개→ambiguous, 빈 이름·이웃 지번 무시, 정확 일치 우선, 재실행 멱등·MANUAL 보존; 실측 모양 결과(지번 뒤 건물명, `lnbrSlno`, `bdMgtSn[:19]`)·필지 단위 집계 5종), `b/integration/test_juso.py` 실측 모양 3종(지번 필드·첫 지번 토큰·`bdMgtSn` 산 구분 일치); (D′) 공유지연명 건수만(0010): `b/integration/test_co_owner.py`(29), `b/integration/test_co_owner_ref.py`(6), `b/api/test_co_owner_ref_api.py`(4), `b/integration/test_migration.py::test_0010_*`, `f/co-owner-ref.test.tsx`, `b/integration/test_migration.py::test_0009_allows_api_address_lot_and_downgrade_clears_those_estimates`, `b/api/test_admin_assets.py::test_admin_edit_turns_a_lot_estimated_name_into_a_manual_one`, `b/api/test_admin_dashboard.py::test_fill_building_names_endpoint_roles_scope_and_report`, `f/assets.test.tsx` "API 추정(필지 기준) badge …", `f/units-consent.test.tsx` "(A)(B) …", `f/connections.test.tsx` "(A) 건물명 채우기 …" | **NOT VERIFIED** — 합성 테스트는 PASS. 실제 인증키로 실제 주소/건축HUB/V-World를 호출한 적 없음("실데이터 미검증"). V-World 성공 응답 형식, 건축HUB 성공 resultCode·numOfRows 최대값, 주소 API 호출 한도는 공식 문서로도 미확인(`docs/04`) |
| REQ-062 | §3, §16-2 | `integrations/templates.py`, `docs/04` | `b/api/test_admin_dashboard.py::test_templates_contain_only_verified_entries` | PASS(문서 대조 기준) |
| REQ-063 | §15, §16-3 | `integrations/land_register.py` | `b/integration/test_land_register.py::test_land_adapter_discards_owner_fields`, `b/integration/test_sync_service.py::test_owner_fields_never_persisted` | PASS(합성 fixture). 실제 응답은 NOT VERIFIED |
| REQ-064 | §5 | `integrations/{runner,http,net}.py` | `b/integration/test_adapters.py::test_run_sync_retries_then_succeeds`, `::test_overall_deadline_bounds_the_run`, `::test_safe_get_pins_validated_ip`, `b/integration/test_net.py::test_hostname_resolving_to_private_ip_rejected`, `b/integration/test_bld_hub.py::test_pagination_does_not_trust_num_of_rows`, `b/integration/test_juso.py::test_juso_rate_interval_enforced_with_injected_clock` | PASS(합성). 실제 TLS 연결에서의 IP 고정은 NOT VERIFIED |

## 6. 산출물·운영

| ID | 설계서 | 코드 | 테스트 | 결과 |
|---|---|---|---|---|
| REQ-070 | §10 | `docker-compose.yml`, `docker-compose.prod.yml`, `README.md`, `.env.example`, `app/cli.py`(`recalc`, `reencrypt-secrets`) | 이번 재실행: 자체 프로젝트로 전체 스택 빌드·테스트·E2E(`docs/17`); 운영 override 기동 점검은 Final fix wave 기록(`ffw-prod`); 사전 병합: `b/api/test_cli_reencrypt.py`(5개) | PASS(로컬). HTTPS 운영 배포·운영 DB에서의 키 재암호화 NOT VERIFIED |
| REQ-071 | §10 | `backend/tests`, `frontend/tests`, `frontend/e2e`, `scripts/security-checks.sh` | 전체 실행 결과 `docs/17` §2 | PASS |
| REQ-072 | §10 | `docs/01`~`19` | 문서 검토(자동 테스트 없음) | 작성됨(테스트 대상 아님) |
| REQ-073 | §9 | `docs/17` §5 | — | 작성됨 |

## 7. 후속 단계 · 제외

| ID | 결과 | 사유 |
|---|---|---|
| REQ-080 | DEFERRED | Phase 2: 연속지적도·정비구역 공간정보 어댑터, 정기 동기화 없음. 구역 동기화는 수동·요청 내 동기 실행 |
| REQ-081 | DEFERRED | Phase 3: 동의서 파일 업로드·저장소 없음. `/admin/consent-documents`는 자리표시. 제출·검증 여부만 입력 |
| REQ-082 | DEFERRED | Phase 3(D2): 필지 분할·합병 이력 없음. 소유권 이력(`ownership_history`)만 있음 |
| REQ-083 | DEFERRED | Phase 3: PDF 보고서 없음(화면에서 "준비 중"). xlsx/csv 내보내기만 |
| REQ-090 | N/A | 사용자 지시로 제외. 잔여 코드 삭제 확인: `b/api/test_consent_lifecycle.py::test_withdrawn_column_is_gone`(PASS) |

## 8. 요약

| 결과 | 개수 | ID |
|---|---|---|
| PASS | 38 | REQ-001~008, 012~016, 018~020, 030~036, 039~041, 050~055, 060, 062~064, 070, 071 (일부는 비고에 한계 기재) |
| PASS(코드) + 법적 해석 NOT VERIFIED | 1 | REQ-010 |
| NOT VERIFIED | 1 | REQ-061 |
| PARTIAL | 1 | REQ-038 |
| DEFERRED | 7 | REQ-011, 017, 037, 080~083 |
| N/A | 1 | REQ-090 |
| 문서(테스트 대상 아님) | 2 | REQ-072, 073 |
