"""Connection templates for the admin screen — ONLY services verified in
docs/04-public-api-research.md (2026-11-26). Never add an entry here that was not
verified from the provider's official documentation."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from app.models import ServiceKind


@dataclass(frozen=True)
class ConnectionTemplate:
    service_kind: ServiceKind
    display_name: str
    official_spec_url: str
    application_url: str
    suggested_endpoint: str | None
    notes: str
    verified: bool = True

    def public(self) -> dict:
        d = asdict(self)
        d.pop("verified")
        d["service_kind"] = self.service_kind.value
        return d


VERIFIED_TEMPLATES: tuple[ConnectionTemplate, ...] = (
    ConnectionTemplate(
        service_kind=ServiceKind.ADDRESS,
        display_name="도로명주소 검색 API (행정안전부 주소기반산업지원서비스)",
        official_spec_url="https://business.juso.go.kr/",
        application_url="https://business.juso.go.kr/",
        suggested_endpoint="https://business.juso.go.kr/addrlink/addrLinkApi.do",
        notes=(
            "검색 API용 승인키(confmKey)를 입력하세요. 결과는 HTTP 200 + errorCode로 옵니다"
            " (E0001 미승인 키, E0014 개발키 만료). PNU가 정확히 일치하는 결과만 주소로 채택합니다."
            " 호출 한도 미기재 → 호출 간 0.5초. 실데이터 미검증."
        ),
    ),
    ConnectionTemplate(
        service_kind=ServiceKind.BUILDING_REGISTER,
        display_name="국토교통부_건축HUB_건축물대장정보 서비스 (표제부·부속지번)",
        official_spec_url="https://www.data.go.kr/data/15134735/openapi.do",
        application_url="https://www.data.go.kr/data/15134735/openapi.do",
        suggested_endpoint="https://apis.data.go.kr/1613000/BldRgstHubService",
        notes=(
            "공공데이터포털 인증키(serviceKey)를 Encoding/Decoding 어느 형태로 입력해도 됩니다."
            " 엔드포인트는 서비스 기본 경로까지만 입력(getBrTitleInfo, getBrAtchJibunInfo는 자동)."
            " 개발계정 일 10,000건, 무료, 월간 갱신. numOfRows 최대값 미기재 → 100. 실데이터 미검증."
        ),
    ),
    ConnectionTemplate(
        service_kind=ServiceKind.LAND_REGISTER,
        display_name="국토교통부_토지임야정보(속성정보) — V-World 토지임야목록조회(ladfrlList)",
        official_spec_url="https://www.vworld.kr/dtna/dtna_apiSvcFc_s001.do?apiNum=128",
        application_url="https://www.data.go.kr/data/15123884/openapi.do",
        suggested_endpoint="https://api.vworld.kr/ned/data/ladfrlList",
        notes=(
            "V-World 인증키(key)를 입력하세요. 소유자 개인정보는 제공되지 않으며 소유구분·공유인수"
            " 항목도 저장하지 않습니다. 키 발급 시 등록한 도메인과 다르면 INCORRECT_KEY가 납니다."
            " 정상 응답 구조는 문서에 없어 실데이터 미검증."
        ),
    ),
)
