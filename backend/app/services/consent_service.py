"""Consent service: voter-unit rebuild (two populations), per-OWNER consent edits and rate
recalculation (건물 동의율 + 토지 동의율, migration 0012).

Nothing here commits. Callers own the transaction; ``set_owner_consent`` runs its whole unit
of work (version check -> update -> history -> audit -> recalculate) inside a SAVEPOINT so a
failure leaves no partial state behind.

Rebuild and recalculation serialise on one transaction-scoped advisory lock so voter-unit
upserts never race and snapshots are produced in commit order.

Legacy (before 0012): ``consent_records`` held one consent per mixed voter unit ("V-…"). They
are read-only now (re-review lists, history); no code path writes them.
"""
from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import UTC, date, datetime, time, timedelta, timezone
from fractions import Fraction

from sqlalchemy import func, select, text, true
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.audit import write_audit
from app.engine.rates import (
    OwnerConsentInput,
    RateResult,
    UnitResult,
    compute_population_rates,
    compute_rates,
    unit_threshold,
)
from app.engine.types import Intent, OwnerKind, Policy, Population, VoterUnit
from app.engine.types import Owner as EOwner
from app.engine.types import Ownership as EOwnership
from app.engine.units import build_population_units, build_voter_units
from app.models import (
    AssetType,
    CalculationSnapshot,
    ConsentHistory,
    ConsentPolicy,
    ConsentRecord,
    Owner,
    OwnerConsent,
    Ownership,
    VoterUnitRow,
)
from app.schemas.consent import ConsentPatch
from app.services import data_checks
from app.services.scope import scope_sql

KST = timezone(timedelta(hours=9))  # Korea has no DST

# Used until a SUPER_ADMIN approves a policy. Never persisted; every summary computed with it is
# provisional (no target -> no "achieved" verdict) for BOTH rates.
PROVISIONAL_POLICY = Policy(
    version=0,
    approved=False,
    target_ratio=None,
    target_op="GTE",
    joint_rep_threshold=Fraction(3, 4),
    area_requirement_applies=False,
    land_target_ratio=None,
    land_target_op="GTE",
    land_count_each_coowner=False,
    land_include_building_lots=False,
    exclude_public_owners=False,
)

_LOCK_KEY = 2026_1126_07
AREA_RULE_NOT_IMPLEMENTED = "AREA_RULE_NOT_IMPLEMENTED"
RATE_KEYS = {Population.BUILDING: "building_rate", Population.LAND: "land_rate"}


class StaleVersion(Exception):
    def __init__(self, current_version: int | None):
        super().__init__("stale_version")
        self.current_version = current_version


class ConsentNotFound(Exception):
    pass


class ConsentInvalid(Exception):
    """Semantically invalid patch (422). Message is fixed text, never input."""


# Fields whose change voids an existing document verification.
_VERIFICATION_INPUTS = ("intent", "document_submitted")


class ConsentConflict(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def today_kst() -> date:
    return datetime.now(KST).date()


def acquire_lock(db: Session) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})


def asset_key(asset_type: AssetType, asset_id: uuid.UUID) -> str:
    return f"{AssetType(asset_type).value}:{asset_id}"


def parse_asset_key(key: str) -> tuple[AssetType, uuid.UUID]:
    t, i = key.split(":", 1)
    return AssetType(t), uuid.UUID(i)


# ---- policy -----------------------------------------------------------------
def latest_approved_policy_row(db: Session) -> ConsentPolicy | None:
    return db.scalars(
        select(ConsentPolicy)
        .where(ConsentPolicy.approved.is_(True))
        .order_by(ConsentPolicy.version.desc())
        .limit(1)
    ).first()


def current_policy(db: Session) -> Policy:
    row = latest_approved_policy_row(db)
    if row is None:
        return PROVISIONAL_POLICY
    return Policy(
        version=row.version,
        approved=True,
        target_ratio=row.target_fraction,
        target_op=row.target_op,  # type: ignore[arg-type]
        joint_rep_threshold=row.joint_fraction,
        area_requirement_applies=row.area_requirement_applies,
        land_target_ratio=row.land_target_fraction,
        land_target_op=(row.land_target_op or "GTE"),  # type: ignore[arg-type]
        land_count_each_coowner=row.land_count_each_coowner,
        land_include_building_lots=row.land_include_building_lots,
        exclude_public_owners=row.exclude_public_owners,
        interim_target_ratio=row.interim_target_fraction,
    )


# ---- serialisation helpers --------------------------------------------------
def frac_json(f: Fraction | None) -> dict | None:
    return None if f is None else {"num": f.numerator, "den": f.denominator}


def frac_float(f: Fraction | None) -> float | None:
    """Display convenience only; None stays None (never 0)."""
    return None if f is None else float(f)


