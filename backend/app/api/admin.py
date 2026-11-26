from fastapi import APIRouter, Depends

from app.security.rbac import Role, require_role

router = APIRouter(prefix="/api/admin", tags=["admin"])

_ANY_STAFF = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)


# Stub probe; Task 6 replaces this module with the real asset routes.
@router.get("/assets/parcels")
def list_parcels(_=Depends(_ANY_STAFF)) -> dict:
    return {"items": [], "total": 0}
