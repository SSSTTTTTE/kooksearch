from datetime import datetime, timezone
from typing import Optional

from fastapi import Request

from app.config import get_settings
from app.db import create_session, get_user_by_session_token


SESSION_COOKIE = "kooksearch_session"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def login_user(response, user_id: int) -> str:
    token = create_session(user_id=user_id)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 24,
    )
    return token


def clear_login(response) -> None:
    response.delete_cookie(SESSION_COOKIE)


def current_user(request: Request) -> Optional[dict]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    row = get_user_by_session_token(token)
    return dict(row) if row else None


def ensure_admin_user() -> None:
    from app.db import count_users, create_user, get_user_by_email

    settings = get_settings()
    if settings.app_env.lower() in {"prod", "production"} and (
        settings.admin_email == "admin@example.com" or settings.admin_password == "phase0"
    ):
        raise RuntimeError("Production requires ADMIN_EMAIL and ADMIN_PASSWORD to override defaults")
    if get_user_by_email(settings.admin_email):
        return
    if count_users() >= 5:
        return
    create_user(
        email=settings.admin_email,
        password=settings.admin_password,
        display_name="admin",
        role="admin",
    )