def policy_json(p: Policy) -> dict:
    return {
        "version": p.version,
        "approved": p.approved,
        "target_ratio": frac_json(p.target_ratio),
        "target_op": p.target_op,
        "joint_rep_threshold": frac_json(p.joint_rep_threshold),
        "area_requirement_applies": p.area_requirement_applies,
        "land_target_ratio": frac_json(p.land_target_ratio),
        "land_target_op": p.land_target_op if p.land_target_ratio is not None else None,
        "land_count_each_coowner": p.land_count_each_coowner,
        "land_include_building_lots": p.land_include_building_lots,
        # (0014) only when ON: with the flag off the policy block (and so the input hash and the
        # stored snapshot) stays byte-identical to before 0014
        **({"exclude_public_owners": True} if p.exclude_public_owners else {}),
        # (0017) the interim (1차) 건물 target, only when set: without one the policy block (input
        # hash, stored snapshot) stays byte-identical to before 0017
        **({"interim_target_ratio": frac_json(p.interim_target_ratio)}
           if p.interim_target_ratio is not None else {}),
    }


def owner_consent_state(rec: OwnerConsent) -> dict:
    """History snapshot of an owner consent (never contains owner contact)."""
    return {
        "intent": Intent(rec.intent).value,
        "document_submitted": rec.document_submitted,
        "document_verified": rec.document_verified,
        "confirmed_on": rec.confirmed_on.isoformat() if rec.confirmed_on else None,
        "method": rec.method,
        "note": rec.note,
        "agreed_on": rec.agreed_on.isoformat() if rec.agreed_on else None,
        "version": rec.version,
    }


def record_state(rec: ConsentRecord) -> dict:
    """History snapshot of a LEGACY voter-unit record (read-only since 0012)."""
    return {
        "intent": Intent(rec.intent).value,
        "document_submitted": rec.document_submitted,
        "document_verified": rec.document_verified,
        "confirmed_on": rec.confirmed_on.isoformat() if rec.confirmed_on else None,
        "method": rec.method,
        "note": rec.note,
        "agreed_on": rec.agreed_on.isoformat() if rec.agreed_on else None,
        "joint_agree_count": rec.joint_agree_count,
        "joint_total_count": rec.joint_total_count,
        "version": rec.version,
    }


def _history(db: Session, voter_id: str | None, before, after, actor_id,
             owner_id: uuid.UUID | None = None) -> None:
    # clock_timestamp(): ordering by created_at must follow write order even
    # within one transaction (now() is the transaction start time).
    db.add(
        ConsentHistory(
            voter_id=voter_id, owner_id=owner_id, before=before, after=after, changed_by=actor_id,
            created_at=func.clock_timestamp(), changed_at=func.clock_timestamp(),
        )
    )


def owner_history(db: Session, owner_id: uuid.UUID, before, after, actor_id) -> None:
    _history(db, None, before, after, actor_id, owner_id=owner_id)


# ---- voter units ------------------------------------------------------------
def on_building_lot():
    """SQL: this LAND ownership's parcel has a building on it (a building-parcel link)."""
    return data_checks.land_ownership_on_building_lot()


def land_population_filter(policy: Policy):
    """(0013) Which ownerships may form units. By default (``land_include_building_lots`` False)
    a LAND ownership of a lot UNDER a building never creates a 토지 unit: the 토지 population is the
    in-scope parcels without a building (the '토지만 있는 필지' list, any 지목). The ownership rows
    stay (unverified 대지권 / stand-in lots are kept for the policy switch); they just do not
    count. BUILDING/UNIT ownerships are never affected."""
    if policy.land_include_building_lots:
        return true()
    return ~on_building_lot()


