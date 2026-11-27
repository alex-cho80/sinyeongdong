import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum

from geoalchemy2 import Geometry
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdTimestampMixin, SourceMixin, enum_check, source_check, str_enum


PARCEL_LIST_UNCONFIRMED = "UNCONFIRMED"
PARCEL_LIST_CONFIRMED = "CONFIRMED"


class HousingType(str, Enum):
    DETACHED = "DETACHED"
    MULTI_HOUSEHOLD = "MULTI_HOUSEHOLD"
    MULTI_UNIT = "MULTI_UNIT"
    ROW_HOUSE = "ROW_HOUSE"
    APARTMENT = "APARTMENT"
    NON_RESIDENTIAL = "NON_RESIDENTIAL"
    OTHER = "OTHER"
    UNCLASSIFIED = "UNCLASSIFIED"


class District(IdTimestampMixin, Base):
    __tablename__ = "districts"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    designation_notice: Mapped[str | None] = mapped_column(Text)
    change_notice: Mapped[str | None] = mapped_column(Text)
    boundary_status: Mapped[str] = mapped_column(
        String(30), default="UNKNOWN", server_default="UNKNOWN", nullable=False
    )
    # 편입 필지 목록 (DistrictParcel rows of this district): where it came from and whether
    # the 구청 confirmed it. UNCONFIRMED keeps every result provisional
    # (OFFICIAL_LIST_UNCONFIRMED); a new list import resets it (migration 0006).
    parcel_list_source: Mapped[str | None] = mapped_column(String(500))
    parcel_list_status: Mapped[str] = mapped_column(
        String(12), default=PARCEL_LIST_UNCONFIRMED, server_default=PARCEL_LIST_UNCONFIRMED,
        nullable=False,
    )
    parcel_list_confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    parcel_list_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    parcel_list_confirm_note: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (
        CheckConstraint(
            "parcel_list_status IN ('UNCONFIRMED', 'CONFIRMED')", name="parcel_list_status"),
        CheckConstraint(
            "parcel_list_status = 'UNCONFIRMED' OR (parcel_list_confirmed_at IS NOT NULL "
            "AND parcel_list_confirm_note IS NOT NULL)",
            name="parcel_list_confirmation"),
    )


class DistrictBoundary(IdTimestampMixin, Base):
    __tablename__ = "district_boundaries"
    __table_args__ = (
        UniqueConstraint("district_id", "version", name="uq_district_boundaries_district_id_version"),
        UniqueConstraint(
            "district_id", "version_label", name="uq_district_boundaries_district_id_version_label"
        ),
    )

    district_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("districts.id"), nullable=False, index=True
    )
    geom = mapped_column(Geometry("MULTIPOLYGON", srid=4326), nullable=False)
    # Sequence per district (1, 2, ...): the highest is the current boundary.
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # Operator-supplied version name; unique per district. Old versions are never overwritten.
    version_label: Mapped[str] = mapped_column(String(100), nullable=False)
    source_doc: Mapped[str | None] = mapped_column(Text)


# (D') 공유지연명 소유구분 classes (app.integrations.co_owner maps names/codes onto these)
OWNERSHIP_CLASSES = ("INDIVIDUAL", "CORPORATION", "STATE", "LOCAL_GOV", "FOREIGN", "CLAN",
                     "RELIGIOUS", "OTHER_GROUP", "OTHER", "MIXED", "UNKNOWN")
OWNER_REF_SOURCE = "API_VWORLD_CNRDLN"


