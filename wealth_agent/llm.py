"""Model factory built on ChatOpenAI (OpenAI-compatible endpoints).

Default target: Alibaba Cloud Bailian (DashScope) compatible-mode endpoint —
WEALTH_LLM_MODEL=qwen-plus for the main model, qwen-flash for the cheaper
compliance judge (qwen-turbo is unavailable on some Bailian accounts).
Any OpenAI-compatible gateway works by changing
WEALTH_LLM_BASE_URL / WEALTH_LLM_API_KEY / WEALTH_LLM_MODEL.
"""

from __future__ import annotations

from langchain_openai import ChatOpenAI

from .config import Settings, get_settings


class LLMConfigError(RuntimeError):
    pass


def make_llm(settings: Settings | None = None, *, judge: bool = False) -> ChatOpenAI:
    """Return a ChatOpenAI client for the main or compliance-judge model."""
    s = settings or get_settings()
    if not s.api_key:
        raise LLMConfigError(
            "未设置 WEALTH_LLM_API_KEY。请复制 .env.example 为 .env，"
            "填入 DashScope（百炼）API Key；或使用 --llm fake / WEALTH_FAKE_MODEL=1 离线运行。"
        )
    return ChatOpenAI(
        model=s.judge_model if judge else s.model,
        base_url=s.base_url,
        api_key=s.api_key,
        temperature=s.temperature,
        max_tokens=s.max_tokens,
        timeout=120,
    )
