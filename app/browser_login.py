from pathlib import Path
import base64
import json
import threading
import time
from uuid import uuid4

from app.config import get_settings
from app.db import upsert_kook_session
from app.temporary_join_policy import browser_context_options, dialog_dismiss_action


DISCOVER_URL = "https://www.kookapp.cn/app/discover"
_LOGIN_SESSIONS: dict[str, dict[str, str]] = {}
_PLACEHOLDER_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


def user_browser_profile_dir(user_id: int) -> Path:
    profile_dir = get_settings().data_dir / "browser_profiles" / f"user_{user_id}"
    profile_dir.mkdir(parents=True, exist_ok=True)
    return profile_dir


def start_browser_login(user_id: int) -> dict[str, str]:
    session_id = uuid4().hex
    profile_dir = user_browser_profile_dir(user_id) / f"login_{session_id}"
    profile_dir.mkdir(parents=True, exist_ok=True)
    marker = profile_dir / f"login_{session_id}.txt"
    marker.write_text("waiting_scan\n", encoding="utf-8")
    screenshot_path = profile_dir / f"login_{session_id}.png"
    screenshot_path.write_bytes(_PLACEHOLDER_PNG)
    _LOGIN_SESSIONS[session_id] = {
        "login_session_id": session_id,
        "status": "waiting_scan",
        "screenshot_path": str(screenshot_path),
    }
    thread = threading.Thread(
        target=_run_browser_login,
        args=(session_id, user_id, profile_dir, screenshot_path),
        daemon=True,
    )
    thread.start()
    return {
        "login_session_id": session_id,
        "status": "waiting_scan",
        "screenshot_url": f"/api/kook/scan-login/{session_id}/screenshot",
    }


def get_browser_login_status(session_id: str) -> dict[str, str]:
    status = _LOGIN_SESSIONS.get(session_id, {"login_session_id": session_id, "status": "missing"})
    if status.get("status") != "missing":
        status = dict(status)
        status["screenshot_url"] = f"/api/kook/scan-login/{session_id}/screenshot"
    return status


def _set_status(session_id: str, status: str) -> None:
    if session_id in _LOGIN_SESSIONS:
        _LOGIN_SESSIONS[session_id]["status"] = status


def _capture_scan_image(page, screenshot_path: Path) -> None:
    selectors = [
        "canvas",
        "img[src*='qr']",
        "img[alt*='二维码']",
        "img[alt*='扫码']",
        ".qrcode",
        ".qr-code",
        "[class*='qrcode']",
        "[class*='qrCode']",
        "[class*='scan'] canvas",
        "[class*='login'] canvas",
    ]
    for selector in selectors:
        locator = page.locator(selector).first
        try:
            if locator.count() and locator.is_visible(timeout=600):
                box = locator.bounding_box()
                if box and box["width"] >= 80 and box["height"] >= 80:
                    locator.screenshot(path=str(screenshot_path))
                    return
        except Exception:
            continue
    viewport = page.viewport_size or {"width": 1280, "height": 720}
    size = min(420, viewport["width"], viewport["height"])
    page.screenshot(
        path=str(screenshot_path),
        clip={
            "x": max(0, (viewport["width"] - size) / 2),
            "y": max(0, (viewport["height"] - size) / 2),
            "width": size,
            "height": size,
        },
    )


def _run_browser_login(session_id: str, user_id: int, profile_dir: Path, screenshot_path: Path) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        _set_status(session_id, "browser_unavailable")
        return

    captured_auth = {"value": ""}
    try:
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                str(profile_dir),
                headless=True,
                **browser_context_options(),
            )
            page = context.new_page()

            def dismiss_unsafe_dialog(dialog):
                dialog_dismiss_action(dialog.message)
                dialog.dismiss()

            def capture_authorization(request):
                value = request.headers.get("authorization", "")
                if value:
                    captured_auth["value"] = value

            page.on("request", capture_authorization)
            page.on("dialog", dismiss_unsafe_dialog)
            page.goto(DISCOVER_URL, wait_until="domcontentloaded", timeout=30000)
            _capture_scan_image(page, screenshot_path)
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                if captured_auth["value"]:
                    upsert_kook_session(
                        user_id=user_id,
                        source="browser_scan",
                        status="active",
                        auth_value=captured_auth["value"],
                        cookie_json=json.dumps(context.cookies(), ensure_ascii=False),
                    )
                    _set_status(session_id, "active")
                    context.close()
                    return
                page.wait_for_timeout(1500)
                _capture_scan_image(page, screenshot_path)
            upsert_kook_session(
                user_id=user_id,
                source="browser_scan",
                status="invalid",
                cookie_json=json.dumps(context.cookies(), ensure_ascii=False),
            )
            _set_status(session_id, "timeout")
            context.close()
    except Exception:
        _set_status(session_id, "failed")
