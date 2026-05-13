from contextlib import asynccontextmanager
import json
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
from pathlib import Path
from secrets import token_hex
from typing import Optional

from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.auth import SESSION_COOKIE, clear_login, current_user, ensure_admin_user, login_user
from app.bailian_ai import BailianAIError, stream_followup_reply, stream_fun_order_analysis, validate_bailian_key
from app.browser_login import get_browser_login_status, start_browser_login
from app.config import get_settings
from app.db import (
    authenticate_user,
    count_tasks_for_user,
    create_ai_analysis_log,
    create_batch_scrape_tasks,
    create_scrape_task,
    delete_ai_analysis_log_for_user,
    delete_session,
    get_ai_analysis_log_for_user,
    find_guild_id_for_channel,
    get_kook_session_for_user,
    get_active_kook_session_secret,
    get_task_for_user,
    get_task_media_asset_for_user,
    init_db,
    list_ai_analysis_logs_for_user,
    list_ai_analysis_media_for_user,
    list_discovered_guilds_for_user,
    list_completed_tasks_with_media_for_user,
    list_task_media_for_ai_analysis,
    list_task_guilds_for_user,
    list_task_media_for_user,
    list_task_threads_for_user,
    list_tasks_for_user,
    record_discovery_candidates,
    revoke_kook_session_for_user,
    update_tasks_for_user_by_status,
    update_task_status,
)
from app.discovery_search import DiscoveryCandidate, candidates_from_kook_guilds, discover_guild_candidates
from app.kook_client import KookClient, KookClientError, is_numeric_guild_id
from app.kook_session import check_kook_session, save_manual_auth
from app.models import DashboardTask
from app.scraper_service import (
    extract_items,
    select_candidate_channels,
    start_batch_task_worker,
    start_task_worker,
    thread_id,
    thread_matches_keyword,
    thread_title,
)
from app.temporary_join_policy import access_status_message
from app.zip_export import build_task_zip


settings = get_settings()
templates = Jinja2Templates(directory="app/templates")
templates.env.globals["app_version"] = settings.app_version
TASKS_PER_PAGE = 10
BEIJING_TZ = ZoneInfo("Asia/Shanghai")
REALTIME_RANDOM_GUILD_ID = "9577911194650617"
REALTIME_RANDOM_GUILD_NAME = "方块电竞俱乐部"


def create_realtime_random_task(user_id: int, requested_count: int, keyword: str = "趣味单") -> int:
    cleaned_keyword = (keyword or "").strip() or "趣味单"
    if cleaned_keyword == "趣味单":
        cleaned_keyword = "趣味"
    task_id = create_scrape_task(
        user_id,
        input_mode="random",
        keyword=cleaned_keyword,
        guild_id=REALTIME_RANDOM_GUILD_ID,
        channel_id=None,
        limit_count=max(1, min(requested_count, 100)),
        page_size=50,
    )
    start_task_worker(task_id)
    return task_id


