"""Consent unit (voter unit) construction.

PROVISIONAL POLICY v0: owners connected through shared assets (transitive
co-ownership) are merged into a single voter unit. This is the documented
provisional interpretation of 시행령 제33조제1항제1호 가·다·라목 and is
flagged as 행정기관 확인 필요 (to be confirmed with the administrative
authority). Units with more than one owner carry reason CO_OWNERSHIP_MERGED.

PUBLIC owners are grouped by ``agency_id`` (재산관리청 각각, 시행령 제33조제1항제5호):
owners of the same agency form one unit, owners of DIFFERENT agencies never merge,
not even when they co-own a lot, and PUBLIC never merges into a PRIVATE unit; when
PUBLIC and PRIVATE owners share an asset they stay separate units, both flagged
PUBLIC_PRIVATE_SHARED_ASSET. A unit is excluded iff every owner in it has
``whereabouts_unknown`` (reason WHEREABOUTS_UNKNOWN).

voter_id = "V-" + sha1(canonical JSON of ["P", sorted owner ids] or ["G", sorted agency
ids])[:12]: no separator can make two different groups collide.

An owner that appears in no ownership creates NO voter unit: a 토지등소유자 owns
land or buildings, so an owner record without any ownership row is not (yet) a
consent target and must not inflate the denominator. The unit appears as soon as
the first ownership exists and disappears when the last one is removed.

Pure domain module: no SQLAlchemy / FastAPI / app.db imports.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

from app.engine.types import Owner, OwnerKind, Ownership, Policy, VoterUnit


def _vid(kind: str, members: Sequence[str]) -> str:
    key = json.dumps([kind, sorted(members)], ensure_ascii=False, separators=(",", ":"))
    return "V-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _node(o: Owner) -> str:
    """Union-find key: PRIVATE owners individually, PUBLIC owners by agency."""
    if o.kind is OwnerKind.PUBLIC:
        return "G:" + str(o.agency_id)
    return "P:" + o.owner_id


def build_voter_units(
    owners: Sequence[Owner],
    ownerships: Sequence[Ownership],
    policy: Policy,
) -> list[VoterUnit]:
    by_id: dict[str, Owner] = {}
    for o in owners:
        if o.owner_id in by_id:
            raise ValueError(f"duplicate owner {o.owner_id!r}")
        by_id[o.owner_id] = o
    for o in owners:
        if o.kind is OwnerKind.PUBLIC and o.agency_id is None:
            raise ValueError(f"PUBLIC owner {o.owner_id!r} has no agency_id")
    for ow in ownerships:
        if ow.owner_id not in by_id:
            raise ValueError(f"ownership references unknown owner {ow.owner_id!r}")

    owning = {ow.owner_id for ow in ownerships}
    holders = [o for o in owners if o.owner_id in owning]

    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    for o in holders:
        find(_node(o))

    # Merge only within the same kind (and for PUBLIC, the same agency): PUBLIC owners
    # never merge into a PRIVATE unit and agencies never merge with each other
    # (시행령 제33조제1항제5호). Cross-kind sharing is flagged.
    nodes_of_asset: dict[tuple[str, OwnerKind, str | None], str] = {}
    kinds_of_asset: dict[str, set[OwnerKind]] = {}
    for ow in ownerships:
        o = by_id[ow.owner_id]
        n = _node(o)
        kinds_of_asset.setdefault(ow.asset_id, set()).add(o.kind)
        agency = str(o.agency_id) if o.kind is OwnerKind.PUBLIC else None
        key = (ow.asset_id, o.kind, agency)
        if key in nodes_of_asset:
            union(nodes_of_asset[key], n)
        else:
            nodes_of_asset[key] = n

    shared_roots = {
        find(n)
        for (asset_id, _k, _a), n in nodes_of_asset.items()
        if len(kinds_of_asset[asset_id]) > 1
    }

    groups: dict[str, list[Owner]] = {}
    for o in holders:
        groups.setdefault(find(_node(o)), []).append(o)

    assets_by_root: dict[str, set[str]] = {}
    for ow in ownerships:
        root = find(_node(by_id[ow.owner_id]))
        assets_by_root.setdefault(root, set()).add(ow.asset_id)

    units: list[VoterUnit] = []
    for root, members in groups.items():
        owner_ids = tuple(sorted({m.owner_id for m in members}))
        if members[0].kind is OwnerKind.PUBLIC:
            kind = OwnerKind.PUBLIC
            agencies = sorted({str(m.agency_id) for m in members})
            voter_id = _vid("G", agencies)
        else:
            kind = OwnerKind.PRIVATE
            voter_id = _vid("P", owner_ids)
        reasons: list[str] = []
        if len(owner_ids) > 1:
            reasons.append("CO_OWNERSHIP_MERGED")
        if root in shared_roots:
            reasons.append("PUBLIC_PRIVATE_SHARED_ASSET")
        excluded = all(m.whereabouts_unknown for m in members)
        if excluded:
            reasons.append("WHEREABOUTS_UNKNOWN")
        units.append(
            VoterUnit(
                voter_id=voter_id,
                owner_ids=owner_ids,
                asset_ids=tuple(sorted(assets_by_root.get(root, ()))),
                kind=kind,
                excluded=excluded,
                reasons=tuple(reasons),
            )
        )
    units.sort(key=lambda u: u.voter_id)
    return units
