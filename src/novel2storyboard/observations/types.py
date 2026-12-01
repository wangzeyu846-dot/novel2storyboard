"""无正文的字段白名单；新增枚举必须经过显式修改与审查。"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)
from pydantic.alias_generators import to_camel

MAX_COUNT = 2**53 - 1
UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
UNIT_PATTERN = r"^(n0/source|n1/ch[0-9]{2,6}|n2/bible_draft|n3/plan_draft|n[456]/E[0-9]{2,6})$"


class StrictRecord(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        hide_input_in_errors=True,
        alias_generator=to_camel,
        validate_by_alias=True,
        validate_by_name=False,
        revalidate_instances="always",
    )


def utc_time(value: str) -> str:
    datetime.fromisoformat(value)
    return value


Identifier = Annotated[str, StringConstraints(pattern=UUID_PATTERN, max_length=36)]
Version = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$")]
UtcTime = Annotated[
    str,
    StringConstraints(
        pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z$",
        max_length=27,
    ),
    AfterValidator(utc_time),
]
Count = Annotated[int, Field(ge=0, le=MAX_COUNT)]
PositiveCount = Annotated[int, Field(ge=1, le=MAX_COUNT)]
Amount = Annotated[float, Field(ge=0, le=MAX_COUNT, allow_inf_nan=False)]
Revision = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$", max_length=64)]
UnitKey = Annotated[str, StringConstraints(pattern=UNIT_PATTERN, max_length=32)]
LegacyCall = Annotated[
    str,
    StringConstraints(
        pattern=r"^n[1-6]__(ch[0-9]{2,6}|bible_draft|plan_draft|E[0-9]{2,6})\.[0-9]{3,9}\.json$",
        max_length=48,
    ),
]
TargetId = Annotated[
    str,
    StringConstraints(
        pattern=r"^(review1|bible_draft|plan_draft|C[0-9]{2,6}|L[0-9]{2,6}|P[0-9]{2,6}-[0-9]{2,6}|E[0-9]{2,6}(-S[0-9]{2,6}(-K[0-9]{2,6})?)?)$",
        max_length=32,
    ),
]
ModelName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9.-]{1,64}$", max_length=64)]
Node = Literal["n0", "n1", "n2", "n3", "n4", "n5", "n6"]
Trigger = Literal["run", "rerun"]
ProblemCode = Literal[
    "parse",
    "schema",
    "reference",
    "continuity",
    "duration",
    "placeholder",
    "empty",
    "other_known",
]
GapReason = Literal["storage_failure", "invalid_event", "id_conflict", "mixed_failures"]


class PriceSnapshot(StrictRecord):
    input_per_million: Amount
    output_per_million: Amount


class Envelope(StrictRecord):
    schema_version: Literal[1]
    event_id: Identifier
    project_id: Identifier
    occurred_at: UtcTime
    producer_version: Version
    source: Literal["desktop", "fixture"]
    recording_session_id: Identifier

    @field_validator("schema_version", mode="before")
    @classmethod
    def exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("版本必须为整数")
        return value