def rebuild_voter_units(db: Session) -> list[VoterUnitRow]:
    """Recompute BOTH populations from owners/ownerships and UPSERT the units by voter_id.

    Units produced by the engine are upserted (active). Every owner of an active unit gets an
    OwnerConsent (intent UNKNOWN) if it has none. Existing rows the engine no longer produces
    are deactivated, never deleted — legacy "V-" units (before 0012) included; for a legacy unit
    with a consent record a ``{"superseded": true}`` history row is written. Returns active rows.
    """
    acquire_lock(db)
    policy = current_policy(db)
    owners = db.scalars(select(Owner)).all()
    # Only ownerships of IN-SCOPE assets (official 편입 필지 list) create voter
    # units; an owner whose only ownerships are outside gets none (OUTSIDE_DISTRICT).
    ownerships = db.scalars(
        select(Ownership).where(scope_sql(db).ownership(), land_population_filter(policy))
    ).all()
    pops = build_population_units(
        [EOwner(str(o.id), OwnerKind(o.kind), o.agency_id, o.whereabouts_unknown)
         for o in owners],
        [EOwnership(str(x.owner_id), asset_key(x.asset_type, x.asset_id), AssetType(x.asset_type).value)
         for x in ownerships],
        policy,
    )
    if policy.exclude_public_owners:
        # (0014) user decision: 재산관리청 (kind PUBLIC) units are not created in either population.
        # PUBLIC never merges with PRIVATE, so every PRIVATE unit (and its reasons, e.g.
        # PUBLIC_PRIVATE_SHARED_ASSET) stays exactly as with the flag off.
        pops = {p: [u for u in us if u.kind is not OwnerKind.PUBLIC] for p, us in pops.items()}
    units = [u for p in Population for u in pops[p]]
    existing = {r.voter_id: r for r in db.scalars(select(VoterUnitRow))}
    unit_ids = {u.voter_id for u in units}
    owner_to_units: dict[str, list[str]] = {}
    for u in units:
        for o in u.owner_ids:
            owner_to_units.setdefault(o, []).append(u.voter_id)

    active_rows: list[VoterUnitRow] = []
    for u in units:
        vals = {
            "owner_ids": list(u.owner_ids),
            "asset_ids": list(u.asset_ids),
            "excluded": u.excluded,
            "reasons": list(u.reasons),
            "policy_version": policy.version,
            "population": u.population.value if u.population else None,
        }
        row = existing.get(u.voter_id)
        if row is None:
            row = VoterUnitRow(voter_id=u.voter_id, active=True, **vals)
            db.add(row)
        else:
            if not row.active:
                row.active = True
            for k, v in vals.items():
                if getattr(row, k) != v:
                    setattr(row, k, v)
        active_rows.append(row)
    db.flush()

    # one consent record per owner of an active unit (entered once, counted in both rates)
    have = {str(o) for o in db.scalars(select(OwnerConsent.owner_id))}
    for oid in sorted(owner_to_units):
        if oid not in have:
            db.add(OwnerConsent(owner_id=uuid.UUID(oid), intent=Intent.UNKNOWN))

    legacy_records = {r.voter_id: r for r in db.scalars(
        select(ConsentRecord).join(VoterUnitRow, VoterUnitRow.voter_id == ConsentRecord.voter_id)
        .where(VoterUnitRow.active.is_(True), VoterUnitRow.population.is_(None)))}
    # System changes (rebuild): changed_by stays NULL (no user did it) and "system": true.
    for vid, row in existing.items():
        if vid in unit_ids or not row.active:
            continue
        row.active = False
        rec = legacy_records.get(vid)
        if rec is None:
            continue  # a population unit: its consent lives on its owners, nothing to record
        state = record_state(rec)
        superseded_by = sorted({v for o in row.owner_ids for v in owner_to_units.get(o, [])})
        _history(db, vid, state,
                 {**state, "superseded": True, "superseded_by": superseded_by, "system": True},
                 None)
    db.flush()
    return active_rows


def _owner_kinds(db: Session) -> dict[str, OwnerKind]:
    return {str(i): OwnerKind(k) for i, k in db.execute(select(Owner.id, Owner.kind))}


def unit_from_row(db: Session, row: VoterUnitRow, kinds: dict | None = None) -> VoterUnit:
    kinds = kinds if kinds is not None else _owner_kinds(db)
    public = any(kinds.get(o) is OwnerKind.PUBLIC for o in row.owner_ids)
    return VoterUnit(
        voter_id=row.voter_id,
        owner_ids=tuple(row.owner_ids),
        asset_ids=tuple(row.asset_ids),
        kind=OwnerKind.PUBLIC if public else OwnerKind.PRIVATE,
        excluded=row.excluded,
        reasons=tuple(row.reasons or ()),
        population=Population(row.population) if row.population else None,
    )


def owner_consent_input(rec: OwnerConsent) -> OwnerConsentInput:
    return OwnerConsentInput(
        owner_id=str(rec.owner_id),
        intent=Intent(rec.intent),
        document_verified=rec.document_verified,
        agreed_on=rec.agreed_on,
    )


def owner_consents_of(db: Session, owner_ids) -> dict[str, OwnerConsent]:
    ids = {uuid.UUID(str(o)) for o in owner_ids}
    if not ids:
        return {}
    return {str(r.owner_id): r for r in db.scalars(
        select(OwnerConsent).where(OwnerConsent.owner_id.in_(ids)))}


def unverified_breakdown(db: Session) -> dict[str, int]:
    """Per-kind counts of the provisional rule v0 (see ``data_checks``)."""
    return data_checks.unverified_breakdown(db)


def unverified_asset_count(db: Session, breakdown: dict[str, int] | None = None) -> int:
    """소유권 미확인 total — provisional rule v0, needs 행정기관 확인.

    Sum of: unverified Ownership rows; Parcels with no LAND ownership;
    buildings WITHOUT units that have no BUILDING ownership; building units
    with no UNIT ownership. A building with units is judged by its units only
    (never counted twice). Any non-zero value keeps BOTH rates provisional.
    """
    bd = breakdown if breakdown is not None else unverified_breakdown(db)
    return int(sum(bd[k] for k in data_checks.BLOCKER_KEYS))


