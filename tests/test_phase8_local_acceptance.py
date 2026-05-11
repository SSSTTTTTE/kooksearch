from io import BytesIO
from pathlib import Path
import json
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import (
    create_kook_session,
    create_scrape_task,
    create_user,
    get_connection,
    get_kook_session_for_user,
    get_task_for_user,
    init_db,
    revoke_kook_session_for_user,
)
from app.main import app
from app.scraper_service import run_scrape_task


class FakeKookClient:
    def __init__(self, auth_value: str, delay_seconds: float):
        self.auth_value = auth_value
        self.delay_seconds = delay_seconds

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def fetch_guild(self, guild_id: str):
        return {
            "id": guild_id,
            "name": f"测试服务器 {guild_id}",
            "channels": [{"id": f"channel-{guild_id}", "name": "趣味价目表", "type": 4}],
        }

    def fetch_thread_list(self, guild_id: str, channel_id: str, *, page: int, page_size: int):
        return {
            "items": [
                {"id": f"thread-new-{guild_id}", "title": "趣味单 新"},
                {"id": f"thread-old-{guild_id}", "title": "趣味单 旧"},
            ]
        }

    def fetch_thread_view(self, guild_id: str, channel_id: str, thread_id: str):
        create_time = 2000 if "new" in thread_id else 1000
        return {
            "id": thread_id,
            "title": "趣味单",
            "create_time": create_time,
            "medias": [{"src": f"https://img.example/{guild_id}/{thread_id}.jpg"}],
        }

    def download_media(self, src_url: str, dest: Path, referer: str):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(f"{self.auth_value}:{src_url}".encode("utf-8"))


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


def login(client: TestClient, email: str, password: str = "pass"):
    response = client.post("/login", data={"email": email, "password": password}, follow_redirects=False)
    assert response.status_code == 303


def test_phase8_prelaunch_two_users_tasks_zip_isolation_and_revoke(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_a = create_user("phase8-a@example.com", "pass", "Phase8 A")
    user_b = create_user("phase8-b@example.com", "pass", "Phase8 B")
    create_kook_session(user_a, auth_value="token-a")
    create_kook_session(user_b, auth_value="token-b")

    task_a = create_scrape_task(user_a, guild_id="guild-a", channel_id="channel-guild-a", limit_count=2)
    task_b = create_scrape_task(user_b, guild_id="guild-b", channel_id="channel-guild-b", limit_count=2)

    summary_a = run_scrape_task(task_a, client_factory=FakeKookClient)
    summary_b = run_scrape_task(task_b, client_factory=FakeKookClient)

    assert summary_a.status == "success"
    assert summary_b.status == "success"
    assert get_task_for_user(task_b, user_a) is None

    with TestClient(app) as client:
        login(client, "phase8-a@example.com")
        own_zip = client.get(f"/api/tasks/{task_a}/download.zip")
        other_zip = client.get(f"/api/tasks/{task_b}/download.zip")

    assert own_zip.status_code == 200
    assert other_zip.status_code == 404
    with ZipFile(BytesIO(own_zip.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        thread_ids = [item["thread_id"] for item in manifest["items"]]
        assert thread_ids == ["thread-new-guild-a", "thread-old-guild-a"]
        assert all(item["guild_id"] == "guild-a" for item in manifest["items"])

    revoke_kook_session_for_user(user_a)
    assert get_kook_session_for_user(user_a)["status"] == "revoked"

    blocked_task = create_scrape_task(user_a, guild_id="guild-a")
    blocked_summary = run_scrape_task(blocked_task, client_factory=FakeKookClient)

    assert blocked_summary.status == "unauthorized"
    assert blocked_summary.result_status == "missing_kook_session"
