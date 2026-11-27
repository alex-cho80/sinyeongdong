# 04. 공공데이터 API 조사 (주소 · 건축물대장 · 토지대장)

- 조사일: 2026-11-26 (Task 9B Step 1)
- 원칙: 공식 페이지(공공데이터포털 데이터셋 상세 + 그 페이지에 내장된 공식 Swagger, 제공기관 개발자센터, 국가법령정보 훈령)에서 직접 읽은 내용만 기록한다. 기억·블로그·GitHub 자료는 사용하지 않았다(검색 중 본 제3자 자료는 아래 "미검증" 항목에서만 언급).
- **실데이터 미검증**: 실제 인증키가 없어 정상 응답(데이터가 있는 응답)은 한 번도 받아 보지 않았다. 아래 "실측"은 키 없이/임의 키로 호출해 받은 **오류 응답의 형태**만이다. 관리자 화면에 실제 키가 입력되면 각 서비스의 "연결 테스트"로 확인하고 결과를 `docs/17-verification-report.md`에 기록해야 한다.

## 요약

| 구분 | 서비스 | 검증 상태 | 시스템 반영 |
|---|---|---|---|
| 주소 | 행정안전부 주소기반산업지원서비스 도로명주소 검색 API (`addrLinkApi.do`) | 요청·응답·오류코드 공식 확인 | `JusoAdapter` (service_kind=ADDRESS) |
| 건축물대장 | 국토교통부_건축HUB_건축물대장정보 서비스 (data.go.kr 15134735) 표제부 `getBrTitleInfo`, 부속지번 `getBrAtchJibunInfo` | 요청·응답 필드·오류코드 공식 확인 (성공 resultCode 값·numOfRows 최대값은 미기재) | `BldHubAdapter` (service_kind=BUILDING_REGISTER) |
| 토지대장 | 국토교통부_토지임야정보(속성정보) (data.go.kr 15123884 → 제공형태 LINK, V-World 국가중점데이터 API `ladfrlList`) | 요청·응답 필드·오류코드 공식 확인 (정상 응답의 JSON 감싸기 구조는 미기재) | `LandRegisterAdapter` (service_kind=LAND_REGISTER) |
| (제외) | 국토교통부_토지임야정보(공유지분) data.go.kr 15123969 | 공식 설명상 "소유자 및 지분" 제공 → 개인정보 | 사용하지 않음 |

세 서비스 모두 공식 문서상 **https** 엔드포인트가 있고, 키 없이 호출한 https 요청에 서버가 정상적으로 (오류) 응답하는 것을 확인했다. 따라서 `safe_get`(https/443 전용)을 완화할 필요가 없다.

---

## 1. 주소 — 도로명주소 검색 API

- 공식 명칭: 도로명주소 검색 API (주소기반산업지원서비스 > 검색API)
- 제공: 행정안전부 / 주소기반산업지원서비스 (business.juso.go.kr)
- 명세 출처: https://business.juso.go.kr/ 의 "도로명주소 검색 API" 개발자 안내 화면(SPA). 화면 내용은 공식 사이트가 내려주는 번들 `https://business.juso.go.kr/assets/jstRoadNmAddrApiSearch-3418888a.js`, 예제 코드 `https://business.juso.go.kr/assets/codeBlockZip-ecca7ea4.js` 에서 읽었다.
- 엔드포인트(공식 표기): `https://business.juso.go.kr/addrlink/addrLinkApi.do` (GET/POST, xml/json). JSONP용 `addrLinkApiJsonp.do`는 사용하지 않음. 안내문: "(※ JAVA 1.6이상버전, TLS1.2 사용가능 이외 환경 http:// 사용)" → 우리는 https 사용.
- 인증: 요청변수 `confmKey` (신청 시 발급받은 승인키). 오류 E0001 설명에 "검색API 승인키 사용불가"가 있어 **검색 API용 승인키**가 필요하다.
- 요청변수 (공식 표):

| 변수 | 타입 | 필수 | 기본값 | 설명 |
|---|---|---|---|---|
| confmKey | String | Y | - | 승인키 |
| currentPage | Integer | Y | 1 | 현재 페이지 번호 |
| countPerPage | Integer | Y | 10 | 페이지당 출력할 결과 Row 수 |
| keyword | String | Y | - | 주소 검색어 |
| resultType | String | N | xml | xml, json |
| hstryYn | String | N | N | 변동된 주소정보 포함 여부 |
| firstSort | String | N | none | none / road / location |
| addInfoYn | String | N | N | hstryYn, relJibun, hemdNm 추가 제공 여부 |

- 응답(JSON): 공식 예제 코드가 `jsonStr.results.common.errorCode`, `jsonStr.results.juso` 로 접근한다.
  - common: `totalCount`(String), `currentPage`, `countPerPage`, `errorCode`, `errorMessage`
  - juso[]: `roadAddr`(전체 도로명주소), `roadAddrPart1`, `roadAddrPart2`, `jibunAddr`(지번주소), `engAddr`, `zipNo`, `admCd`(행정구역코드), `rnMgtSn`(도로명코드), `bdMgtSn`(건물관리번호), `detBdNmList`, `bdNm`(건물명), `bdKdcd`(공동주택여부 1/0), `siNm`, `sggNm`, `emdNm`, `liNm`, `rn`, `udrtYn`, `buldMnnm`, `buldSlno`, `mtYn`(산여부 0:대지, 1:산), `lnbrMnnm`(지번본번), `lnbrSlno`, `emdNo`, (addInfoYn=Y) `hstryYn`, `relJibun`, `hemdNm`
  - 주의: 공식 표에는 지번본번이 `InbrMnnm`(대문자 I)로 오타 표기되어 있고, 공식 예제 코드는 `lnbrMnnm`을 사용한다 → 어댑터는 `lnbrMnnm`을 읽는다. 공식 표의 `lnbrSlno` 설명("읍면동일련번호")은 이름과 맞지 않아, 어댑터는 이 값을 PNU 대조에 사용하지 않는다(아래 매칭 규칙 참조).
