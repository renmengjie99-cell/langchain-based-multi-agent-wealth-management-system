"""Contract for the compliance semantic judge (used from L3 onwards)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ComplianceVerdict(BaseModel):
    """Structured verdict returned by the LLM semantic compliance layer."""

    passed: bool = Field(alias="pass")
    violations: list[str] = Field(default_factory=list)
    severity: Literal["none", "low", "mid", "high"] = "none"
    reason: str = ""

    model_config = {"populate_by_name": True}
