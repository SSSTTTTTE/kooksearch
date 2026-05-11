from fastapi.testclient import TestClient

from app.main import app


def test_home_redirects_to_login():
    with TestClient(app) as client:
        response = client.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/login"


def test_login_page_renders():
    with TestClient(app) as client:
        response = client.get("/login")
    assert response.status_code == 200
    assert "趣味单抓取后台" in response.text


def test_dashboard_contains_phase0_required_modules():
    with TestClient(app) as client:
        login = client.post(
            "/login",
            data={"email": "admin@example.com", "password": "phase0"},
            follow_redirects=False,
        )
        assert login.status_code == 303
        response = client.get("/dashboard")
    assert response.status_code == 200
    for required_text in [
        "仪表盘",
        "KOOK 授权状态",
        "KOOK 未绑定",
        "任务队列",
        "关键词搜索",
        "随机任务",
    ]:
        assert required_text in response.text