# ---- recalculation ----------------------------------------------------------
def _canonical_hash(obj) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def rate_json(r: RateResult) -> dict:
    """One population's result as stored in the snapshot (and read by every consumer)."""
    provisional = r.provisional
    return {
        "population": r.population.value if r.population else None,
        "denominator": r.denominator,
        "voter_units": r.denominator + r.excluded_units,
        "excluded_units": r.excluded_units,
        # derived unit results (AGREE / DISAGREE / PENDING / UNKNOWN) over non-excluded units;
        # the four cells always sum to the denominator. MIXED never exists at unit level.
        "counts_by_result": dict(r.counts),
        "intent_agree": r.intent_agree,
        "intent_rate": frac_json(r.intent_rate),
        "intent_rate_float": frac_float(r.intent_rate),
        "official_agree": r.official_agree,
        "official_rate": frac_json(r.official_rate),
        "official_rate_float": frac_float(r.official_rate),
        # AGREE units whose documents are not (sufficiently) verified: never official
        "agree_unverified": r.intent_agree - r.official_agree,
        "provisional": provisional,
        "reasons": list(r.reasons),
        "target": (None if r.target_ratio is None else
                   {"num": r.target_ratio.numerator, "den": r.target_ratio.denominator,
                    "op": r.target_op}),
        # A provisional count must never read as "achieved".
        "target_reached": None if provisional else r.target_reached,
        "additional_needed": None if provisional else r.additional_needed,
        "joint_units": r.joint_units,
        "joint_partial": r.joint_partial,
        # (0017) BUILDING only and only when the policy has an interim (1차) target: same shape and
        # rule as the final target (verdict / gap only for an OFFICIAL result)
        **({"interim_target": {"num": r.interim_target_ratio.numerator,
                               "den": r.interim_target_ratio.denominator, "op": r.target_op},
            "interim_target_reached": None if provisional else r.interim_target_reached,
            "interim_additional_needed": None if provisional else r.interim_additional_needed}
           if r.interim_target_ratio is not None else {}),
    }


def with_unassigned(rate: dict, unassigned: int) -> dict:
    """(Item S) Add the owner-UNKNOWN assets of this population and the conservative LOWER BOUND
    ``rate_all`` = agree / (units + unassigned): every unassigned asset is assumed to be one more
    separate owner whose intent is 미확인. One owner may hold several assets, so the true rate can
    only be >= rate_all; it never overstates. Exact fraction; None when there is nothing at all
    (never 0% over an empty denominator). The OFFICIAL rate is untouched (an unassigned asset is
    already an UNVERIFIED_ASSETS blocker)."""
    den_all = int(rate["denominator"]) + int(unassigned)
    f = Fraction(int(rate["intent_agree"]), den_all) if den_all else None
    return {**rate, "unassigned_assets": int(unassigned), "denominator_all": den_all,
            "rate_all": frac_json(f), "rate_all_float": frac_float(f)}


def building_composition(db: Session, scope, units: list[VoterUnit]) -> dict:
    """(Item S-4) How the 건물 동의 대상 (``denominator_all``) is made up, for the admin dashboard only:

    - ``units_total`` 호 in scope + ``standalone_total`` buildings WITHOUT a 호 list = ``assets_total``
      (the same asset definition as ``data_checks.unassigned_assets`` / the provisional rule v0);
    - ``unassigned_units`` / ``unassigned_buildings``: of those, no owner yet (sum = ``unassigned_assets``);
    - ``owned_assets`` = assets_total − unassigned; ``owner_units`` = the counted units (= ``denominator``);
    - ``not_counted_assets``: owned assets none of whose units is counted (all owners 소재불명, or a
      재산관리청 left out by the 0014 policy) — kept apart so the next figure means only what it says;
    - ``merged_by_multi_owner`` = (owned_assets − not_counted_assets) − owner_units: assets that
      collapse into one unit because one owner (or one co-owner group) holds several (다물권자 1인,
      시행령 제33조제1항제1호 다목). A NET figure: None (unknown, never a negative or a made-up 0) when
      the units outnumber their assets (e.g. a 국공유·사유 shared 호 counted for both).

    Identity (when merged is not None): assets_total − not_counted_assets − merged_by_multi_owner
    = owner_units + unassigned = ``denominator_all``."""
    unit_ids, standalone_ids = data_checks.building_population_assets(db, scope)
    split = data_checks.unassigned_building_split(db, scope)
    pop_keys = ({asset_key(AssetType.UNIT, i) for i in unit_ids}
                | {asset_key(AssetType.BUILDING, i) for i in standalone_ids})
    counted = [u for u in units if not u.excluded]
    counted_keys = {a for u in counted for a in u.asset_ids} & pop_keys
    assets_total = len(unit_ids) + len(standalone_ids)
    owned = assets_total - split["units"] - split["buildings"]
    not_counted = owned - len(counted_keys)
    net = len(counted_keys) - len(counted)
    return {
        "units_total": len(unit_ids),
        "standalone_total": len(standalone_ids),
        "assets_total": assets_total,
        "owned_assets": owned,
        "not_counted_assets": not_counted if not_counted >= 0 else None,
        "owner_units": len(counted),
        "merged_by_multi_owner": net if net >= 0 and not_counted >= 0 else None,
        "unassigned_units": split["units"],
        "unassigned_buildings": split["buildings"],
    }


