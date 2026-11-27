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
- 시스템 매핑: `AddressDTO(road_address=roadAddr, jibun_address=jibunAddr, building_name=bdNm, building_mgmt_no=bdMgtSn, adm_cd=admCd, mountain=mtYn=="1", main_no=lnbrMnnm)`. 시군구코드는 응답 필드가 아니므로 `admCd[:5]`로 만든다(행정구역코드 10자리 = 시도2+시군구3+읍면동3+리2, 아래 §4 근거).
- **PNU 매칭 규칙**: 주소 API는 PNU로 조회하는 API가 아니다. 이미 PNU가 있는 필지의 주소를 채울 때만 쓰며, 검색어는 토지대장/건축물대장에서 받은 지번 위치 문자열이다. 결과 중 `admCd == PNU[0:10]` 이고 `mtYn`이 PNU 대장구분과 일치하고 `lnbrMnnm == int(PNU[11:15])` 인 항목이 **정확히 1건**일 때만 `jibunAddr`을 채택한다(부번 필드 의미가 불명확하므로 부번은 jibunAddr 문자열의 "본번-부번" 끝부분으로 대조). 일치가 없거나 여러 건이면 주소를 채우지 않는다.

## 2. 건축물대장 — 건축HUB 건축물대장정보 서비스

- 공식 명칭: 국토교통부_건축HUB_건축물대장정보 서비스
- 제공: 국토교통부 (관리부서 건축문화경관과)
- 명세 출처: https://www.data.go.kr/data/15134735/openapi.do — 페이지에 내장된 공식 Swagger 2.0 JSON(`swaggerJson`)을 그대로 파싱해 읽었다. (첨부 "OpenAPI활용가이드-_건축HUB_건축물대장_1.0.zip"의 HWP 가이드는 이 환경에서 열 수 없어 읽지 못함 — 아래 미검증 항목 참조.)
- 엔드포인트: Swagger `host = apis.data.go.kr/1613000/BldRgstHubService`, `schemes = ["https","http"]` → `https://apis.data.go.kr/1613000/BldRgstHubService/{operation}`
- 오퍼레이션(공식 operationId): `getBrTitleInfo`(표제부), `getBrBasisOulnInfo`(기본개요), `getBrFlrOulnInfo`(층별개요), `getBrExposPubuseAreaInfo`(전유공용면적), `getBrHsprcInfo`(주택가격), `getBrExposInfo`(전유부), `getBrWclfInfo`(오수정화시설), `getBrRecapTitleInfo`(총괄표제부), `getBrAtchJibunInfo`(부속지번), `getBrJijiguInfo`(지역지구구역). 이 시스템은 `getBrTitleInfo`, `getBrAtchJibunInfo`만 사용.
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
- 페이지 처리: 요청한 numOfRows/countPerPage를 믿지 않고, 수집 건수 < totalCount 이고 마지막 페이지가 비어 있지 않은 동안 계속한다. 페이지 상한(50)에 걸리면 `truncated`로 보고한다.
- V-World `domain`: `ApiConnection.extra_params = {"domain": "<호스트명>"}` (LAND_REGISTER만, SUPER_ADMIN만 입력, 비밀 아님)로 설정하면 테스트·동기화 호출에 전달된다. 개발용 키를 서비스 URL `localhost`로 발급받은 경우를 위해 점 없는 이름 중 `localhost`(대소문자 무관)만 예외로 받는다(스킴·포트·경로는 여전히 거부, 값은 그대로 `domain=localhost`로 전송 — `b/api/test_extra_params.py::test_localhost_domain_*`).
- 공급자 오류 메시지는 `scrub`을 거쳐서만 저장·표시한다.
- 실데이터 미검증 (Step 6 생략): 실제 키 입력 후 연결 테스트 결과를 `docs/17-verification-report.md`에 기록할 것.
