"""Tool layer: deterministic Python functions wrapped as LangChain tools.

Every tool returns plain JSON-serializable data.  The LLM chooses WHICH tool to
call and with what arguments; Python does the actual work.
"""

from __future__ import annotations


class ToolError(Exception):
    """A recoverable tool error; the message is returned to the model."""
