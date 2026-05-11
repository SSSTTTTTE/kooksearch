from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import (
    create_channel,
    create_guild_for_user,
    create_kook_session,
    create_media_asset,
    create_random_task_from_pool,
    create_scrape_task,
    create_thread,
    create_user,
    get_connection,
    get_task_for_user,
    init_db,
    list_task_media_for_user,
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


def seed_pool(tmp_path: Path, user_id: int, prefix: str, count: int = 3) -> None:
    task_id = create_scrape_task(user_id, guild_id=f"guild-{prefix}", status="success")
    guild_id = create_guild_for_user(user_id, f"guild-{prefix}", name=f"服务器 {prefix}")
    channel_id = create_channel(guild_id, f"channel-{prefix}", name="趣味价目")
    for index in range(count):
        thread_id = create_thread(
            task_id,
            guild_id,
            channel_id,
            f"thread-{prefix}-{index}",
            f"趣味单 {index}",
            server_create_time_ms=2000 - index,
        )
        file_path = tmp_path / f"{prefix}-{index}.jpg"
        file_path.write_bytes(f"{prefix}:{index}".encode())
        create_media_asset(
            user_id,
            thread_id,
            f"https://img.example/{prefix}/{index}.jpg",
            str(file_path),
            file_path.name,
        )


def test_random_task_samples_only_current_user_pool(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_a = create_user("random-a@example.com", "pass", "A")
    user_b = create_user("random-b@example.com", "pass", "B")
    seed_pool(tmp_path, user_a, "a", count=3)
    seed_pool(tmp_path, user_b, "b", count=3)

    task_id, obtained_count, error_message = create_random_task_from_pool(user_a, 2)

    assert obtained_count == 2
    assert error_message == ""
    task = get_task_for_user(task_id, user_a)
    assert task["input_mode"] == "random"
    assert task["status"] == "success"
    media = list_task_media_for_user(task_id, user_a)
    assert len(media) == 2
    assert all("/a-" in asset["file_path"] for asset in media)


def test_random_task_reports_insufficient_pool(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_id = create_user("short@example.com", "pass", "A")
    seed_pool(tmp_path, user_id, "short", count=1)

    task_id, obtained_count, error_message = create_random_task_from_pool(user_id, 5)

    task = get_task_for_user(task_id, user_id)
    assert obtained_count == 1
    assert task["status"] == "partial_success"
    assert task["result_status"] == "random_pool_insufficient"
    assert "素材池不足" in error_message
    assert "已获得 1" in task["error_message"]


def test_dashboard_random_form_creates_normal_task(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_id = create_user("random-form@example.com", "pass", "A")
    create_kook_session(user_id, auth_value="fake-token")
    monkeypatch.setattr("app.main.require_active_kook_session", lambda user_id: None)
    monkeypatch.setattr("app.main.start_task_worker", lambda task_id: None)

    with TestClient(app) as client:
        login(client, "random-form@example.com")
        response = client.post("/tasks/random", data={"random_count": 1}, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"].startswith("/tasks/")
    task_id = int(response.headers["location"].rsplit("/", 1)[-1])
    task = get_task_for_user(task_id, user_id)
    assert task["input_mode"] == "random"
    assert task["status"] == "queued"
    assert task["guild_id"] == "9577911194650617"
    assert task["keyword"] == "趣味"


def test_api_random_form_queues_realtime_scrape(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_id = create_user("random-api@example.com", "pass", "A")
    create_kook_session(user_id, auth_value="fake-token")
    started = []
    monkeypatch.setattr("app.main.require_active_kook_session", lambda user_id: None)
    monkeypatch.setattr("app.main.start_task_worker", lambda task_id: started.append(task_id))

    with TestClient(app) as client:
        login(client, "random-api@example.com")
        response = client.post(
            "/api/tasks/random",
            data={"random_count": 10, "random_keyword": "趣味"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "queued"
    task = get_task_for_user(int(payload["task_id"]), user_id)
    assert task["input_mode"] == "random"
    assert task["status"] == "queued"
    assert task["guild_id"] == "9577911194650617"
    assert task["limit_count"] == 10
    assert task["keyword"] == "趣味"
    assert started == [int(payload["task_id"])]