def format_beijing_time(value) -> str:
    if value in (None, ""):
        return "-"
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            return "-"
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            try:
                dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                return str(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")


templates.env.globals["format_beijing_time"] = format_beijing_time


def dashboard_redirect(**params: str) -> RedirectResponse:
    query = urlencode(params)
    return RedirectResponse(url=f"/dashboard?{query}" if query else "/dashboard", status_code=303)


def format_kook_time(value) -> str:
    if value in (None, ""):
        return "-"
    try:
        seconds = int(value) / 1000
    except (TypeError, ValueError):
        return "-"
    return datetime.fromtimestamp(seconds, timezone.utc).astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")


def task_progress(status: str) -> tuple[int, str]:
    if status in ("success", "partial_success"):
        return 100, "已完成"
    if status == "running":
        return 55, "抓取中"
    if status == "queued":
        return 8, "等待中"
    return 100, "已结束"


def task_download_progress(downloaded_count: int, limit_count: int, status: str, found_count: int = 0) -> tuple[int, str]:
    found_total = max(0, int(found_count or 0))
    requested_total = max(0, int(limit_count or 0))
    if found_total:
        total = found_total
    elif status in ("success", "partial_success", "failed", "cancelled"):
        total = 0
    else:
        total = max(1, requested_total)
    downloaded = max(0, int(downloaded_count or 0))
    if total == 0:
        return 0, "0/0 已下载"
    progress = min(100, round((downloaded / total) * 100))
    if status == "queued":
        return 0, f"{downloaded}/{total} 等待下载"
    if status == "running":
        return progress, f"{downloaded}/{total} 已下载"
    return progress, f"{downloaded}/{total} 已下载"


def kook_status_label(status: str) -> str:
    labels = {
        "active": "已绑定",
        "missing": "未绑定",
        "revoked": "已注销",
        "expired": "已过期",
        "invalid": "不可用",
        "rate_limited": "被限流",
    }
    return labels.get(status or "missing", status or "未绑定")


def require_active_kook_session(user_id: int) -> Optional[str]:
    result = check_kook_session(user_id)
    if result.status == "active":
        return None
    if result.status == "rate_limited":
        return "KOOK API 当前被限流，请稍后再创建抓取任务"
    if result.status == "expired":
        return "KOOK 登录态已过期，请重新绑定后再创建抓取任务"
    if result.status == "invalid":
        return "KOOK 登录态不可用，请重新绑定后再创建抓取任务"
    return "请先完成 KOOK 授权，再创建抓取任务"


def search_kook_guild_candidates(user_id: int, keyword: str, limit: int, refresh_seed: str = "") -> tuple[list[DiscoveryCandidate], str]:
    secret = get_active_kook_session_secret(user_id)
    if not secret or not secret["auth_value"]:
        return discover_guild_candidates(keyword, limit=limit, refresh_seed=refresh_seed), "fixture"
    with KookClient(str(secret["auth_value"])) as client:
        candidates: list[DiscoveryCandidate] = []
        cleaned = keyword.strip()
        seen: set[str] = set()

        def append_candidates(items: list[DiscoveryCandidate]) -> None:
            for item in items:
                candidate_id = item.guild_id
                if not candidate_id or candidate_id in seen:
                    continue
                seen.add(candidate_id)
                candidates.append(item)

        try:
            if cleaned:
                try:
                    guild = client.fetch_guild(cleaned)
                    append_candidates(candidates_from_kook_guilds([guild], cleaned))
                except KookClientError:
                    pass
                guilds = client.search_public_guilds(cleaned)
                append_candidates(candidates_from_kook_guilds(guilds, cleaned))
        except KookClientError:
            raise
    return candidates[:limit], "kook"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    ensure_admin_user()
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/", include_in_schema=False)
def home() -> RedirectResponse:
    return RedirectResponse(url="/login", status_code=302)


@app.head("/", include_in_schema=False)
def home_head() -> RedirectResponse:
    return RedirectResponse(url="/login", status_code=302)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request) -> HTMLResponse:
    if current_user(request):
        return RedirectResponse(url="/dashboard", status_code=302)
    return templates.TemplateResponse(
        request,
        "login.html",
        {"app_name": settings.app_name, "error": None},
    )


@app.head("/login", include_in_schema=False)
def login_page_head() -> Response:
    return Response(status_code=200)


@app.post("/login", include_in_schema=False)
def login_submit(
    request: Request,
    email: str = Form(default=""),
    password: str = Form(default=""),
):
    user = authenticate_user(email=email, password=password)
    if not user:
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                "app_name": settings.app_name,
                "error": "用户名或密码不正确",
                "email": email,
            },
            status_code=401,
        )
    response = RedirectResponse(url="/dashboard", status_code=303)
    login_user(response, user_id=int(user["id"]))
    return response