- 오류코드 (공식 표): `0` 정상, `-999` 시스템에러, `E0001` 승인되지 않은 KEY, `E0005` 검색어 미입력, `E0006` 주소를 상세히, `E0008` 두 글자 이상, `E0009` 문자+숫자, `E0010` 검색어가 너무 김(한글 40/영숫 80), `E0011` 숫자 10자 초과, `E0012` 특수문자+숫자만, `E0013` SQL 예약어/특수문자(%,=,>,<,[,]), `E0014` 개발승인키 기간 만료, `E0015` 검색 범위 초과(9천건 초과).
- 실측(키 없음, 2026-11-26): `https://business.juso.go.kr/addrlink/addrLinkApi.do?confmKey=INVALIDKEY&...&resultType=json` → HTTP 200, `{"results":{"common":{...,"errorCode":"E0001",...,"totalCount":"0"},"juso":null}}`. 즉 오류도 HTTP 200 + 본문 errorCode로 온다.
- 호출 한도/트래픽: 안내 화면에 수치 없음 → **미기재**. 어댑터는 보수적 기본값(호출 간 최소 0.5초)을 쓴다.
- 비용 / 갱신주기: 안내 화면에 기재 없음 → **미기재**.
- 개인정보: 응답 필드에 소유자 정보 없음 (주소·코드만).
- 시스템 매핑: `AddressDTO(road_address=roadAddr, jibun_address=jibunAddr, building_name=bdNm, building_mgmt_no=bdMgtSn, adm_cd=admCd, mountain=mtYn=="1", main_no=lnbrMnnm)`.
- **건물명 채우기(2026-11-27)**: 대장에 건물명이 없는(빈) 건축물만, 주소 API 결과 중 `bdMgtSn == Building.mgmt_bld_no`가 정확히 같고 이름이 한 가지일 때만 `bdNm`을 넣는다(`name_source=API_ADDRESS`; 관리자 입력 이름은 바꾸지 않음; 검색어는 필지의 지번 주소). **주의 — 식별 체계가 다르다**: `Building.mgmt_bld_no`는 건축HUB `mgmBldrgstPk`(관리건축물대장PK, 예 `11110-100000000`)이고 `bdMgtSn`은 도로명주소 건물관리번호(25자리)다. 공식 문서 어디에도 두 번호의 대응이 없어, 실데이터에서는 이 규칙이 **거의 또는 전혀 일치하지 않을 것으로 예상**된다(동기화 결과 `names.unmatched`로 보임). **필지 기준 규칙(소유자 승인, 2026-11-27)**: 관리번호가 일치하는 결과가 없으면, 빈(관리자 입력이 아닌) 건물명을 다음 두 조건이 **모두** 맞을 때만 채운다 — (a) 그 건축물이 해당 필지에 연결된 **유일한** 건축물이고, (b) 그 필지와 **같은 지번(행정구역코드·산 여부·본번·부번 일치, 이웃 지번 제외)** 의 주소 API 결과에 공백이 아닌 건물명이 **정확히 한 가지**. 이름 없는 결과는 세지 않으며, 서로 다른 이름이 둘 이상이면 비워 둔다(`names.ambiguous`). 이렇게 넣은 이름은 `name_source=API_ADDRESS_LOT`(마이그레이션 0009)로 구분되어 화면에 "API 추정(필지 기준)" 표시가 붙고, 관리자가 수정하면 MANUAL이 된다. 되돌리기: `UPDATE buildings SET name=NULL, name_source=NULL WHERE name_source='API_ADDRESS_LOT'`(0009 downgrade도 같은 일을 한다). 관리자 입력(MANUAL)·대장(REGISTER)·가져오기(IMPORT) 이름은 어느 규칙으로도 덮어쓰지 않는다(빈 이름만 대상). 보고: `names.filled`(= `filled_exact` + `filled_lot`), `filled_exact`(API_ADDRESS), `filled_lot`(API_ADDRESS_LOT), `ambiguous`, `unmatched`, 필지 단위 `lots_searched`(검색한 필지), `lots_with_results`(그 필지 지번의 결과가 있음), `lots_with_one_name`, `lots_with_several_names`. **같은 지번 판정(2026-11-27 실측 버그 수정)**: 실제 `jibunAddr`는 지번 **뒤에 건물명**이 붙는다(예 `서울특별시 종로구 신영동 214-15 부영빌라`, `bdNm 부영빌라`, `bdMgtSn 1111018600102140015024264`). 예전에는 부번을 `jibunAddr` 끝에서 읽어 이름이 붙은 결과(=이름이 있는 필지)만 빠졌다(실행 결과 미일치 99). 이제 ① 본번·부번은 응답 필드 `lnbrMnnm`·`lnbrSlno`, 없으면 `jibunAddr`의 **첫 번째 지번 모양 토큰**(`214-15`, `산3-1`)에서 읽고, ② `bdMgtSn` 앞 19자리(법정동코드10 + 산구분1(1 일반·2 산) + 본번4 + 부번4 — 실측 값과 일치)를 그 결과의 PNU로 보고 **있으면 이것으로** 필지를 맞춘다(`mtYn`과 산 구분이 어긋나면 쓰지 않고 필드 비교로 대체). 이웃 지번 결과는 어느 쪽으로도 맞지 않는다. `bdMgtSn` 앞 19자리 해석은 실측 2건에서 도출(공식 건물관리번호 정의서로는 미확인). **유형 단어 거부(실측: 221-3에 `다세대`가 채워짐)**: `bdNm` 전체(공백 제거)가 `다세대·다세대주택·단독·단독주택·다가구·다가구주택·연립·연립주택·아파트·주택·빌라` 중 하나와 같으면 이름으로 보지 않는다(정확 일치·필지 기준 둘 다, 쓰지 않음; `names.generic_name`으로 세고 미일치에도 포함). 이름 일부에 들어 있는 경우(`신영다세대주택`)는 그대로 쓴다. 구역 동기화의 names 단계와 "건물명 채우기"(재실행) 둘 다 같은 규칙. 시군구코드는 응답 필드가 아니므로 `admCd[:5]`로 만든다(행정구역코드 10자리 = 시도2+시군구3+읍면동3+리2, 아래 §4 근거).
- **PNU 매칭 규칙**: 주소 API는 PNU로 조회하는 API가 아니다. 이미 PNU가 있는 필지의 주소를 채울 때만 쓰며, 검색어는 토지대장/건축물대장에서 받은 지번 위치 문자열이다. 결과 중 `admCd == PNU[0:10]` 이고 `mtYn`이 PNU 대장구분과 일치하고 `lnbrMnnm == int(PNU[11:15])` 인 항목이 **정확히 1건**일 때만 `jibunAddr`을 채택한다(부번 필드 의미가 불명확하므로 부번은 jibunAddr 문자열의 "본번-부번" 끝부분으로 대조). 일치가 없거나 여러 건이면 주소를 채우지 않는다.

