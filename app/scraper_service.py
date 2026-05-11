from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import threading
from typing import Any, Callable, Iterable, Optional

from app.config import get_settings
from app.db import (
    create_channel,
    create_guild_for_user,
    create_media_asset,
    create_thread,
    get_active_kook_session_secret,
    get_task,
    update_kook_session_status,
    update_task_status,
)
from app.kook_client import (
    KookClient,
    KookClientError,
    KookEmptyChannelsError,
    KookPermissionDeniedError,
    KookRateLimitedError,
    KookUnauthorizedError,
    build_referer,
    flatten_guild_channels,
    media_extension,
    safe_name,
)
from app.temporary_join_policy import can_enter_channel


CANDIDATE_CHANNEL_WORDS = ("价目", "价格", "价 格", "趣味", "菜单", "游戏价目", "价格表")
ACCESS_STATUSES = {
    "success",
    "preview_only",
    "need_join",
    "joined_for_scrape",
    "cleanup_required",
    "redirect_customer_service",
    "unauthorized",
    "rate_limited",
    "failed",
}


@dataclass(frozen=True)
class ScrapeSummary:
    status: str
    result_status: str
    saved_threads: int = 0
    saved_media: int = 0
    error_message: str = ""


def extract_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("items", "list", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = extract_items(value)
            if nested:
                return nested
    return []


def normalize_timestamp_ms(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    if number < 10_000_000_000:
        number *= 1000
    return int(number)


def thread_title(payload: dict[str, Any]) -> str:
    return str(payload.get("title") or payload.get("name") or payload.get("subject") or "")


def _nested_text(value: Any) -> str:
    if isinstance(value, dict):
        return " ".join(_nested_text(item) for item in value.values())
    if isinstance(value, list):
        return " ".join(_nested_text(item) for item in value)
    return str(value or "")


def thread_search_text(payload: dict[str, Any], channel_name: str = "") -> str:
    parts = [
        channel_name,
        thread_title(payload),
        str(payload.get("content") or ""),
        str(payload.get("preview_content") or ""),
        str(payload.get("summary") or ""),
        _nested_text(payload.get("category")),
        _nested_text(payload.get("tags")),
        _nested_text(payload.get("medias")),
    ]
    return " ".join(part for part in parts if part).lower()


def thread_matches_keyword(payload: dict[str, Any], keyword: str, channel_name: str = "") -> bool:
    cleaned = str(keyword or "").strip().lower()
    if not cleaned:
        return True
    return cleaned in thread_search_text(payload, channel_name)


def thread_id(payload: dict[str, Any]) -> str:
    return str(payload.get("id") or payload.get("thread_id") or payload.get("post_id") or "")


def thread_medias(payload: dict[str, Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    cover = str(payload.get("cover") or "").strip()
    if cover:
        normalized.append({"src": cover, "type": "image/*", "source": "cover"})
        seen.add(cover)
    medias = payload.get("medias") or payload.get("media") or []
    if isinstance(medias, dict):
        medias = medias.get("items") or medias.get("list") or []
    if not isinstance(medias, list):
        return normalized
    for media in medias:
        if not isinstance(media, dict) or not media.get("src"):
            continue
        src = str(media["src"])
        if src in seen:
            continue
        seen.add(src)
        normalized.append(media)
    return normalized


def sort_thread_details(details: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        details,
        key=lambda item: (
            normalize_timestamp_ms(item.get("create_time")) is None,
            -(normalize_timestamp_ms(item.get("create_time")) or 0),
        ),
    )


def select_candidate_channels(guild: dict[str, Any], requested_channel_id: str = "") -> list[dict[str, Any]]:
    if requested_channel_id:
        return [{"id": requested_channel_id, "name": requested_channel_id, "type": 4}]
    channels = [channel for channel in flatten_guild_channels(guild) if channel.get("type") == 4]
    preferred = [channel for channel in channels if any(word in str(channel.get("name") or "") for word in CANDIDATE_CHANNEL_WORDS)]
    return preferred or channels


def infer_guild_access_status(guild: dict[str, Any]) -> str:
    explicit = str(guild.get("access_status") or guild.get("accessStatus") or "").strip()
    if explicit in ACCESS_STATUSES:
        return explicit

    text = " ".join(
        str(guild.get(key) or "")
        for key in ("name", "guild_name", "description", "notice", "redirect_reason")
    )
    if not can_enter_channel(text).allowed:
        return "redirect_customer_service"
    if guild.get("need_join") is True or guild.get("needJoin") is True:
        return "need_join"
    if guild.get("preview_only") is True or guild.get("previewOnly") is True or guild.get("is_preview") is True:
        return "preview_only"
    return "success"


def _record_task_guild_skip(
    task: Any,
    *,
    access_status: str,
    message: str,
    raw_json: str | None = None,
) -> ScrapeSummary:
    user_id = int(task["user_id"])
    guild_id = str(task["guild_id"] or "")
    keyword = str(task["keyword"] or "趣味单")
    if guild_id:
        create_guild_for_user(
            user_id,
            guild_id,
            name=guild_id,
            source_keyword=keyword,
            access_status=access_status,
            raw_json=raw_json,
        )
    return _finish_error(int(task["id"]), "failed", access_status, message)


def _media_path(user_id: int, task_id: int, thread: dict[str, Any], index: int, src_url: str) -> Path:
    thread_part = safe_name(thread_id(thread) or thread_title(thread) or "thread")
    filename = f"media_{index:02d}{media_extension(src_url)}"
    return get_settings().data_dir / "media" / f"user_{user_id}" / f"task_{task_id}" / thread_part / filename


def run_scrape_task(
    task_id: int,
    *,
    client_factory: Callable[[str, float], KookClient] | None = None,
) -> ScrapeSummary:
    task = get_task(task_id)
    if not task:
        return ScrapeSummary("failed", "missing_task", error_message="任务不存在")
    if task["status"] not in ("queued", "running"):
        return ScrapeSummary(str(task["status"]), str(task["result_status"] or task["status"]), error_message=str(task["error_message"] or ""))

    user_id = int(task["user_id"])
    update_task_status(task_id, "running", started=True)
    session = get_active_kook_session_secret(user_id)
    if not session or not session["auth_value"]:
        update_task_status(
            task_id,
            "unauthorized",
            result_status="missing_kook_session",
            error_message="请先绑定有效的 KOOK 登录态",
            finished=True,
        )
        return ScrapeSummary("unauthorized", "missing_kook_session", error_message="请先绑定有效的 KOOK 登录态")

    factory = client_factory or (lambda auth, delay: KookClient(auth, request_interval_seconds=delay))
    try:
        with factory(str(session["auth_value"]), float(task["delay_seconds"])) as client:
            return _execute_with_client(task, client)
    except KookUnauthorizedError as exc:
        update_kook_session_status(int(session["id"]), "expired", touch_checked_at=True)
        if str(task["guild_id"] or ""):
            create_guild_for_user(
                user_id,
                str(task["guild_id"]),
                name=str(task["guild_id"]),
                source_keyword=str(task["keyword"] or "趣味单"),
                access_status="unauthorized",
            )
        return _finish_error(task_id, "unauthorized", exc.status, exc.message)
    except KookRateLimitedError as exc:
        if str(task["guild_id"] or ""):
            create_guild_for_user(
                user_id,
                str(task["guild_id"]),
                name=str(task["guild_id"]),
                source_keyword=str(task["keyword"] or "趣味单"),
                access_status="rate_limited",
            )
        return _finish_error(task_id, "rate_limited", exc.status, exc.message)
    except KookPermissionDeniedError as exc:
        if not int(task["allow_temporary_join"]):
            return _record_task_guild_skip(
                task,
                access_status="need_join",
                message=exc.message,
            )
        if int(task["allow_temporary_join"]):
            return _finish_error(task_id, "failed", "need_join", "需要临时加入服务器；自动加入流程未能安全完成")
    except KookClientError as exc:
        return _finish_error(task_id, "failed", exc.status, exc.message)
    except Exception:
        return _finish_error(task_id, "failed", "unexpected_error", "抓取任务执行失败")


def _execute_with_client(task: Any, client: KookClient) -> ScrapeSummary:
    task_id = int(task["id"])
    user_id = int(task["user_id"])
    guild_id = str(task["guild_id"] or "")
    channel_id = str(task["channel_id"] or "")
    keyword = str(task["keyword"] or "趣味单")

    if not guild_id:
        return _finish_error(task_id, "failed", "missing_guild_id", "请补充服务器 ID")

    guild = client.fetch_guild(guild_id)
    guild_id = str(guild.get("id") or guild_id)
    access_status = infer_guild_access_status(guild)
    raw_guild_json = json.dumps(guild, ensure_ascii=False)
    guild_row_id = create_guild_for_user(
        user_id,
        guild_id,
        name=str(guild.get("name") or guild.get("guild_name") or guild_id),
        description=str(guild.get("description") or ""),
        source_keyword=keyword,
        access_status=access_status,
        raw_json=raw_guild_json,
    )
    if access_status == "redirect_customer_service":
        return _finish_error(task_id, "failed", "redirect_customer_service", "疑似进入客服、接待、语音或麦克风引导，已跳过")
    if access_status == "need_join" and not int(task["allow_temporary_join"]):
        return _finish_error(task_id, "failed", "need_join", "目标频道或帖子需要加入服务器后才能访问；未勾选临时加入时已跳过")

    candidates = select_candidate_channels(guild, channel_id)
    if not candidates:
        if access_status == "preview_only":
            return _finish_error(task_id, "failed", "preview_only", "当前账号仅可预览该服务器，未发现可读取的目标素材，系统未自动加入服务器")
        raise KookEmptyChannelsError()

    saved_threads = 0
    saved_media = 0
    skipped_customer_service = 0
    limit_count = max(1, int(task["limit_count"]))
    page_size = max(1, int(task["page_size"]))

    for candidate in candidates:
        candidate_name = str(candidate.get("name") or "")
        decision = can_enter_channel(str(candidate.get("name") or ""), candidate.get("type"))
        if not decision.allowed:
            skipped_customer_service += 1
            continue
        channel_row_id = create_channel(
            guild_row_id,
            str(candidate.get("id") or channel_id),
            str(candidate.get("name") or candidate.get("id") or ""),
            int(candidate.get("type") or 4),
            is_candidate=True,
            raw_json=json.dumps(candidate, ensure_ascii=False),
        )
        listing = client.fetch_thread_list(guild_id, str(candidate.get("id") or channel_id), page=1, page_size=page_size)
        matched_details: list[dict[str, Any]] = []
        for item in extract_items(listing):
            title = thread_title(item)
            if not thread_matches_keyword(item, keyword, candidate_name):
                continue
            item_thread_id = thread_id(item)
            if not item_thread_id:
                continue
            detail = client.fetch_thread_view(guild_id, str(candidate.get("id") or channel_id), item_thread_id)
            detail.setdefault("title", title)
            detail.setdefault("id", item_thread_id)
            matched_details.append(detail)

        for detail in sort_thread_details(matched_details):
            if saved_threads >= limit_count:
                break
            source_url = f"https://www.kookapp.cn/app/channels/{guild_id}/{candidate.get('id')}/{thread_id(detail)}"
            thread_row_id = create_thread(
                task_id,
                guild_row_id,
                channel_row_id,
                thread_id(detail),
                thread_title(detail),
                content=str(detail.get("content") or ""),
                source_url=source_url,
                server_create_time_ms=normalize_timestamp_ms(detail.get("create_time")),
                server_update_time_ms=normalize_timestamp_ms(detail.get("update_time")),
                server_latest_active_time_ms=normalize_timestamp_ms(detail.get("latest_active_time")),
                raw_json=json.dumps(detail, ensure_ascii=False),
            )
            saved_threads += 1
            for index, media in enumerate(thread_medias(detail), start=1):
                src_url = str(media["src"])
                dest = _media_path(user_id, task_id, detail, index, src_url)
                client.download_media(src_url, dest, build_referer(guild_id, str(candidate.get("id") or channel_id)))
                digest = hashlib.sha256(dest.read_bytes()).hexdigest()
                create_media_asset(
                    user_id,
                    thread_row_id,
                    src_url,
                    str(dest),
                    dest.name,
                    content_type=str(media.get("type") or "") or None,
                    sha256=digest,
                    size_bytes=dest.stat().st_size,
                    download_status="success",
                )
                saved_media += 1
        if saved_threads >= limit_count:
            break

    if saved_threads == 0:
        if candidates and skipped_customer_service == len(candidates):
            return _finish_error(task_id, "failed", "redirect_customer_service", "候选频道疑似客服、接待、语音或麦克风入口，已全部跳过")
        if access_status == "preview_only":
            return _finish_error(task_id, "failed", "preview_only", "当前账号仅可预览该服务器，未发现可读取的目标素材，系统未自动加入服务器")
        return _finish_error(task_id, "failed", "no_matching_threads", "未找到匹配关键词的帖子")
    update_task_status(task_id, "success", result_status="success", error_message="", finished=True)
    return ScrapeSummary("success", "success", saved_threads=saved_threads, saved_media=saved_media)


def _finish_error(task_id: int, status: str, result_status: str, message: str) -> ScrapeSummary:
    update_task_status(task_id, status, result_status=result_status, error_message=message, finished=True)
    return ScrapeSummary(status, result_status, error_message=message)


def start_task_worker(task_id: int) -> None:
    thread = threading.Thread(target=run_scrape_task, args=(task_id,), daemon=True)
    thread.start()


def run_batch_scrape_tasks(task_ids: Iterable[int]) -> list[ScrapeSummary]:
    summaries = []
    for task_id in task_ids:
        summaries.append(run_scrape_task(int(task_id)))
    return summaries


def start_batch_task_worker(task_ids: Iterable[int]) -> None:
    ids = [int(task_id) for task_id in task_ids]
    thread = threading.Thread(target=run_batch_scrape_tasks, args=(ids,), daemon=True)
    thread.start()
