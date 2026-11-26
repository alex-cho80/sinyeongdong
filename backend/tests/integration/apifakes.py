"""Test helpers for the public-data adapters: synthetic fixtures + an httpx MockTransport.

All hosts are ``*.example`` (never real provider hosts); DNS is patched to a public
documentation address so ``safe_get``'s SSRF guard passes without network access.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from urllib.parse import parse_qs

import httpx

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "api"

JUSO_URL = "https://juso.example/addrlink/addrLinkApi.do"
BLD_URL = "https://bld.example/1613000/BldRgstHubService"
LAND_URL = "https://land.example/ned/data/ladfrlList"

PNU_A = "9999910100100120000"  # 시험동 12
PNU_B = "9999910100100130000"  # 시험동 13 (attached lot of building 1)
PNU_C = "9999910100100140000"  # 시험동 14 (bare land)


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def public_dns(monkeypatch) -> None:
    from app.integrations import net

    monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34"])


class FakeServer:
    """Route GETs by path suffix to a handler ``(params) -> httpx.Response | dict``."""

    def __init__(self) -> None:
        self.routes: dict[str, object] = {}
        self.requests: list[httpx.Request] = []

    def route(self, suffix: str, handler) -> None:
        self.routes[suffix] = handler

    def params(self, i: int = -1) -> dict[str, str]:
        q = parse_qs(self.requests[i].url.query.decode(), keep_blank_values=True)
        return {k: v[0] for k, v in q.items()}

    def calls(self, suffix: str) -> int:
        return sum(1 for r in self.requests if r.url.path.endswith(suffix))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        for suffix, h in self.routes.items():
            if request.url.path.endswith(suffix):
                out = h(q) if callable(h) else h
                if isinstance(out, httpx.Response):
                    return out
                return httpx.Response(200, json=copy.deepcopy(out))
        return httpx.Response(404, json={})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)


class Clock:
    """Injectable monotonic clock; ``sleep`` advances it and is recorded."""

    def __init__(self) -> None:
        self.t = 1000.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s


def title_page(items: list[dict], total: int, page: int, rows: int) -> dict:
    return {
        "response": {
            "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
            "body": {
                "items": {"item": items} if items else "",
                "numOfRows": rows, "pageNo": page, "totalCount": total,
            },
        }
    }


def title_item(n: int, pnu: str = PNU_A, **kw) -> dict:
    item = {
        "mgmBldrgstPk": f"99999-2000{n:05d}", "platPlc": f"가상시 모의구 시험동 {int(pnu[11:15])}번지",
        "sigunguCd": pnu[:5], "bjdongCd": pnu[5:10], "platGbCd": "0",
        "bun": pnu[11:15], "ji": pnu[15:19], "bldNm": f"시험주택{n}",
        "mainPurpsCdNm": "공동주택", "etcPurps": "다세대주택", "grndFlrCnt": 4,
        "totArea": 300.5, "hhldCnt": 8, "fmlyCnt": 0,
    }
    item.update(kw)
    return item
