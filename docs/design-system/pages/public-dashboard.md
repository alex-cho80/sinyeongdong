# Public Dashboard (`/`) — page rules (overrides MASTER.md)

Implemented 2026-11-27 (item H). Source: `frontend/components/public/*`. Data rules are unchanged
(two rates, 산정 불가 never 0%, 공식 badge only with a number, small-cell "5 미만", 미확인 ≠ 비동의,
보류 ≠ 미확인, 공유자 동의 확인 중 cell, 세대수/가구수 "—" + "n건 미확인", provisional reasons,
data-source banner, 30 s polling, no new data).

## (2026-12-02) '자세한 현황 보기' removed — supersedes every mention below

User decision 2026-12-02: the native `<details>` **자세한 현황 보기** section (per-population composition cards,
KPI / 대상 규모 cards incl. 건축물대장 기준 세대수/가구수 and 전유부(호) 수, the two trend charts) is no longer on the
public page (`/` and the GitHub Pages export). The page is now header + one hero (건물 동의율 / 토지 동의율) only;
the page has no interactive control (no summary, no button). The admin dashboard is unchanged. The components
(`KpiCards`, `TrendChart`, `ConsentComposition`) and their unit tests stay in the codebase. The screenshots below
were not regenerated and still show the section.

## Layout (mobile-first reading order)

1. **Header** — eyebrow "주거환경개선지구 해제 동의현황", h1 = the zone name (`NEXT_PUBLIC_SITE_TITLE`, unchanged),
   (2026-12-07 user decision: the "링크로만 공개되는 현황 · 주민 조회 전용" line was removed), and 산정 기준일 / 마지막 갱신 (minute precision, KST).
2. **Hero** (lg: 3/5 + 2/5) — *의사 확인 기준 동의율* as the headline figure (text-6xl/7xl) with a thick
   progress bar; the **동의 기준 marker** only when the API returns a policy target and the result is
   not UNAVAILABLE (never hard-coded). Under it the **composition**: a segmented bar (only when every
   cell is a number and there is a target; a suppressed cell makes shares unknowable) and the legend
   cards (count + share). Next to it the *공식(잠정) 동의율* card with a 잠정 / 공식 / 미확정 chip, the
   reason in plain Korean, the provisional reasons list and the target ratio.
3. **KPI row** — 전체 동의 대상, 추가 필요 동의, 전체 필지, 전체 건축물, **건축물대장 기준 세대수 / 가구수** (ⓘ "대장에 0 또는 빈 값인 단독주택이 있어 실제 세대수와 다를 수 있습니다", 0으로 적힌 건축물 수), **전유부(호) 수** ("호 목록을 가져온 건축물 n개 기준 · 주거용이 아닌 호가 포함될 수 있음"; 없으면 —) — (I), never shown as the actual 세대수 (2 / 3 / 4 columns).
4. **Trend** (ECharts line, sr-only table) and **건축물 유형별** (bars, suppressed buckets labelled, sr-only table).
5. **현황 읽는 법** — four plain-language points + "산정 기준 보기" (basis note).
6. Footer — 조회 전용 · 개인정보 비공개.

States: loading skeletons in the final layout; **empty DB** → "아직 집계할 자료가 없습니다" panel in the
hero (the legend keeps its real zeros, no bar, no %); **provisional** → 잠정 chip + reasons box;
**official** → 공식 chip + target marker.

## (K) Readability pass — three states for a missing rate (2026-11-28)