## 2. 건축물대장 — 건축HUB 건축물대장정보 서비스

- 공식 명칭: 국토교통부_건축HUB_건축물대장정보 서비스
- 제공: 국토교통부 (관리부서 건축문화경관과)
- 명세 출처: https://www.data.go.kr/data/15134735/openapi.do — 페이지에 내장된 공식 Swagger 2.0 JSON(`swaggerJson`)을 그대로 파싱해 읽었다. (첨부 "OpenAPI활용가이드-_건축HUB_건축물대장_1.0.zip"의 HWP 가이드는 이 환경에서 열 수 없어 읽지 못함 — 아래 미검증 항목 참조.)
- 엔드포인트: Swagger `host = apis.data.go.kr/1613000/BldRgstHubService`, `schemes = ["https","http"]` → `https://apis.data.go.kr/1613000/BldRgstHubService/{operation}`
- 오퍼레이션(공식 operationId): `getBrTitleInfo`(표제부), `getBrBasisOulnInfo`(기본개요), `getBrFlrOulnInfo`(층별개요), `getBrExposPubuseAreaInfo`(전유공용면적), `getBrHsprcInfo`(주택가격), `getBrExposInfo`(전유부), `getBrWclfInfo`(오수정화시설), `getBrRecapTitleInfo`(총괄표제부), `getBrAtchJibunInfo`(부속지번), `getBrJijiguInfo`(지역지구구역). 이 시스템은 `getBrTitleInfo`, `getBrAtchJibunInfo`, `getBrExposPubuseAreaInfo`를 사용.
- **전유공용면적 `getBrExposPubuseAreaInfo`** (2026-11-27, 같은 페이지의 내장 Swagger를 다시 파싱): 요청변수(페이지 표) 필수 `serviceKey`, `sigunguCd`, `bjdongCd` / 선택 `platGbCd`, `bun`, `ji`, `startDate`, `endDate`, `dongNm`(동명칭), `hoNm`(호명칭), `_type`, `numOfRows`, `pageNo`. 응답 item 필드(Swagger): `regstrGbCd`(대장구분코드)/`regstrGbCdNm`, `regstrKindCd`/`regstrKindCdNm`(대장종류), `newPlatPlc`, `bldNm`, `splotNm`, `block`, `lot`, `naRoadCd`, `naBjdongCd`, `naUgrndCd`, `naMainBun`, `naSubBun`, `dongNm`(동명칭), `hoNm`(호명칭), `flrGbCd`/`flrGbCdNm`(층구분), `flrNo`/`flrNoNm`(층번호), `exposPubuseGbCd`/`exposPubuseGbCdNm`(전유공용구분), `mainAtchGbCd`/`Nm`, `strctCd`/`Nm`, `etcStrct`, `mainPurpsCd`/`Nm`, `etcPurps`, `area`(면적㎡), `crtnDay`, `rnum`, `platPlc`, `sigunguCd`, `bjdongCd`, `platGbCd`, `bun`, `ji`, `mgmBldrgstPk`(관리건축물대장PK). **소유자 필드는 없다.** 표제부에도 `regstrGbCd`/`regstrGbCdNm`, `dongNm`, `hoCnt`가 있다.
  - Swagger에는 코드값 표가 없다 → **집합 = `regstrGbCdNm` "집합"(없으면 코드 "2"), 전유 = `exposPubuseGbCdNm` "전유"(없으면 코드 "1")로 판정하며 코드 매핑은 미검증**. 한 호는 여러 행(층별·공용)으로 올 수 있어 전유 행만, `mgmBldrgstPk`(전유부 대장 PK) 단위로 1개 `building_units` 행을 만든다(동·호 텍스트만 저장; 층·면적은 현재 모델에 칸이 없어 저장 안 함).
  - 사용 조건: 표제부가 집합인 필지만 조회한다. 결과가 없는(`items: ""`) 응답은 오류가 아니다. 한 필지에 집합 표제부가 여럿이면 호를 동명칭이 정확히 같은 건축물에만 붙이고, 아니면 "동 미일치"로 센다(추측 없음). 대장 세대수(`hhldCnt`)는 바꾸지 않고 호 수와 다르면 동기화 결과에 보고한다.
  - **실데이터 미검증**(실제 키 없음): 전유/집합 코드값, 한 호의 행 구성, 빈 결과 봉투 모양은 합성 fixture로만 시험.
