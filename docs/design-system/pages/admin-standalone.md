# 단독·건물 소유자/동의 (`/admin/standalone`) — page notes (item L)

(0012) Consent is entered per owner — see `admin-owner-consent.md` (chips 건물/토지, 공유 line, labels).

Same system as the 세대 list (F/G): two tabs — **건물 (호 목록 없음)** and **토지만 있는 필지** (지목 '대' by default,
"도로·공공 필지도 보기" toggle). Filters (소유자 상태, 동의 상태, 용도 / toggle), 지번 search, counts line, table on
≥ 768px and cards below, designed empty states. Ownerless rows: the 동의 select opens the provisional-owner
confirmation (the building's free lots join the same stand-in); 소유자 지정 offers "필지 소유자와 같은 소유자"; road /
국·공유 parcels show the PUBLIC hint. Badges, 이름 확정, 실제 소유자로 바꾸기 and the ADMIN bulk action as in G.

| State | 375 | 1280 |
|---|---|---|
| Empty DB | ![](../screens/admin-standalone-empty-375.png) | ![](../screens/admin-standalone-empty-1280.png) |
| Working (단독주택 with a provisional owner and 동의) | ![](../screens/admin-standalone-working-375.png) | ![](../screens/admin-standalone-working-1280.png) |
