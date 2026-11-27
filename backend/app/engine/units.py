"""Consent unit (voter unit) construction — two populations (migration 0012).

PROVISIONAL POLICY v0 (행정기관 확인 필요): 시행령 제33조제1항제1호 is applied to this zone as
the provisional reading. Since 0012 the units are built TWICE, once per population, from the
same owner graph (``build_population_units``):

- BUILDING population (건물 동의율): ownerships of a BUILDING or a UNIT (호);
- LAND population (토지 동의율): ownerships of a LAND parcel (토지소유자; the statute's
  "토지면적 동의자 수를 산정할 때는 토지소유자").

Within each population (``build_voter_units``):

- owners connected through a shared asset (transitive co-ownership) are merged into ONE unit
  (공유 → 대표 1인; reason CO_OWNERSHIP_MERGED). Building-side sharing never merges land-side
  owners and vice versa: 5 호 owners co-owning one 대지 are 5 building units and 1 land unit.
- an owner holding several assets of the population is one unit (다물권자 1인);
- PUBLIC owners are grouped by ``agency_id`` (재산관리청 각각 1인): the same agency forms one
  unit, different agencies never merge, PUBLIC never merges into PRIVATE; PUBLIC and PRIVATE
  sharing an asset stay separate, both flagged PUBLIC_PRIVATE_SHARED_ASSET;
- a unit is excluded iff every owner in it has ``whereabouts_unknown`` (소재불명 제외).
- LAND only, policy switch ``land_count_each_coowner`` (default False = statute): when True the
  PRIVATE co-owners of land are NOT merged — each counts as a separate 토지소유자 (reason
  CO_OWNER_COUNTED_SEPARATELY on units holding a shared lot).

voter_id = prefix + sha1(canonical JSON)[:12] with prefix "B-" / "L-" for the populations
(key [population, "P"|"G", sorted owner ids | agency ids]) and "V-" for the legacy single
population (key ["P"|"G", ...], ``population=None``): no separator can make two groups collide.

An owner that appears in no ownership of a population creates NO unit in it: a 토지등소유자
owns land or buildings, so an owner without such an ownership must not inflate that
denominator.

Pure domain module: no SQLAlchemy / FastAPI / app.db imports.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

from app.engine.types import Owner, OwnerKind, Ownership, Policy, Population, VoterUnit

PREFIX = {None: "V-", Population.BUILDING: "B-", Population.LAND: "L-"}


def _vid(kind: str, members: Sequence[str], population: Population | None = None) -> str:
    key_parts = [kind, sorted(members)] if population is None else [population.value, kind, sorted(members)]
    key = json.dumps(key_parts, ensure_ascii=False, separators=(",", ":"))
    return PREFIX[population] + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _node(o: Owner) -> str:
    """Union-find key: PRIVATE owners individually, PUBLIC owners by agency."""
    if o.kind is OwnerKind.PUBLIC:
        return "G:" + str(o.agency_id)
    return "P:" + o.owner_id


def _validate(owners: Sequence[Owner], ownerships: Sequence[Ownership]) -> dict[str, Owner]:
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
    return by_id


def build_voter_units(
    owners: Sequence[Owner],
    ownerships: Sequence[Ownership],
    policy: Policy,
    *,
    population: Population | None = None,
    merge_coowners: bool = True,
) -> list[VoterUnit]:
    """Cluster ONE population. ``ownerships`` must already be that population's ownerships
    (``build_population_units`` splits them). ``merge_coowners=False`` keeps PRIVATE
    co-owners apart (the LAND switch); PUBLIC owners are always one unit per agency."""
    by_id = _validate(owners, ownerships)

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
    private_holders: dict[str, set[str]] = {}
    for ow in ownerships:
        o = by_id[ow.owner_id]
        n = _node(o)
        kinds_of_asset.setdefault(ow.asset_id, set()).add(o.kind)
        if o.kind is OwnerKind.PRIVATE:
            private_holders.setdefault(ow.asset_id, set()).add(o.owner_id)
        agency = str(o.agency_id) if o.kind is OwnerKind.PUBLIC else None
        key = (ow.asset_id, o.kind, agency)
        if key in nodes_of_asset:
            if merge_coowners or o.kind is OwnerKind.PUBLIC:
                union(nodes_of_asset[key], n)
        else:
            nodes_of_asset[key] = n

    shared_roots = {
        find(_node(by_id[ow.owner_id]))
        for ow in ownerships
        if len(kinds_of_asset[ow.asset_id]) > 1
    }
    separately = set()
    if not merge_coowners:
        separately = {
            find("P:" + oid)
            for holders_ in private_holders.values() if len(holders_) > 1
            for oid in holders_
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
            voter_id = _vid("G", agencies, population)
        else:
            kind = OwnerKind.PRIVATE
            voter_id = _vid("P", owner_ids, population)
        reasons: list[str] = []
        if len(owner_ids) > 1:
            reasons.append("CO_OWNERSHIP_MERGED")
        if root in separately:
            reasons.append("CO_OWNER_COUNTED_SEPARATELY")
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
                population=population,
            )
        )
    units.sort(key=lambda u: u.voter_id)
    return units


def build_population_units(
    owners: Sequence[Owner],
    ownerships: Sequence[Ownership],
    policy: Policy,
) -> dict[Population, list[VoterUnit]]:
    """The BUILDING and LAND populations from one owner graph (see module docstring)."""
    _validate(owners, ownerships)
    split: dict[Population, list[Ownership]] = {p: [] for p in Population}
    for ow in ownerships:
        split[ow.population].append(ow)
    return {
        Population.BUILDING: build_voter_units(
            owners, split[Population.BUILDING], policy, population=Population.BUILDING),
        Population.LAND: build_voter_units(
            owners, split[Population.LAND], policy, population=Population.LAND,
            merge_coowners=not policy.land_count_each_coowner),
    }
