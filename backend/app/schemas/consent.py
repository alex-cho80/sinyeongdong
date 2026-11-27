import re
from datetime import date
from fractions import Fraction
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, PlainSerializer, model_validator

from app.engine.types import Intent
from app.schemas.admin import Strict


class ConsentPatch(Strict):
    """Partial update of one consent record; `version` is the expected version."""

    intent: Intent | None = None
    document_submitted: bool | None = None
    document_verified: bool | None = None
    confirmed_on: date | None = None
    method: str | None = Field(default=None, max_length=30)
    note: str | None = Field(default=None, max_length=2000)
    # Co-owner consent of a multi-owner unit as exact counts ("2 of 3 agree"), compared
    # exactly with the policy's joint fraction. Given together (both null = clear).
    joint_agree_count: int | None = Field(default=None, ge=0, le=100_000)
    joint_total_count: int | None = Field(default=None, ge=1, le=100_000)
    version: int = Field(ge=1)

    @model_validator(mode="after")
    def _no_null(self):
        for n in ("intent", "document_submitted", "document_verified"):
            if n in self.model_fields_set and getattr(self, n) is None:
                raise ValueError(f"{n} must not be null")
        given = {"joint_agree_count", "joint_total_count"} & self.model_fields_set
        if given and len(given) != 2:
            raise ValueError("joint_agree_count and joint_total_count must be given together")
        a, t = self.joint_agree_count, self.joint_total_count
        if (a is None) != (t is None):
            raise ValueError("joint_agree_count and joint_total_count must both be set or both null")
        if a is not None and t is not None and a > t:
            raise ValueError("joint_agree_count must not exceed joint_total_count")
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

    target_ratio: Ratio | None
    target_op: Literal["GTE", "GT"]
    joint_rep_threshold: Ratio
    area_requirement_applies: bool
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