class Parcel(IdTimestampMixin, SourceMixin, Base):
    __tablename__ = "parcels"
    __table_args__ = (
        source_check(),
        CheckConstraint("geom_source IS NULL OR geom_source IN ('FILE', 'API_VWORLD_CBND')",
                        name="geom_source"),
        # (D') 공유지연명 reference, counts only (migration 0010)
        CheckConstraint("parcel_co_owner_count IS NULL OR parcel_co_owner_count >= 0",
                        name="co_owner_count"),
        CheckConstraint("parcel_ownership_class IS NULL OR parcel_ownership_class IN ("
                        + ", ".join(f"'{c}'" for c in OWNERSHIP_CLASSES) + ")",
                        name="ownership_class"),
        CheckConstraint("parcel_owner_ref_source IS NULL OR parcel_owner_ref_source IN "
                        "('API_VWORLD_CNRDLN')", name="owner_ref_source"),
        CheckConstraint("(parcel_owner_ref_at IS NULL) = (parcel_owner_ref_source IS NULL) AND "
                        "(parcel_owner_ref_at IS NOT NULL OR "
                        "(parcel_co_owner_count IS NULL AND parcel_ownership_class IS NULL))",
                        name="owner_ref_consistent"),
    )

    pnu: Mapped[str] = mapped_column(String(19), unique=True, nullable=False)
    address: Mapped[str | None] = mapped_column(String(300))
    jimok: Mapped[str | None] = mapped_column(String(50))
    area_m2: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    geom = mapped_column(Geometry("MULTIPOLYGON", srid=4326), nullable=True)
    # where ``geom`` came from (migration 0008): FILE (uploaded GeoJSON) or API_VWORLD_CBND
    # (V-World 연속지적도 via the explicit 'Fetch parcel shapes' action; never overwrites FILE)
    geom_source: Mapped[str | None] = mapped_column(String(30))
    # Set when a SUCCESSFUL building-register lookup found no building on this lot
    # (나대지); cleared when a building is linked. NULL + no building = unmatched.
    no_building_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # (D') 공유지연명정보 reference — COUNTS ONLY, never a calc input, never owner rows:
    # number of 공유인 and a 소유구분 class (app.integrations.co_owner.OWNERSHIP_CLASSES).
    parcel_co_owner_count: Mapped[int | None] = mapped_column(Integer)
    parcel_ownership_class: Mapped[str | None] = mapped_column(Text)
    parcel_owner_ref_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    parcel_owner_ref_source: Mapped[str | None] = mapped_column(Text)


class DistrictParcel(IdTimestampMixin, Base):
    __tablename__ = "district_parcels"
    __table_args__ = (UniqueConstraint("district_id", "parcel_id"),)

    district_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("districts.id"), nullable=False
    )
    parcel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("parcels.id"), nullable=False, index=True
    )
    included_area_m2: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))


NAME_SOURCES = ("REGISTER", "API_ADDRESS", "API_ADDRESS_LOT", "MANUAL", "IMPORT")


class Building(IdTimestampMixin, SourceMixin, Base):
    __tablename__ = "buildings"
    __table_args__ = (
        enum_check("housing_type", HousingType), source_check(),
        CheckConstraint(
            "name_source IS NULL OR name_source IN "
            "('REGISTER', 'API_ADDRESS', 'API_ADDRESS_LOT', 'MANUAL', 'IMPORT')",
            name="name_source"),
    )

    register_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    mgmt_bld_no: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(String(200))
    # where ``name`` came from (migration 0007): REGISTER (건축물대장), API_ADDRESS (주소 API, exact
    # management number only), API_ADDRESS_LOT (주소 API, lot-unique estimate, 0009), MANUAL
    # (admin; never overwritten), IMPORT. NULL = no name.
    name_source: Mapped[str | None] = mapped_column(String(20))
    main_use_name: Mapped[str | None] = mapped_column(String(100))
    etc_use_text: Mapped[str | None] = mapped_column(Text)
    floors: Mapped[int | None] = mapped_column(Integer)
    total_floor_area_m2: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    household_count: Mapped[int | None] = mapped_column(Integer)
    dwelling_count: Mapped[int | None] = mapped_column(Integer)
    name_hint_villa: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    housing_type: Mapped[HousingType] = mapped_column(
        str_enum(HousingType),
        default=HousingType.UNCLASSIFIED,
        server_default=HousingType.UNCLASSIFIED.value,
        nullable=False,
    )
    housing_type_suggested: Mapped[str | None] = mapped_column(String(30))
    housing_type_basis: Mapped[str | None] = mapped_column(Text)
    housing_type_warnings = mapped_column(JSONB, nullable=True)
    housing_type_confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    housing_type_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )


class BuildingParcel(IdTimestampMixin, Base):
    __tablename__ = "building_parcels"
    __table_args__ = (UniqueConstraint("building_id", "parcel_id"),)

    building_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("buildings.id"), nullable=False
    )
    parcel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("parcels.id"), nullable=False, index=True
    )


class BuildingUnit(IdTimestampMixin, SourceMixin, Base):
    __tablename__ = "building_units"
    __table_args__ = (source_check(),)

    building_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("buildings.id"), nullable=False, index=True
    )
    dong: Mapped[str | None] = mapped_column(String(50))
    ho: Mapped[str | None] = mapped_column(String(50))
    register_unit_id: Mapped[str | None] = mapped_column(String(64))
