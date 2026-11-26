import re

from app.main import app
from app.schemas.public import PublicSummary

FORBIDDEN = re.compile(
    r"(?<![a-z])(owner|name|phone|contact|document|voter_id|unit|ho|dong)(?![a-z])"
)
ALLOWED = {"voter_units", "households", "dwellings"}


def _props(schema):
    out = set(schema.get("properties", {}))
    for d in schema.get("$defs", {}).values():
        out |= set(d.get("properties", {}))
    return out


def test_public_schema_has_no_personal_fields():
    props = _props(PublicSummary.model_json_schema())
    assert props
    bad = [p for p in props if p not in ALLOWED and FORBIDDEN.search(p)]
    assert bad == []


def test_public_paths_are_get_only():
    paths = {p: v for p, v in app.openapi()["paths"].items() if p.startswith("/api/public")}
    assert "/api/public/summary" in paths
    for p, ops in paths.items():
        assert set(ops) == {"get"}, p
