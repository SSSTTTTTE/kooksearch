from fastapi.testclient import TestClient

from app.db import create_kook_session, create_user, get_connection, init_db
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


def test_kook_secret_is_not_rendered_or_returned():
    reset_db()
    user_id = create_user("secret@example.com", "pass", "Secret")
    create_kook_session(
        user_id,
        auth_value="super-sensitive-authorization",
        cookie_json='{"PHPSESSID":"super-sensitive-cookie"}',
    )

    with TestClient(app) as client:
        login(client, "secret@example.com")
        session_response = client.get("/api/kook/session")
        page_response = client.get("/kook/auth")

    combined = session_response.text + page_response.text
    assert "super-sensitive-authorization" not in combined
    assert "super-sensitive-cookie" not in combined
    assert "auth_value" not in combined
    assert "cookie_json" not in combined