- 인증: 쿼리 변수 `serviceKey`(필수, "공공데이터포털에서 받은 인증키").
- 요청변수 (getBrTitleInfo, getBrAtchJibunInfo 동일): `serviceKey`(필수), `sigunguCd`(필수, 시군구코드), `bjdongCd`(필수, 법정동코드), `platGbCd`(선택, **대지구분코드 0:대지 1:산 2:블록**), `bun`(선택, 번), `ji`(선택, 지), `startDate`/`endDate`(선택, YYYYMMDD), `_type`(선택, xml/json, 생략 시 xml), `numOfRows`(선택, 리스트수), `pageNo`(선택, 페이지번호). 샘플: sigunguCd=11680, bjdongCd=10300, platGbCd=0, bun=0012, ji=0000.
- 응답: Swagger 응답 스키마 `xml.name = "response"`, `header{resultCode, resultMsg}`, `body{items{item{...}}, numOfRows, pageNo, totalCount}`.
  - getBrTitleInfo item 주요 필드: `mgmBldrgstPk`(관리건축물대장PK), `platPlc`(대지위치), `newPlatPlc`(도로명대지위치), `sigunguCd`, `bjdongCd`, `platGbCd`, `bun`, `ji`, `bldNm`(건물명), `dongNm`(동명칭), `mainAtchGbCdNm`(주부속구분), `regstrKindCdNm`(대장종류), `mainPurpsCdNm`(주용도코드명), `etcPurps`(기타용도), `grndFlrCnt`(지상층수), `ugrndFlrCnt`(지하층수), `totArea`(연면적㎡), `platArea`(대지면적), `archArea`, `hhldCnt`(세대수), `fmlyCnt`(가구수), `hoCnt`(호수), `bylotCnt`(외필지수), `useAprDay`(사용승인일), `crtnDay`(생성일자) 외 다수(구조·지붕·승강기·주차·에너지 등).
  - getBrAtchJibunInfo item: `mgmBldrgstPk`, `platPlc`, `sigunguCd`, `bjdongCd`, `platGbCd`, `bun`, `ji`, `bldNm`, `regstrKindCdNm`, `atchRegstrGbCdNm`(부속대장구분), `atchSigunguCd`, `atchBjdongCd`, `atchPlatGbCd`, `atchBun`, `atchJi`(부속 지번), `atchSplotNm`, `atchBlock`, `atchLot`, `atchEtcJibunNm`, `crtnDay` 등.
- 오류코드 (데이터셋 페이지 "오픈API 에러코드 안내", 공공데이터포털 게이트웨이 공통): `01` APPLICATION_ERROR, `04` HTTP_ERROR, `05` SERVICETIMEOUT_ERROR, `10` INVALID_REQUEST_PARAMETER_ERROR, `12` NO_OPENAPI_SERVICE_ERROR, `20` SERVICE_KEY_IS_NULL / PERMISSION_DENIED / SERVICE_ACCESS_DENIED_ERROR, `22` LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR(일일 허용량 초과), `23` LIMITED_NUMBER_OF_SERVICE_REQUESTS_PER_SECOND_EXCEEDS_ERROR(초당 허용량 초과), `29` BLACKLIST_IP_ACCESS_ERROR, `30` SERVICE_KEY_IS_NOT_REGISTERED_ERROR, `31` DEADLINE_HAS_EXPIRED_ERROR.
- 실측(2026-11-26): 키 없이 https 호출 → HTTP 401 + `{"OpenAPI_ServiceResponse":{"cmmMsgHeader":{"errMsg":"SERVICE_KEY_IS_NULL","returnAuthMsg":"서비스 접근거부","returnReasonCode":"20"}}}`; 임의 키 → HTTP 403 + `errMsg "SERVICE_KEY_IS_NOT_REGISTERED_ERROR"`, `returnReasonCode "30"`. 게이트웨이 오류는 HTTP 4xx와 `OpenAPI_ServiceResponse.cmmMsgHeader` 본문으로 온다.
- 트래픽: "개발계정 : 10,000 / 운영계정 : 활용사례 등록시 신청하면 트래픽 증가 가능" (일일). 초당 한도는 오류코드 23이 존재하지만 수치 **미기재** → 어댑터 기본 최소 간격 0.5초.
- 비용: 무료. 갱신주기: 월간. 형식: JSON+XML. 심의: 개발/운영 자동승인. 이용허락범위 제한 없음.
- 개인정보: 응답 스키마에 소유자 필드 없음.
- 인증키 인코딩: 공공데이터포털은 같은 키를 "Encoding"(퍼센트 인코딩된) 형태와 "Decoding"(원문) 형태로 보여준다. 어댑터는 입력 키에 `%XX` 이스케이프가 있으면 한 번 `unquote`하여 원문으로 되돌린 뒤 httpx `params`로 넘겨 **정확히 한 번만** 인코딩되게 한다(이중 인코딩 방지).
- **미검증/미기재**:
  - 성공 시 `resultCode` 값은 Swagger에 "결과코드"로만 적혀 있다. 어댑터는 숫자 0으로만 이루어진 값(예 `00`)을 성공으로, 그 밖의 값은 위 오류코드 표로 해석하고 표에 없는 값은 비재시도 오류로 처리한다.
  - `numOfRows` 최대값은 Swagger/페이지에 **미기재**. 어댑터는 100을 상한으로 쓴다(보수적).
  - PNU → `platGbCd` 대응은 HWP 가이드에서 확인하지 못했고, 아래 §4의 공식 코드표 두 개와 시행령 조문을 연결해 도출했다.

