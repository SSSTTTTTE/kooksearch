from fastapi.testclient import TestClient

from app.db import (
    create_kook_session,
    create_scrape_task,
    create_user,
    get_connection,
    get_kook_session_for_user,
    get_task_for_user,
    init_db,
)
from app.kook_session import KookSessionStatus, check_kook_session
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


def test_manual_auth_validates_and_saves_without_returning_secret(monkeypatch):
    reset_db()
    user_id = create_user("kook@example.com", "pass", "KOOK")

    def fake_probe(auth_value: str, timeout: float = 8.0):
        assert auth_value == "secret-token"
        return KookSessionStatus(status="active")

    monkeypatch.setattr("app.kook_session.probe_auth_value", fake_probe)

    with TestClient(app) as client:
        login(client, "kook@example.com")
        response = client.post("/api/kook/manual-auth", data={"authorization": "secret-token"})

    assert response.status_code == 200
    assert response.json() == {"status": "active", "source": "manual_auth"}
    assert "secret-token" not in response.text
    session = get_kook_session_for_user(user_id)
    assert session["status"] == "active"
    assert session["source"] == "manual_auth"


def test_invalid_manual_auth_is_not_saved(monkeypatch):
    reset_db()
    user_id = create_user("bad-kook@example.com", "pass", "KOOK")
    monkeypatch.setattr(
        "app.kook_session.probe_auth_value",
        lambda auth_value, timeout=8.0: KookSessionStatus(status="expired"),
    )

    with TestClient(app) as client:
        login(client, "bad-kook@example.com")
        response = client.post("/api/kook/manual-auth", data={"authorization": "bad-secret"})

    assert response.status_code == 400
    assert get_kook_session_for_user(user_id) is None
    assert "bad-secret" not in response.text


def test_check_kook_session_statuses(monkeypatch):
    reset_db()
    user_id = create_user("check-kook@example.com", "pass", "KOOK")

    assert check_kook_session(user_id).status == "missing"

    create_kook_session(user_id, auth_value="live-secret")
    monkeypatch.setattr(
        "app.kook_session.probe_auth_value",
        lambda auth_value, timeout=8.0: KookSessionStatus(status="rate_limited"),
    )
    assert check_kook_session(user_id).status == "rate_limited"
    assert get_kook_session_for_user(user_id)["status"] == "active"

    monkeypatch.setattr(
        "app.kook_session.probe_auth_value",
        lambda auth_value, timeout=8.0: KookSessionStatus(status="expired"),
    )
    assert check_kook_session(user_id).status == "expired"
    assert get_kook_session_for_user(user_id)["status"] == "expired"


def test_revoke_deletes_credentials_and_cancels_active_tasks():
    reset_db()
    user_id = create_user("revoke-kook@example.com", "pass", "KOOK")
    create_kook_session(user_id, auth_value="secret-to-remove", cookie_json='{"a": 1}')
    task_id = create_scrape_task(user_id, status="queued")

    with TestClient(app) as client:
        login(client, "revoke-kook@example.com")
        response = client.post("/api/kook/revoke")

    assert response.status_code == 200
    session = get_kook_session_for_user(user_id)
    assert session["status"] == "revoked"
    assert get_task_for_user(task_id, user_id)["status"] == "cancelled"
