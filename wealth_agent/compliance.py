"""Small, explicit compliance filter for the prototype.

This is not a substitute for a compliance department.  It catches the phrases
that most often turn a planning output into an unlawful promise.

L3 adds a negation-window exemption: a forbidden phrase appearing inside a
negated disclosure (e.g. “不构成预期收益承诺”) is not counted as a violation.
"""

from __future__ import annotations

FORBIDDEN_PHRASES = [
    "保本保息",
    "保证收益",
    "承诺收益",
    "稳赚不赔",
    "稳赚",
    "必涨",
    "零风险",
    "无风险高收益",
    "预期收益",
    "抄底",
]

NEGATION_MARKERS = (
    "不构成",
    "不得",
    "严禁",
    "禁止",
    "不是",
    "并非",
    "不可",
    "不能",
    "不承诺",
    "不属于",
    "不保证",
    "不保",
)

NEGATION_WINDOW = 14


def _is_negated(text: str, index: int) -> bool:
    # "不保证收益" / "非保证收益": negation directly prefixes the phrase.
    if index > 0 and text[index - 1] in ("不", "非", "未"):
        return True
    start = max(0, index - NEGATION_WINDOW)
    clause_start = start
    for sep in ("。", "；", ";", "，", ",", "\n"):
        pos = text.rfind(sep, start, index)
        if pos != -1:
            clause_start = max(clause_start, pos + 1)
    window = text[clause_start:index]
    return any(marker in window for marker in NEGATION_MARKERS)


def find_forbidden(text: str) -> list[str]:
    hits: list[str] = []
    for phrase in FORBIDDEN_PHRASES:
        start = 0
        violated = False
        while True:
            index = text.find(phrase, start)
            if index == -1:
                break
            if not _is_negated(text, index):
                violated = True
                break
            start = index + len(phrase)
        if violated:
            hits.append(phrase)
    return hits


def check_text(text: str) -> dict:
    hits = find_forbidden(text)
    return {"ok": not hits, "hits": hits}
