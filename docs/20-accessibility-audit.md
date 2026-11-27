# 20. 접근성 점검 보고서 (item V, 보고 전용)

작성 2026-11-28 · 코드 기준 `3916ba2`(main) · **수정은 적용하지 않았다**(UI는 다른 작업이 바꾸는 중 — 일정은 관리자가 정한다).

## 1. 방법

- 도구: **axe-core 4.10.2**(npm에서 고정 버전을 e2e 컨테이너 안 `/tmp/axe`에만 설치, 저장소·이미지에 추가하지 않음, CDN 미사용) + Playwright 1.65.1(Chromium, compose `e2e` 이미지). `@axe-core/playwright`는 저장소에 없어서 `axe.min.js`를 페이지에 직접 주입했다(`page.evaluate`, CSP 영향 없음).
- 규칙 묶음: `wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa, best-practice`. Next 개발 서버의 `nextjs-portal`(개발 표시기)은 제외.
- 스택: 자체 compose 프로젝트 `opsva`(서브넷 `10.89.93.0/24`), e2e 프로필(`backend-e2e`·`frontend-e2e`·`e2e-seeder`, DB `opsv_e2e`). **프론트는 e2e 프로필의 `next dev`**(운영 빌드 아님 — 마크업은 같지만 개발 전용 요소가 있음). 끝난 뒤 `down -v`.
- 상태 두 가지: **빈 DB**(seeder `clear`) / **시드 상태**(`seed` + `seed-land` + `seed-gis`: 테스트빌라·소유자 A/B/C·3×3 지도 필지·승인된 시험 정책). 시드 내용이 실제로 화면에 나왔는지 확인함(세대 탭 "테스트빌라", 소유자 관리 "지도소유자" = true).
- 화면(상태마다 16회, 총 32회): 공개 대시보드 `/`(375·768·1280), `/admin/login`(375·1280), 종합 대시보드 `/admin`(1280·375), 세대·건물 소유자/동의 3탭(`/admin/units?tab=units|buildings|land`), 동의 대상자 관리 `/admin/consents`, 소유자 관리 `/admin/owners`, 시스템 설정 `/admin/settings`(그리고 **목표 동의율 대화상자를 연 상태**), 공공데이터 연계 `/admin/public-data`, 데이터 검증 `/admin/validation`(관리자 화면은 1280, SUPER_ADMIN으로 로그인).
- axe가 보지 못하는 것 보충(Playwright 스크립트): 320 CSS px 리플로(WCAG 1.4.10), Tab 25회 동안 포커스 표시(2.4.7), 대화상자 포커스 이동·가둠·복귀(2.4.3, 2.1.2).
- **양성 대조**: 공개 화면에 저대비 문단과 레이블 없는 입력을 넣고 같은 하네스로 실행 → `color-contrast:#ctl-contrast`, `label:#ctl-label` 검출. 하네스가 위반을 실제로 잡는다.

## 2. 결과 요약

| 등급 | 건수 | 항목 |
|---|---|---|
| critical | 0 | — |
| serious | 1 | A11Y-1 대화상자를 닫으면 포커스가 `<body>`로 사라짐 |
| moderate | 2 | A11Y-2 320px 리플로에서 목록 검색 폼이 가로로 넘침, A11Y-3 공공데이터 연계 제목 단계 건너뜀(h1→h3) |
| minor / 검토 | 2 | A11Y-4 대화상자 열림 시 `aria-hidden-focus` "검토 필요"(실제 포커스 탈출 없음), A11Y-5 `/admin/consents` 320px에서 1px 넘침 |

axe 자동 위반은 32회 실행 중 **`heading-order` 1건(공공데이터 연계, 두 상태 모두)뿐**이었다. 색 대비·레이블·랜드마크·`lang`·이름 없는 버튼·대상 크기(`target-size`, 2.5.8) 위반 없음. 나머지 두 건(A11Y-1, A11Y-2)은 보충 스크립트로 찾았다.

원문(요약 출력):

