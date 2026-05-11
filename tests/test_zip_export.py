from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import (
    create_channel,
    create_guild_for_user,
    create_media_asset,
    create_scrape_task,
    create_thread,
    create_user,
    get_connection,
    init_db,
)
from app.main import app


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


def seed_task_with_media(tmp_path: Path, user_id: int, email_prefix: str = "a") -> int:
    task_id = create_scrape_task(user_id, guild_id=f"guild-{email_prefix}", status="success")
    guild_id = create_guild_for_user(user_id, f"guild-{email_prefix}", name=f"服务器 {email_prefix}")
    channel_id = create_channel(guild_id, f"channel-{email_prefix}", name="价目表")
    new_thread = create_thread(
        task_id,
        guild_id,
        channel_id,
        f"thread-new-{email_prefix}",
        "趣味单 新",
        server_create_time_ms=2000,
    )
    old_thread = create_thread(
        task_id,
        guild_id,
        channel_id,
        f"thread-old-{email_prefix}",
        "趣味单 旧",
        server_create_time_ms=1000,
    )
    new_file = tmp_path / f"new-{email_prefix}.jpg"
    old_file = tmp_path / f"old-{email_prefix}.jpg"
    new_file.write_bytes(b"new-image")
    old_file.write_bytes(b"old-image")
    create_media_asset(user_id, new_thread, "https://img.example/new.jpg", str(new_file), new_file.name, sha256="hash-new")
    create_media_asset(user_id, old_thread, "https://img.example/old.jpg", str(old_file), old_file.name, sha256="hash-old")
    return task_id


def test_task_zip_contains_only_current_user_task_media_and_manifest(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_a = create_user("zip-a@example.com", "pass", "A")
    user_b = create_user("zip-b@example.com", "pass", "B")
    task_a = seed_task_with_media(tmp_path, user_a, "a")
    seed_task_with_media(tmp_path, user_b, "b")

    with TestClient(app) as client:
        login(client, "zip-a@example.com")
        response = client.get(f"/api/tasks/{task_a}/download.zip")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(response.content)) as archive:
        names = archive.namelist()
        assert "manifest.json" in names
        assert any(name.endswith("new-a.jpg") for name in names)
        assert any(name.endswith("old-a.jpg") for name in names)
        assert not any("new-b.jpg" in name or "old-b.jpg" in name for name in names)
        manifest = json.loads(archive.read("manifest.json"))

    assert [item["server_create_time_ms"] for item in manifest["items"]] == [2000, 1000]
    assert "authorization" not in response.content.decode("utf-8", errors="ignore").lower()
    assert "cookie" not in response.content.decode("utf-8", errors="ignore").lower()


def test_other_user_cannot_download_task_zip(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_a = create_user("owner@example.com", "pass", "A")
    create_user("intruder@example.com", "pass", "B")
    task_a = seed_task_with_media(tmp_path, user_a, "owner")

    with TestClient(app) as client:
        login(client, "intruder@example.com")
        response = client.get(f"/api/tasks/{task_a}/download.zip")

    assert response.status_code == 404