# ---- unified (건물 + 순수 토지) rate ------------------------------------------
# 도시정비법 제21조 제1항 제3호 (토지등소유자 100분의 30 이상 해제 요청, 추진위원회 미구성 구역)
# 도시정비법 제21조 제1항 제4호 (주거환경개선사업, 토지등소유자 과반수 해제 동의)
# Statute, not policy: the committee targets (1차/2차) still come from the approved policy.
STATUTORY_TARGETS = (
    ("LEGAL_30", Fraction(3, 10), "GTE"),
    ("LEGAL_MAJORITY", Fraction(1, 2), "GT"),
)


def needed_count(ratio: Fraction, op: str, den: int) -> int:
    """Agreements needed for ``ratio`` over ``den`` (GT: strictly more, GTE: at least)."""
    return math.floor(ratio * den) + 1 if op == "GT" else math.ceil(ratio * den)


def _target_row(key: str, ratio: Fraction, op: str, den_all: int, agree: int) -> dict:
    needed = needed_count(ratio, op, den_all) if den_all else None
    return {"key": key, "num": ratio.numerator, "den": ratio.denominator, "op": op,
            "needed": needed,
            "additional_needed": None if needed is None else max(0, needed - agree)}


def unified_targets(policy: Policy, den_all: int, agree: int) -> list[dict]:
    """Needed agreements for the statutory thresholds and (approved policy only) the committee's
    1차/2차 targets, all over the maximum denominator ``den_all``. Never a 달성 verdict."""
    rows = [_target_row(k, r, op, den_all, agree) for k, r, op in STATUTORY_TARGETS]
    if policy.approved and policy.interim_target_ratio is not None:
        rows.append(_target_row("COMMITTEE_INTERIM", policy.interim_target_ratio, policy.target_op,
                                den_all, agree))
    if policy.approved and policy.target_ratio is not None:
        rows.append(_target_row("COMMITTEE_FINAL", policy.target_ratio, policy.target_op,
                                den_all, agree))
    return rows


def compute_unified(db: Session, scope, policy: Policy, unverified: int, blockers) -> dict:
    """토지등소유자 한 집단 (법 제2조 제9호 가목): BUILDING/UNIT ownerships + LAND ownerships of
    parcels WITHOUT a building (변경 전 모수), clustered by PERSON in one population: 공유 대표 1인,
    다물권자 1인 -- also across a building and a pure lot (시행령 제33조 제1항 제1호 가·다·라목) --,
    재산관리청 per policy, 소재불명 excluded. Read-only; the two population rates are untouched.

    With the policy switch ``land_include_building_lots`` the LAND ownerships of lots UNDER buildings
    (e.g. 대지 of 공동주택 owned by people who hold no 호) count too -- the same switch as the 토지
    rate -- and ``land_count_each_coowner`` keeps their private co-owners apart (구분소유자 각각 1인,
    엑셀 최종목록 v6 기준). Both off (default): unchanged."""
    owners = db.scalars(select(Owner)).all()
    rows = db.scalars(select(Ownership).where(scope.ownership(), land_population_filter(policy))).all()
    units = build_voter_units(
        [EOwner(str(o.id), OwnerKind(o.kind), o.agency_id, o.whereabouts_unknown) for o in owners],
        [EOwnership(str(x.owner_id), asset_key(x.asset_type, x.asset_id), AssetType(x.asset_type).value)
         for x in rows],
        policy, population=None, merge_coowners=not policy.land_count_each_coowner)
    if policy.exclude_public_owners:
        units = [u for u in units if u.kind is not OwnerKind.PUBLIC]
    recs = owner_consents_of(db, {o for u in units for o in u.owner_ids})
    consents = [owner_consent_input(r) for r in recs.values()]
    r = compute_rates(units, consents, policy, unverified, blockers, None)
    un = data_checks.unassigned_assets(db, scope, False)
    out = with_unassigned(rate_json(r), un["BUILDING"] + un["LAND"])
    for k in ("target", "target_reached", "additional_needed", "interim_target",
              "interim_target_reached", "interim_additional_needed", "population"):
        out.pop(k, None)
    out.update({
        "basis": "PERSON_UNIFIED",
        "unassigned_building": un["BUILDING"],
        "unassigned_land": un["LAND"],
        "targets": unified_targets(policy, out["denominator_all"], r.intent_agree),
    })
    return out


