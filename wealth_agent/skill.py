"""Load a skill package from disk.

A skill is a versioned prompt plus a written contract:
    skills/<skill_id>/SKILL.md      # front matter + body (used as system prompt)
    skills/<skill_id>/manifest.yml  # skill_id, version, artifact, tools, gates...

Keeping it in files (not buried in Python) lets a domain expert review and
change it without touching the runtime.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from .config import PROJECT_ROOT, SKILLS_DIR

SKILL_DIR = SKILLS_DIR / "goal-quantification"  # legacy alias


def _parse_front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    front, body = parts[1], parts[2]
    try:
        meta = yaml.safe_load(front) or {}
    except yaml.YAMLError:
        # Fall back to the simple line parser if front matter is not valid YAML.
        meta = {}
        for line in front.splitlines():
            if ":" in line and not line.strip().startswith("#"):
                key, value = line.split(":", 1)
                meta[key.strip()] = value.strip()
    return meta, body.strip()


def load_skill(skill_id: str = "goal-quantification") -> tuple[dict, str]:
    """Return (metadata, body) for the given skill id.

    Metadata = front matter of SKILL.md merged with manifest.yml (manifest wins).
    Raises FileNotFoundError when the skill directory or SKILL.md is missing.
    """
    directory = SKILLS_DIR / skill_id
    skill_file = directory / "SKILL.md"
    if not skill_file.exists():
        raise FileNotFoundError(f"找不到 Skill: {skill_file}")
    meta, body = _parse_front_matter(skill_file.read_text(encoding="utf-8"))
    manifest_path = directory / "manifest.yml"
    if manifest_path.exists():
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
        meta = {**meta, **manifest}
    meta.setdefault("name", skill_id)
    meta.setdefault("snapshot_dir", str(directory))
    return meta, body