@app.post("/logout", include_in_schema=False)
def logout(request: Request) -> RedirectResponse:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        delete_session(token)
    response = RedirectResponse(url="/login", status_code=303)
    clear_login(response)
    return response


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request) -> HTMLResponse:
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    try:
        task_page = int(request.query_params.get("page", "1"))
    except ValueError:
        task_page = 1
    task_page = max(1, task_page)
    task_count = count_tasks_for_user(int(user["id"]))
    total_task_pages = max(1, (task_count + TASKS_PER_PAGE - 1) // TASKS_PER_PAGE)
    task_page = min(task_page, total_task_pages)
    task_offset = (task_page - 1) * TASKS_PER_PAGE
    tasks = []
    for row in list_tasks_for_user(int(user["id"]), limit=TASKS_PER_PAGE, offset=task_offset):
        progress, progress_label = task_download_progress(
            int(row["downloaded_count"] or 0),
            int(row["limit_count"]),
            row["status"],
            int(row["found_count"] or 0),
        )
        tasks.append(DashboardTask(
            task_id=f"#{row['id']}",
            guild_id=row["guild_id"] or "-",
            guild_name=row["guild_name"] or "-",
            keyword=row["keyword"] or "-",
            amount=int(row["limit_count"]),
            status=row["status"],
            progress=progress,
            created_at=row["created_at"],
            error_message=row["error_message"],
            progress_label=progress_label,
            downloaded_count=int(row["downloaded_count"] or 0),
            found_count=int(row["found_count"] or 0),
        ))
    has_active_tasks = any(task.status in ("queued", "running") for task in tasks)
    session = get_kook_session_for_user(int(user["id"]))
    recent_success = next((row for row in list_tasks_for_user(int(user["id"])) if row["status"] in ("success", "partial_success")), None)
    recent_media = list_task_media_for_user(int(recent_success["id"]), int(user["id"])) if recent_success else []
    recent_threads = list_task_threads_for_user(int(recent_success["id"]), int(user["id"])) if recent_success else []
    discovery_keyword = request.query_params.get("discovery_keyword") or ""
    discovery_refresh = request.query_params.get("discovery_refresh") or ""
    try:
        discovery_count = int(request.query_params.get("discovery_count", "1"))
    except ValueError:
        discovery_count = 1
    discovery_count = max(1, min(discovery_count, 20))
    discovered_guilds = []
    for row in list_discovered_guilds_for_user(int(user["id"]), discovery_keyword or None):
        item = dict(row)
        try:
            raw = json.loads(item.get("raw_json") or "{}")
        except json.JSONDecodeError:
            raw = {}
        if discovery_refresh and raw.get("search_token") != discovery_refresh:
            continue
        item["entry_url"] = raw.get("entry_url") or ""
        item["matched_reason"] = raw.get("matched_reason") or item.get("source_keyword") or "发现页候选"
        item["skipped_reason"] = raw.get("skipped_reason") or ""
        if item["skipped_reason"] == "疑似接待/客服/语音入口，已跳过":
            item["skipped_reason"] = ""
        is_legacy_fixture_alias = (
            str(item["matched_reason"]).startswith("模拟候选")
            and not re.fullmatch(r"\d+", str(item.get("kook_guild_id") or ""))
            and str(item.get("kook_guild_id") or "").lower() != "kasa"
        )
        if is_legacy_fixture_alias:
            item["skipped_reason"] = "旧模拟候选未验证，已禁用；请重新搜索或输入准确公开 ID"
        item["search_rank"] = int(raw.get("search_rank") or 9999)
        discovered_guilds.append(item)
    discovered_guilds.sort(key=lambda item: (int(item.get("search_rank") or 9999), -int(item.get("id") or 0)))
    discovered_guilds = discovered_guilds[:discovery_count]
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "app_name": settings.app_name,
            "tasks": tasks,
            "task_count": task_count,
            "task_page": task_page,
            "total_task_pages": total_task_pages,
            "has_previous_task_page": task_page > 1,
            "has_next_task_page": task_page < total_task_pages,
            "has_active_tasks": has_active_tasks,
            "user": user,
            "kook_session": dict(session) if session else {"status": "missing"},
            "kook_status_label": kook_status_label,
            "recent_success": recent_success,
            "recent_media_count": len(recent_media),
            "recent_thread_count": len(recent_threads),
            "discovered_guilds": discovered_guilds,
            "discovery_keyword": discovery_keyword,
            "discovery_count": discovery_count,
            "discovery_refresh": discovery_refresh,
            "message": request.query_params.get("message"),
            "error": request.query_params.get("error"),
        },
    )


@app.get("/ai-analysis", response_class=HTMLResponse)
def ai_analysis_page(request: Request) -> HTMLResponse:
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    user_id = int(user["id"])
    completed_tasks = list_completed_tasks_with_media_for_user(user_id)
    task_media = {
        int(task["id"]): list_task_media_for_user(int(task["id"]), user_id)
        for task in completed_tasks
    }
    analysis_logs = list_ai_analysis_logs_for_user(user_id)
    return templates.TemplateResponse(
        request,
        "ai_analysis.html",
        {
            "app_name": settings.app_name,
            "user": user,
            "tasks": completed_tasks,
            "task_media": task_media,
            "analysis_logs": analysis_logs,
            "model_name": "qwen3.5-omni-plus",
        },
    )


