"""Extension points called by API endpoints and bulk services."""

from sqlalchemy.orm import Session


def after_data_change(db: Session) -> None:
    """THE recalculation hook: call it (flushed, before commit) after EVERY data
    mutation that can touch the calculation — assets (parcels, buildings, units,
    building-parcel links), owners, ownerships, the official parcel list
    (DistrictParcel), policies, imports / rollbacks and public-data syncs.

    Rebuilds voter units (the scope and the owner graph may have changed) and
    stores a new snapshot inside the caller's transaction; no commit here, so a
    failure rolls back the mutation too. ``tests/api/test_recalc_hook.py``
    checks that every mutating admin/super route either calls this hook or is
    allow-listed with a reason.
    """
    from app.services.consent_service import rebuild_voter_units, recalculate

    rebuild_voter_units(db)
    recalculate(db)


# Backwards-compatible name used by older call sites.
after_ownership_change = after_data_change
