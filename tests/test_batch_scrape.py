from pathlib import Path

import pytest

from app.config import get_settings
from app.db import (
    create_batch_scrape_tasks,
    create_kook_session,
    create_user,
    get_connection,
    get_task_for_user,
    init_db,
)
from app.kook_client import KookPermissionDeniedError
from app.scraper_service import run_batch_scrape_tasks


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


class FirstGuildFailsClient:
    def __init__(self, auth: str, delay: float):
        self.auth = auth
        self.delay = delay

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def fetch_guild(self, guild_id: str):
        if guild_id == "fail-guild":
            raise KookPermissionDeniedError("无权限访问该服务器，已跳过")
        return {
            "id": guild_id,
            "name": "可访问电竞",
            "channels": [{"id": "price", "name": "游戏价目表", "type": 4}],
        }

    def fetch_thread_list(self, guild_id: str, channel_id: str, *, page: int, page_size: int):
        return {"items": [{"id": f"thread-{guild_id}", "title": "趣味单"}]}

    def fetch_thread_view(self, guild_id: str, channel_id: str, thread_id: str):
        return {
            "id": thread_id,
            "title": "趣味单",
            "create_time": 1700000000,
            "medias": [{"src": f"https://img.example.test/{thread_id}.jpg", "type": "image/jpeg"}],
        }

    def download_media(self, url: str, dest: Path, referer: str):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"image")


def test_batch_tasks_record_independent_statuses(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_id = create_user("batch@example.com", "pass")
    create_kook_session(user_id, auth_value="secret")
    task_ids = create_batch_scrape_tasks(
        user_id,
        ["fail-guild", "ok-guild"],
        keyword="趣味单",
        limit_count=5,
    )

    summaries = []
    for task_id in task_ids:
        from app.scraper_service import run_scrape_task

        summaries.append(run_scrape_task(task_id, client_factory=FirstGuildFailsClient))

    first = get_task_for_user(task_ids[0], user_id)
    second = get_task_for_user(task_ids[1], user_id)
    assert [summary.status for summary in summaries] == ["failed", "success"]
    assert first["result_status"] == "need_join"
    assert second["status"] == "success"
    assert second["input_mode"] == "discovery_batch"


def test_batch_runner_continues_after_failure(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_id = create_user("batch-runner@example.com", "pass")
    task_ids = create_batch_scrape_tasks(user_id, ["missing-session-a", "missing-session-b"])

    summaries = run_batch_scrape_tasks(task_ids)

    assert [summary.status for summary in summaries] == ["unauthorized", "unauthorized"]
    assert get_task_for_user(task_ids[0], user_id)["status"] == "unauthorized"
    assert get_task_for_user(task_ids[1], user_id)["status"] == "unauthorized"
