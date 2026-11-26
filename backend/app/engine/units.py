"""Consent unit (voter unit) construction.

PROVISIONAL POLICY v0: owners connected through shared assets (transitive
co-ownership) are merged into a single voter unit. This is the documented
provisional interpretation of 시행령 제33조제1항제1호 가·다·라목 and is
flagged as 행정기관 확인 필요 (to be confirmed with the administrative
authority). Units with more than one owner carry reason CO_OWNERSHIP_MERGED.

PUBLIC owners are grouped by ``agency_id`` and never merge into a PRIVATE
unit (시행령 제33조제1항제5호); when PUBLIC and PRIVATE owners share an asset
they stay separate units, both flagged PUBLIC_PRIVATE_SHARED_ASSET. A unit is excluded iff every
owner in it has ``whereabouts_unknown`` (reason WHEREABOUTS_UNKNOWN).

An owner that appears in no ownership creates NO voter unit: a 토지등소유자 owns
land or buildings, so an owner record without any ownership row is not (yet) a
consent target and must not inflate the denominator. The unit appears as soon as
the first ownership exists and disappears when the last one is removed.

Pure domain module: no SQLAlchemy / FastAPI / app.db imports.
"""
from __future__ import annotations

import hashlib
from collections.abc import Sequence

from app.engine.types import Owner, OwnerKind, Ownership, Policy, VoterUnit


def _vid(key: str) -> str:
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
    by_id = {o.owner_id: o for o in owners}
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

    # Merge only within the same kind: PUBLIC owners never merge into a
    # PRIVATE unit (시행령 제33조제1항제5호). Cross-kind sharing is flagged.
    nodes_of_asset: dict[tuple[str, OwnerKind], str] = {}
    kinds_of_asset: dict[str, set[OwnerKind]] = {}
    for ow in ownerships:
        o = by_id[ow.owner_id]
        n = _node(o)
        kinds_of_asset.setdefault(ow.asset_id, set()).add(o.kind)
        key = (ow.asset_id, o.kind)
        if key in nodes_of_asset:
            union(nodes_of_asset[key], n)
        else:
            nodes_of_asset[key] = n

    shared_roots = {
        find(n)
        for (asset_id, _k), n in nodes_of_asset.items()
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
            voter_id = _vid("PUBLIC:" + ",".join(agencies))
        else:
            kind = OwnerKind.PRIVATE
            voter_id = _vid(",".join(owner_ids))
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
