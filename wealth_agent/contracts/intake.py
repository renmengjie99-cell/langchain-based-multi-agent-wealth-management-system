"""Contract for the intake (demand reception / slot extraction) node."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .goal import GoalInput


class IntakeResult(BaseModel):
    """Result of extracting a GoalInput draft from natural language."""

    goal_input: GoalInput | None = None
    missing_fields: list[str] = Field(default_factory=list)
    workflow_type: Literal["quick_goal", "full_advisory"] = "quick_goal"
    clarification_question: str | None = None
