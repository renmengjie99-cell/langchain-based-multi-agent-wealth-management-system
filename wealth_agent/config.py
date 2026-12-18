"""Central configuration: paths, .env loading, and typed settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = PROJECT_ROOT / "skills"
DATA_DIR = PROJECT_ROOT / "data"
WEB_DIR = PROJECT_ROOT / "web"


def load_env_file() -> None:
    """Load .env without adding python-dotenv as a dependency.

    Looks in the current working directory first, then the project root.
    Existing environment variables are never overwritten.
    """
    candidates = [Path.cwd() / ".env", PROJECT_ROOT / ".env"]
    for path in candidates:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(
                key.strip(), value.strip().strip('"').strip("'")
            )
        return


@dataclass(frozen=True)
class Settings:
    base_url: str
    api_key: str
    model: str
    judge_model: str
    temperature: float
    max_tokens: int
    db_path: Path
    checkpoint_path: Path
    fake_model: bool
    auth_required: bool = False


DASHCOPE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"


def get_settings() -> Settings:
    load_env_file()
    return Settings(
        base_url=os.getenv("WEALTH_LLM_BASE_URL", DASHCOPE_BASE_URL),
        api_key=os.getenv("WEALTH_LLM_API_KEY", "").strip(),
        model=os.getenv("WEALTH_LLM_MODEL", "qwen-plus").strip(),
        judge_model=os.getenv("WEALTH_LLM_JUDGE_MODEL", "qwen-flash").strip(),
        temperature=float(os.getenv("WEALTH_LLM_TEMPERATURE", "0.2")),
        max_tokens=int(os.getenv("WEALTH_LLM_MAX_TOKENS", "8192")),
        db_path=Path(
            os.getenv("WEALTH_DB_PATH", str(PROJECT_ROOT / "wealth_agent.db"))
        ),
        checkpoint_path=Path(
            os.getenv(
                "WEALTH_CHECKPOINT_PATH", str(PROJECT_ROOT / "checkpoints.db")
            )
        ),
        fake_model=os.getenv("WEALTH_FAKE_MODEL", "0").strip() == "1",
        auth_required=os.getenv("WEALTH_AUTH_REQUIRED", "0").strip() == "1",
    )