def public_units_excluded(db: Session, scope, policy: Policy) -> dict[str, int]:
    """(0014) How many 재산관리청 units the policy left out, per population (PUBLIC owners are one
    unit per agency); 0 while ``exclude_public_owners`` is off."""
    if not policy.exclude_public_owners:
        return {p.value: 0 for p in Population}
    base = (select(func.count(func.distinct(Owner.agency_id)))
            .select_from(Ownership).join(Owner, Owner.id == Ownership.owner_id)
            .where(Owner.kind == OwnerKind.PUBLIC, scope.ownership(), land_population_filter(policy)))
    return {
        "BUILDING": int(db.scalar(base.where(Ownership.asset_type.in_(
            [AssetType.BUILDING, AssetType.UNIT]))) or 0),
        "LAND": int(db.scalar(base.where(Ownership.asset_type == AssetType.LAND)) or 0),
    }


def _public_out(policy: Policy, n: int) -> dict:
    """(0014) ``excluded_public_units`` only when the policy excludes PUBLIC owners (byte-identical
    snapshots otherwise)."""
    return {"excluded_public_units": n} if policy.exclude_public_owners else {}


def land_basis(policy: Policy) -> str:
    """(0013) What the 토지 population is, stored with the land rate so every reader (dashboard,
    public page, exports) describes the snapshot it shows, not today's policy."""
    return "ALL_LOTS" if policy.land_include_building_lots else "BUILDINGLESS"


def _store_unit_results(rows: dict[str, VoterUnitRow], results: list[UnitResult]) -> None:
    for ur in results:
        row = rows.get(ur.voter_id)
        if row is None:
            continue
        vals = {"result": ur.result.value, "agree_count": ur.agree,
                "verified_agree_count": ur.verified_agree, "official": ur.official}
        for k, v in vals.items():
            if getattr(row, k) != v:
                setattr(row, k, v)


def active_population_rows(db: Session, population: Population | None = None) -> list[VoterUnitRow]:
    stmt = select(VoterUnitRow).where(VoterUnitRow.active.is_(True),
                                      VoterUnitRow.population.is_not(None))
    if population is not None:
        stmt = stmt.where(VoterUnitRow.population == population.value)
    return list(db.scalars(stmt.order_by(VoterUnitRow.voter_id)))


def recalculate(db: Session, as_of: date | None = None) -> CalculationSnapshot:
    acquire_lock(db)
    as_of_date = as_of or today_kst()
    policy = current_policy(db)
    kinds = _owner_kinds(db)
    rows = active_population_rows(db)
    pops: dict[Population, list[VoterUnit]] = {p: [] for p in Population}
    for r in rows:
        u = unit_from_row(db, r, kinds)
        pops[u.population].append(u)  # type: ignore[index]
    owner_ids = sorted({o for r in rows for o in r.owner_ids})
    recs = owner_consents_of(db, owner_ids)
    consents = [owner_consent_input(recs[o]) for o in owner_ids if o in recs]
    scope = scope_sql(db)
    breakdown = data_checks.unverified_breakdown(db, scope)
    unverified = unverified_asset_count(db, breakdown)
    blockers = data_checks.blocker_codes(db, scope)
    if policy.approved and policy.area_requirement_applies:
        # the area-based rule is not implemented: never present such a result as official
        blockers.append(AREA_RULE_NOT_IMPLEMENTED)
    rates = compute_population_rates(pops, consents, policy, unverified, blockers)
    by_vid = {r.voter_id: r for r in rows}
    for res in rates.values():
        _store_unit_results(by_vid, list(res.unit_results))
    unassigned = data_checks.unassigned_assets(db, scope, policy.land_include_building_lots)
    public_out = public_units_excluded(db, scope, policy)

    by_source = {
        s.value: n
        for s, n in db.execute(
            select(Ownership.source, func.count())
            .where(scope.ownership())
            .group_by(Ownership.source)
        )
    }
    reasons: list[str] = []
    for res in rates.values():
        for x in res.reasons:
            if x not in reasons:
                reasons.append(x)
    result = {
        "schema": 2,  # 0012: two populations; no combined rate exists any more
        "as_of": as_of_date.isoformat(),
        "policy_version": policy.version,
        "policy": policy_json(policy),
        # True while EITHER rate is provisional (each rate carries its own flag + reasons)
        "provisional": any(r.provisional for r in rates.values()),
        "reasons": reasons,
        # data-level reasons forcing 잠정 (OFFICIAL_LIST_MISSING, ...) — apply to BOTH rates
        "blockers": list(blockers),
        "building_rate": {**with_unassigned(rate_json(rates[Population.BUILDING]), unassigned["BUILDING"]),
                          **_public_out(policy, public_out["BUILDING"]),
                          # (S-4) admin-only: what the 건물 동의 대상 is made of (absent in older snapshots)
                          "composition": building_composition(db, scope, pops[Population.BUILDING])},
        "land_rate": {**with_unassigned(rate_json(rates[Population.LAND]), unassigned["LAND"]),
                      "land_basis": land_basis(policy), **_public_out(policy, public_out["LAND"])},
        # 토지등소유자 한 집단 (건물 + 순수 토지, 사람 단위) -- the legal reading; docs/24
        "unified_rate": compute_unified(db, scope, policy, unverified, blockers),
        # what keeps the rates 잠정 (provisional rule v0): counts per gap kind
        "unverified_breakdown": breakdown,
        "data_source": {
            "unverified_asset_count": unverified,
            "owners_with_consent_target": len(owner_ids),
            "ownerships_by_source": by_source,
            # {present, source, status, confirmed_at} of the 편입 필지 목록
            "official_list": data_checks.official_list_info(db, scope),
            # None until the official list exists (the check does not apply yet)
            "ownerships_outside_scope": data_checks.ownerships_outside_scope_count(db, scope),
        },
    }
    input_hash = _canonical_hash({
        "policy": policy_json(policy),
        "units": [
            {"voter_id": u.voter_id, "population": p.value, "owner_ids": list(u.owner_ids),
             "asset_ids": list(u.asset_ids), "excluded": u.excluded}
            for p in Population for u in pops[p]
        ],
        "consents": [
            {"owner_id": c.owner_id, "intent": c.intent.value,
             "document_verified": c.document_verified,
             "agreed_on": c.agreed_on.isoformat() if c.agreed_on else None}
            for c in consents
        ],
        "unverified_asset_count": unverified,
        "blockers": list(blockers),
        "as_of": as_of_date.isoformat(),
    })
    snap = CalculationSnapshot(
        as_of=(datetime.now(UTC) if as_of is None
               else datetime.combine(as_of, time.min, tzinfo=KST)),
        policy_version=policy.version,
        input_hash=input_hash,
        result=result,
        created_at=func.clock_timestamp(),
    )
    db.add(snap)
    db.flush()
    return snap


