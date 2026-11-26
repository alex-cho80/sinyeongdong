from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, model_validator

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
    # Agreeing share of a multi-owner unit (compared to policy.joint_rep_threshold).
    joint_agree_ratio: Decimal | None = Field(
        default=None, ge=0, le=1, max_digits=7, decimal_places=6
    )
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


class PolicyIn(Strict):
    """A new policy version. Every legal parameter must be given explicitly."""

    target_ratio: Decimal | None = Field(gt=0, le=1, max_digits=7, decimal_places=6)
    target_op: Literal["GTE", "GT"]
    joint_rep_threshold: Decimal = Field(gt=0, le=1, max_digits=7, decimal_places=6)
    area_requirement_applies: bool
    # Plain strings are kept for older clients; the settings screen sends LawRef objects.
    law_refs: list[LawRef | Annotated[str, Field(min_length=1, max_length=500)]] = Field(
        min_length=1, max_length=50
    )
    approved: bool = False

    @model_validator(mode="after")
    def _approved_needs_target(self):
        if self.approved and self.target_ratio is None:
            raise ValueError("an approved policy requires target_ratio")
        return self
