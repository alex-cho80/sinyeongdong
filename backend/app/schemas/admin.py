import unicodedata
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.engine.types import OwnerKind
from app.models.people import AssetType

T = TypeVar("T")

PNU = Annotated[str, Field(pattern=r"^\d{19}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int


# ---- parcels ----------------------------------------------------------------
class ParcelCreate(Strict):
    pnu: PNU
    address: str | None = Field(default=None, max_length=300)
    jimok: str | None = Field(default=None, max_length=50)
    area_m2: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class ParcelUpdate(Strict):
    address: str | None = Field(default=None, max_length=300)
    jimok: str | None = Field(default=None, max_length=50)
    area_m2: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class ParcelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    pnu: str
    address: str | None
    jimok: str | None
    area_m2: Decimal | None
    source: str
    # (D') 공유지연명 reference — counts/class only (migration 0010)
    parcel_co_owner_count: int | None = None
    parcel_ownership_class: str | None = None
    parcel_owner_ref_at: datetime | None = None
    parcel_owner_ref_source: str | None = None
    created_at: datetime
    updated_at: datetime


# ---- buildings --------------------------------------------------------------
class _BuildingFields(Strict):
    mgmt_bld_no: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=200)
    main_use_name: str | None = Field(default=None, max_length=100)
    etc_use_text: str | None = None
    floors: int | None = Field(default=None, ge=0)
    total_floor_area_m2: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
    household_count: int | None = Field(default=None, ge=0)
    dwelling_count: int | None = Field(default=None, ge=0)


class BuildingCreate(_BuildingFields):
    register_id: str = Field(min_length=1, max_length=64)
    name_hint_villa: bool = False
    parcel_ids: list[uuid.UUID] = Field(default_factory=list)


class BuildingUpdate(_BuildingFields):
    # housing_type* fields are deliberately absent (Task 9A); extra="forbid" rejects them.
    name_hint_villa: bool | None = None
    parcel_ids: list[uuid.UUID] | None = None

    @model_validator(mode="after")
    def _no_null(self):
        for n in ("name_hint_villa", "parcel_ids"):
            if n in self.model_fields_set and getattr(self, n) is None:
                raise ValueError(f"{n} must not be null")
        return self


class BuildingOut(BaseModel):
    id: uuid.UUID
    register_id: str
    mgmt_bld_no: str | None
    name: str | None
    main_use_name: str | None
    etc_use_text: str | None
    floors: int | None
    total_floor_area_m2: Decimal | None
    household_count: int | None
    dwelling_count: int | None
    name_hint_villa: bool
    housing_type: str
    parcel_ids: list[uuid.UUID]
    source: str
    created_at: datetime
    updated_at: datetime
    # REGISTER | API_ADDRESS | API_ADDRESS_LOT | MANUAL | IMPORT | None (no name)
    name_source: str | None = None
    # jibun address of a linked parcel: the UI's neutral label for a nameless building
    # ("이름 없음 · 신영동 214-39"), never a made-up name
    parcel_address: str | None = None


# ---- units ------------------------------------------------------------------
class UnitCreate(Strict):
    dong: str | None = Field(default=None, max_length=50)
    ho: str | None = Field(default=None, max_length=50)
    register_unit_id: str | None = Field(default=None, max_length=64)


class UnitUpdate(UnitCreate):
    pass


class UnitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    building_id: uuid.UUID
    dong: str | None
    ho: str | None
    register_unit_id: str | None
    source: str
    created_at: datetime
    updated_at: datetime


class UnitOwnerOut(BaseModel):
    owner_id: uuid.UUID
    display_name: str
    is_provisional: bool = False
    # (0014) PRIVATE | PUBLIC — the UI marks a PUBLIC owner '산정 제외(공공)' when the policy excludes them
    kind: str = "PRIVATE"


class UnitListOut(UnitOut):
    """A 호 in the 세대 list: its UNIT owners (never contact) and, when an owner exists and the
    unit is in the calculation, the consent row of its voter unit (the /api/admin/consents row
    shape, so the existing PUT + version + history are reused). None = no consent target yet."""
    owners: list[UnitOwnerOut] = []
    consent: dict | None = None


class UnitAcrossOut(UnitListOut):
    """(F) A 호 in the cross-building list: the per-building row plus its building's label fields."""
    building_name: str | None = None
    building_register_id: str
    building_parcel_address: str | None = None


class ProvisionalBulk(Strict):
    unit_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class ProvisionalReplace(Strict):
    owner_id: uuid.UUID
    verified: bool


class UnitsSummary(BaseModel):
    units: int
    owner_missing: int
    agree: int


class UnitAcrossPage(BaseModel):
    items: list[UnitAcrossOut]
    total: int
    summary: UnitsSummary


# ---- owners -----------------------------------------------------------------
AGENCY_CONTROL_CHARS = "agency_id must not contain control characters"


def normalise_agency(v: str | None) -> str | None:
    """재산관리청 grouping key (PUBLIC owners with the same value are ONE 토지등소유자). It is a name
    the user types (e.g. 서울특별시, 종로구) or an older code (e.g. SEOUL) — not an official code.
    Trimmed and inner whitespace collapsed so repeated entries stay identical; control characters are
    refused; empty -> None. Any script (Hangul, Latin, digits) is accepted; max 64 characters."""
    if v is None:
        return None
    if any(unicodedata.category(ch).startswith("C") and ch not in " \t\n\r" for ch in v):
        raise ValueError(AGENCY_CONTROL_CHARS)
    out = " ".join(v.split())
    return out or None

WHEREABOUTS_NOTE_REQUIRED = "whereabouts_note is required when whereabouts_unknown is true"
WHEREABOUTS_ROLES = frozenset({"ADMIN", "SUPER_ADMIN"})
class OwnerCreate(Strict):
    kind: OwnerKind  # required: no silent default
    display_name: str = Field(min_length=1, max_length=200)
    agency_id: str | None = Field(default=None, max_length=64)
    rrn_absent_in_register: bool = False
    address_mismatch: bool = False
    # 소재불명 excludes the owner from the denominator: ADMIN/SUPER_ADMIN only (enforced
    # by the API / import) and always with a written basis (whereabouts_note).
    whereabouts_unknown: bool = False
    whereabouts_note: str | None = Field(default=None, max_length=500)
    contact: str | None = Field(default=None, max_length=200)  # ADMIN/SUPER_ADMIN only

    _agency = field_validator("agency_id", mode="before")(lambda v: normalise_agency(v) if isinstance(v, str) else v)

    @model_validator(mode="after")
    def _public_needs_agency(self):
        if self.kind == OwnerKind.PUBLIC and not self.agency_id:
            raise ValueError("agency_id is required when kind is PUBLIC")
        if self.whereabouts_unknown and not (self.whereabouts_note or "").strip():
            raise ValueError(WHEREABOUTS_NOTE_REQUIRED)
        return self


class OwnerUpdate(Strict):
    kind: OwnerKind | None = None
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    agency_id: str | None = Field(default=None, max_length=64)
    rrn_absent_in_register: bool | None = None
    address_mismatch: bool | None = None
    whereabouts_unknown: bool | None = None
    whereabouts_note: str | None = Field(default=None, max_length=500)
    contact: str | None = Field(default=None, max_length=200)
    # (G) 이름 확정 clears it; an owner is never made provisional by hand (only false is accepted)
    is_provisional: bool | None = None

    _agency = field_validator("agency_id", mode="before")(lambda v: normalise_agency(v) if isinstance(v, str) else v)

    @model_validator(mode="after")
    def _no_null(self):
        for n in (
            "kind", "display_name", "rrn_absent_in_register", "address_mismatch",
            "whereabouts_unknown", "is_provisional",
        ):
            if n in self.model_fields_set and getattr(self, n) is None:
                raise ValueError(f"{n} must not be null")
        if self.is_provisional:
            raise ValueError("is_provisional can only be cleared")
        return self


class OwnershipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    owner_id: uuid.UUID
    asset_type: AssetType
    asset_id: uuid.UUID
    share_num: int
    share_den: int
    verified: bool
    source: str
    created_at: datetime


class OwnerOut(BaseModel):
    """`contact` is intentionally NOT declared: it exists only on OwnerAdminOut."""

    id: uuid.UUID
    kind: OwnerKind
    agency_id: str | None
    display_name: str
    rrn_absent_in_register: bool
    address_mismatch: bool
    whereabouts_unknown: bool
    whereabouts_note: str | None
    source: str
    is_provisional: bool = False
    created_at: datetime
    updated_at: datetime
    ownerships: list[OwnershipOut] | None = None


class OwnerAdminOut(OwnerOut):
    contact: str | None
    # True when a contact is stored but cannot be decrypted with the current
    # CONNECTION_ENC_KEY (key changed without re-encryption): contact is then null.
    contact_unreadable: bool = False


# ---- ownerships -------------------------------------------------------------
class OwnershipCreate(Strict):
    owner_id: uuid.UUID
    asset_type: AssetType  # required
    asset_id: uuid.UUID
    share_num: int | None = None
    share_den: int | None = None
    verified: bool

    @model_validator(mode="after")
    def _shares(self):
        if (self.share_num is None) != (self.share_den is None):
            raise ValueError("share_num and share_den must be given together")
        if self.share_num is not None:
            if self.share_den <= 0 or not (0 <= self.share_num <= self.share_den):
                raise ValueError("invalid share")
        return self


class OwnershipUpdate(Strict):
    share_num: int | None = None
    share_den: int | None = None
    verified: bool | None = None

    @model_validator(mode="after")
    def _no_null(self):
        for n in ("share_num", "share_den", "verified"):
            if n in self.model_fields_set and getattr(self, n) is None:
                raise ValueError(f"{n} must not be null")
        return self