def latest_snapshot(db: Session) -> CalculationSnapshot | None:
    return db.scalars(
        select(CalculationSnapshot)
        .order_by(CalculationSnapshot.created_at.desc(), CalculationSnapshot.id.desc())
        .limit(1)
    ).first()


SUMMARY_KEYS = (
    "as_of", "policy_version", "provisional", "reasons", "blockers", "unverified_breakdown",
    "building_rate", "land_rate", "unified_rate",
)


SNAPSHOT_OUTDATED = "SNAPSHOT_OUTDATED"
# keys of a pre-0012 result that described the ONE combined rate: never read again (no alias)
_LEGACY_RATE_KEYS = (
    "denominator", "counts_by_intent", "intent_agree", "intent_rate", "intent_rate_float",
    "official_agree", "official_rate", "official_rate_float", "target_reached",
    "additional_needed", "agree_incomplete_joint", "incomplete_joint_by_reason",
)


def official_list_of(data_source: dict | None) -> dict:
    """The snapshot's list info as a dict; snapshots before migration 0006 stored a bool."""
    v = (data_source or {}).get("official_list")
    if isinstance(v, dict):
        return v
    return {"present": bool(v), "source": None, "status": None, "confirmed_at": None}


def _rate_view(rate: dict | None) -> dict | None:
    if not isinstance(rate, dict):
        return None
    out = dict(rate)
    if out.get("provisional"):  # defensive: never "achieved" while provisional
        out["official_rate"] = None
        out["official_rate_float"] = None
        out["target_reached"] = None
        out["additional_needed"] = None
        if "interim_target" in out:
            out["interim_target_reached"] = None
            out["interim_additional_needed"] = None
    return out


def effective_result(result: dict | None) -> dict:
    """The one reading of a stored snapshot result used by every consumer (public, dashboard,
    consent summary, exports).

    A result WITHOUT ``building_rate`` was written before migration 0012: it holds ONE combined
    rate over mixed voter units, which is neither the 건물 nor the 토지 rate, so it is never
    relabelled as either (no alias). It is read as outdated: both rates None (shown as 산정 불가 /
    재계산 전), provisional, reason SNAPSHOT_OUTDATED, until the next recalculation writes a
    current snapshot."""
    res = dict(result or {})
    if not res:
        return res
    if "building_rate" not in res:
        for k in _LEGACY_RATE_KEYS:
            res.pop(k, None)
        res["provisional"] = True
        res["blockers"] = [*(res.get("blockers") or []), SNAPSHOT_OUTDATED]
        res["reasons"] = [*(res.get("reasons") or []), SNAPSHOT_OUTDATED]
        res["building_rate"] = None
        res["land_rate"] = None
        return res
    res["building_rate"] = _rate_view(res.get("building_rate"))
    res["land_rate"] = _rate_view(res.get("land_rate"))
    return res


def summary_of(snap: CalculationSnapshot | None) -> dict | None:
    if snap is None:
        return None
    res = effective_result(snap.result)
    out = {k: res.get(k) for k in SUMMARY_KEYS}
    out["snapshot_id"] = str(snap.id)
    return out


