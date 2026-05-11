from fastapi.testclient import TestClient

from app.db import (
    create_channel,
    create_guild_for_user,
    create_kook_session,
    create_media_asset,
    create_scrape_task,
    create_thread,
    create_user,
    get_connection,
    get_kook_session_for_user,
    get_task_for_user,
    init_db,
    list_media_for_user,
    list_tasks_for_user,
)
from app.main import app


def reset_db():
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
    response = client.post(
        "/login",
        data={"email": email, "password": password},
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_task_and_kook_session_queries_are_user_scoped():
    reset_db()
    user_a = create_user("a@example.com", "pass", "A")
    user_b = create_user("b@example.com", "pass", "B")

    task_a = create_scrape_task(user_a, guild_id="guild-a", channel_id="channel-a")
    task_b = create_scrape_task(user_b, guild_id="guild-b", channel_id="channel-b")
    create_kook_session(user_a, auth_value="secret-a")
    create_kook_session(user_b, auth_value="secret-b")

    assert get_task_for_user(task_a, user_a)["guild_id"] == "guild-a"
    assert get_task_for_user(task_b, user_a) is None
    assert get_kook_session_for_user(user_a)["user_id"] == user_a

    with TestClient(app) as client:
        login(client, "a@example.com")
        tasks = client.get("/api/tasks").json()["tasks"]
        assert [task["id"] for task in tasks] == [task_a]

        session = client.get("/api/kook/session").json()
        assert session["status"] == "active"
        assert "auth_value" not in session
        assert "secret-a" not in str(session)
        assert "secret-b" not in str(session)


def test_media_assets_are_user_scoped():
    reset_db()
    user_a = create_user("asset-a@example.com", "pass", "A")
    user_b = create_user("asset-b@example.com", "pass", "B")

    task_a = create_scrape_task(user_a, guild_id="guild-a")
    guild_a = create_guild_for_user(user_a, "guild-a")
    channel_a = create_channel(guild_a, "channel-a")
    thread_a = create_thread(task_a, guild_a, channel_a, "thread-a")
    create_media_asset(user_a, thread_a, "https://example.com/a.jpg", "/data/a.jpg", "a.jpg")

    task_b = create_scrape_task(user_b, guild_id="guild-b")
    guild_b = create_guild_for_user(user_b, "guild-b")
    channel_b = create_channel(guild_b, "channel-b")
    thread_b = create_thread(task_b, guild_b, channel_b, "thread-b")
    create_media_asset(user_b, thread_b, "https://example.com/b.jpg", "/data/b.jpg", "b.jpg")

    user_a_media = list_media_for_user(user_a)
    assert len(user_a_media) == 1
    assert user_a_media[0]["file_name"] == "a.jpg"


def test_dashboard_shows_server_name_and_bulk_task_actions():
    reset_db()
    user_id = create_user("queue@example.com", "pass", "Queue")
    task_id = create_scrape_task(user_id, guild_id="guild-a", status="queued")
    create_guild_for_user(user_id, "guild-a", name="方块电竞")

    with TestClient(app) as client:
        login(client, "queue@example.com")
        response = client.get("/dashboard")

    assert response.status_code == 200
    assert "服务器名称" in response.text
    assert "频道 ID" not in response.text
    assert "方块电竞" in response.text
    assert "暂停所有任务" in response.text
    assert "取消所有任务" in response.text

    task = get_task_for_user(task_id, user_id)
    assert task["status"] == "queued"


def test_bulk_pause_and_cancel_tasks_are_user_scoped():
    reset_db()
    user_a = create_user("bulk-a@example.com", "pass", "A")
    user_b = create_user("bulk-b@example.com", "pass", "B")
    task_a = create_scrape_task(user_a, guild_id="guild-a", status="queued")
    task_a_done = create_scrape_task(user_a, guild_id="guild-a-done", status="success")
    task_b = create_scrape_task(user_b, guild_id="guild-b", status="queued")

    with TestClient(app) as client:
        login(client, "bulk-a@example.com")
        pause = client.post("/tasks/pause-all", follow_redirects=False)
        assert pause.status_code == 303
        cancel = client.post("/tasks/cancel-all", follow_redirects=False)
        assert cancel.status_code == 303

    assert get_task_for_user(task_a, user_a)["status"] == "cancelled"
    assert get_task_for_user(task_a_done, user_a)["status"] == "success"
    assert get_task_for_user(task_b, user_b)["status"] == "queued"
    assert [task["status"] for task in list_tasks_for_user(user_a)] == ["success", "cancelled"]
