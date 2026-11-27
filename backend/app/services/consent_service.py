"""Consent service: voter-unit rebuild, consent edits and rate recalculation.

Nothing here commits. Callers own the transaction; ``set_consent`` runs its
whole unit of work (version check -> update -> history -> audit -> recalculate)
inside a SAVEPOINT so a failure leaves no partial state behind.

Rebuild and recalculation serialise on one transaction-scoped advisory lock so
voter-unit upserts never race and snapshots are produced in commit order.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, date, datetime, time, timedelta, timezone
from fractions import Fraction

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.audit import write_audit
from app.engine.rates import ConsentInput, RateResult, compute_rates
from app.engine.types import Intent, OwnerKind, Policy, VoterUnit
from app.engine.types import Owner as EOwner
from app.engine.types import Ownership as EOwnership
from app.engine.units import build_voter_units
from app.models import (
    AssetType,
    CalculationSnapshot,
    ConsentHistory,
    ConsentPolicy,
    ConsentRecord,
    Owner,
    Ownership,
    VoterUnitRow,
)
from app.schemas.consent import ConsentPatch
from app.services import data_checks
from app.services.scope import scope_sql

KST = timezone(timedelta(hours=9))  # Korea has no DST

# Used until a SUPER_ADMIN approves a policy. Never persisted; every summary
# computed with it is provisional (no target_ratio -> no "achieved" verdict).
PROVISIONAL_POLICY = Policy(
    version=0,
    approved=False,
    target_ratio=None,
    target_op="GTE",
    joint_rep_threshold=Fraction(3, 4),
    area_requirement_applies=False,
)

_LOCK_KEY = 2026_1126_07
AREA_RULE_NOT_IMPLEMENTED = "AREA_RULE_NOT_IMPLEMENTED"


class StaleVersion(Exception):
    def __init__(self, current_version: int | None):
        super().__init__("stale_version")
        self.current_version = current_version


class ConsentNotFound(Exception):
    pass


class ConsentInvalid(Exception):
    """Semantically invalid patch (422). Message is fixed text, never input."""


class JointCountMismatch(ConsentInvalid):
    """joint_total_count differs from the number of owners of the voter unit (R6)."""

    def __init__(self, expected_total: int):
        super().__init__("joint_total_count_mismatch")
        self.expected_total = expected_total


def check_joint_total(owner_count: int, total: int | None) -> None:
    """The co-owner total must be the unit's owner count (persons; D4 persons-vs-shares is an
    open owner decision, docs/09 §7). ``None`` (counts cleared) is always allowed."""
    if total is not None and total != owner_count:
        raise JointCountMismatch(owner_count)


# Fields whose change voids an existing document verification.
_VERIFICATION_INPUTS = ("intent", "joint_agree_count", "joint_total_count", "document_submitted")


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
    }


def record_state(rec: ConsentRecord) -> dict:
    """History snapshot of a record (never contains owner contact)."""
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


def _history(db: Session, voter_id: str, before, after, actor_id) -> None:
    # clock_timestamp(): ordering by created_at must follow write order even
    # within one transaction (now() is the transaction start time).
    db.add(
        ConsentHistory(
            voter_id=voter_id, before=before, after=after, changed_by=actor_id,
            created_at=func.clock_timestamp(), changed_at=func.clock_timestamp(),
        )
    )


# ---- voter units ------------------------------------------------------------
def rebuild_voter_units(db: Session) -> list[VoterUnitRow]:
    """Recompute voter units from owners/ownerships and UPSERT them by voter_id.

    Units produced by the engine are upserted (active) and get a ConsentRecord
    (intent UNKNOWN) if they have none. Existing rows the engine no longer
    produces are deactivated, never deleted; their record and history are kept
    and a ``{"superseded": true}`` history row is written. Returns active rows.
    """
    acquire_lock(db)
    policy = current_policy(db)
    owners = db.scalars(select(Owner)).all()
    # Only ownerships of IN-SCOPE assets (official 편입 필지 list) create voter
    # units; an owner whose only ownerships are outside gets none (OUTSIDE_DISTRICT).
    ownerships = db.scalars(select(Ownership).where(scope_sql(db).ownership())).all()
    units = build_voter_units(
        [EOwner(str(o.id), OwnerKind(o.kind), o.agency_id, o.whereabouts_unknown)
         for o in owners],
        [EOwnership(str(x.owner_id), asset_key(x.asset_type, x.asset_id))
         for x in ownerships],
        policy,
    )
    existing = {r.voter_id: r for r in db.scalars(select(VoterUnitRow))}
    records = {r.voter_id: r for r in db.scalars(select(ConsentRecord))}
    unit_ids = {u.voter_id for u in units}
    owner_to_unit = {oid: u.voter_id for u in units for oid in u.owner_ids}

    active_rows: list[VoterUnitRow] = []
    reactivated: list[str] = []
    for u in units:
        vals = {
            "owner_ids": list(u.owner_ids),
            "asset_ids": list(u.asset_ids),
            "excluded": u.excluded,
            "reasons": list(u.reasons),
            "policy_version": policy.version,
        }
        row = existing.get(u.voter_id)
        if row is None:
            row = VoterUnitRow(voter_id=u.voter_id, active=True, **vals)
            db.add(row)
        else:
            if not row.active:
                row.active = True
                reactivated.append(u.voter_id)
            for k, v in vals.items():
                if getattr(row, k) != v:
                    setattr(row, k, v)
        active_rows.append(row)
    db.flush()

    for u in units:
        if u.voter_id not in records:
            rec = ConsentRecord(voter_id=u.voter_id, intent=Intent.UNKNOWN)
            db.add(rec)
            records[u.voter_id] = rec
    # System changes (rebuild): changed_by stays NULL (no user did it; users.id is an FK, so
    # there is no "system" user row) and the after-state carries "system": true.
    for vid in reactivated:
        state = record_state(records[vid])
        _history(db, vid, state, {**state, "reactivated": True, "system": True}, None)
    for vid, row in existing.items():
        if vid in unit_ids or not row.active:
            continue
        row.active = False
        rec = records.get(vid)
        state = record_state(rec) if rec is not None else None
        superseded_by = sorted({owner_to_unit[o] for o in row.owner_ids if o in owner_to_unit})
        _history(
            db, vid, state,
            {**(state or {}), "superseded": True, "superseded_by": superseded_by, "system": True},
            None,
        )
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
    )


def consent_input(rec: ConsentRecord) -> ConsentInput:
    return ConsentInput(
        voter_id=rec.voter_id,
        intent=Intent(rec.intent),
        document_verified=rec.document_verified,
        agreed_on=rec.agreed_on,
        joint_agree_ratio=rec.joint_fraction,  # exact Fraction(count, total) or None
        joint_total_count=rec.joint_total_count,  # checked against the owner count (stale)
    )


def unverified_breakdown(db: Session) -> dict[str, int]:
    """Per-kind counts of the provisional rule v0 (see ``data_checks``)."""
    return data_checks.unverified_breakdown(db)


def unverified_asset_count(db: Session, breakdown: dict[str, int] | None = None) -> int:
    """소유권 미확인 total — provisional rule v0, needs 행정기관 확인.

    Sum of: unverified Ownership rows; Parcels with no LAND ownership;
    buildings WITHOUT units that have no BUILDING ownership; building units
    with no UNIT ownership. A building with units is judged by its units only
    (never counted twice). Any non-zero value keeps the rate provisional.
    """
    bd = breakdown if breakdown is not None else unverified_breakdown(db)
    return int(sum(bd[k] for k in data_checks.BLOCKER_KEYS))


# ---- recalculation ----------------------------------------------------------
def _canonical_hash(obj) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def recalculate(db: Session, as_of: date | None = None) -> CalculationSnapshot:
    acquire_lock(db)
    as_of_date = as_of or today_kst()
    policy = current_policy(db)
    kinds = _owner_kinds(db)
    rows = db.scalars(
        select(VoterUnitRow)
        .where(VoterUnitRow.active.is_(True))
        .order_by(VoterUnitRow.voter_id)
    ).all()
    units = [unit_from_row(db, r, kinds) for r in rows]
    unit_ids = [u.voter_id for u in units]
    recs = db.scalars(
        select(ConsentRecord)
        .where(ConsentRecord.voter_id.in_(unit_ids))
        .order_by(ConsentRecord.voter_id)
    ).all() if unit_ids else []
    consents = [consent_input(r) for r in recs]
    scope = scope_sql(db)
    breakdown = data_checks.unverified_breakdown(db, scope)
    unverified = unverified_asset_count(db, breakdown)
    blockers = data_checks.blocker_codes(db, scope)
    if policy.approved and policy.area_requirement_applies:
        # the area-based rule is not implemented: never present such a result as official
        blockers.append(AREA_RULE_NOT_IMPLEMENTED)
    res: RateResult = compute_rates(units, consents, policy, unverified, blockers)

    intents = {c.voter_id: c.intent for c in consents}
    counts = {i.value: 0 for i in Intent}
    for u in units:
        if not u.excluded:
            counts[intents.get(u.voter_id, Intent.UNKNOWN).value] += 1
    by_source = {
        s.value: n
        for s, n in db.execute(
            select(Ownership.source, func.count())
            .where(scope.ownership())
            .group_by(Ownership.source)
        )
    }
    provisional = res.provisional
    result = {
        "as_of": as_of_date.isoformat(),
        "policy_version": policy.version,
        "policy": policy_json(policy),
        "provisional": provisional,
        "reasons": list(res.reasons),
        # data-level reasons forcing 잠정 (OFFICIAL_LIST_MISSING, ...), subset of reasons
        "blockers": list(blockers),
        "denominator": res.denominator,
        "counts_by_intent": counts,
        "intent_agree": res.intent_agree,
        # AGREE units counted in neither rate because the co-owner consent is not established
        # (counts missing / stale / below threshold): counts_by_intent.AGREE - intent_agree
        "agree_incomplete_joint": res.agree_incomplete_joint,
        "incomplete_joint_by_reason": dict(res.incomplete_joint_by_reason),
        "intent_rate": frac_json(res.intent_rate),
        "intent_rate_float": frac_float(res.intent_rate),
        "official_agree": res.official_agree,
        "official_rate": frac_json(res.official_rate),
        "official_rate_float": frac_float(res.official_rate),
        # A provisional count must never read as "achieved".
        "target_reached": None if provisional else res.target_reached,
        "additional_needed": None if provisional else res.additional_needed,
        # what keeps the rate 잠정 (provisional rule v0): counts per gap kind
        "unverified_breakdown": breakdown,
        "data_source": {
            "unverified_asset_count": unverified,
            "voter_units": len(units),
            "excluded_units": sum(1 for u in units if u.excluded),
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
            {"voter_id": u.voter_id, "owner_ids": list(u.owner_ids),
             "asset_ids": list(u.asset_ids), "excluded": u.excluded}
            for u in units
        ],
        "consents": [
            {"voter_id": c.voter_id, "intent": c.intent.value,
             "document_verified": c.document_verified,
             "agreed_on": c.agreed_on.isoformat() if c.agreed_on else None,
             "joint_agree_ratio": frac_json(c.joint_agree_ratio),
             "joint_total_count": c.joint_total_count}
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
    "as_of", "policy_version", "provisional", "reasons", "denominator",
    "counts_by_intent", "intent_agree", "intent_rate", "intent_rate_float",
    "official_agree", "official_rate", "official_rate_float",
    "target_reached", "additional_needed", "unverified_breakdown", "blockers",
    "agree_incomplete_joint", "incomplete_joint_by_reason",
)


SNAPSHOT_OUTDATED = "SNAPSHOT_OUTDATED"


def official_list_of(data_source: dict | None) -> dict:
    """The snapshot's list info as a dict; snapshots before migration 0006 stored a bool."""
    v = (data_source or {}).get("official_list")
    if isinstance(v, dict):
        return v
    return {"present": bool(v), "source": None, "status": None, "confirmed_at": None}


