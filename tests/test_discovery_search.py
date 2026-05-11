from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import create_guild_for_user, create_user, get_connection, init_db
from app.discovery_search import discover_guild_candidates, parse_discovery_candidates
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


def test_fixture_search_returns_required_keywords():
    for keyword in ("电竞", "Club", "俱乐部"):
        candidates = discover_guild_candidates(keyword)
        assert candidates
        assert all(candidate.guild_id for candidate in candidates)
        assert all(candidate.name for candidate in candidates)


def test_fixture_search_does_not_return_unresolvable_kasa_aliases():
    candidates = discover_guild_candidates("kasa", limit=20)
    ids = [candidate.guild_id for candidate in candidates]

    assert "kasa" in ids
    assert "kasa-club" not in ids
    assert "kasa-order" not in ids


def test_parser_marks_customer_service_entry_as_skipped():
    html = """
    <div class="server-card">
      <a href="/app/channels/111222333/444555">直达接待频道</a>
      <h3>电竞接待大厅</h3>
      <p>客服 麦克风 语音</p>
    </div>
    <div class="server-card">
      <a href="/app/channels/999888777/666555" title="安全电竞 Club">进入服务器</a>
      <p>安全电竞 Club 趣味单</p>
    </div>
    """

    candidates = parse_discovery_candidates(html, "电竞")

    skipped = [candidate for candidate in candidates if candidate.guild_id == "111222333"]
    usable = [candidate for candidate in candidates if candidate.guild_id == "999888777"]
    assert skipped and skipped[0].skipped_reason
    assert usable and usable[0].is_usable


def test_discovery_api_does_not_expose_credentials(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    create_user("discovery@example.com", "pass", "D")

    with TestClient(app) as client:
        login(client, "discovery@example.com")
        response = client.get("/api/discovery/search", params={"keyword": "Club"})

    assert response.status_code == 200
    body = response.json()
    assert body["candidates"]
    assert "authorization" not in response.text.lower()
    assert "cookie" not in response.text.lower()


def test_dashboard_search_records_candidates(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    create_user("search-page@example.com", "pass", "D")

    with TestClient(app) as client:
        login(client, "search-page@example.com")
        response = client.post("/discovery/search", data={"discovery_keyword": "俱乐部"}, follow_redirects=False)
        assert response.status_code == 303
        dashboard = client.get(response.headers["location"])

    assert dashboard.status_code == 200
    assert "关键词搜索" in dashboard.text
    assert "创建批量任务" in dashboard.text
    assert "筛选原因" not in dashboard.text or "fixture 命中" in dashboard.text


def test_guild_record_updates_existing_discovery_candidate(tmp_path, monkeypatch):
    reset_db(tmp_path, monkeypatch)
    user_id = create_user("guild-upsert@example.com", "pass", "D")

    first_id = create_guild_for_user(
        user_id,
        "9577911194650617",
        name="方块电竞俱乐部",
        source_keyword="Club",
        access_status="success",
    )
    second_id = create_guild_for_user(
        user_id,
        "9577911194650617",
        name="9577911194650617",
        source_keyword="Club",
        access_status="unauthorized",
    )

    assert second_id == first_id
    with get_connection() as connection:
        row = connection.execute("SELECT access_status FROM guilds WHERE id = ?", (first_id,)).fetchone()
    assert row["access_status"] == "unauthorized"
