"""Simple local authentication: pbkdf2 passwords + opaque cookie tokens."""

from __future__ import annotations

import hashlib
import os
import secrets
from datetime import datetime, timedelta

from wealth_agent.db import Store

PBKDF2_ITERATIONS = 120_000
COOKIE_NAME = "wealth_auth"
TOKEN_DAYS = 7


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS
    ).hex()
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt, digest = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        calc = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iterations)
        ).hex()
        return secrets.compare_digest(calc, digest)
    except Exception:
        return False


def create_user(
    store: Store,
    username: str,
    password: str,
    role: str = "client",
    display_name: str | None = None,
) -> int:
    username = (username or "").strip()
    if not username or not password:
        raise ValueError("用户名和密码不能为空")
    if role not in ("advisor", "client"):
        raise ValueError("role 只能是 advisor 或 client")
    if store.get_user_by_username(username) is not None:
        raise ValueError("用户名已存在")
    return store.create_user(username, hash_password(password), role, display_name or username)


def ensure_default_users(store: Store) -> bool:
    """Create demo advisor/client users only when the users table is empty."""
    if store.count_users() > 0:
        return False
    advisor_user = os.getenv("WEALTH_ADVISOR_USERNAME", "advisor").strip() or "advisor"
    advisor_pw = os.getenv("WEALTH_ADVISOR_PASSWORD", "advisor123")
    client_user = os.getenv("WEALTH_CLIENT_USERNAME", "client").strip() or "client"
    client_pw = os.getenv("WEALTH_CLIENT_PASSWORD", "client123")
    store.create_user(advisor_user, hash_password(advisor_pw), "advisor", "持牌顾问")
    store.create_user(client_user, hash_password(client_pw), "client", "客户")
    print(
        f"[wealth-agent] created default demo users: {advisor_user} (advisor) / "
        f"{client_user} (client) — change passwords before deployment!",
        flush=True,
    )
    return True


def issue_token(store: Store, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = (datetime.now().astimezone() + timedelta(days=TOKEN_DAYS)).isoformat(
        timespec="seconds"
    )
    store.add_auth_token(token, user_id, expires)
    return token


def user_public(user: dict | None) -> dict | None:
    if not user:
        return None
    return {
        "username": user.get("username"),
        "role": user.get("role"),
        "display_name": user.get("display_name"),
    }