```
[empty] 공개 대시보드 / @375x812: 0 violation rules ()        … (@768x1024, @1280x900 동일)
[empty] /admin/login @375x812: 0 violation rules ()            … (@1280x900 동일)
[empty] admin 종합 대시보드 @1280x900: 0 violation rules ()
[empty] 세대·건물 소유자/동의 — 세대(units)/건물(buildings)/토지(land) @1280x900: 0 violation rules ()
[empty] 동의 대상자 관리 / 소유자 관리 / 시스템 설정 / 데이터 검증 @1280x900: 0 violation rules ()
[empty] 공공데이터 연계 @1280x900: 1 violation rules (heading-order:moderatex1)
[empty] admin 종합 대시보드 @375x812: 0 violation rules ()
[empty] 시스템 설정 + 목표 동의율 대화상자 열림 @1280x900: 0 violation rules ()
[seeded] … 위와 같은 16회, 같은 결과 (공공데이터 연계 heading-order:moderatex1 만)
A11Y_EXIT=0

positive control violations: ["color-contrast:#ctl-contrast","label:#ctl-label"]
reflow 320 /admin/units?tab=units: scrollWidth=342 clientWidth=320 OVERFLOW ["div.flex.flex-wrap.items-end right=342","form.flex.items-end.gap-2 right=342","button.inline-flex.items-center.justify-center right=342"]
reflow 320 /admin/units?tab=buildings|land, /admin/owners: 같은 342/320 OVERFLOW
reflow 320 /admin/consents: scrollWidth=321 clientWidth=320 ok(1px)
reflow 320 /, /admin, /admin/settings, /admin/public-data, /admin/validation: 320/320 ok
focus /admin: 25 stops, without outline/box-shadow: none
focus /admin/settings: 24 stops, without outline/box-shadow: ["nextjs-portal \"\""]   (개발 서버 표시기만)
focus /: 19 stops, without outline/box-shadow: ["nextjs-portal \"\"" x6]               (개발 서버 표시기만)
[empty]  dialog focus: trigger=button text="설정하기" | on open=select#_r_e_-src | after Escape=body | after cancel=body
[seeded] dialog focus: trigger=button text="목표 동의율 수정" | on open=select#_r_e_-src | after Escape=body | after cancel=body
dialog: name="목표 동의율 수정" focusInsideOnOpen=true tabEscapes(40 tabs)=0 escCloses=true
[empty|seeded] overflow 320 /admin/units?tab=units: [{"right":342,"role":"search","controls":["input[지번, 건물명, 동·호 검색] w=256 right=272","button[검색] w=62 right=342"]}]
[empty|seeded] overflow 320 /admin/owners: [{"right":342,"role":"search","controls":["input[표시명 또는 기관 ID] w=256 right=272","button[검색] w=62 right=342"]}]
```

## 3. 발견 사항 (등급순)

### A11Y-1 (serious) 목표 동의율 대화상자를 닫으면 포커스가 사라짐 — WCAG 2.4.3 포커스 순서

- 위치: `/admin/settings` → 목표 동의율 카드 `[data-testid="target-card"]`의 "설정하기"/"목표 동의율 수정" 버튼 → `role="dialog"`(이름 "목표 동의율 설정/수정").
- 관찰: 열면 포커스가 대화상자 안 첫 컨트롤(`select#…-src`)로 이동하고, Tab 40회 동안 밖으로 나가지 않으며(가둠 정상), Escape로 닫힌다. 그러나 **Escape나 "취소"로 닫은 뒤 포커스가 트리거 버튼이 아니라 `<body>`**에 있다(두 상태 모두). 키보드·화면낭독기 사용자는 페이지 맨 앞부터 다시 이동해야 한다.
- 원인(추정): `components/admin/TargetRateCard.tsx`가 대화상자를 조건부로 렌더링하고(`{dialog && <TargetRateDialog … />}`), `TargetRateDialog`는 `<Dialog open …>`만 쓰며 Radix `DialogTrigger`를 쓰지 않는다 → Radix가 돌아갈 트리거를 모른다.
- 권장 수정: 트리거 버튼 ref를 보관해 닫힐 때 `DialogContent`의 `onCloseAutoFocus={(e) => { e.preventDefault(); triggerRef.current?.focus(); }}`로 되돌린다(또는 `Dialog`를 항상 렌더링하고 `open` 상태 + `DialogTrigger asChild` 사용). 저장 후 닫힐 때는 카드의 결과 문구(또는 카드 제목)로 포커스를 옮긴다. 같은 패턴을 쓰는 다른 대화상자(조건부 렌더링 + `open` 고정)도 함께 점검한다 — 이번에는 이 대화상자만 시험했다.

### A11Y-2 (moderate) 320 CSS px에서 목록 검색 폼이 22px 넘쳐 가로 스크롤 — WCAG 1.4.10 리플로

