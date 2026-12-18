"""Safety tools for the customer-profile Skill (PII masking, risk scoring)."""

from __future__ import annotations

import re

from langchain_core.tools import tool

_ID_RE = re.compile(r"(?<!\d)(\d{17}[\dXx])(?!\d)")
_BANK_RE = re.compile(r"(?<!\d)(\d{16,19})(?!\d)")
_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")

_DIM_KEYS = (
    "risk_aversion",
    "return_expectation",
    "volatility_tolerance",
    "equity_preference",
)


def pii_scrub_impl(text: str) -> dict:
    """Mask Chinese ID numbers, bank card numbers and mobile phone numbers."""
    found: list[str] = []
    out = str(text or "")
    if _ID_RE.search(out):
        found.append("id_card")
        out = _ID_RE.sub("[已脱敏:身份证]", out)
    if _BANK_RE.search(out):
        found.append("bank_card")
        out = _BANK_RE.sub("[已脱敏:银行卡]", out)
    if _PHONE_RE.search(out):
        found.append("phone")
        out = _PHONE_RE.sub("[已脱敏:手机号]", out)
    return {"masked_text": out, "found": found}


def risk_score_impl(dims: dict) -> dict:
    """Deterministic L-PPR style heuristic: four 0-1 dimensions -> 1..10 score."""
    values: list[float] = []
    if isinstance(dims, dict):
        for key in _DIM_KEYS:
            raw = dims.get(key)
            if raw is None:
                continue
            try:
                values.append(max(0.0, min(1.0, float(raw))))
            except (TypeError, ValueError):
                continue
    if not values:
        return {
            "score": 5,
            "label": "稳健型",
            "basis": "未提供有效维度，默认中性 5 分",
            "valid_dimensions": 0,
        }
    average = sum(values) / len(values)
    score = int(round(1 + average * 9))
    score = max(1, min(10, score))
    if score <= 3:
        label = "保守型"
    elif score <= 6:
        label = "稳健型"
    elif score <= 8:
        label = "平衡偏进取型"
    else:
        label = "进取型"
    return {
        "score": score,
        "label": label,
        "basis": f"有效维度 {len(values)}/4，均值 {average:.2f}，1+均值×9={score}",
        "valid_dimensions": len(values),
    }


@tool
def pii_scrub(text: str) -> dict:
    """对文本中的身份证号、银行卡号、手机号进行脱敏，返回 masked_text 与 found 列表。"""
    return pii_scrub_impl(text)


@tool
def risk_score(dims: dict) -> dict:
    """四维偏好量化（risk_aversion、return_expectation、volatility_tolerance、
    equity_preference，各 0–1），返回 1–10 的风险偏好评分与标签。"""
    return risk_score_impl(dims)