A missing rate is never "0%" and never just "산정 불가":
- **아직 자료 없음** — no consent target yet (empty DB) + the empty-state panel.
- **일부 집계 비공개** — a cell below 5 is hidden, so the rate is withheld ("5 미만 구간이 있어 비율을 표시하지
  않습니다."); the visible count stays prominent ("동의 확인 45건"); hidden cells stay "5 미만".
- **산정 불가(검증 전)** — official not computable yet (unverified / list not confirmed).

The 목표 동의 비율 row and the 동의 기준 marker appear only when an approved policy has a target. The two rate
cards sit side by side (balanced height); the composition is its own full-width "동의 현황" card (one legend
row on large screens). Body text 16px (`text-base`, `max-w-prose` in the guide), numerals larger, shorter
definitions on the cards; the explanations live in "현황 읽는 법". Admin: only the 정책 승인 reason says
"목표 비율은 시스템 설정 → 동의 정책에서 입력".

## (M) One hero: 달성 동의율 + 목표 동의율 — supersedes the layout above

Design pass with `ui-ux-pro-max` (`--domain chart "progress toward goal bullet gauge target"` → *Bullet chart*:
one bar + a dark target marker, value labelled beside it; `--domain ux` → progress indicator, 44px touch targets,
mobile-first). Source: `components/public/ConsentHero.tsx`, `PublicDashboard.tsx`.

1. **Header, source banner, 산정 기준일/마지막 갱신** — unchanged.
2. **Hero** (one card, top accent border; md+: 달성 left, 목표 right with a divider; mobile: stacked)
   - **달성 동의율** (h2) → big numeral (text-6xl/7xl, tabular) + basis line: `의사 확인 기준 · 잠정` while
     PROVISIONAL; `공식 동의율 · 의사 확인 기준 n%` only when OFFICIAL **with** a number; an OFFICIAL result whose
     official rate is withheld shows the 의사 확인 기준 figure labelled `의사 확인 기준` + "공식 동의율은 일부 집계
     비공개로 표시하지 않습니다". The provisional 공식(잠정) number is no longer shown anywhere.
   - **목표 동의율** (h2) → `4분의 3 이상` (text-4xl/5xl) + `75% · 승인된 정책 기준` — only from the API's `target`
     (the approved policy; never hard-coded, shown in any status). Without one: a quiet one-line
     `ⓘ 목표 동의율은 정책 승인 후 표시됩니다` at the foot of the hero (not a data row, no heading).
   - **One thick bar** (h-6, the 달성 fill) with the **목표 marker** (3px navy line, label `목표 75%`, kept inside
     the card at either end) only with a target. `role=progressbar`, `aria-valuetext="61.2%, 목표 75%"`.
   - **Verdict line**: OFFICIAL with a number → `목표까지 13.8%p` (+ `추가 동의 37건 필요` from `additional_needed`)
     or `목표 동의율에 도달했습니다 (공식)` (additional_needed 0, else the op: GTE ≥ / GT >; GT equality is "0.1%p 미만").
     PROVISIONAL with a target → "잠정 수치라 목표 도달 여부는 판단하지 않습니다" — never 달성/미달 for provisional numbers.
   - **Missing rate** keeps the three (K) headlines (`아직 자료 없음` + empty panel, `일부 집계 비공개` + reason +
     `동의 확인 45건`, `산정 불가(검증 전)`), no bar. With `PUBLIC_RATE_BAND_ENABLED` the withheld state adds a
     soft box `45% 이상 · 의사 확인 기준` + "가려진 집계를 가장 크게 잡아 계산한 최솟값입니다. 정확한 비율이 아닙니다."
   - 공식 동의율이 아닌 이유 (amber box) stays in the hero while PROVISIONAL.
3. **자세한 현황 보기** — a native `<details>` (keyboard/AT support without a JS button; the summary is ≥48px,
   full width, chevron rotates with `motion-reduce:transition-none`, global focus ring). Inside, unchanged:
   동의 현황 composition, KPI cards (incl. 건축물대장 기준 세대수/가구수, 전유부(호) 수), trend, 건축물 유형별,
   현황 읽는 법 (+ the `‘n% 이상’` point only while a band is shown). **Collapsed below 1024px, open from 1024px**
   (UX call: on a phone the hero answers "how far are we?" in one screen; on a desktop the committee reads the
   detail anyway and the hero still leads). The reader's toggle survives the 30 s polls (component state).
   ECharts resize when opened (ResizeObserver).

Checks kept: contrast (navy/ink/muted on white/#F8FAFC ≥ 4.5:1; marker navy on slate-200 ≥ 3:1), 44px targets,
375/768/1280 without horizontal scroll (asserted), no external requests, Pretendard self-hosted, reduced motion.

## Checks

- Text contrast >= 4.5:1 (ink 19.3, muted 7.2, accent 5.7 on #F8FAFC); segments >= 3:1 non-text.
- 44px targets (the only control is now the "자세한 현황 보기" summary, min-h-12; "산정 기준 보기" was removed with
  현황 읽는 법); visible focus ring (global).
- 375 / 768 / 1280: no horizontal scroll (asserted in `e2e/public-screens.spec.ts` and `e2e/public.spec.ts`).
- No external requests (fonts self-hosted; e2e "makes no third-party requests").

## Screens (light theme, Playwright, `SCREENSHOTS=1 npx playwright test e2e/public-screens.spec.ts`)

| State | 375 | 768 | 1280 |
|---|---|---|---|
| Empty DB (seeder clear) | ![](../screens/public-empty-375.png) | ![](../screens/public-empty-768.png) | ![](../screens/public-empty-1280.png) |
| Provisional, synthetic MOCK seed (`e2e/seed_public_mock.py`) | ![](../screens/public-provisional-375.png) | ![](../screens/public-provisional-768.png) | ![](../screens/public-provisional-1280.png) |
| Suppressed — the user's case (동의 45, 비동의/보류 5 미만, 미확인 0), synthetic | ![](../screens/public-suppressed-375.png) | ![](../screens/public-suppressed-768.png) | ![](../screens/public-suppressed-1280.png) |
| (M) Suppressed + band flag (`intent_rate_band` 45), synthetic | ![](../screens/public-suppressed-band-375.png) | ![](../screens/public-suppressed-band-768.png) | ![](../screens/public-suppressed-band-1280.png) |
| (M) Official with the approved target 4분의 3 이상, synthetic (page.route) | ![](../screens/public-official-target-375.png) | ![](../screens/public-official-target-768.png) | ![](../screens/public-official-target-1280.png) |
| (M) No approved target, provisional with numbers, synthetic (page.route) | ![](../screens/public-no-target-375.png) | ![](../screens/public-no-target-768.png) | ![](../screens/public-no-target-1280.png) |

(M) shots are of the first load: 375/768 show the details collapsed, 1280 open. The provisional row now carries
the seed's synthetic approved 3/4 target (marker, no verdict).

## (0012) Two rates in one hero — supersedes the hero/screens above

Contract: `two-rates-api.md` §5 (`building` / `land` blocks, no combined rate). Design pass with `ui-ux-pro-max`
(`--domain chart "comparison two metrics side by side progress toward goal target marker"` → *Bullet chart*,
target = dark 3px marker, value labelled beside it; `--domain chart "two series line chart trend"` → distinct
carriers per series, so the two trends stay **two small charts** with their own sr-only tables;
`--domain ux` → mobile-first, stack on small screens, 44px targets). Source: `components/public/ConsentHero.tsx`
(`ConsentHero` + `RateColumn`), `PublicDashboard.tsx`.

1. **Hero = one card** (top accent border) titled `동의율 현황` (h2). (2026-12-07 user decision: the sub-line "건물과 토지는 따로 계산합니다 (합치지 않음)" was removed.)
   Inside, two columns (`md:grid-cols-2`, vertical divider; **stacked below 768px, 건물 first**):
   `건물 동의율` (h3, "건물·호 소유자 기준") and `토지 동의율` (h3, "토지 소유자 수 기준"). Each column:
   - **chip** 잠정 / 공식 / 미확정 — 공식 only when the official rate is a number (OFFICIAL with a withheld rate: no chip);
   - **달성 동의율** numeral (text-5xl/6xl) + basis line (`의사 확인 기준 · 잠정` / `공식 동의율 · 의사 확인 기준 n%`);
   - **목표 동의율** beside it as a **percent only** (`75%`, `약 66.7%`) + "승인된 정책 기준", only with that
     population's approved `target`; without one the foot line `ⓘ 목표 동의율은 정책 승인 후 표시됩니다` (건물) /
     `ⓘ 토지 목표 동의율은 정책에서 정해지면 표시됩니다` (토지);
   - **thick bar** (h-6) with the target marker (`목표 30%`) only with a target; aria-valuetext keeps 이상/초과;
   - **verdict** only for an OFFICIAL figure with a target: `목표까지 13.8%p` (+ `추가 동의 37건 필요`) or
     `목표 도달 (공식)`; otherwise the explicit **no-verdict line** (`data-testid="no-verdict"`): 잠정 수치라… /
     공식 동의율이 비공개라… / 목표가 정해지지 않아… / 동의율이 없어… (the empty state shows its panel instead);
   - missing rate = the three (K) headlines per column (`아직 자료 없음` + panel, `일부 집계 비공개` + reason +
     `동의 확인 n건` (+ band box when enabled), `산정 불가(검증 전)`); hiding is per population;
   - `공식 동의율이 아닌 이유` (amber) per column with that block's own `provisional_reasons`.
2. **자세한 현황 보기** (unchanged disclosure): per-population composition cards (`건물 동의율 동의 현황` /
   `토지 동의율 동의 현황`, basis + `동의 대상 n단위 / n명(단위)`, legend list named per population), KPI cards
   (건물/토지 동의 대상, 건물/토지 추가 필요 동의 + area figures), two trend charts, 건축물 유형별, 현황 읽는 법.
3. **현황 읽는 법** adds: `건물 동의율과 토지 동의율` (따로, 합치지 않음, 목표도 각각), `한 사람의 동의는 두 동의율에
   모두` (건물과 토지를 함께 가진 사람의 동의는 한 번 확인되면 두 동의율에 모두 반영), `토지는 소유자 수 기준`
   (면적 아님; 공유는 공유자 기준을 채워야 동의).

Data rules kept: unknown ≠ 0% (no bar/percent without a number), 미확인 ≠ 비동의, 보류 ≠ 미확인, 공식 badge only
with a number, no verdict for a provisional figure, no personal data, no external requests, Pretendard self-hosted,
contrast ≥ 4.5:1, 44px summary, focus ring, reduced motion. With the dev `PUBLIC_MIN_CELL=1` nothing is hidden;
the suppressed shots use a synthetic `min_cell: 5` response.

### Screens (0012; `SCREENSHOTS=1 npx playwright test e2e/public-screens.spec.ts`; synthetic data)

| State | 375 | 768 | 1280 |
|---|---|---|---|
| Empty DB | ![](../screens/public-empty-375.png) | ![](../screens/public-empty-768.png) | ![](../screens/public-empty-1280.png) |
| MOCK seed (건물 잠정 + 목표 75%, 토지 잠정 목표 없음) | ![](../screens/public-provisional-375.png) | ![](../screens/public-provisional-768.png) | ![](../screens/public-provisional-1280.png) |
| Provisional both, both targets | ![](../screens/public-provisional-both-375.png) | ![](../screens/public-provisional-both-768.png) | ![](../screens/public-provisional-both-1280.png) |
| Official both, both targets | ![](../screens/public-official-both-375.png) | ![](../screens/public-official-both-768.png) | ![](../screens/public-official-both-1280.png) |
| One target missing (건물 공식, 토지 잠정 목표 미설정) | ![](../screens/public-land-target-missing-375.png) | ![](../screens/public-land-target-missing-768.png) | ![](../screens/public-land-target-missing-1280.png) |
| No approved target | ![](../screens/public-no-target-375.png) | ![](../screens/public-no-target-768.png) | ![](../screens/public-no-target-1280.png) |
| Suppressed (건물 block, min_cell 5) | ![](../screens/public-suppressed-375.png) | ![](../screens/public-suppressed-768.png) | ![](../screens/public-suppressed-1280.png) |
| Suppressed + band 45 | ![](../screens/public-suppressed-band-375.png) | ![](../screens/public-suppressed-band-768.png) | ![](../screens/public-suppressed-band-1280.png) |
| (S) 소유자 미지정 → 최소 수치 (건물 137+108, 토지 3+10) | ![](../screens/public-unassigned-lower-bound-375.png) | ![](../screens/public-unassigned-lower-bound-768.png) | ![](../screens/public-unassigned-lower-bound-1280.png) |

`public-official-target-*.png` are pre-0012 shots (one combined rate) kept for history only. The full-basis re-shoot
(2026-11-28, section below) covers every row **including** the MOCK-seed row (`public-provisional-*`, shot after
`seed_public_mock.py`).

## (S) Item S — honest denominator, no reasons box

- Each rate column: the 잠정 chip stays; the '공식 동의율이 아닌 이유' box and the "잠정 수치라 목표 도달 여부는 판단하지
  않습니다 …" paragraph are gone (the reasons are on the admin dashboard only). The no-verdict line remains only for
  "목표가 정해지지 않아 …", an OFFICIAL figure withheld, or no figure.
- While some in-scope assets have no owner (`unassigned_assets > 0`, PROVISIONAL) the big 달성 동의율 is the lower bound
  `rate_all`, captioned "소유자 미지정 n곳은 각각 미확인 1명으로 계산한 최소 수치", with the owner-known figure as the
  second line "소유자가 확인된 m곳 기준 x%" (`docs/09` §0.2 Ruling S-1). The bar follows the headline. No owner-known
  unit at all → '산정 불가' + "소유자 미지정 n곳 · 소유자가 확인된 곳이 아직 없습니다". 현황 읽는 법 gains
  "소유자 미지정과 최소 수치".
- (later, user decision) the caption and the second line were removed from the public hero (4081c05).

## (S, full basis) One population everywhere; hero and guide removals — supersedes the sections above

User decisions (2026-11-28). Source: `lib/public.ts` (`fullBasisCounts`, `populationFigures`, `lowerBoundRate`,
`formatShare`), `components/public/{ConsentHero,PublicDashboard,KpiCards,ConsentComposition,TrendChart}.tsx`.

- **Full basis.** Whenever the headline is the lower bound (PROVISIONAL, `unassigned_assets` a known number > 0 and
  `rate_all` sent), every population figure on the page uses the same population: the details composition (bar,
  counts, percentages, aria text) and the KPI cards `건물 동의 대상` / `토지 동의 대상` show units + unassigned (e.g.
  245 / 11), and **미확인 = owner-known 미확인 + unassigned** (e.g. 1 + 108 = 109). The unassigned part appears only
  inside 미확인 — no explanatory line on the public page. OFFICIAL, `unassigned_assets` 0 / null, a hidden `{lt}`
  count or a withheld `rate_all` → the owner-known figures as before (with the existing "소유자 미지정 n 미만 곳은 포함하지
  않음" note when the count is hidden). `추가 필요 동의` stays `—` while not OFFICIAL.
- **Shares** are rounded **each on its own**, half up, to one decimal — the headline's rounding, so 동의's share always
  equals the headline and each number is one division away. The four shown shares add up to 100.0 within rounding
  (at most ±0.2), e.g. 47.3 + 6.5 + 1.6 + 44.5 = 99.9. A non-zero count whose share would round to 0.0 shows
  `0.1% 미만`; a real 0 count shows no share (public) / `0.0%` (admin table); no share over a zero or unknown total.
- **Hero removals:** no "승인된 정책 기준" under the 목표 percent; no basis line under the 달성 numeral
  (`의사 확인 기준 · 잠정`, and for OFFICIAL nothing extra either). The basis survives only in the progress bar's
  accessible name (`건물 동의율 — 의사 확인 기준 · 잠정` / `— 공식 동의율`); the 잠정/공식/미확정 chip is unchanged.
  Visible words that still say "의사 확인 기준": only the trend titles/subtitle inside 자세한 현황 보기 (the hero says
  `달성 동의율` + the chip).
- **현황 읽는 법 removed** (the whole card incl. "산정 기준 보기"). The API's `basis_note` is still sent but no longer
  rendered; nothing else on the page referenced it. The details summary line no longer lists "읽는 법".
- **Trend** (`trend[] = {date, rate, basis}`, `two-rates-api.md` §6b): the line is the full-basis `rate_all` series
  (filled markers); days computed before item S (`basis: "OWNER_KNOWN"`) are **hollow grey markers, never joined to
  the line**, with a visible legend `의사 확인 기준 동의율` / `이전 방식(소유자 확인된 곳 기준)` (only when such days
  exist). The sr-only table lists 날짜 · 동의율 · 기준. A single point still renders (marker + one-row table); no
  points → the existing "추이를 표시할 수 없습니다" text.

| State (full-basis re-shoot) | 375 | 768 | 1280 |
|---|---|---|---|
| (S) 소유자 미지정, full basis + marked trend (건물 137+108, 토지 3+8) | ![](../screens/public-unassigned-lower-bound-375.png) | ![](../screens/public-unassigned-lower-bound-768.png) | ![](../screens/public-unassigned-lower-bound-1280.png) |
| Provisional, MOCK seed (seed snapshots carry `rate_all`) | ![](../screens/public-provisional-375.png) | ![](../screens/public-provisional-768.png) | ![](../screens/public-provisional-1280.png) |
| Empty / official-both / suppressed / suppressed-band / no-target / land-target-missing | see the 0012 table above (all re-shot) | | |


## 2026-12-07 additions (user decisions)

- One left-aligned line below the hero card: `※ 동의율 산정 근거: 건축물대장 · 토지대장 · 국토교통부 국가중점데이터 · 주소 API · 국가법령정보센터` (`data-testid="basis-note"`).
- Removed: the hero sub-line "건물과 토지는 따로 계산합니다 (합치지 않음)" and the header line "링크로만 공개되는 현황 · 주민 조회 전용".
- Second line directly below it, same style: `※ 본 동의율은 참고용 자료이며, 산정 방식에 따라 달라질 수 있음` (`data-testid="reference-note"`).
## (0017) 건물 동의율 1차 / 2차 목표 — two markers on the building bar

Contract: `building.interim_target` (`{num, den, op}` or null, next to `target`; `docs/09` §0.4). Only the 건물 column
ever has it; 토지 is unchanged. Values come from the approved policy only (the user's request is 1차 51%, 2차 75%).

- **Bar**: two markers. The interim one (2px, `pub-navy/70`) is labelled **above** the bar (`1차 51%`), the final one
  (the existing 3px navy line) **below** it (`2차 75%`), so the labels never overlap however close the two targets are;
  each label keeps the existing edge rule (right-aligned past 80%, left-aligned under 20%) so nothing leaves the card at
  375px. The bar gets extra top space (`mt-9`) only with an interim target. `aria-valuetext`:
  `44.4%, 1차 목표 51% 이상, 2차 목표 75% 이상`.
- **목표 block** (right of the figure; wraps under it on narrow screens): `1차 목표 51% · 2차 목표 75%` in one line
  (text-xl/2xl instead of the single target's text-3xl). `target-percent-BUILDING` now holds `2차 목표 75%`;
  `target-interim-percent-BUILDING` the 1차 part.
- **Verdict**: unchanged rule (OFFICIAL with a number only) and still against the final target, prefixed `2차`
  (`2차 목표까지 13.8%p`). The public page never shows an interim verdict (the API does not send one).
- **No interim target** (null, absent in an older snapshot/Pages file, or not below the final one): exactly the old
  hero — one marker `목표 75%`, the block `75%`.
- Admin dashboard card (`RateBar` `interimTarget`/`interimLabel`): the same two markers (`1차 51%` above, `2차 75%`
  below); the verdict line names both targets while 잠정 and gives both verdicts for an OFFICIAL result.
- Checked: Vitest `tests/interim-target.test.tsx`; e2e `public.spec.ts` "(0017) two building targets" at 375/768/1280
  (labels inside the viewport, not overlapping, no horizontal scroll). Screenshots were not re-shot (user instruction).

- (2026-12-07 user decision) Two building targets: the gauge labels read `1차 목표: 51%` (above the bar) and `2차 목표: 75%` (below), **red + bold** (`text-red-600`, `font-bold`); the large right-hand 목표 block is NOT shown when an interim target exists (it only repeated the gauge). Single-target hero (land, or building without an interim target) is unchanged. The admin dashboard RateBar keeps its own labels.