def agree_incomplete_joint_of(res: dict) -> int:
    """AGREE units the rates did not count. Stored since pre-merge fix 3; for older snapshots
    it is exactly counts_by_intent.AGREE - intent_agree (both over non-excluded units)."""
    if res.get("agree_incomplete_joint") is not None:
        return int(res["agree_incomplete_joint"])
    agree = (res.get("counts_by_intent") or {}).get("AGREE")
    num = res.get("intent_agree")
    if agree is None or num is None:
        return 0
    return max(0, int(agree) - int(num))


def effective_result(result: dict | None) -> dict:
    """The one reading of a stored snapshot result used by every consumer (public, dashboard,
    consent summary). A result WITHOUT a ``blockers`` key was written by an engine older than
    the scope / MOCK / area checks (R3): its ``provisional: false`` was decided without them,
    so it is read as provisional (official rate and target verdict withheld, reason
    SNAPSHOT_OUTDATED) until the next recalculation writes a current snapshot."""
    res = dict(result or {})
    if res and "agree_incomplete_joint" not in res:
        res["agree_incomplete_joint"] = agree_incomplete_joint_of(res)
        res.setdefault("incomplete_joint_by_reason", None)  # unknown for old snapshots
    if res and "blockers" not in res:
        res["provisional"] = True
        res["official_rate"] = None
        res["official_rate_float"] = None
        res["target_reached"] = None
        res["additional_needed"] = None
        res["blockers"] = [SNAPSHOT_OUTDATED]
        res["reasons"] = [*(res.get("reasons") or []), SNAPSHOT_OUTDATED]
    return res


