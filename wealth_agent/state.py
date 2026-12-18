"""Graph state for the wealth-management agent (L0: quick_goal slice).

Only JSON-serializable data lives here.  Sub-agent message histories are kept
private inside each agent call and never stored in the parent state.
"""

from __future__ import annotations

from typing import Literal, TypedDict


class AdvisoryState(TypedDict, total=False):
    # ── identity ──
    session_id: str
    thread_id: str  # == session_id
    client_id: str | None
    workflow_type: Literal["quick_goal", "full_advisory", "companion"]

    # ── inputs ──
    user_input: str
    goal_input: dict
    market_state: dict
    structured_input: bool
    trigger_id: str
    trigger: dict
    portfolio_snapshot: dict

    # ── per-stage artifacts (dicts; also versioned in Store.artifacts) ──
    profile: dict
    profile_transcript: list[dict]
    goals: dict
    allocation: dict
    screening: dict
    companion_report: dict

    # ── control fields ──
    missing_fields: list[str]
    pending_question: str | None
    form_error: str | None
    review_comment: str | None
    last_producer: str  # goals (later: profile / allocation / screening)
    compliance_result: dict
    compliance_attempts: dict  # {producer: int}
    review_decision: dict | None
    confirm_decision: dict | None
    failed_reason: str | None
    finalized: bool
