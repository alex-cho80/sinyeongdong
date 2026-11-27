"""V-World 2D 데이터 API — 연속지적도 (data=LP_PA_CBND_BUBUN) parcel polygons.

Spec: https://www.vworld.kr/dev/v4dv_2ddataguide2_s002.do?svcIde=cadastral (docs/04 §3b):
``GET https://api.vworld.kr/req/data`` with service=data, request=GetFeature,
data=LP_PA_CBND_BUBUN, key, (domain), attrFilter=``pnu:=:<19자리>`` (pnu is a 단일검색 key: no
geomFilter needed), format=json, crs (EPSG:4326 default; requested explicitly), size/page.
Response ``response.status`` OK / NOT_FOUND / ERROR (``error{level, code, text}``); OK carries
``result.featureCollection`` (GeoJSON, lon/lat order for EPSG:4326 — verified live 2026-11-27 by
the coordinator, no ``crs`` member). NOT_FOUND and ERROR bodies are UNVERIFIED live.

It reuses the LAND_REGISTER connection (same V-World key + domain): the request goes to
``/req/data`` on that connection's host. ONLY the geometry (and, for the parcel verification,
the public 지번 label) is returned: every other property (jiga 공시지가, addr …) is discarded
here and never stored.
"""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit

from app.integrations.base import AdapterError, ConnectionConfig
from app.integrations.common import BaseHttpAdapter, raise_unrecognised, s, valid_pnu
from app.integrations.land_register import _classify

LAYER = "LP_PA_CBND_BUBUN"
DATA_PATH = "/req/data"


def data_endpoint(land_endpoint: str) -> str:
    """The Data API URL on the same host as the stored LAND_REGISTER endpoint."""
    u = urlsplit(land_endpoint or "")
    return urlunsplit((u.scheme or "https", u.netloc, DATA_PATH, "", ""))


class CadastralAdapter(BaseHttpAdapter):
    provider = "vworld-data-cbnd"

    def fetch_shape(self, conn: ConnectionConfig, pnu: str) -> dict | None:
        """The lot's polygon as a GeoJSON geometry dict, or None when V-World has none."""
        info = self._shape(conn, pnu, strict=False)
        return info["geometry"] if info else None

    def fetch_shape_info(self, conn: ConnectionConfig, pnu: str) -> dict | None:
        """{"geometry": GeoJSON geometry | None, "jibun": the feature's 지번 label (e.g. "27-7대")}
        for the parcel verification (docs/22), or None when V-World has no feature for this PNU.
        Only these two values are returned; every other property (공시지가, 주소 …) is discarded.
        Stricter than ``fetch_shape``: features for OTHER PNUs only is an error, not "no polygon"
        (a not-found here may lead to a removal proposal, docs/22 §5)."""
        return self._shape(conn, pnu, strict=True)

    def _shape(self, conn: ConnectionConfig, pnu: str, *, strict: bool) -> dict | None:
        valid_pnu(pnu)
        params = {
            "service": "data", "request": "GetFeature", "data": LAYER, "key": self._key(conn),
            "attrFilter": f"pnu:=:{pnu}", "format": "json", "crs": "EPSG:4326",
            "size": 10, "page": 1,
        }
        domain = s(conn.params.get("domain"))
        if domain:
            params["domain"] = domain
        # a non-JSON 200 is already transient (common._get_json)
        data = self._get_json(conn, data_endpoint(conn.endpoint), params)
        resp = data.get("response") if isinstance(data, dict) else None
        if not isinstance(resp, dict):
            raise_unrecognised(data, self._last_status, conn, "malformed_response:no_response")
        status = (s(resp.get("status")) or "").upper()
        if status == "NOT_FOUND":
            return None
        if status == "ERROR":
            err = resp.get("error")
            code = s(err.get("code")) if isinstance(err, dict) else s(err)
            text = s(err.get("text")) if isinstance(err, dict) else None
            if not code:
                raise_unrecognised(data, self._last_status, conn, "unrecognized_error")
            raise _classify(code, text, conn)
        if status != "OK":
            raise_unrecognised(data, self._last_status, conn, "unrecognized_response")
        result = resp.get("result")
        fc = result.get("featureCollection") if isinstance(result, dict) else None
        feats = fc.get("features") if isinstance(fc, dict) else None
        if not isinstance(feats, list):
            raise_unrecognised(data, self._last_status, conn, "unrecognized_response")
        hits = [f for f in feats if isinstance(f, dict) and isinstance(f.get("properties"), dict)
                and s(f["properties"].get("pnu")) == pnu]
        if not hits:
            if feats and strict:
                # features came back but none for this PNU: not a clean "zero rows" answer, so it
                # must never count as a definitive not-found (docs/22 §5 removal safety)
                raise AdapterError("features_without_matching_pnu")
            return None
        if len(hits) > 1:
            raise AdapterError("ambiguous_shape:several_features_for_one_pnu")
        g = hits[0].get("geometry")
        geom = {"type": g.get("type"), "coordinates": g.get("coordinates")} if isinstance(g, dict) else None
        return {"geometry": geom, "jibun": s(hits[0]["properties"].get("jibun"))}

    def test_connection(self, conn: ConnectionConfig):  # pragma: no cover - not a connection kind
        raise AdapterError("use_land_register_connection_test")