def summary_of(snap: CalculationSnapshot | None) -> dict | None:
    if snap is None:
        return None
    res = effective_result(snap.result)
    out = {k: res.get(k) for k in SUMMARY_KEYS}
    if out["provisional"]:  # defensive: never "achieved" while provisional
        out["target_reached"] = None
        out["additional_needed"] = None
    out["snapshot_id"] = str(snap.id)
    return out


# ---- consent edits ----------------------------------------------------------
def _lock_record(db: Session, voter_id: str) -> ConsentRecord | None:
    return db.scalars(
        select(ConsentRecord)
        .where(ConsentRecord.voter_id == voter_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()


def set_consent(
    db: Session,
    voter_id: str,
    patch: ConsentPatch,
    expected_version: int,
    actor_id: uuid.UUID | None,
    recalc: bool = True,
) -> ConsentRecord:
    """Apply ``patch`` atomically. Role checks are the caller's job.

    Raises StaleVersion (expected_version mismatch or lost compare-and-set),
    ConsentNotFound, ConsentConflict("VOTER_UNIT_INACTIVE"). Any exception
    rolls back the savepoint: no history, audit, snapshot or field change.
    """
    changes = patch.changes()
    try:
        with db.begin_nested():
            # Advisory lock FIRST, like rebuild/recalculate: a rebuild cannot deactivate this
            # unit between the "active" check below and the save, and the lock order
            # (advisory -> row) is the same everywhere (no deadlock with recalculate).
            acquire_lock(db)
            # Row lock: concurrent editors queue here and then see the new version.
            rec = _lock_record(db, voter_id)
            if rec is None:
                raise ConsentNotFound(voter_id)
            row = db.scalars(
                select(VoterUnitRow).where(VoterUnitRow.voter_id == voter_id)
            ).one()
            if not row.active:
                raise ConsentConflict("VOTER_UNIT_INACTIVE")
            if rec.version != expected_version:
                raise StaleVersion(rec.version)
            if "joint_total_count" in changes:  # R6: checked against the CURRENT owner set
                check_joint_total(len(row.owner_ids), changes["joint_total_count"])
            before = record_state(rec)
            was_agree = Intent(rec.intent) is Intent.AGREE
            for k, v in changes.items():
                setattr(rec, k, v)
            after_pre = record_state(rec)
            # A verification only covers the consent it was given for: any change
            # to intent / joint ratio / submitted document voids it, unless this
            # same patch (from a verifier role, enforced by the API) re-verifies.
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
            after = record_state(rec)
            history_after = {**after, "verification_reset": True} if verification_reset else after
            _history(db, voter_id, before, history_after, actor_id)
            write_audit(
                db, actor_id, "consent.update", f"consent:{voter_id}",
                {"fields": sorted(changes), "intent_before": before["intent"],
                 "intent_after": after["intent"], "version": rec.version,
                 "verification_reset": verification_reset},
            )
            if recalc:  # bulk callers (imports) recalculate once at the end
                recalculate(db)
    except StaleDataError:
        current = db.scalar(
            select(ConsentRecord.version).where(ConsentRecord.voter_id == voter_id)
        )
        raise StaleVersion(current) from None
    return rec
