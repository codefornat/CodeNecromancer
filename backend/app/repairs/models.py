"""Pydantic v2 models for Repairs (Requirements 3.2, 3.16-3.18, 3.39, 4.3)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import ClassVar, Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

DISCLAIMER = (
    "Heuristic repairs are validated for syntax and structure only. "
    "They do not guarantee that runtime behaviour is preserved."
)


class RepairStatus(StrEnum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    STALE = "stale"
    ROLLED_BACK = "rolled_back"


class BehaviourImpact(StrEnum):
    NONE_EXPECTED = "none_expected"
    POTENTIALLY_CHANGING = "potentially_changing"


class Risk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ValidationStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"


class RepairSource(StrEnum):
    DETERMINISTIC = "deterministic"
    AI = "ai"


class RepairKind(StrEnum):
    DOCSTRING_STUB = "docstring_stub"
    UNUSED_IMPORT = "unused_import"
    TRAILING_WHITESPACE = "trailing_whitespace"
    FINAL_NEWLINE = "final_newline"


# The repairs table has no kind column, so kind is derived from the finding rule.
KIND_BY_RULE: dict[str, RepairKind] = {
    "docstring.missing_module": RepairKind.DOCSTRING_STUB,
    "docstring.missing_function": RepairKind.DOCSTRING_STUB,
    "docstring.missing_class": RepairKind.DOCSTRING_STUB,
    "import.unused": RepairKind.UNUSED_IMPORT,
    "format.trailing_whitespace": RepairKind.TRAILING_WHITESPACE,
    "format.missing_final_newline": RepairKind.FINAL_NEWLINE,
}


def _utc_now() -> str:
    """UTC timestamp in the table's default format, e.g. 2025-01-02T03:04:05.678Z."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _check_uuid(value: str) -> str:
    try:
        UUID(value)
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError("must be a UUID string") from exc
    return value


class Validation(BaseModel):
    """Validation levels. Runtime verification is never performed (Requirement 3.17)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    syntax: ValidationStatus
    structural: ValidationStatus
    runtime: Literal["not_verified"] = Field(
        default="not_verified", validation_alias=AliasChoices("runtime", "runtime_verification")
    )


class Repair(BaseModel):
    model_config = ConfigDict(extra="forbid")

    DISCLAIMER: ClassVar[str] = DISCLAIMER

    id: str
    workspace_id: str
    rule_id: str
    symbol_id: str | None = None
    file: str
    line: int | None = None
    kind: RepairKind
    original_code: str
    proposed_code: str
    explanation: str
    risk: Risk
    expected_benefit: str
    behaviour_impact: BehaviourImpact
    validation: Validation
    source: RepairSource
    status: RepairStatus = RepairStatus.PROPOSED
    base_sha256: str
    post_sha256: str | None = None
    apply_seq: int | None = None
    documentation_stub: bool = False
    ai_generated: bool = False
    created_at: str = Field(default_factory=_utc_now)
    decided_at: str | None = None
    disclaimer: str = DISCLAIMER

    @field_validator("disclaimer")
    @classmethod
    def _fixed_disclaimer(cls, value: str) -> str:
        if value != DISCLAIMER:
            raise ValueError("disclaimer text is fixed")
        return value

    @field_validator("id", "workspace_id")
    @classmethod
    def _uuid_strings(cls, value: str) -> str:
        return _check_uuid(value)

    @model_validator(mode="after")
    def _kind_matches_rule(self) -> Repair:
        expected = KIND_BY_RULE.get(self.rule_id)
        if expected is None:
            raise ValueError(f"no repair kind is defined for rule_id {self.rule_id!r}")
        if expected != self.kind:
            raise ValueError(f"kind {self.kind.value!r} does not match rule_id {self.rule_id!r}")
        return self
