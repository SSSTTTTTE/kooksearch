from pathlib import Path

import pytest

from app.config import get_settings
from app.db import (
    create_kook_session,
    create_scrape_task,
    create_user,
    get_connection,
    get_task_for_user,
    init_db,
    list_task_media_for_user,
    list_task_threads_for_user,
)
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


class FakeKookClient:
    def __init__(self, auth: str, delay: float):
        self.auth = auth
        self.delay = delay

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def fetch_guild(self, guild_id: str):
        return {
            "id": guild_id,
            "name": "方块电竞",
            "channels": [
                {"id": "noise", "name": "聊天", "type": 4},
                {"id": "price", "name": "游戏价目表", "type": 4},
            ],
        }

    def fetch_thread_list(self, guild_id: str, channel_id: str, *, page: int, page_size: int):
        assert channel_id == "price"
        return {
            "items": [
                {"id": "thread-old", "title": "趣味单 A"},
                {"id": "thread-new", "title": "趣味单 B"},
                {"id": "thread-other", "title": "无关"},
            ]
        }

    def fetch_thread_view(self, guild_id: str, channel_id: str, thread_id: str):
        return {
            "id": thread_id,
            "title": {"thread-old": "趣味单 A", "thread-new": "趣味单 B"}[thread_id],
            "content": "content",
            "create_time": {"thread-old": 1700000000, "thread-new": 1700000200}[thread_id],
            "update_time": 1700000300,
            "latest_active_time": 1700000400,
            "medias": [{"src": f"https://img.example.test/{thread_id}.jpg", "type": "image/jpeg"}],
        }

    def download_media(self, url: str, dest: Path, referer: str):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(f"bytes:{url}".encode())


class NestedChannelKookClient(FakeKookClient):
    def fetch_guild(self, guild_id: str):
        return {
            "id": guild_id,
            "name": "300电竞",
            "channels": [
                {
                    "id": "category",
                    "name": "欢迎分类",
                    "type": 0,
                    "channels": [
                        {"id": "guide", "name": "导航", "type": 1},
                        {"id": "price", "name": "300游戏价格", "type": 4},
                    ],
                }
            ],
        }

    def fetch_thread_list(self, guild_id: str, channel_id: str, *, page: int, page_size: int):
        assert channel_id == "price"
        return {
            "items": [
                {
                    "id": "thread-price",
                    "title": "赌红单",
                    "category": {"id": "category-bet", "name": "对赌单"},
                }
            ]
        }

    def fetch_thread_view(self, guild_id: str, channel_id: str, thread_id: str):
        return {
            "id": thread_id,
            "title": "赌红单",
            "category": {"id": "category-bet", "name": "对赌单"},
            "create_time": 1700000000,
            "medias": [{"src": "https://img.example.test/price.jpg", "type": "image/jpeg"}],
        }


def test_run_scrape_task_saves_sorted_threads_and_media(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_id = create_user("scrape@example.com", "pass")
    create_kook_session(user_id, auth_value="secret")
    task_id = create_scrape_task(user_id, guild_id="9577911194650617", keyword="趣味单", limit_count=10, page_size=20)

    result = run_scrape_task(task_id, client_factory=FakeKookClient)

    assert result.status == "success"
    task = get_task_for_user(task_id, user_id)
    assert task["status"] == "success"
    threads = list_task_threads_for_user(task_id, user_id)
    assert [thread["kook_thread_id"] for thread in threads] == ["thread-new", "thread-old"]
    assert [thread["server_create_time_ms"] for thread in threads] == [1700000200000, 1700000000000]
    media = list_task_media_for_user(task_id, user_id)
    assert len(media) == 2
    assert all(Path(asset["file_path"]).exists() for asset in media)


def test_run_scrape_task_uses_nested_price_channel(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_id = create_user("nested@example.com", "pass")
    create_kook_session(user_id, auth_value="secret")
    task_id = create_scrape_task(user_id, guild_id="1066784074641630", keyword="对赌单", limit_count=10, page_size=20)

    result = run_scrape_task(task_id, client_factory=NestedChannelKookClient)

    assert result.status == "success"
    task = get_task_for_user(task_id, user_id)
    assert task["status"] == "success"
    threads = list_task_threads_for_user(task_id, user_id)
    assert [thread["kook_channel_id"] for thread in threads] == ["price"]


def test_run_scrape_task_without_kook_session_marks_unauthorized(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_id = create_user("missing@example.com", "pass")
    task_id = create_scrape_task(user_id, guild_id="guild")

    result = run_scrape_task(task_id, client_factory=FakeKookClient)

    assert result.status == "unauthorized"
    task = get_task_for_user(task_id, user_id)
    assert task["status"] == "unauthorized"
    assert task["result_status"] == "missing_kook_session"
