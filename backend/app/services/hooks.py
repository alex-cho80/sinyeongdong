"""Extension points called by API endpoints."""

from sqlalchemy.orm import Session


def after_ownership_change(db: Session) -> None:
    """Called (flushed, before commit) after any owner/ownership mutation.

    Rebuilds voter units and stores a new snapshot inside the caller's
    transaction; no commit here, so a failure rolls back the mutation too.
    """
    from app.services.consent_service import rebuild_voter_units, recalculate

    rebuild_voter_units(db)
    recalculate(db)
