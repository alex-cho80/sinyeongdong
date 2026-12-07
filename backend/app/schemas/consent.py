import re
from datetime import date
from fractions import Fraction
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, PlainSerializer, model_validator

from app.engine.types import Intent
from app.schemas.admin import Strict


class ConsentPatch(Strict):
    """Partial update of ONE OWNER's consent (migration 0012); `version` is the expected version.

    There are no co-owner counts any more: a multi-owner unit's result is derived from its
    members' own intents (engine.rates.derive_unit), so ``joint_*`` fields are rejected (extra
    fields are forbidden)."""

    intent: Intent | None = None
    document_submitted: bool | None = None
    document_verified: bool | None = None
    confirmed_on: date | None = None
    method: str | None = Field(default=None, max_length=30)
    note: str | None = Field(default=None, max_length=2000)
    version: int = Field(ge=1)

    @model_validator(mode="after")
    def _no_null(self):
        for n in ("intent", "document_submitted", "document_verified"):
            if n in self.model_fields_set and getattr(self, n) is None:
                raise ValueError(f"{n} must not be null")
        return self

    def changes(self) -> dict:
        return self.model_dump(exclude_unset=True, exclude={"version"})


_URL_RE = r"^https?://[^\s/$.?#][^\s]*$"


class LawRef(Strict):
    """One legal reference typed by the user. Nothing is suggested or prefilled."""

    law: str = Field(min_length=1, max_length=200)
    article: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=500)
    # http(s) only: the UI renders it as a link.
    url: str | None = Field(default=None, max_length=500, pattern=_URL_RE)


_FRACTION_RE = re.compile(r"^\s*(\d{1,7})\s*/\s*(\d{1,7})\s*$")
_DECIMAL_RE = re.compile(r"^\s*(0|1)?(\.\d{1,6})?\s*$")


def parse_ratio(v) -> Fraction:
    """'2/3' or a decimal string ('0.75', max 6 places) -> exact Fraction in (0, 1].

    Floats are refused (binary floats are not exact). Never rounds.
    """
    if isinstance(v, Fraction):
        f = v
    elif isinstance(v, str):
        m = _FRACTION_RE.match(v)
        if m:
            num, den = int(m.group(1)), int(m.group(2))
            if den == 0:
                raise ValueError("denominator must be positive")
            f = Fraction(num, den)
        elif _DECIMAL_RE.match(v) and v.strip() not in ("", "."):
            f = Fraction(v.strip())
        else:
            raise ValueError('ratio must be a fraction like "2/3" or a decimal like "0.75"')
    else:
        raise ValueError('ratio must be a string such as "2/3" or "0.75"')
    if not (0 < f <= 1):
        raise ValueError("ratio must be greater than 0 and at most 1")
    if f.denominator > 1_000_000:
        raise ValueError("denominator too large")
    return f


Ratio = Annotated[Fraction, BeforeValidator(parse_ratio), PlainSerializer(
    lambda f: f"{f.numerator}/{f.denominator}", return_type=str)]


class PolicyIn(Strict):
    """A new policy version. Every legal parameter must be given explicitly.

    Ratios are exact: "2/3" or a decimal string ("0.75"); stored as integer
    numerator/denominator. Nothing is prefilled or suggested."""

    # 건물 동의율 target (required for approval)
    target_ratio: Ratio | None
    target_op: Literal["GTE", "GT"]
    # (0017) optional INTERIM (1차) 건물 target; target_ratio above is the FINAL (2차) one. Uses
    # target_op. Never defaulted; when given it must be strictly below target_ratio.
    interim_target_ratio: Ratio | None = None
    joint_rep_threshold: Ratio
    # Still means "an AREA-based rate is required" (unimplemented: approval refused). The 토지
    # 동의율 below is owner-COUNT based and is not an area rule.
    area_requirement_applies: bool
    # (0012) 토지 동의율 target (owner count). Optional even for approval: without it the land
    # rate stays provisional (LAND_TARGET_NOT_SET). Never prefilled or seeded.
    land_target_ratio: Ratio | None = None
    land_target_op: Literal["GTE", "GT"] | None = None
    # (0012) False = statute (land co-owners are one 토지소유자); True = count each co-owner
    land_count_each_coowner: bool = False
    # (0013) False (default) = 토지 동의율 over parcels WITHOUT a building only; True = also the
    # owners of the lots under buildings (choose only after the legal reading is confirmed)
    land_include_building_lots: bool = False
    # (0014) True = owners of kind PUBLIC (재산관리청) are excluded from both rates — a user decision
    # against the default reading of 시행령 제33조 (needs 구청 확인). Never preselected.
    exclude_public_owners: bool = False
    # Plain strings are kept for older clients; the settings screen sends LawRef objects.
    law_refs: list[LawRef | Annotated[str, Field(min_length=1, max_length=500)]] = Field(
        min_length=1, max_length=50
    )
    approved: bool = False
    # Why this version was made, typed by the user (settings screen requires it; optional
    # for older clients). Kept as text in the policy.create audit row, never elsewhere.
    change_reason: str | None = Field(default=None, max_length=500)
    # Optimistic concurrency: the newest version number the client saw (0 = none yet).
    # When given and another version was created since, the PUT is refused with 409.
    expected_latest_version: int | None = Field(default=None, ge=0)
    # The earlier version whose values the form was prefilled from (audit only).
    based_on_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _reason_not_blank(self):
        if self.change_reason is not None:
            self.change_reason = self.change_reason.strip()
            if not self.change_reason:
                raise ValueError("change_reason must not be blank")
        return self

    @model_validator(mode="after")
    def _approved_needs_target(self):
        if self.approved and self.target_ratio is None:
            raise ValueError("an approved policy requires target_ratio")
        return self

    @model_validator(mode="after")
    def _interim_below_final(self):
        if self.interim_target_ratio is None:
            return self
        if self.target_ratio is None:
            raise ValueError("interim_target_ratio requires target_ratio")
        if self.interim_target_ratio >= self.target_ratio:
            raise ValueError("interim_target_ratio must be less than target_ratio")
        return self

    @model_validator(mode="after")
    def _land_target_with_op(self):
        if (self.land_target_ratio is None) != (self.land_target_op is None):
            raise ValueError("land_target_ratio and land_target_op must be given together")
        return self