# ---- consent edits (per OWNER) ----------------------------------------------
def _lock_owner_consent(db: Session, owner_id: uuid.UUID) -> OwnerConsent | None:
    return db.scalars(
        select(OwnerConsent)
        .where(OwnerConsent.owner_id == owner_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()


def owner_unit_rows(db: Session, owner_id: uuid.UUID | str) -> list[VoterUnitRow]:
    """The ACTIVE population units (건물 / 토지) the owner belongs to."""
    return list(db.scalars(
        select(VoterUnitRow)
        .where(VoterUnitRow.active.is_(True), VoterUnitRow.population.is_not(None),
               VoterUnitRow.owner_ids.contains([str(owner_id)]))
        .order_by(VoterUnitRow.population, VoterUnitRow.voter_id)))


def set_owner_consent(
    db: Session,
    owner_id: uuid.UUID,
    patch: ConsentPatch,
    expected_version: int,
    actor_id: uuid.UUID | None,
    recalc: bool = True,
) -> OwnerConsent:
    """Apply ``patch`` to ONE owner's consent atomically. Role checks are the caller's job.

    Raises StaleVersion (expected_version mismatch or lost compare-and-set), ConsentNotFound
    (no consent record: the owner holds no in-scope ownership yet), ConsentConflict
    ("OWNER_NOT_IN_ANY_UNIT": the owner is no longer in any active unit, so the entry would
    count nowhere). Any exception rolls back the savepoint: no history, audit, snapshot or
    field change.
    """
    changes = patch.changes()
    try:
        with db.begin_nested():
            # Advisory lock FIRST, like rebuild/recalculate (same lock order everywhere).
            acquire_lock(db)
            rec = _lock_owner_consent(db, owner_id)
            if rec is None:
                raise ConsentNotFound(str(owner_id))
            if not owner_unit_rows(db, owner_id):
                raise ConsentConflict("OWNER_NOT_IN_ANY_UNIT")
            if rec.version != expected_version:
                raise StaleVersion(rec.version)
            before = owner_consent_state(rec)
            was_agree = Intent(rec.intent) is Intent.AGREE
            for k, v in changes.items():
                setattr(rec, k, v)
            after_pre = owner_consent_state(rec)
            # A verification only covers the consent it was given for: any change to the intent
            # or the submitted document voids it, unless this same patch (from a verifier role,
            # enforced by the API) re-verifies.
            touched = any(before[f] != after_pre[f] for f in _VERIFICATION_INPUTS)
            reverified = changes.get("document_verified") is True
            verification_reset = False
            if touched and not reverified and rec.document_verified:
                rec.document_verified = False
                verification_reset = True
            if reverified and not rec.document_submitted:
                raise ConsentInvalid("document_verified requires a submitted document")
            if Intent(rec.intent) is Intent.AGREE and not was_agree:
                rec.agreed_on = rec.confirmed_on or today_kst()
            elif Intent(rec.intent) is not Intent.AGREE and was_agree:
                rec.agreed_on = None  # the agreement no longer stands
            rec.updated_by = actor_id
            # version_id_col: UPDATE ... WHERE version = :loaded (compare-and-set).
            db.flush()
            after = owner_consent_state(rec)
            history_after = {**after, "verification_reset": True} if verification_reset else after
            owner_history(db, owner_id, before, history_after, actor_id)
            write_audit(
                db, actor_id, "consent.update", f"owner_consent:{owner_id}",
                {"fields": sorted(changes), "intent_before": before["intent"],
                 "intent_after": after["intent"], "version": rec.version,
                 "verification_reset": verification_reset},
            )
            if recalc:  # bulk callers (imports) recalculate once at the end
                recalculate(db)
    except StaleDataError:
        current = db.scalar(
            select(OwnerConsent.version).where(OwnerConsent.owner_id == owner_id)
        )
        raise StaleVersion(current) from None
    return rec


def remove_owner_consent(db: Session, owner: Owner, actor_id, reason: str,
                         replaced_by: uuid.UUID | None = None) -> dict | None:
    """Before an owner row is deleted (provisional-owner replace): the consent record is deleted
    with a closing history row (the history keeps owner_id; no FK). Returns the old state."""
    rec = db.scalars(select(OwnerConsent).where(OwnerConsent.owner_id == owner.id)).first()
    if rec is None:
        return None
    state = owner_consent_state(rec)
    after = {**state, "removed": True, "reason": reason, "system": True}
    if replaced_by is not None:
        after["replaced_by_owner"] = str(replaced_by)
    owner_history(db, owner.id, state, after, actor_id)
    db.delete(rec)
    db.flush()
    return state


def threshold_of(db: Session, row: VoterUnitRow, policy: Policy | None = None) -> Fraction:
    return unit_threshold(unit_from_row(db, row), policy or current_policy(db))