@app.post("/api/ai-analysis/validate-key")
async def api_ai_analysis_validate_key(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    try:
        body = await request.json()
    except json.JSONDecodeError:
        body = {}
    api_key = str(body.get("api_key") or "")
    try:
        return validate_bailian_key(api_key)
    except BailianAIError as exc:
        return JSONResponse({"detail": "bailian_key_invalid", "message": exc.message}, status_code=exc.status_code)


@app.post("/api/ai-analysis/analyze")
async def api_ai_analysis_analyze(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    try:
        body = await request.json()
    except json.JSONDecodeError:
        body = {}
    api_key = str(body.get("api_key") or "")
    user_prompt = str(body.get("user_prompt") or "")[:200]
    try:
        idea_count = max(1, min(int(body.get("idea_count") or 5), 10))
    except (TypeError, ValueError):
        idea_count = 5
    try:
        image_limit = max(1, min(int(body.get("image_limit") or 5), 10))
    except (TypeError, ValueError):
        image_limit = 5
    try:
        max_output_tokens = max(1000, min(int(body.get("max_output_tokens") or 12000), 24000))
    except (TypeError, ValueError):
        max_output_tokens = 12000
    task_ids = []
    for raw_id in body.get("task_ids") or []:
        try:
            task_ids.append(int(raw_id))
        except (TypeError, ValueError):
            continue
    user_id = int(user["id"])
    media_ids = []
    for raw_id in body.get("media_ids") or []:
        try:
            media_ids.append(int(raw_id))
        except (TypeError, ValueError):
            continue
    if media_ids:
        media_rows = list_ai_analysis_media_for_user(user_id, media_ids)
        media_rows = media_rows[:image_limit]
        task_ids = sorted({int(row["task_id"]) for row in media_rows})
    else:
        if not task_ids:
            return JSONResponse({"detail": "missing_task_ids", "message": "请至少选择一个已完成任务"}, status_code=400)
        media_rows = list_task_media_for_ai_analysis(user_id, task_ids)[:image_limit]
    media_ids = [int(row["id"]) for row in media_rows]
    if not media_rows:
        return JSONResponse({"detail": "missing_media", "message": "请至少选择一张可分析图片"}, status_code=400)

    def stream_events():
        analysis_parts: list[str] = []
        image_count = 0
        model_name = "qwen3.5-omni-plus"
        finish_reason = ""
        try:
            for event in stream_fun_order_analysis(
                api_key,
                media_rows,
                user_prompt,
                idea_count=idea_count,
                max_output_tokens=max_output_tokens,
            ):
                if event.get("type") == "meta":
                    image_count = int(event.get("image_count") or 0)
                    model_name = str(event.get("model") or model_name)
                elif event.get("type") == "delta":
                    analysis_parts.append(str(event.get("text") or ""))
                elif event.get("type") == "done":
                    finish_reason = str(event.get("finish_reason") or "")
                    analysis_text = "".join(analysis_parts).strip()
                    if analysis_text:
                        report_id = create_ai_analysis_log(
                            user_id,
                            model=model_name,
                            task_ids=task_ids,
                            media_ids=media_ids[:image_count] if image_count else media_ids,
                            user_prompt=user_prompt,
                            analysis_text=analysis_text,
                            image_count=image_count,
                            finish_reason=finish_reason,
                        )
                        event = dict(event)
                        event["report_id"] = report_id
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except BailianAIError as exc:
            event = {"type": "error", "message": exc.message}
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        stream_events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/ai-analysis/reports/{report_id}", response_class=HTMLResponse)
def ai_analysis_report_page(request: Request, report_id: int) -> HTMLResponse:
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    log = get_ai_analysis_log_for_user(report_id, int(user["id"]))
    if not log:
        return dashboard_redirect(error="AI 分析报告不存在或无权查看")
    try:
        media_ids = json.loads(log["media_ids_json"] or "[]")
    except json.JSONDecodeError:
        media_ids = []
    media = list_ai_analysis_media_for_user(int(user["id"]), [int(media_id) for media_id in media_ids])
    return templates.TemplateResponse(
        request,
        "ai_report.html",
        {
            "app_name": settings.app_name,
            "user": user,
            "report": log,
            "media": media,
            "model_name": log["model"],
        },
    )


@app.delete("/api/ai-analysis/reports/{report_id}")
def api_delete_ai_analysis_report(request: Request, report_id: int):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    deleted = delete_ai_analysis_log_for_user(report_id, int(user["id"]))
    if not deleted:
        return JSONResponse({"detail": "not_found", "message": "报告不存在或无权删除"}, status_code=404)
    return {"status": "deleted", "report_id": report_id}


@app.post("/api/ai-analysis/chat")
async def api_ai_analysis_chat(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    try:
        body = await request.json()
    except json.JSONDecodeError:
        body = {}
    api_key = str(body.get("api_key") or "")
    context = str(body.get("context") or "")
    question = str(body.get("question") or "")
    user_prompt = str(body.get("user_prompt") or "")

    def stream_events():
        try:
            for event in stream_followup_reply(api_key, context, question, user_prompt):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except BailianAIError as exc:
            event = {"type": "error", "message": exc.message}
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        stream_events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/kook/auth", response_class=HTMLResponse)
def kook_auth_page(request: Request) -> HTMLResponse:
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    session = get_kook_session_for_user(int(user["id"]))
    status = dict(session) if session else {"status": "missing"}
    return templates.TemplateResponse(
        request,
        "kook_auth.html",
        {
            "app_name": settings.app_name,
            "user": user,
            "kook_session": status,
            "kook_status_label": kook_status_label,
            "message": request.query_params.get("message"),
            "error": request.query_params.get("error"),
        },
    )


@app.get("/kook/auth/manual", response_class=HTMLResponse)
def kook_manual_auth_page(request: Request) -> HTMLResponse:
    return kook_auth_page(request)


@app.post("/api/kook/manual-auth")
def api_kook_manual_auth(request: Request, authorization: str = Form(default="")):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    result = save_manual_auth(int(user["id"]), authorization)
    if result.status != "active":
        return JSONResponse(
            {"status": result.status, "detail": "KOOK 授权值验证失败，未保存凭证"},
            status_code=400,
        )
    return {"status": "active", "source": "manual_auth"}


@app.post("/kook/auth/manual", include_in_schema=False)
def kook_manual_auth_submit(request: Request, authorization: str = Form(default="")):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    result = save_manual_auth(int(user["id"]), authorization)
    if result.status != "active":
        return RedirectResponse(url="/kook/auth?error=KOOK%20授权值验证失败，未保存凭证", status_code=303)
    return RedirectResponse(url="/kook/auth?message=KOOK%20授权已保存并验证通过", status_code=303)


@app.post("/api/kook/scan-login")
def api_kook_scan_login(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    login = start_browser_login(int(user["id"]))
    return {
        "login_session_id": login["login_session_id"],
        "status": login["status"],
        "screenshot_url": login.get("screenshot_url"),
    }


@app.get("/api/kook/scan-login/{login_session_id}")
def api_kook_scan_login_status(request: Request, login_session_id: str):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    status = get_browser_login_status(login_session_id)
    return {
        "login_session_id": status["login_session_id"],
        "status": status["status"],
        "screenshot_url": status.get("screenshot_url"),
    }


@app.get("/api/kook/scan-login/{login_session_id}/screenshot")
def api_kook_scan_login_screenshot(request: Request, login_session_id: str):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    status = get_browser_login_status(login_session_id)
    if status.get("status") == "missing":
        return JSONResponse({"detail": "not_found"}, status_code=404)
    screenshot_path = Path(status.get("screenshot_path") or "")
    if not screenshot_path.exists():
        return JSONResponse({"detail": "screenshot_pending"}, status_code=404)
    return FileResponse(
        screenshot_path,
        media_type="image/png",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.post("/api/kook/check")
def api_kook_check(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    result = check_kook_session(int(user["id"]))
    return {"status": result.status, "source": result.source}


@app.post("/kook/auth/check", include_in_schema=False)
def kook_check_submit(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    result = check_kook_session(int(user["id"]))
    if result.status == "active":
        return RedirectResponse(url="/kook/auth?message=KOOK%20登录态验证通过", status_code=303)
    return RedirectResponse(url=f"/kook/auth?{urlencode({'error': f'KOOK 登录态状态：{result.status}'})}", status_code=303)


@app.post("/api/kook/revoke")
def api_kook_revoke(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    revoke_kook_session_for_user(int(user["id"]))
    return {"status": "revoked"}


@app.post("/kook/auth/revoke", include_in_schema=False)
def kook_revoke_submit(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    revoke_kook_session_for_user(int(user["id"]))
    return RedirectResponse(url="/kook/auth?message=KOOK%20登录态已注销", status_code=303)


@app.get("/api/tasks")
def api_tasks(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    rows = list_tasks_for_user(int(user["id"]))
    return {
        "tasks": [
            {
                "id": row["id"],
                "status": row["status"],
                "input_mode": row["input_mode"],
                "keyword": row["keyword"],
                "guild_id": row["guild_id"],
                "channel_id": row["channel_id"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]
    }


@app.get("/tasks/new", response_class=HTMLResponse)
def new_task_page(request: Request) -> HTMLResponse:
    return dashboard(request)


@app.post("/tasks", include_in_schema=False)
def create_task_page(
    request: Request,
    task_mode: str = Form(default="guild"),
    guild_id: str = Form(default=""),
    channel_id: str = Form(default=""),
    keyword: str = Form(default="趣味单"),
    limit_count: int = Form(default=10),
    page_size: int = Form(default=20),
    allow_temporary_join: str = Form(default=""),
):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    missing_kook = require_active_kook_session(int(user["id"]))
    if missing_kook:
        return dashboard_redirect(error=missing_kook)
    if task_mode == "random":
        task_id = create_realtime_random_task(int(user["id"]), max(1, min(limit_count, 100)), keyword)
        return RedirectResponse(url=f"/tasks/{task_id}", status_code=303)
    cleaned_guild_id = guild_id.strip()
    cleaned_channel_id = channel_id.strip()
    input_mode = "channel" if cleaned_channel_id else "guild"
    if cleaned_channel_id and not cleaned_guild_id:
        found_guild_id = find_guild_id_for_channel(int(user["id"]), cleaned_channel_id)
        if not found_guild_id:
            return dashboard_redirect(error="频道 ID 缺少服务器 ID，且历史记录中无法反查，请补充服务器 ID")
        cleaned_guild_id = found_guild_id
    if not cleaned_guild_id:
        return dashboard_redirect(error="请填写服务器 ID")
    task_id = create_scrape_task(
        int(user["id"]),
        input_mode=input_mode,
        keyword=(keyword.strip() or "趣味单"),
        guild_id=cleaned_guild_id,
        channel_id=cleaned_channel_id or None,
        limit_count=max(1, min(limit_count, 1000)),
        page_size=max(1, min(page_size, 100)),
        allow_temporary_join=allow_temporary_join == "on",
    )
    start_task_worker(task_id)
    return RedirectResponse(url=f"/tasks/{task_id}", status_code=303)


@app.post("/api/tasks/channel")
def api_create_channel_task(
    request: Request,
    guild_id: str = Form(default=""),
    channel_id: str = Form(default=""),
    keyword: str = Form(default="趣味单"),
    limit_count: int = Form(default=10),
    page_size: int = Form(default=20),
):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    missing_kook = require_active_kook_session(int(user["id"]))
    if missing_kook:
        return JSONResponse({"detail": "missing_kook_session", "message": missing_kook}, status_code=409)
    cleaned_channel_id = channel_id.strip()
    cleaned_guild_id = guild_id.strip()
    if not cleaned_channel_id:
        return JSONResponse({"detail": "missing_channel_id"}, status_code=400)
    if not cleaned_guild_id:
        found = find_guild_id_for_channel(int(user["id"]), cleaned_channel_id)
        if not found:
            return JSONResponse({"detail": "missing_guild_id"}, status_code=400)
        cleaned_guild_id = found
    task_id = create_scrape_task(
        int(user["id"]),
        input_mode="channel",
        keyword=(keyword.strip() or "趣味单"),
        guild_id=cleaned_guild_id,
        channel_id=cleaned_channel_id,
        limit_count=max(1, min(limit_count, 1000)),
        page_size=max(1, min(page_size, 100)),
    )
    start_task_worker(task_id)
    return {"task_id": task_id, "status": "queued"}


@app.post("/tasks/random", include_in_schema=False)
def create_random_task_page(
    request: Request,
    random_count: int = Form(default=10),
    random_keyword: str = Form(default="趣味单"),
):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    missing_kook = require_active_kook_session(int(user["id"]))
    if missing_kook:
        return dashboard_redirect(error=missing_kook)
    task_id = create_realtime_random_task(int(user["id"]), random_count, random_keyword)
    return RedirectResponse(url=f"/tasks/{task_id}", status_code=303)


@app.post("/api/tasks/random")
def api_create_random_task(
    request: Request,
    random_count: int = Form(default=10),
    random_keyword: str = Form(default="趣味单"),
):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    missing_kook = require_active_kook_session(int(user["id"]))
    if missing_kook:
        return JSONResponse({"detail": "missing_kook_session", "message": missing_kook}, status_code=409)
    task_id = create_realtime_random_task(int(user["id"]), random_count, random_keyword)
    return {
        "task_id": task_id,
        "status": "queued",
        "message": f"已选择{REALTIME_RANDOM_GUILD_NAME}，正在实时读取含趣味单或趣味字样的帖子频道并保存图片。",
    }


@app.post("/discovery/search", include_in_schema=False)
def discovery_search_page(
    request: Request,
    discovery_keyword: str = Form(default=""),
    discovery_count: int = Form(default=10),
    discovery_refresh: str = Form(default=""),
):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    keyword = discovery_keyword.strip()
    if not keyword:
        return dashboard_redirect(error="请填写搜索关键词")
    search_count = max(1, min(discovery_count, 20))
    search_token = token_hex(4)
    refresh_seed = search_token if discovery_refresh else ""
    try:
        candidates, search_source = search_kook_guild_candidates(int(user["id"]), keyword, search_count, refresh_seed)
    except KookClientError as exc:
        return dashboard_redirect(error=f"KOOK 实时搜索失败：{exc.message}")
    record_discovery_candidates(
        int(user["id"]),
        keyword,
        [
            {
                "guild_id": candidate.guild_id,
                "name": candidate.name,
                "description": candidate.description,
                "entry_url": candidate.entry_url,
                "matched_reason": candidate.matched_reason,
                "skipped_reason": candidate.skipped_reason,
                "search_rank": index,
                "search_token": search_token,
                "search_source": search_source,
            }
            for index, candidate in enumerate(candidates)
        ],
    )
    usable_count = sum(1 for candidate in candidates if candidate.is_usable)
    return dashboard_redirect(
        discovery_keyword=keyword,
        discovery_count=str(search_count),
        discovery_refresh=search_token,
        message=f"已发现 {len(candidates)} 个候选服务器，其中 {usable_count} 个可创建批量任务",
    )


@app.get("/api/discovery/search")
def api_discovery_search(request: Request, keyword: str = "", count: int = 1, refresh: str = ""):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    cleaned = keyword.strip()
    if not cleaned:
        return JSONResponse({"detail": "missing_keyword"}, status_code=400)
    try:
        candidates, search_source = search_kook_guild_candidates(
            int(user["id"]),
            cleaned,
            max(1, min(count, 20)),
            refresh,
        )
    except KookClientError as exc:
        return JSONResponse(
            {"detail": "kook_search_failed", "message": exc.message, "candidates": []},
            status_code=502,
        )
    return {
        "keyword": cleaned,
        "source": search_source,
        "candidates": [
            {
                "guild_id": candidate.guild_id,
                "name": candidate.name,
                "description": candidate.description,
                "entry_url": candidate.entry_url,
                "matched_reason": candidate.matched_reason,
                "skipped_reason": candidate.skipped_reason,
                "usable": candidate.is_usable,
            }
            for candidate in candidates
        ],
    }


@app.get("/api/discovery/preview")
def api_discovery_preview(request: Request, guild_id: str = "", keyword: str = "趣味单", count: int = 10):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    cleaned_guild_id = guild_id.strip()
    if not cleaned_guild_id:
        return JSONResponse({"detail": "missing_guild_id"}, status_code=400)
    session = get_active_kook_session_secret(int(user["id"]))
    if not session:
        return JSONResponse({"detail": "missing_kook_session", "message": "请先绑定有效的 KOOK 登录态"}, status_code=409)

    cleaned_keyword = keyword.strip() or "趣味单"
    limit_count = max(1, min(count, 1000))
    page_size = max(20, min(limit_count, 100))
    try:
        with KookClient(str(session["auth_value"]), request_interval_seconds=0) as client:
            guild = client.fetch_guild(cleaned_guild_id)
            resolved_guild_id = str(guild.get("id") or cleaned_guild_id)
            matches = []
            for channel in select_candidate_channels(guild):
                channel_id = str(channel.get("id") or "")
                if not channel_id:
                    continue
                channel_name = str(channel.get("name") or channel_id)
                listing = client.fetch_thread_list(resolved_guild_id, channel_id, page=1, page_size=page_size)
                for item in extract_items(listing):
                    if not thread_matches_keyword(item, cleaned_keyword, channel_name):
                        continue
                    category = item.get("category") if isinstance(item.get("category"), dict) else {}
                    matches.append(
                        {
                            "thread_id": thread_id(item),
                            "title": thread_title(item) or thread_id(item),
                            "channel_id": channel_id,
                            "channel_name": channel_name,
                            "category": str(category.get("name") or ""),
                        }
                    )
                    if len(matches) >= limit_count:
                        break
                if len(matches) >= limit_count:
                    break
    except KookClientError as exc:
        return JSONResponse(
            {"detail": "kook_preview_failed", "message": exc.message, "matches": []},
            status_code=502,
        )

    return {
        "guild_id": cleaned_guild_id,
        "keyword": cleaned_keyword,
        "count": len(matches),
        "limit": limit_count,
        "matches": matches,
    }


@app.post("/tasks/batch", include_in_schema=False)
async def create_batch_tasks_page(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    missing_kook = require_active_kook_session(int(user["id"]))
    if missing_kook:
        return dashboard_redirect(error=missing_kook)
    form = await request.form()
    guild_ids = [str(value).strip() for value in form.getlist("guild_ids") if str(value).strip()]
    if not guild_ids:
        return dashboard_redirect(error="请选择至少一个候选服务器")
    keyword = str(form.get("keyword") or "趣味单").strip() or "趣味单"
    limit_count = int(str(form.get("limit_count") or "10"))
    page_size = int(str(form.get("page_size") or "20"))
    task_ids = create_batch_scrape_tasks(
        int(user["id"]),
        guild_ids,
        keyword=keyword,
        limit_count=max(1, min(limit_count, 1000)),
        page_size=max(1, min(page_size, 100)),
        allow_temporary_join=str(form.get("allow_temporary_join") or "") == "on",
    )
    start_batch_task_worker(task_ids)
    return dashboard_redirect(message=f"已创建 {len(task_ids)} 个批量抓取任务，将按服务器顺序执行")


@app.get("/tasks/{task_id}", response_class=HTMLResponse)
def task_detail_page(request: Request, task_id: int) -> HTMLResponse:
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    task = get_task_for_user(task_id, int(user["id"]))
    if not task:
        return dashboard_redirect(error="任务不存在或无权查看")
    threads = list_task_threads_for_user(task_id, int(user["id"]))
    media = list_task_media_for_user(task_id, int(user["id"]))
    guilds = list_task_guilds_for_user(task_id, int(user["id"]))
    return templates.TemplateResponse(
        request,
        "task_detail.html",
        {
            "app_name": settings.app_name,
            "user": user,
            "task": task,
            "threads": threads,
            "media": media,
            "guilds": guilds,
            "access_status_message": access_status_message,
            "format_kook_time": format_kook_time,
            "message": request.query_params.get("message"),
        },
    )


@app.get("/api/tasks/{task_id}/download.zip")
def download_task_zip(request: Request, task_id: int) -> Response:
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    task = get_task_for_user(task_id, int(user["id"]))
    if not task:
        return JSONResponse({"detail": "not_found"}, status_code=404)
    content, media_count = build_task_zip(task_id, int(user["id"]))
    if media_count == 0:
        return JSONResponse({"detail": "empty_task_media"}, status_code=404)
    return Response(
        content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="task-{task_id}.zip"'},
    )


@app.get("/api/tasks/{task_id}/media/{media_id}")
def preview_task_media(request: Request, task_id: int, media_id: int) -> Response:
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    asset = get_task_media_asset_for_user(task_id, media_id, int(user["id"]))
    if not asset:
        return JSONResponse({"detail": "not_found"}, status_code=404)
    path = Path(str(asset["file_path"]))
    if not path.exists() or not path.is_file():
        return JSONResponse({"detail": "missing_file"}, status_code=404)
    return FileResponse(
        path,
        media_type=asset["content_type"] or "application/octet-stream",
        filename=asset["file_name"] or path.name,
    )


@app.get("/exports/{task_id}.zip")
def download_task_zip_export_alias(request: Request, task_id: int) -> Response:
    return download_task_zip(request, task_id)


@app.post("/api/tasks/{task_id}/cancel")
def api_cancel_task(request: Request, task_id: int):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    task = get_task_for_user(task_id, int(user["id"]))
    if not task:
        return JSONResponse({"detail": "not_found"}, status_code=404)
    if task["status"] not in ("queued", "running"):
        return JSONResponse({"detail": "not_cancellable", "status": task["status"]}, status_code=409)
    update_task_status(task_id, "cancelled", result_status="user_cancelled", error_message="用户已取消任务", finished=True)
    return {"status": "cancelled"}


@app.post("/tasks/pause-all", include_in_schema=False)
def pause_all_tasks_page(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    count = update_tasks_for_user_by_status(
        int(user["id"]),
        ("queued", "running"),
        "paused",
        result_status="user_paused",
        error_message="用户已暂停任务",
    )
    return RedirectResponse(url=f"/dashboard?{urlencode({'message': f'已暂停 {count} 个任务'})}#tasks", status_code=303)


@app.post("/tasks/cancel-all", include_in_schema=False)
def cancel_all_tasks_page(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    count = update_tasks_for_user_by_status(
        int(user["id"]),
        ("queued", "running", "paused"),
        "cancelled",
        result_status="user_cancelled",
        error_message="用户已取消任务",
        finished=True,
    )
    return RedirectResponse(url=f"/dashboard?{urlencode({'message': f'已取消 {count} 个任务'})}#tasks", status_code=303)


@app.post("/api/tasks/{task_id}/cleanup")
def api_cleanup_task(request: Request, task_id: int):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    task = get_task_for_user(task_id, int(user["id"]))
    if not task:
        return JSONResponse({"detail": "not_found"}, status_code=404)
    return {"status": "cleanup_recorded", "task_id": task_id}


@app.get("/api/kook/session")
def api_kook_session(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    row = get_kook_session_for_user(int(user["id"]))
    if not row:
        return {"status": "missing"}
    return {
        "id": row["id"],
        "source": row["source"],
        "status": row["status"],
        "last_checked_at": row["last_checked_at"],
        "expires_hint_at": row["expires_hint_at"],
    }
