from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import (
    create_kook_session,
    create_scrape_task,
    create_user,
    get_connection,
    get_task_for_user,
    init_db,
    list_task_guilds_for_user,
)
from app.kook_client import KookRateLimitedError, KookUnauthorizedError
from app.main import app
from app.scraper_service import run_scrape_task


@pytest.fixture(autouse=True)
def clear_settings_cache_after_test():
    yield
    get_settings.cache_clear()


def reset_db(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'app.sqlite3'}")
    get_settings.cache_clear()
    init_db()
    with get_connection() as connection:
        for table in [
            "media_assets",
            "threads",
            "channels",
            "guilds",
            "scrape_tasks",
            "kook_sessions",
            "web_sessions",
            "users",
        ]:
            connection.execute(f"DELETE FROM {table}")
        connection.commit()


class BaseFakeClient:
    def __init__(self, auth: str, delay: float):
        self.auth = auth
        self.delay = delay

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def fetch_thread_list(self, guild_id: str, channel_id: str, *, page: int, page_size: int):
        return {"items": []}


class PreviewOnlyClient(BaseFakeClient):
    def fetch_guild(self, guild_id: str):
        return {"id": guild_id, "name": "预览服务器", "access_status": "preview_only", "channels": []}


class NeedJoinClient(BaseFakeClient):
    def fetch_guild(self, guild_id: str):
        return {"id": guild_id, "name": "需加入服务器", "need_join": True, "channels": []}


class CustomerServiceClient(BaseFakeClient):
    def fetch_guild(self, guild_id: str):
        return {
            "id": guild_id,
            "name": "电竞接待大厅",
            "description": "客服 语音 麦克风",
            "channels": [{"id": "cs", "name": "24H接待", "type": 4}],
        }


class UnauthorizedClient(BaseFakeClient):
    def fetch_guild(self, guild_id: str):
        raise KookUnauthorizedError()


class RateLimitedClient(BaseFakeClient):
    def fetch_guild(self, guild_id: str):
        raise KookRateLimitedError()


@pytest.mark.parametrize(
    ("client_factory", "expected_status", "expected_task_status"),
    [
        (PreviewOnlyClient, "preview_only", "failed"),
        (NeedJoinClient, "need_join", "failed"),
        (CustomerServiceClient, "redirect_customer_service", "failed"),
        (UnauthorizedClient, "unauthorized", "unauthorized"),
        (RateLimitedClient, "rate_limited", "rate_limited"),
    ],
)
def test_preview_and_safety_statuses_are_recorded(
    tmp_path,
    monkeypatch,
    client_factory,
    expected_status,
    expected_task_status,
):
    reset_db(tmp_path, monkeypatch)
    user_id = create_user(f"{expected_status}@example.com", "pass")
    create_kook_session(user_id, auth_value="secret")
    task_id = create_scrape_task(user_id, guild_id="guild-1", keyword="趣味单")

    result = run_scrape_task(task_id, client_factory=client_factory)

    task = get_task_for_user(task_id, user_id)
    assert result.result_status == expected_status
    assert task["status"] == expected_task_status
    assert task["result_status"] == expected_status
    guilds = list_task_guilds_for_user(task_id, user_id)
    assert guilds
    assert guilds[0]["access_status"] == expected_status


def test_task_detail_shows_chinese_preview_and_safety_messages(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_id = create_user("detail-preview@example.com", "pass", "Preview")
    create_kook_session(user_id, auth_value="secret")
    task_id = create_scrape_task(user_id, guild_id="guild-1", keyword="趣味单")
    run_scrape_task(task_id, client_factory=CustomerServiceClient)

    with TestClient(app) as client:
        response = client.post(
            "/login",
            data={"email": "detail-preview@example.com", "password": "pass"},
            follow_redirects=False,
        )
        assert response.status_code == 303
        detail = client.get(f"/tasks/{task_id}")

    assert detail.status_code == 200
    assert "访问边界" in detail.text
    assert "疑似进入客服、接待、语音或麦克风引导" in detail.text
    assert "redirect_customer_service" in detail.text
