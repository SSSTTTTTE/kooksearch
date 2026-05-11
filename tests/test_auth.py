from fastapi.testclient import TestClient

from app.db import (
    authenticate_user,
    create_user,
    get_connection,
    get_user_by_email,
    init_db,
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


def test_password_is_hashed_and_authenticates():
    reset_db()
    create_user("hash@example.com", "secret-pass", "Hash User")
    user = get_user_by_email("hash@example.com")

    assert user["password_hash"] != "secret-pass"
    assert user["password_hash"].startswith("pbkdf2_sha256$")
    assert authenticate_user("hash@example.com", "secret-pass")
    assert authenticate_user("hash@example.com", "wrong-pass") is None


def test_protected_pages_require_login_and_logout_clears_access():
    reset_db()
    create_user("admin@example.com", "phase0", "admin", "admin")

    with TestClient(app) as client:
        blocked = client.get("/dashboard", follow_redirects=False)
        assert blocked.status_code == 302
        assert blocked.headers["location"] == "/login"

        login = client.post(
            "/login",
            data={"email": "admin@example.com", "password": "phase0"},
            follow_redirects=False,
        )
        assert login.status_code == 303
        assert "kooksearch_session" in login.headers["set-cookie"]

        allowed = client.get("/dashboard")
        assert allowed.status_code == 200
        assert "任务队列" in allowed.text

        logout = client.post("/logout", follow_redirects=False)
        assert logout.status_code == 303

        blocked_again = client.get("/dashboard", follow_redirects=False)
        assert blocked_again.status_code == 302
        assert blocked_again.headers["location"] == "/login"


def test_user_limit_is_five():
    reset_db()
    for index in range(5):
        create_user(f"user{index}@example.com", "pass")

    try:
        create_user("sixth@example.com", "pass")
    except ValueError as exc:
        assert "5" in str(exc)
    else:
        raise AssertionError("creating a sixth user should fail")
