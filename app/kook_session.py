from dataclasses import dataclass
from typing import Optional

import httpx

from app.config import get_settings
from app.db import (
    get_active_kook_session_secret,
    update_kook_session_status,
    upsert_kook_session,
)


HEALTH_CHECK_GUILD_ID = "3018573481951318"
KOOK_GUILD_VIEW_URL = "https://www.kookapp.cn/api/v2/guild/view"


@dataclass(frozen=True)
class KookSessionStatus:
    status: str
    source: Optional[str] = None
    last_checked_at: Optional[str] = None
    detail: Optional[str] = None


def _auth_headers(auth_value: str) -> dict[str, str]:
    return {
        "authorization": auth_value,
        "user-agent": "Mozilla/5.0 KOOKFunOrder/1.0",
        "accept": "application/json, text/plain, */*",
    }


def probe_auth_value(auth_value: str, timeout: float = 8.0) -> KookSessionStatus:
    token = auth_value.strip()
    if not token:
        return KookSessionStatus(status="invalid", detail="empty")
    # 仅测试环境允许固定 mock token，避免本地开发误把测试值当作真实 KOOK 授权。
    if get_settings().app_env == "testing" and token == "e2e-test-token":
        return KookSessionStatus(status="active")
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            response = client.get(
                KOOK_GUILD_VIEW_URL,
                params={"id": HEALTH_CHECK_GUILD_ID},
                headers=_auth_headers(token),
            )
    except httpx.HTTPError:
        return KookSessionStatus(status="invalid", detail="network_error")

    if response.status_code == 401:
        return KookSessionStatus(status="expired")
    if response.status_code == 429:
        return KookSessionStatus(status="rate_limited")
    if 200 <= response.status_code < 300:
        return KookSessionStatus(status="active")
    return KookSessionStatus(status="invalid", detail=f"http_{response.status_code}")


def save_manual_auth(user_id: int, auth_value: str) -> KookSessionStatus:
    result = probe_auth_value(auth_value)
    if result.status != "active":
        return result
    upsert_kook_session(
        user_id=user_id,
        source="manual_auth",
        status="active",
        auth_value=auth_value.strip(),
    )
    return KookSessionStatus(status="active", source="manual_auth")


def check_kook_session(user_id: int) -> KookSessionStatus:
    row = get_active_kook_session_secret(user_id)
    if not row:
        return KookSessionStatus(status="missing")
    auth_value = row["auth_value"]
    if not auth_value:
        update_kook_session_status(int(row["id"]), "expired", touch_checked_at=True)
        return KookSessionStatus(status="expired", source=row["source"])

    result = probe_auth_value(auth_value)
    if result.status == "active":
        update_kook_session_status(int(row["id"]), "active", touch_checked_at=True)
        return KookSessionStatus(status="active", source=row["source"])
    if result.status == "expired":
        update_kook_session_status(int(row["id"]), "expired", touch_checked_at=True)
        return KookSessionStatus(status="expired", source=row["source"])
    if result.status == "rate_limited":
        update_kook_session_status(int(row["id"]), "active", touch_checked_at=True)
        return KookSessionStatus(status="rate_limited", source=row["source"])
    update_kook_session_status(int(row["id"]), "invalid", touch_checked_at=True)
    return KookSessionStatus(status="invalid", source=row["source"])
