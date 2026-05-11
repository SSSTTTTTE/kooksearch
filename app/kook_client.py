from __future__ import annotations

from dataclasses import dataclass
import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import quote, urlparse

import httpx


DEFAULT_GUILD_ID = "3018573481951318"
DEFAULT_CHANNEL_ID = "3012874834036601"
DEFAULT_REFERER = (
    "https://www.kookapp.cn/app/channels/"
    f"{DEFAULT_GUILD_ID}/{DEFAULT_CHANNEL_ID}"
)
DEFAULT_REQUEST_INTERVAL_SECONDS = 2.0
KOOK_API_BASE = "https://www.kookapp.cn"
TRANSIENT_429_ATTEMPTS = 3


class KookClientError(Exception):
    status = "kook_error"

    def __init__(self, status: str, message: str, *, http_status: Optional[int] = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.http_status = http_status

    def to_result(self) -> dict[str, Any]:
        result: dict[str, Any] = {"status": self.status, "message": self.message}
        if self.http_status is not None:
            result["http_status"] = self.http_status
        return result


class KookUnauthorizedError(KookClientError):
    def __init__(self, message: str = "KOOK 登录态无效或已过期"):
        super().__init__("unauthorized", message, http_status=401)


class KookRateLimitedError(KookClientError):
    def __init__(self, message: str = "KOOK API 限流，请稍后重试"):
        super().__init__("rate_limited", message, http_status=429)


class KookPermissionDeniedError(KookClientError):
    def __init__(self, message: str = "当前 KOOK 账号无权限访问该服务器或频道"):
        super().__init__("permission_denied", message, http_status=403)


class KookEmptyChannelsError(KookClientError):
    def __init__(self, message: str = "未发现可读取的帖子频道"):
        super().__init__("channels_empty", message)


class KookApiError(KookClientError):
    def __init__(self, message: str, *, http_status: Optional[int] = None):
        super().__init__("api_error", message, http_status=http_status)


@dataclass
class KookRateLimiter:
    interval_seconds: float = DEFAULT_REQUEST_INTERVAL_SECONDS
    clock: Callable[[], float] = time.monotonic
    sleeper: Callable[[float], None] = time.sleep

    def __post_init__(self) -> None:
        self._lock = threading.Lock()
        self._last_request_at: Optional[float] = None

    def wait(self) -> None:
        with self._lock:
            now = self.clock()
            if self._last_request_at is not None:
                remaining = self.interval_seconds - (now - self._last_request_at)
                if remaining > 0:
                    self.sleeper(remaining)
                    now = self.clock()
            self._last_request_at = now


def safe_name(value: str) -> str:
    value = re.sub(r"[\\/:*?\"<>|]+", "_", value).strip()
    value = re.sub(r"\s+", " ", value)
    return value[:120] or "untitled"


def media_extension(url: str) -> str:
    path = urlparse(url).path
    ext = Path(path).suffix.lower()
    return ext if ext else ".jpg"


def build_referer(guild_id: str, channel_id: str = DEFAULT_CHANNEL_ID) -> str:
    return f"https://www.kookapp.cn/app/channels/{guild_id}/{channel_id}"


def is_numeric_guild_id(value: str) -> bool:
    return bool(re.fullmatch(r"\d+", value.strip()))


def _normalized_lookup_value(value: Any) -> str:
    return str(value or "").strip().lower()


def _guild_matches_keyword(guild: dict[str, Any], needle: str) -> bool:
    fields = (
        "id",
        "guild_id",
        "open_id",
        "custom_id",
        "rare_id",
        "name",
        "guild_name",
        "server_name",
        "topic",
        "description",
        "desc",
        "summary",
        "label",
    )
    haystack = " ".join(_normalized_lookup_value(guild.get(field)) for field in fields)
    return needle in haystack


def flatten_guild_channels(guild: dict[str, Any]) -> list[dict[str, Any]]:
    flattened: list[dict[str, Any]] = []

    def walk(items: Any) -> None:
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            flattened.append(item)
            walk(item.get("channels"))

    walk(guild.get("channels"))
    return flattened


def _is_permission_denied_payload(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    code = payload.get("code")
    if code in (403, 40003, 40013):
        return True
    message = str(payload.get("message") or payload.get("msg") or payload.get("detail") or "")
    return any(word in message.lower() for word in ("permission", "forbidden", "无权限", "权限不足", "不可见"))


def classify_http_status(status_code: int) -> None:
    if status_code == 401:
        raise KookUnauthorizedError()
    if status_code == 429:
        raise KookRateLimitedError()
    if status_code == 403:
        raise KookPermissionDeniedError()
    if status_code >= 400:
        raise KookApiError(f"KOOK API HTTP {status_code}", http_status=status_code)


class KookClient:
    def __init__(
        self,
        auth_value: str,
        *,
        request_interval_seconds: float = DEFAULT_REQUEST_INTERVAL_SECONDS,
        timeout: float = 30.0,
        client: Optional[httpx.Client] = None,
        rate_limiter: Optional[KookRateLimiter] = None,
    ) -> None:
        token = auth_value.strip()
        if not token:
            raise KookUnauthorizedError("缺少 KOOK 授权值")
        self.auth_value = token
        self.timeout = timeout
        self._client = client
        self._owns_client = client is None
        self.rate_limiter = rate_limiter or KookRateLimiter(request_interval_seconds)

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> "KookClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout, follow_redirects=False)
        return self._client

    def headers(self, referer: str) -> dict[str, str]:
        return {
            "authorization": self.auth_value,
            "referer": referer,
            "user-agent": "Mozilla/5.0 KOOKFunOrder/1.0",
            "accept": "application/json, text/plain, */*",
        }

    def request_raw(self, url: str, referer: str = DEFAULT_REFERER) -> dict[str, Any]:
        last_rate_limit: Optional[KookRateLimitedError] = None
        for attempt in range(TRANSIENT_429_ATTEMPTS):
            self.rate_limiter.wait()
            try:
                response = self.client.get(url, headers=self.headers(referer))
            except httpx.HTTPError as exc:
                raise KookApiError("KOOK API 网络请求失败") from exc
            if response.status_code == 429:
                last_rate_limit = KookRateLimitedError()
                if attempt < TRANSIENT_429_ATTEMPTS - 1:
                    self.rate_limiter.sleeper(2.0 + attempt * 2.0)
                    continue
            classify_http_status(response.status_code)
            try:
                payload = response.json()
            except json.JSONDecodeError as exc:
                raise KookApiError("KOOK API 返回了非 JSON 内容", http_status=response.status_code) from exc
            self._raise_for_business_payload(payload)
            return payload
        raise last_rate_limit or KookRateLimitedError()

    def request_json(self, url: str, referer: str = DEFAULT_REFERER) -> Any:
        payload = self.request_raw(url, referer)
        if isinstance(payload, dict) and "data" in payload:
            return payload["data"]
        return payload

    def list_joined_guilds(self) -> list[dict[str, Any]]:
        data = self.request_json(f"{KOOK_API_BASE}/api/v2/guilds")
        if not isinstance(data, list):
            raise KookApiError("KOOK 服务器列表返回格式异常")
        return [item for item in data if isinstance(item, dict)]

    def list_server_index_guilds(self) -> list[dict[str, Any]]:
        url = f"{KOOK_API_BASE}/api/v3/guild/index?guild_id=none&type=-1"
        data = self.request_json(url, DEFAULT_REFERER)
        if isinstance(data, dict):
            for key in ("items", "list", "guilds", "data"):
                nested = data.get(key)
                if isinstance(nested, list):
                    data = nested
                    break
        if not isinstance(data, list):
            raise KookApiError("KOOK 服务器列表返回格式异常")
        return [item for item in data if isinstance(item, dict)]

    def list_public_guild_recommends(self) -> list[dict[str, Any]]:
        data = self.request_json(f"{KOOK_API_BASE}/api/v2/guild-recommends", DEFAULT_REFERER)
        if isinstance(data, dict):
            for key in ("items", "list", "guilds", "data"):
                nested = data.get(key)
                if isinstance(nested, list):
                    data = nested
                    break
        if not isinstance(data, list):
            raise KookApiError("KOOK 公开服务器列表返回格式异常")
        return [item for item in data if isinstance(item, dict)]

    def search_discover_guilds(self, keyword: str) -> list[dict[str, Any]]:
        cleaned = str(keyword or "").strip()
        if not cleaned:
            return []
        url = f"{KOOK_API_BASE}/api/v3/discover/view?id=2100&s={quote(cleaned)}&v=discover_v654"
        data = self.request_json(url, "https://www.kookapp.cn/app/discover")
        if not isinstance(data, dict):
            raise KookApiError("KOOK 发现页搜索返回格式异常")
        return self._extract_discover_guilds(data)

    def _extract_discover_guilds(self, payload: Any) -> list[dict[str, Any]]:
        guilds: list[dict[str, Any]] = []
        seen: set[str] = set()

        def append(item: dict[str, Any]) -> None:
            guild_id = str(item.get("guild_id") or item.get("id") or "").strip()
            if not guild_id or guild_id in seen:
                return
            seen.add(guild_id)
            guilds.append(item)

        def walk(value: Any) -> None:
            if isinstance(value, list):
                for child in value:
                    walk(child)
                return
            if not isinstance(value, dict):
                return
            if value.get("guild_id") and (value.get("name") or value.get("desc") or value.get("description")):
                append(value)
            for key in ("modules", "content", "items", "list", "data"):
                walk(value.get(key))

        walk(payload.get("modules"))
        return guilds

    def search_public_guilds(self, keyword: str) -> list[dict[str, Any]]:
        cleaned = str(keyword or "").strip()
        needle = _normalized_lookup_value(cleaned)
        guilds: list[dict[str, Any]] = []
        seen: set[str] = set()

        def append(items: list[dict[str, Any]]) -> None:
            for item in items:
                guild_id = str(item.get("guild_id") or item.get("id") or "").strip()
                unique_key = guild_id or json.dumps(item, ensure_ascii=False, sort_keys=True)
                if unique_key in seen:
                    continue
                seen.add(unique_key)
                guilds.append(item)

        if cleaned:
            append(self.search_discover_guilds(cleaned))
        append(self.list_server_index_guilds())
        append(self.list_public_guild_recommends())
        if not needle:
            return guilds
        return [guild for guild in guilds if _guild_matches_keyword(guild, needle)]

    def resolve_guild_id(self, guild_id: str) -> str:
        cleaned = str(guild_id or "").strip()
        if not cleaned:
            raise KookApiError("请补充服务器 ID")
        if is_numeric_guild_id(cleaned):
            return cleaned

        joined_match = self._find_matching_guild_identifier(cleaned, self.list_joined_guilds())
        if joined_match:
            return joined_match

        public_match = self._find_matching_guild_identifier(cleaned, self.search_public_guilds(cleaned))
        if public_match:
            return public_match

        raise KookApiError(f"未找到公开 ID 为“{cleaned}”的 KOOK 服务器，请输入纯数字服务器 ID 或准确的服务器公开 ID")

    def _find_matching_guild_identifier(self, value: str, guilds: list[dict[str, Any]]) -> str:
        needle = _normalized_lookup_value(value)
        exact_fields = ("id", "guild_id", "open_id", "custom_id", "rare_id", "name")
        for guild in guilds:
            if any(_normalized_lookup_value(guild.get(field)) == needle for field in exact_fields):
                resolved = str(guild.get("guild_id") or guild.get("id") or "").strip()
                if resolved:
                    return resolved
        return ""

    def fetch_guild(self, guild_id: str, referer: Optional[str] = None) -> dict[str, Any]:
        resolved_guild_id = self.resolve_guild_id(guild_id)
        url = f"{KOOK_API_BASE}/api/v2/guild/view?id={quote(resolved_guild_id)}"
        data = self.request_json(url, referer or build_referer(resolved_guild_id))
        if not isinstance(data, dict):
            raise KookApiError("KOOK 服务器详情返回格式异常")
        return data

    def fetch_thread_list(
        self,
        guild_id: str,
        channel_id: str,
        *,
        page: int = 1,
        page_size: int = 30,
        referer: Optional[str] = None,
    ) -> dict[str, Any]:
        url = (
            f"{KOOK_API_BASE}/api/v3/thread/list"
            f"?channel_id={quote(channel_id)}&guild_id={quote(guild_id)}"
            f"&page={page}&page_size={page_size}&sort=0"
        )
        data = self.request_json(url, referer or build_referer(guild_id, channel_id))
        if not isinstance(data, dict):
            raise KookApiError("KOOK 帖子列表返回格式异常")
        return data

    def fetch_thread_view(
        self,
        guild_id: str,
        channel_id: str,
        thread_id: str,
        *,
        referer: Optional[str] = None,
    ) -> dict[str, Any]:
        url = (
            f"{KOOK_API_BASE}/api/v3/thread/view"
            f"?thread_id={quote(thread_id)}&channel_id={quote(channel_id)}&guild_id={quote(guild_id)}"
        )
        data = self.request_json(url, referer or build_referer(guild_id, channel_id))
        if not isinstance(data, dict):
            raise KookApiError("KOOK 帖子详情返回格式异常")
        return data

    def find_thread_channels(
        self,
        guild_id: str,
        *,
        channel_id: str = "",
        referer: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        if channel_id:
            return [{"id": channel_id, "name": channel_id, "type": 4}]

        guild = self.fetch_guild(guild_id, referer)
        channels = [c for c in flatten_guild_channels(guild) if c.get("type") == 4]
        preferred = []
        fallback = []
        for channel in channels:
            name = channel.get("name", "")
            if any(word in name for word in ("价目", "价格", "价 格", "趣味", "菜单")):
                preferred.append(channel)
            else:
                fallback.append(channel)
        candidates = preferred or fallback
        if not candidates:
            raise KookEmptyChannelsError()
        return candidates

    def download_media(self, url: str, dest: Path, referer: str) -> None:
        self.rate_limiter.wait()
        try:
            response = self.client.get(
                url,
                headers={
                    "authorization": self.auth_value,
                    "referer": referer,
                    "user-agent": "Mozilla/5.0 KOOKFunOrder/1.0",
                    "accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
                },
            )
        except httpx.HTTPError as exc:
            raise KookApiError("KOOK 媒体下载网络请求失败") from exc
        classify_http_status(response.status_code)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(response.content)

    def _raise_for_business_payload(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        code = payload.get("code")
        if code in (None, 0):
            return
        if code == 401:
            raise KookUnauthorizedError()
        if code == 429:
            raise KookRateLimitedError()
        if _is_permission_denied_payload(payload):
            raise KookPermissionDeniedError()
        message = str(payload.get("message") or payload.get("msg") or "KOOK API 业务错误")
        raise KookApiError(message)


def request_raw(url: str, auth: str, referer: str = DEFAULT_REFERER) -> dict[str, Any]:
    with KookClient(auth) as client:
        return client.request_raw(url, referer)


def request_json(url: str, auth: str, referer: str = DEFAULT_REFERER) -> Any:
    with KookClient(auth) as client:
        return client.request_json(url, referer)


def fetch_guild(auth: str, guild_id: str, referer: str = DEFAULT_REFERER) -> dict[str, Any]:
    with KookClient(auth) as client:
        return client.fetch_guild(guild_id, referer)


def fetch_thread_list(
    auth: str,
    guild_id: str,
    channel_id: str,
    page: int,
    page_size: int,
    referer: str,
) -> dict[str, Any]:
    with KookClient(auth) as client:
        return client.fetch_thread_list(guild_id, channel_id, page=page, page_size=page_size, referer=referer)


def fetch_thread_view(
    auth: str,
    guild_id: str,
    channel_id: str,
    thread_id: str,
    referer: str,
) -> dict[str, Any]:
    with KookClient(auth) as client:
        return client.fetch_thread_view(guild_id, channel_id, thread_id, referer=referer)


def find_thread_channels(
    auth: str,
    guild_id: str,
    referer: str = DEFAULT_REFERER,
    channel_id: Optional[str] = None,
) -> list[dict[str, Any]]:
    with KookClient(auth) as client:
        return client.find_thread_channels(guild_id, referer=referer, channel_id=channel_id or "")


def download_file(url: str, dest: Path, referer: str) -> None:
    with KookClient("media-download") as client:
        client.download_media(url, dest, referer)
