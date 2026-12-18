"""Compliance tools (layer 1: deterministic forbidden-phrase scan)."""

from __future__ import annotations

from langchain_core.tools import tool

from ..compliance import check_text


def keyword_scan_impl(text: str) -> dict:
    return check_text(text)


@tool
def compliance_check(text: str) -> dict:
    """检查一段文本是否包含保本、保证收益、预期收益等违规话术。"""
    if not isinstance(text, str):
        return {"ok": False, "hits": [], "error": "text 必须是字符串"}
    return keyword_scan_impl(text)
