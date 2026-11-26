"""Extension points called by API endpoints; implemented by later tasks."""

from sqlalchemy.orm import Session


def after_ownership_change(db: Session) -> None:
    """Called (flushed, before commit) after any owner/ownership mutation.

    No-op for now; Task 7 wires consent_service.rebuild_voter_units here.
    """
    return None