## 3. 토지대장 — 토지임야정보(속성정보), V-World `ladfrlList`

- 공식 명칭: 국토교통부_토지임야정보(속성정보) (data.go.kr 15123884). 설명: "소유자 개인정보를 제외한 토지 및 임야의 상황을 명확하게 하는 정보를 조회하는 기능 — 토지대장과 임야대장에 등록된 소유자 개인정보를 제외한 토지의 소재, 지번, 지목, 면적 등 토지(임야)정보 확인". 제공형태 **LINK**(외부 링크 https://www.vworld.kr/), 담당 국가공간정보센터.
- 실제 API 명세 출처: V-World 국가중점데이터 API 레퍼런스 "토지임야목록조회" — https://www.vworld.kr/dtna/dtna_apiSvcFc_s001.do?apiNum=128 (부동산 개방데이터 > 토지임야정보), 컬럼정의서 https://www.vworld.kr/contents/국가중점데이터_컬럼정의서_배포용.xlsx (토지임야정보 AL_D003).
- 엔드포인트(공식 "요청주소"): `https://api.vworld.kr/ned/data/ladfrlList` (공식 샘플 코드는 http:// 표기지만 레퍼런스 요청주소는 https).
- 인증: 쿼리 변수 `key`(필수, 발급받은 api key). `domain`(옵션, "API KEY를 발급받을때 입력했던 URL"; 오류 `INCORRECT_KEY` 설명 "인증키 발급 시 입력한 도메인이 다를경우").
- 요청변수: `pnu`(필수, 고유번호), `format`(옵션, xml/json), `numOfRows`(옵션, 검색건수 최대 1000), `pageNo`(옵션), `key`(필수), `domain`(옵션).
- 응답 필드(공식 "출력결과"): `pnu`(고유번호), `ldCode`(법정동코드), `ldCodeNm`(법정동명), `mnnmSlno`(지번), `regstrSeCode`(대장구분코드 1:토지대장, 2:임야대장), `regstrSeCodeNm`, `lndcgrCode`(지목코드), `lndcgrCodeNm`(지목명), `lndpclAr`(면적㎡), `posesnSeCode`(소유구분코드), `posesnSeCodeNm`(소유구분명, 예 "법인"), `cnrsPsnCo`(소유(공유)인수), `ladFrtlSc`, `ladFrtlScNm`(축척), `lastUpdtDt`(데이터기준일자), `numOfRows`, `pageNo`, `totalCount`.
- 오류(공식 표): `URL_TYPE`(1), `PARAM_REQUIRED`(1), `INVALID_TYPE`(1), `INVALID_RANGE`(1), `INVALID_KEY`(2 등록되지 않은 인증키), `INCORRECT_KEY`(2 도메인 불일치 등), `UNAVAILABLE_KEY`(2 임시 사용 불가), `OVER_REQUEST_LIMIT`(2 일일 제한량 초과), `SYSTEM_ERROR`(3), `UNKNOWN_ERROR`(3).
- 오류 처리(2026-11-27 보강): 레퍼런스 오류표는 코드·레벨·메세지만 있고 응답 예시가 없다(재확인). 임의 키 실측 결과는 아래와 같은 평평한 문자열 형식 그대로였다. 실제 키 사용자 테스트에서 `error` 키가 있으나 값이 비어 있는 응답이 `request_rejected:?`로 잘못 표시되어, 이제 빈 `error`는 오류로 보지 않고, 문자열/객체(`code`·`level`·`text`·`message`·`msg`) 형태와 `response.status=="ERROR"` 봉투(미검증, 방어용)를 모두 읽는다. 매핑: `INVALID_KEY`/`INCORRECT_KEY`/`UNAVAILABLE_KEY`/`*EXPIRED*` → Fatal `auth_failed`, `OVER_REQUEST_LIMIT` → Fatal `quota_exceeded`, 코드나 문구에 도메인이 들어간 오류 → `domain_mismatch`(공식표에는 없음, `INCORRECT_KEY`가 도메인 불일치를 포함). 해석할 수 없으면 HTTP 상태·JSON 키 이름·오류성 항목의 짧은 값(키 제거)만 담은 진단을 낸다. **성공 응답 형식은 여전히 미검증**(실제 키 필요). 실키 실측(사용자 실행): 레코드가 있으면 `ladfrlVOList` 봉투(144건 정상 해석), **레코드가 없는 PNU는 HTTP 200 `{"response": {"error": "", "message": "", "numOfRows": .., "pageNo": .., "totalCount": 0}}`** → 어댑터는 "해당 필지 없음"(None)으로 처리해 구역 동기화에서 `not_found`로 남고 오류·차단기 실패로 세지 않는다. `response` 봉투에 오류 코드가 있으면 기존 매핑, 레코드 없이 totalCount가 0이 아니거나 없으면 진단 오류.
- 실측(2026-11-26): 키 없이 → `{"ladfrlVOList" : {"error" : "PARAM_REQUIRED", "message" : "필수 파라미터인 key가 없어서 ..."}}`; 임의 키 → `{"ladfrlVOList" : {"error" : "INVALID_KEY", ...}}` (format=json). XML은 `<fields><error>…</error><message>…</message></fields>`.
- 트래픽: "제공가능 트래픽 999,999,999 (해당 오퍼레이션별로 하루 동안 이용가능한 횟수)". data.go.kr 페이지: "해당 기관의 정책에 따라 트래픽 수는 상이 할 수 있음". 초당 한도 **미기재** → 기본 최소 간격 0.5초.
- 비용: 무료(data.go.kr 표기). 갱신주기: 실시간(data.go.kr 표기), 레퍼런스 기준일 2026-11-24. 심의: 개발 자동승인 / 운영 심의승인.
- 개인정보: 소유자 **성명·주소는 제공하지 않음**(공식 설명). 다만 `posesnSeCode/Nm`(소유구분: 개인/법인/국유지 등)과 `cnrsPsnCo`(공유인수)는 소유 관련 속성이므로 **어댑터가 읽지 않고 버린다**. `ParcelDTO`에는 pnu·주소·지목·면적만 담긴다.
- **미검증**: 정상(데이터 있는) 응답의 JSON 감싸기 구조는 레퍼런스에 없다. 오류 응답에서 최상위 키가 `ladfrlVOList`임은 실측했다. 어댑터는 최상위 `ladfrlVOList` 아래에서 **문서화된 필드 `pnu`를 가진 객체**를 레코드로 인식하고, 문서화된 `totalCount`를 읽는다(새 필드명을 지어내지 않음). 실제 키로 확인 필요.
- 공유지분 API(15123969): 공식 설명 "하나의 필지의 소유자가 여러명일 경우 취득 주체에 따른 소유자 및 지분" → 소유자 정보 제공, **사용하지 않음**.

## 3a. 공유지연명정보 — V-World `cnrdlnList` (공유인 수·소유구분 참고용, 2026-11-28 구현)

- 공식 명칭: 국토교통부_공유지연명정보(속성정보) (data.go.kr 15123969, 제공형태 LINK, 국가공간정보센터). 설명: "토지(임야)대장에 등록된 하나의 필지의 소유자가 여러명일 경우 … 취득 주체에 따른 소유자 및 지분 등 공간정보".
- 실제 API: V-World 국가중점데이터 API 레퍼런스 **apiNum=77 "공유지연명목록조회"** — https://www.vworld.kr/dtna/dtna_apiSvcFc_s001.do?apiNum=77 (2026-11-27 열람). 요청주소 `https://api.vworld.kr/ned/data/cnrdlnList`. 트래픽 표기 999,999,999/일.
- 요청변수: `pnu`(필수), `format`(옵션 xml/json), `numOfRows`(옵션, 최대 1000), `pageNo`(옵션), `key`(필수), `domain`(옵션, 발급 시 URL).
- **출력결과(공식 표)**: `pnu`(고유번호), `cnrsPsnSn`(공유인일련번호, 예 000001), `liCode`(법정동코드), `liCodeNm`(법정동명), `mnnmSlno`(지번), `regstrSeCode`/`regstrSeCodeNm`(대장구분), `posesnSeCode`/`posesnSeCodeNm`(소유구분, 예 06 법인), `lastUpdtDt`(데이터기준일자), `numOfRows`, `pageNo`, `totalCount`. 국가중점데이터 컬럼정의서(AL_D005 공유지연명정보, 11개 열)도 같다: 고유번호, 공유인일련번호, 법정동코드, 법정동명, 지번, 대장구분코드(1 토지대장, 2 임야대장), 대장구분명, 소유구분코드(0 일본인·창씨명등, 1 개인, 2 국유지, 3 외국인·외국공공기관, 4 시·도유지, 5 군유지, 6 법인, 7 종중, 8 종교단체, 9 기타단체), 소유구분명, 데이터기준일자, 원천시도시군구코드.
- **소유자 성명·주소·지분 필드가 없다.** 공유인마다 일련번호와 소유구분만 온다. 따라서 이 API로는 소유자(이름)·지분을 채울 수 없고, 소유자를 만들려면 이름 없는 자리표시 소유자를 만들어야 한다 — 이는 "소유자를 자동으로 만들지 않는다" 원칙(세대별 동의 입력)과 충돌한다. **구현 보류**(사전 병합 보고서 (D)). 쓸 수 있는 것: 필지별 공유인 수와 소유구분(개인/법인/국·공유 등) — 공유자 수(D4) 검증 참고용.
- 오류: 토지임야(§3)와 같은 10개 코드(URL_TYPE … UNKNOWN_ERROR). 성공·"자료 없음" 봉투는 실제 키 없이 **미검증**(§3의 `response` 봉투 totalCount 0 패턴과 같을 것으로 추정).
- 개인정보: 소유구분과 공유인 수는 개인 식별 정보가 아니지만, 공유인일련번호를 필지와 묶으면 소유 관계 정보가 된다 — 쓰게 되면 관리자 전용, 감사는 건수만.
- **구현(사용자 승인 (D′), 건수만, 2026-11-28)**: `integrations/co_owner.py` — 토지대장(V-World) 연결의 키·도메인을 그대로 쓰고 그 호스트의 `/ned/data/cnrdlnList`를 부른다(연결 테스트 성공 필요). 필지마다 **모든 페이지**(`numOfRows=1000`, 최대 50쪽)를 읽고 `pnu`·`cnrsPsnSn`·`posesnSeCode/Nm`·`totalCount`만 읽어 **공유인 수**(서로 다른 일련번호 수; 일련번호가 없으면 행 수)와 **소유구분 등급**만 만든다. 등급은 이름으로 매핑(개인 INDIVIDUAL, 법인 CORPORATION, 국유지 STATE, 시·도유지·군유지·공유지 LOCAL_GOV, 외국인 FOREIGN, 종중 CLAN, 종교단체 RELIGIOUS, 기타단체 OTHER_GROUP, 일본인·창씨명등 OTHER), 이름이 없을 때만 위 코드표, 그 밖은 UNKNOWN(원래 코드는 실행 결과 `unknown_codes`에만), 한 필지에 구분이 여럿이면 MIXED. 다른 필드(법정동·지번·대장구분·기준일)는 읽지 않는다. 오류·안전장치는 §3과 같다(키/한도 Fatal, SYSTEM_ERROR·5xx·비JSON 200 일시 오류 재시도, 논리 호출 차단기, 최소 간격, DNS 고정). **미검증(실제 키 없음)**: 성공 봉투 — `ladfrlVOList`에 맞춰 `cnrdlnVOList` 또는 최상위 `…VOList` 키 아래 `pnu`를 가진 객체를 레코드로 본다. `response` 봉투 totalCount 0(§3 실측 모양)과 레코드 없는 totalCount 0은 "자료 없음". 그 밖은 최상위 키 이름을 담은 진단 오류. 저장: `parcels.parcel_co_owner_count / parcel_ownership_class / parcel_owner_ref_at / parcel_owner_ref_source=API_VWORLD_CNRDLN`(마이그레이션 0010; 자료 없음이면 확인 시각만, 값은 NULL). 별도 관리자 실행(`POST /api/admin/connections/fetch-co-owner-ref/{district_id}`, 기본 미리 확인)만 — 정기 동기화에 넣지 않음, 소유자를 만들지 않음, 산정 입력이 아님(경고·힌트만: `docs/09` §6).

## 3b. 연속지적도 — V-World 2D 데이터 API (`req/data`, `LP_PA_CBND_BUBUN`)

- 공식 레퍼런스: https://www.vworld.kr/dev/v4dv_2ddataguide2_s002.do?svcIde=cadastral (2D데이터 API 2.0, 연속지적도, 제공처 국토교통부, 갱신일 2026-11-16; 2026-11-27 열람). 요청 URL `https://api.vworld.kr/req/data`.
- 요청파라미터(공식 표): `service`(O, data 기본), `version`(O, 2.0 기본), `request`(M, `GetFeature`), `key`(M), `format`(O, json 기본/xml), `errorFormat`(O), `size`(O, 기본 10, 1~1000), `page`(O, 기본 1), `data`(M, `LP_PA_CBND_BUBUN`), `geomFilter`(표에는 M이지만 "단일검색=Y" 속성인 `pnu`를 attrFilter에 넣으면 생략 가능), `attrFilter`(형식 `속성명:연산자:값`, 예 **`pnu:=:<19자리>`**), `columns`, `geometry`(true 기본), `attribute`(true 기본), `buffer`, **`crs`(O, 기본 EPSG:4326)**, `callback`, `domain`(O, 키 발급 시 URL).
- 속성(공식 표): `pnu`, `jibun`, `bonbun`, `bubun`, `ag_geom`, `addr`, `gosi_year`, `gosi_month`, `jiga`(지가). **이 시스템은 도형과 `pnu`(대조용)만 쓰고 나머지 속성(공시지가 등)은 저장·기록하지 않는다.**
- 응답: `response.status` = `OK` / `NOT_FOUND`(결과없음) / `ERROR`, `record{total,current}`, `page{total,current,size}`, `result`(json이면 GeoJSON). 오류 응답 `error{level, code, text}`, 코드 PARAM_REQUIRED, INVALID_TYPE, INVALID_RANGE, INVALID_KEY, INCORRECT_KEY, UNAVAILABLE_KEY, OVER_REQUEST_LIMIT, SYSTEM_ERROR, UNKNOWN_ERROR. 지원좌표계 EPSG:4326(기본)·4019·3857/900913·5180/5185·5181/5186·5182·5183/5187·5184/5188·5179.
- **실측(조정자, 2026-11-27, 토지대장 연결의 같은 키·도메인)**: `service=data, request=GetFeature, data=LP_PA_CBND_BUBUN, attrFilter=pnu:=:<pnu>, format=json, crs=EPSG:4326, size=5` → HTTP 200, `{"response":{"status":"OK",…,"result":{"featureCollection":{"features":[{"type":"Feature","geometry":{"type":"MultiPolygon","coordinates":[[[[126.96…,37.60…],…]]]},"properties":{…}}]}}}}` — featureCollection에 `crs` 멤버 없음, 좌표는 경도,위도 순. `NOT_FOUND`·`ERROR` 봉투는 **실측 안 됨**(공식 표대로 방어적으로 해석; 비JSON은 일시 오류로 재시도).
- 시스템 반영: 별도 관리자 실행(`POST /api/admin/gis/fetch-parcel-shapes/{district_id}`, 기본 미리 확인)만, 정기 동기화에 넣지 않는다. 토지대장 연결(테스트 성공)의 키·도메인을 그대로 쓰며, 그 연결 주소의 호스트에 `/req/data`를 붙인다. 검증(GeoJSON 규칙·대한민국 범위·유효성·축 순서 의심), 파일로 올린 도형은 덮어쓰지 않음, 대장 면적과 10% 넘게 다르면 경고만, 공식 정비구역 경계는 만들거나 바꾸지 않음. `parcels.geom_source = API_VWORLD_CBND`(마이그레이션 0008).

## 4. PNU(고유번호) 구성과 platGbCd 대응 — 근거

1. 「부동산종합공부시스템 운영 및 관리규정」(국토교통부 훈령 제1965호, 2026.6.30) 제19조①: "고유번호는 행정구역코드 10자리(시ㆍ도 2, 시ㆍ군ㆍ구 3, 읍ㆍ면ㆍ동 3, 리 2), 대장구분 1자리, 본번 4자리, 부번 4자리를 합한 19자리로 구성한다." (국가법령정보, korean-law MCP로 조회)
2. 같은 규정 [별표 3] 코드일람표 2) 대장 구분: `1` 토지대장, `2` 임야대장, `8` 토지대장(폐쇄), `9` 임야대장(폐쇄). V-World 컬럼정의서(토지임야정보 AL_D003)도 "대장구분코드 1:토지대장, 2:임야대장".
3. 「공간정보의 구축 및 관리 등에 관한 법률 시행령」 제56조①: "임야대장 및 임야도에 등록하는 토지의 지번은 숫자 앞에 "산"자를 붙인다."
4. 건축HUB Swagger: `platGbCd` "대지구분코드(0:대지 1:산 2:블록)"; 주소 API `mtYn` "산여부(0:대지, 1:산)".

→ 따라서 PNU 11번째 자리 `1`(토지대장, 일반 지번) → `platGbCd="0"`(대지), `2`(임야대장, 산 지번) → `platGbCd="1"`(산). `8`/`9`(폐쇄 대장)와 그 밖의 값은 조회 대상이 아니므로 `pnu_to_query`가 오류를 낸다. `platGbCd="2"`(블록)는 PNU로 표현되지 않아 역변환하지 않는다(부속지번 응답에 블록이 오면 링크하지 않음).
- `sigunguCd = PNU[0:5]`, `bjdongCd = PNU[5:10]`, `bun = PNU[11:15]`, `ji = PNU[15:19]`.
- 참고: V-World 컬럼정의서에 "고유번호(PNU)는 19자리이나, 특수지구분(가지번, 블럭지번, 기타지번 등)에 따라 19자리를 초과할 수 있음"이라는 주석이 있다. 이 시스템의 Parcel.pnu는 19자리 숫자만 허용하므로 그런 필지는 동기화 대상이 될 수 없다(관리자 수동 입력).
- **주의(미검증)**: 위 대응은 공식 코드표·법령을 연결한 도출이다. 건축HUB 활용가이드(HWP)에 명시 문장이 있는지는 확인하지 못했다.

## 5. 시스템 반영 규칙

- 키는 저장된 `endpoint` URL에 넣지 않는다. 어댑터가 요청 시 `serviceKey`/`confmKey`/`key` 쿼리 변수로 붙인다. 엔드포인트는 관리자가 입력하며 템플릿의 권장값은 아래와 같다.
  - ADDRESS: `https://business.juso.go.kr/addrlink/addrLinkApi.do`
  - BUILDING_REGISTER: `https://apis.data.go.kr/1613000/BldRgstHubService` (어댑터가 `/getBrTitleInfo`, `/getBrAtchJibunInfo`를 붙임)
  - LAND_REGISTER: `https://api.vworld.kr/ned/data/ladfrlList`
- 모든 호출은 `app/integrations/http.py::safe_get`(DNS 고정, 리다이렉트 금지, https/443, trust_env=False)을 거친다.
- 오류 분류: 인증/권한/키 만료/일일 한도/파라미터 오류 → `AdapterError`(재시도 안 함). 시스템 오류·타임아웃·초당 한도(23)·HTTP 429/5xx → `TransientAdapterError`(러너/동기화에서 백오프 재시도). 결과 0건은 오류가 아니다(빈 Page).
- (Task 9B 수정) 실제 게이트웨이는 키 오류를 HTTP 401/403 + 본문으로 보낸다. 세 어댑터 모두 HTTP 401 → `FatalAdapterError("auth_failed")`, 403 → `FatalAdapterError("forbidden")`, 429 본문에 일일 한도 코드(22 / LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR / V-World OVER_REQUEST_LIMIT)가 있으면 `FatalAdapterError("quota_exceeded")`. 구역 동기화는 Fatal 또는 연속 5회 실패(재시도 포함, 성공 시 초기화) 시 그 연결을 남은 실행 동안 사용하지 않는다.
- (2026-11-27 실측 반영) 실제 건축HUB 게이트웨이가 HTTP 503 다음에 **HTTP 200 + HTML/XML/빈 본문**을 보냈고 같은 요청은 1분 뒤 성공했다. 이제 **JSON이 아닌 200 응답은 일시 오류**(`TransientAdapterError`)로 재시도하며, 메시지에는 안전한 진단(상태, content-type, 길이, 키를 지운 본문 앞 80자)만 남긴다. 구역 동기화의 일시 오류 재시도: **기본 2초 × 2^시도, 최대 +25% 지터, 최대 3회**, `Retry-After`가 더 길면 따르되 60초 상한(호출 간 최소 간격과 별개). 차단기는 **재시도를 다 쓴 뒤에도 실패한 논리적 호출**만 센다(연속 5회). 차단되면 결과에 건너뛴 필지 수(`parcels_skipped`)와 `rerun_resumes`를 남기며, 다시 실행하면 이어서 채운다(모든 반영은 멱등). 건축HUB는 필지마다 최대 3개 오퍼레이션(표제부·부속지번·전유공용면적)을 호출하므로 **호출 간 최소 간격을 1.0초**로 올렸다.
- 페이지 처리: 요청한 numOfRows/countPerPage를 믿지 않고, 수집 건수 < totalCount 이고 마지막 페이지가 비어 있지 않은 동안 계속한다. 페이지 상한(50)에 걸리면 `truncated`로 보고한다.
- V-World `domain`: `ApiConnection.extra_params = {"domain": "<호스트명>"}` (LAND_REGISTER만, SUPER_ADMIN만 입력, 비밀 아님)로 설정하면 테스트·동기화 호출에 전달된다. 개발용 키를 서비스 URL `localhost`로 발급받은 경우를 위해 점 없는 이름 중 `localhost`(대소문자 무관)만 예외로 받는다(스킴·포트·경로는 여전히 거부, 값은 그대로 `domain=localhost`로 전송 — `b/api/test_extra_params.py::test_localhost_domain_*`).
- 공급자 오류 메시지는 `scrub`을 거쳐서만 저장·표시한다.
- 실데이터 미검증 (Step 6 생략): 실제 키 입력 후 연결 테스트 결과를 `docs/17-verification-report.md`에 기록할 것.
