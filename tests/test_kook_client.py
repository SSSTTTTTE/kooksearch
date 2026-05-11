from pathlib import Path

import httpx
import pytest

from app.kook_client import (
    KookClient,
    KookApiError,
    KookEmptyChannelsError,
    KookPermissionDeniedError,
    KookRateLimitedError,
    KookUnauthorizedError,
    media_extension,
    safe_name,
)


def make_client(handler):
    transport = httpx.MockTransport(handler)
    return httpx.Client(transport=transport, follow_redirects=False)


def json_response(status_code=200, payload=None):
    return httpx.Response(status_code, json=payload if payload is not None else {"code": 0, "data": {}})


def test_fetch_guild_and_thread_methods_use_kook_api_shapes():
    seen_paths = []

    def handler(request: httpx.Request):
        seen_paths.append(request.url.path)
        assert request.headers["authorization"] == "secret-token"
        if request.url.path == "/api/v2/guild/view":
            return json_response(
                payload={
                    "code": 0,
                    "data": {
                        "id": "1234567890123456",
                        "channels": [{"id": "channel-1", "name": "价目表", "type": 4}],
                    },
                }
            )
        if request.url.path == "/api/v3/thread/list":
            return json_response(payload={"code": 0, "data": {"items": [{"id": "thread-1"}]}})
        if request.url.path == "/api/v3/thread/view":
            return json_response(payload={"code": 0, "data": {"id": "thread-1", "medias": []}})
        raise AssertionError(f"unexpected path: {request.url.path}")

    with KookClient("secret-token", request_interval_seconds=0, client=make_client(handler)) as client:
        guild = client.fetch_guild("1234567890123456")
        channels = client.find_thread_channels("1234567890123456")
        listing = client.fetch_thread_list("1234567890123456", "channel-1", page=2, page_size=20)
        detail = client.fetch_thread_view("1234567890123456", "channel-1", "thread-1")

    assert guild["id"] == "1234567890123456"
    assert channels == [{"id": "channel-1", "name": "价目表", "type": 4}]
    assert listing["items"][0]["id"] == "thread-1"
    assert detail["id"] == "thread-1"
    assert seen_paths == [
        "/api/v2/guild/view",
        "/api/v2/guild/view",
        "/api/v3/thread/list",
        "/api/v3/thread/view",
    ]


def test_find_thread_channels_reads_nested_category_channels():
    def handler(request: httpx.Request):
        assert request.url.path == "/api/v2/guild/view"
        return json_response(
            payload={
                "code": 0,
                "data": {
                    "id": "1234567890123456",
                    "channels": [
                        {
                            "id": "category-1",
                            "name": "欢迎",
                            "type": 0,
                            "channels": [
                                {"id": "chat", "name": "聊天", "type": 1},
                                {"id": "price", "name": "游戏价格", "type": 4},
                            ],
                        }
                    ],
                },
            }
        )

    with KookClient("secret-token", request_interval_seconds=0, client=make_client(handler)) as client:
        channels = client.find_thread_channels("1234567890123456")

    assert channels == [{"id": "price", "name": "游戏价格", "type": 4}]


def test_fetch_guild_resolves_custom_id_from_joined_guilds():
    seen_queries = []

    def handler(request: httpx.Request):
        seen_queries.append((request.url.path, dict(request.url.params)))
        if request.url.path == "/api/v2/guilds":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "3908698880655101",
                        "custom_id": "kasa",
                        "name": "Kasa电竞俱乐部",
                    }
                ],
            )
        if request.url.path == "/api/v2/guild/view":
            assert request.url.params["id"] == "3908698880655101"
            return json_response(
                payload={
                    "code": 0,
                    "data": {
                        "id": "3908698880655101",
                        "name": "Kasa电竞俱乐部",
                        "channels": [],
                    },
                }
            )
        raise AssertionError(f"unexpected path: {request.url.path}")

    with KookClient("secret-token", request_interval_seconds=0, client=make_client(handler)) as client:
        guild = client.fetch_guild("kasa")

    assert guild["id"] == "3908698880655101"
    assert seen_queries == [
        ("/api/v2/guilds", {}),
        ("/api/v2/guild/view", {"id": "3908698880655101"}),
    ]