- 위치: `/admin/units`(세대·건물·토지 3탭), `/admin/owners`. 요소: `form[role="search"]`(입력 `w-64` = 256px + "검색" 버튼 62px) — `components/admin/list-controls.tsx` 84행 근처. 문서 폭 342px / 화면 320px.
- 영향: 400% 확대(1280px 화면) 또는 좁은 휴대폰에서 페이지 전체가 가로로 스크롤되고 "검색" 버튼이 화면 밖에 걸친다. 관리자 화면이라 모바일 사용 빈도는 낮지만 확대 사용자는 해당.
- 권장 수정: 입력 `className="w-full sm:w-64"`, 입력을 감싼 `div`에 `min-w-0 flex-1`, 폼에 `w-full sm:w-auto`(또는 `flex-wrap`). 같은 `ListControls`를 쓰는 다른 화면도 함께 고쳐진다.

### A11Y-3 (moderate, axe `heading-order`, best-practice) 공공데이터 연계 제목 단계 건너뜀 — WCAG 1.3.1 관련

- 위치: `/admin/public-data`, `#tile-boundary`(`<h3>01 정비구역 경계</h3>`) — `components/admin/PublicDataView.tsx` 176행. 페이지 `h1 "공공데이터 연계"` 다음에 `h2` 없이 `h3`가 온다(두 상태 모두).
- 영향: 화면낭독기의 제목 탐색에서 구조가 한 단계 비어 보인다. 기능 문제는 아님.
- 권장 수정: 타일 묶음 앞에 시각적으로 숨긴 `h2`("연계 항목")를 두거나, 타일 제목을 `h2`로 올리고 그 아래 제목을 한 단계씩 조정.

### A11Y-4 (minor, 검토 필요) 대화상자 열림 시 `aria-hidden-focus` "incomplete"

- 위치: 대화상자가 열린 `/admin/settings`. axe가 배경의 `aside`, 건너뛰기 링크 `a[href="#main"]`, Radix 포커스 가드 `span[data-radix-focus-guard]`가 `aria-hidden="true"`인데 포커스 가능한 요소를 포함한다고 "검토 필요"(위반 아님)로 보고(8~9개).
- 확인: Tab 40회 동안 포커스가 대화상자 밖으로 한 번도 나가지 않았다(`tabEscapes=0`) — Radix가 포커스를 가두므로 실제 문제는 아님. 조치 불필요. 더 엄격히 하려면 배경에 `inert`를 쓰는 최신 Radix로 올릴 때 자연히 해결.

### A11Y-5 (minor) `/admin/consents` 320px에서 1px 넘침

- `scrollWidth=321 / clientWidth=320`. 반올림 수준. A11Y-2를 고칠 때 같은 화면에서 다시 측정.

## 4. 확인한 좋은 점

- 모든 화면에 `lang="ko"`, 고유한 `<title>`, 건너뛰기 링크("본문으로 건너뛰기"), 랜드마크.
- 관리자 화면 Tab 이동 25회 동안 포커스 표시가 없는 요소 없음(개발 서버 표시기 제외).
- 공개 대시보드 375/768/1280과 320px 리플로 통과, 색 대비 위반 없음(빈 상태·시드 상태 모두).
- 대화상자: 열면 포커스 이동, 가둠, Escape 닫기 정상(복귀만 문제 — A11Y-1).

## 5. 점검하지 않은 것 (한계)

- **운영 빌드에서는 실행하지 않았다**(e2e 프로필은 `next dev`). 마크업은 같지만 최종 확인은 운영 빌드로 다시 하는 것이 좋다.
- 실제 화면낭독기(NVDA·VoiceOver·TalkBack) 청취 시험, 텍스트 간격(1.4.12), 200% 글자 확대만(브라우저 글꼴 설정), 고대비 모드, 움직임 줄이기.
- 지도 화면 `/admin/map`, 동의서 관리·통계·가져오기·변경 이력 화면, 오류·검증 메시지 흐름(3.3.x), 세션 만료(60분) 경고 여부(2.2.1).
- axe 자동 검사는 WCAG 성공 기준의 일부만 판정한다. "위반 0"은 적합 판정이 아니다.

## 6. 재실행 방법 (저장소에 추가한 파일 없음)

자체 compose 프로젝트로 e2e 프로필을 띄우고(`APP_SUBNET`·`FRONTEND_IP`·`FRONTEND_E2E_IP`를 다른 스택과 다르게), Playwright 컨테이너에서 `npm i --prefix /tmp/axe axe-core@4.10.2` 후 스크립트를 `/work/node_modules/.a11y/`(컨테이너의 node_modules 볼륨)로 복사해 `node`로 실행했다. 스크립트 내용은 이 문서 §1의 절차와 같다(페이지 이동 → `networkidle` + 1.2초 → `axe.run`). 저장소에 넣으려면 `@axe-core/playwright`를 devDependency로 추가해 `e2e/a11y.spec.ts`로 만드는 것을 권장한다(관리자 결정).