def test_search_public_guilds_filters_server_lists():
    seen_queries = []

    def handler(request: httpx.Request):
        seen_queries.append((request.url.path, dict(request.url.params)))
        if request.url.path == "/api/v3/discover/view":
            return json_response(
                payload={
                    "code": 0,
                    "data": {
                        "modules": [
                            {
                                "modules": [
                                    {
                                        "content": [
                                            {
                                                "guild_id": "555",
                                                "name": "Last电竞发现页",
                                                "custom_id": "last",
                                                "desc": "发现页搜索结果",
                                            }
                                        ]
                                    }
                                ]
                            }
                        ]
                    },
                }
            )
        if request.url.path == "/api/v3/guild/index":
            return json_response(
                payload={
                    "code": 0,
                    "data": [
                        {
                            "id": "111",
                            "name": "三角洲行动开黑社区",
                            "open_id": "delta",
                        },
                        {
                            "id": "222",
                            "name": "Last电竞",
                            "open_id": "8886",
                        },
                    ],
                }
            )
        if request.url.path == "/api/v2/guild-recommends":
            return httpx.Response(
                200,
                json=[
                    {"guild_id": "333", "name": "Last电竞公开服", "topic": "公开服务器"},
                    {"guild_id": "444", "name": "无关服务器"},
                ],
            )
        raise AssertionError(f"unexpected path: {request.url.path}")

    with KookClient("secret-token", request_interval_seconds=0, client=make_client(handler)) as client:
        guilds = client.search_public_guilds("last电竞")

    assert [guild.get("id") or guild.get("guild_id") for guild in guilds] == ["555", "222", "333"]
    assert seen_queries == [
        ("/api/v3/discover/view", {"id": "2100", "s": "last电竞", "v": "discover_v654"}),
        ("/api/v3/guild/index", {"guild_id": "none", "type": "-1"}),
        ("/api/v2/guild-recommends", {}),
    ]


def test_fetch_guild_reports_unresolved_custom_id_without_parsing_empty_html():
    def handler(request: httpx.Request):
        if request.url.path == "/api/v2/guilds":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v3/discover/view":
            return json_response(payload={"code": 0, "data": {"modules": []}})
        if request.url.path == "/api/v3/guild/index":
            return json_response(payload={"code": 0, "data": []})
        if request.url.path == "/api/v2/guild-recommends":
            return httpx.Response(200, json=[])
        raise AssertionError(f"unexpected path: {request.url.path}")

    with KookClient("secret-token", request_interval_seconds=0, client=make_client(handler)) as client:
        with pytest.raises(KookApiError) as excinfo:
            client.fetch_guild("kasa-club")

    assert "未找到公开 ID 为“kasa-club”" in str(excinfo.value)


def test_download_media_writes_file(tmp_path: Path):
    def handler(request: httpx.Request):
        assert request.url.path == "/media/a.jpg"
        assert request.headers["authorization"] == "secret-token"
        assert request.headers["referer"] == "https://ref.example.test"
        return httpx.Response(200, content=b"image-bytes")

    dest = tmp_path / "nested" / "a.jpg"
    with KookClient("secret-token", request_interval_seconds=0, client=make_client(handler)) as client:
        client.download_media("https://img.example.test/media/a.jpg", dest, "https://ref.example.test")

    assert dest.read_bytes() == b"image-bytes"


def test_error_classification_for_401_429_permission_and_empty_channels():
    with KookClient("secret-token", request_interval_seconds=0, client=make_client(lambda _: httpx.Response(401))) as client:
        with pytest.raises(KookUnauthorizedError) as excinfo:
            client.fetch_guild("1234567890123456")
    assert excinfo.value.status == "unauthorized"

    calls = 0

    def rate_limited(_: httpx.Request):
        nonlocal calls
        calls += 1
        return httpx.Response(429)

    with KookClient("secret-token", request_interval_seconds=0, client=make_client(rate_limited)) as client:
        with pytest.raises(KookRateLimitedError) as excinfo:
            client.fetch_guild("1234567890123456")
    assert excinfo.value.status == "rate_limited"
    assert calls == 3

    with KookClient(
        "secret-token",
        request_interval_seconds=0,
        client=make_client(lambda _: json_response(payload={"code": 40013, "message": "无权限访问"})),
    ) as client:
        with pytest.raises(KookPermissionDeniedError) as excinfo:
            client.fetch_guild("1234567890123456")
    assert excinfo.value.status == "permission_denied"

    with KookClient(
        "secret-token",
        request_interval_seconds=0,
        client=make_client(lambda _: json_response(payload={"code": 0, "data": {"channels": []}})),
    ) as client:
        with pytest.raises(KookEmptyChannelsError) as excinfo:
            client.find_thread_channels("1234567890123456")
    assert excinfo.value.status == "channels_empty"


def test_helpers_are_compatible_with_original_script():
    assert safe_name('  a/b:*?"<>|  c  ') == "a_b_ c"
    assert media_extension("https://example.test/image.PNG?x=1") == ".png"
    assert media_extension("https://example.test/image") == ".jpg"
