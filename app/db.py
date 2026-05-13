from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import sqlite3
from typing import Any, Optional

from app.config import get_settings
from app.security import hash_password, new_session_token, verify_password


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def database_path() -> Path:
    url = get_settings().database_url
    if not url.startswith("sqlite:///"):
        raise ValueError("Phase 0 only supports sqlite:/// database URLs")
    path = Path(url.removeprefix("sqlite:///"))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def get_connection():
    connection = sqlite3.connect(database_path())
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        yield connection
    finally:
        connection.close()


def init_db() -> None:
    with get_connection() as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS app_bootstrap (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                initialized_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            "INSERT OR IGNORE INTO app_bootstrap (id) VALUES (1)"
        )
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                display_name TEXT,
                role TEXT NOT NULL DEFAULT 'user',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS web_sessions (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                token TEXT UNIQUE NOT NULL,
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS kook_sessions (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                auth_value TEXT,
                cookie_json TEXT,
                source TEXT NOT NULL,
                status TEXT NOT NULL,
                last_checked_at TEXT,
                expires_hint_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS scrape_tasks (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                input_mode TEXT NOT NULL,
                keyword TEXT,
                guild_id TEXT,
                channel_id TEXT,
                allow_temporary_join INTEGER NOT NULL DEFAULT 0,
                joined_during_task INTEGER NOT NULL DEFAULT 0,
                leave_after_scrape INTEGER NOT NULL DEFAULT 1,
                limit_count INTEGER NOT NULL,
                page_size INTEGER NOT NULL,
                delay_seconds REAL NOT NULL,
                result_status TEXT,
                error_message TEXT,
                created_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS guilds (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                kook_guild_id TEXT NOT NULL,
                name TEXT,
                description TEXT,
                source_keyword TEXT,
                access_status TEXT,
                raw_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS channels (
                id INTEGER PRIMARY KEY,
                guild_row_id INTEGER NOT NULL,
                kook_channel_id TEXT NOT NULL,
                name TEXT,
                type INTEGER,
                is_candidate INTEGER NOT NULL DEFAULT 0,
                raw_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (guild_row_id) REFERENCES guilds(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS threads (
                id INTEGER PRIMARY KEY,
                task_id INTEGER NOT NULL,
                guild_row_id INTEGER NOT NULL,
                channel_row_id INTEGER NOT NULL,
                kook_thread_id TEXT NOT NULL,
                title TEXT,
                content TEXT,
                source_url TEXT,
                server_create_time_ms INTEGER,
                server_update_time_ms INTEGER,
                server_latest_active_time_ms INTEGER,
                raw_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (task_id) REFERENCES scrape_tasks(id) ON DELETE CASCADE,
                FOREIGN KEY (guild_row_id) REFERENCES guilds(id) ON DELETE CASCADE,
                FOREIGN KEY (channel_row_id) REFERENCES channels(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS media_assets (
                id INTEGER PRIMARY KEY,
                thread_row_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                src_url TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_name TEXT NOT NULL,
                content_type TEXT,
                sha256 TEXT,
                size_bytes INTEGER,
                download_status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (thread_row_id) REFERENCES threads(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS ai_analysis_logs (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                model TEXT NOT NULL,
                task_ids_json TEXT NOT NULL,
                media_ids_json TEXT NOT NULL,
                user_prompt TEXT,
                analysis_text TEXT NOT NULL,
                image_count INTEGER NOT NULL,
                finish_reason TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_web_sessions_token ON web_sessions(token);
            CREATE INDEX IF NOT EXISTS idx_scrape_tasks_user_id ON scrape_tasks(user_id);
            CREATE INDEX IF NOT EXISTS idx_kook_sessions_user_id ON kook_sessions(user_id);
            CREATE INDEX IF NOT EXISTS idx_guilds_user_id ON guilds(user_id);
            CREATE INDEX IF NOT EXISTS idx_ai_analysis_logs_user_id ON ai_analysis_logs(user_id);
            DELETE FROM guilds
            WHERE source_keyword IS NOT NULL
              AND id NOT IN (
                SELECT MAX(id)
                FROM guilds
                WHERE source_keyword IS NOT NULL
                GROUP BY user_id, kook_guild_id, source_keyword
              );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_guilds_discovery_unique
              ON guilds(user_id, kook_guild_id, source_keyword)
              WHERE source_keyword IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_media_assets_user_id ON media_assets(user_id);
            """
        )
        connection.commit()


def count_users() -> int:
    with get_connection() as connection:
        row = connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()
        return int(row["count"])


def create_user(email: str, password: str, display_name: str = "", role: str = "user") -> int:
    if count_users() >= 5:
        raise ValueError("最多只能创建 5 个用户")
    now = utc_now()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO users (email, password_hash, display_name, role, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (email, hash_password(password), display_name, role, now, now),
        )
        connection.commit()
        return int(cursor.lastrowid)


def get_user_by_email(email: str):
    with get_connection() as connection:
        return connection.execute(
            "SELECT * FROM users WHERE email = ?",
            (email,),
        ).fetchone()


def authenticate_user(email: str, password: str):
    row = get_user_by_email(email)
    if not row or not verify_password(password, row["password_hash"]):
        return None
    return row


def create_session(user_id: int) -> str:
    token = new_session_token()
    now = utc_now()
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO web_sessions (user_id, token, created_at, last_seen_at)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, token, now, now),
        )
        connection.commit()
    return token


def delete_session(token: str) -> None:
    with get_connection() as connection:
        connection.execute("DELETE FROM web_sessions WHERE token = ?", (token,))
        connection.commit()


def get_user_by_session_token(token: str):
    now = utc_now()
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT users.*
            FROM web_sessions
            JOIN users ON users.id = web_sessions.user_id
            WHERE web_sessions.token = ?
            """,
            (token,),
        ).fetchone()
        if row:
            connection.execute(
                "UPDATE web_sessions SET last_seen_at = ? WHERE token = ?",
                (now, token),
            )
            connection.commit()
        return row


def create_kook_session(
    user_id: int,
    source: str = "manual_auth",
    status: str = "active",
    auth_value: Optional[str] = None,
    cookie_json: Optional[str] = None,
) -> int:
    now = utc_now()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO kook_sessions
                (user_id, auth_value, cookie_json, source, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, auth_value, cookie_json, source, status, now, now),
        )
        connection.commit()
        return int(cursor.lastrowid)


def upsert_kook_session(
    user_id: int,
    source: str,
    status: str,
    auth_value: Optional[str] = None,
    cookie_json: Optional[str] = None,
) -> int:
    now = utc_now()
    with get_connection() as connection:
        existing = connection.execute(
            "SELECT id FROM kook_sessions WHERE user_id = ? ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if existing:
            connection.execute(
                """
                UPDATE kook_sessions
                SET auth_value = ?, cookie_json = ?, source = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (auth_value, cookie_json, source, status, now, int(existing["id"])),
            )
            connection.commit()
            return int(existing["id"])
        cursor = connection.execute(
            """
            INSERT INTO kook_sessions
                (user_id, auth_value, cookie_json, source, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, auth_value, cookie_json, source, status, now, now),
        )
        connection.commit()
        return int(cursor.lastrowid)


def get_kook_session_for_user(user_id: int):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT id, user_id, source, status, last_checked_at, expires_hint_at, created_at, updated_at
            FROM kook_sessions
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()


def get_active_kook_session_secret(user_id: int):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT *
            FROM kook_sessions
            WHERE user_id = ? AND status = 'active'
            ORDER BY id DESC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()


def update_kook_session_status(
    session_id: int,
    status: str,
    touch_checked_at: bool = False,
) -> None:
    now = utc_now()
    last_checked_at = now if touch_checked_at else None
    with get_connection() as connection:
        if touch_checked_at:
            connection.execute(
                """
                UPDATE kook_sessions
                SET status = ?, last_checked_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, last_checked_at, now, session_id),
            )
        else:
            connection.execute(
                "UPDATE kook_sessions SET status = ?, updated_at = ? WHERE id = ?",
                (status, now, session_id),
            )
        connection.commit()


def revoke_kook_session_for_user(user_id: int) -> None:
    now = utc_now()
    with get_connection() as connection:
        connection.execute(
            """
            UPDATE kook_sessions
            SET auth_value = NULL,
                cookie_json = NULL,
                status = 'revoked',
                updated_at = ?
            WHERE user_id = ?
            """,
            (now, user_id),
        )
        connection.execute(
            """
            UPDATE scrape_tasks
            SET status = 'cancelled',
                result_status = 'kook_session_revoked',
                error_message = 'KOOK 登录态已注销',
                finished_at = ?
            WHERE user_id = ? AND status IN ('queued', 'running')
            """,
            (now, user_id),
        )
        connection.commit()


def create_scrape_task(
    user_id: int,
    input_mode: str = "guild",
    keyword: str = "趣味单",
    guild_id: Optional[str] = None,
    channel_id: Optional[str] = None,
    status: str = "queued",
    limit_count: int = 10,
    page_size: int = 20,
    delay_seconds: float = 1.0,
    allow_temporary_join: bool = False,
    leave_after_scrape: bool = True,
) -> int:
    now = utc_now()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO scrape_tasks
                (user_id, status, input_mode, keyword, guild_id, channel_id,
                 allow_temporary_join, leave_after_scrape, limit_count, page_size, delay_seconds, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                status,
                input_mode,
                keyword,
                guild_id,
                channel_id,
                1 if allow_temporary_join else 0,
                1 if leave_after_scrape else 0,
                limit_count,
                page_size,
                delay_seconds,
                now,
            ),
        )
        connection.commit()
        return int(cursor.lastrowid)


def get_task(task_id: int):
    with get_connection() as connection:
        return connection.execute("SELECT * FROM scrape_tasks WHERE id = ?", (task_id,)).fetchone()


def count_tasks_for_user(user_id: int) -> int:
    with get_connection() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS count FROM scrape_tasks WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        return int(row["count"])


def list_tasks_for_user(user_id: int, *, limit: Optional[int] = None, offset: int = 0):
    limit_clause = ""
    values: list[Any] = [user_id]
    if limit is not None:
        limit_clause = "LIMIT ? OFFSET ?"
        values.extend([limit, max(0, offset)])
    with get_connection() as connection:
        return connection.execute(
            f"""
            SELECT
                scrape_tasks.*,
                latest_guilds.name AS guild_name,
                COUNT(media_assets.id) AS found_count,
                COALESCE(SUM(CASE WHEN media_assets.download_status = 'success' THEN 1 ELSE 0 END), 0) AS downloaded_count
            FROM scrape_tasks
            LEFT JOIN (
                SELECT guilds.*
                FROM guilds
                JOIN (
                    SELECT user_id, kook_guild_id, MAX(id) AS latest_id
                    FROM guilds
                    GROUP BY user_id, kook_guild_id
                ) grouped_guilds
                  ON grouped_guilds.latest_id = guilds.id
            ) latest_guilds
              ON latest_guilds.user_id = scrape_tasks.user_id
             AND latest_guilds.kook_guild_id = scrape_tasks.guild_id
            LEFT JOIN threads ON threads.task_id = scrape_tasks.id
            LEFT JOIN media_assets
              ON media_assets.thread_row_id = threads.id
             AND media_assets.user_id = scrape_tasks.user_id
            WHERE scrape_tasks.user_id = ?
            GROUP BY scrape_tasks.id
            ORDER BY scrape_tasks.id DESC
            {limit_clause}
            """,
            values,
        ).fetchall()


def update_tasks_for_user_by_status(
    user_id: int,
    statuses: tuple[str, ...],
    status: str,
    *,
    result_status: str,
    error_message: str,
    finished: bool = False,
) -> int:
    if not statuses:
        return 0
    now = utc_now()
    placeholders = ", ".join("?" for _ in statuses)
    assignments = "status = ?, result_status = ?, error_message = ?"
    values: list[Any] = [status, result_status, error_message]
    if finished:
        assignments += ", finished_at = ?"
        values.append(now)
    values.extend([user_id, *statuses])
    with get_connection() as connection:
        cursor = connection.execute(
            f"""
            UPDATE scrape_tasks
            SET {assignments}
            WHERE user_id = ? AND status IN ({placeholders})
            """,
            values,
        )
        connection.commit()
        return int(cursor.rowcount)


def get_task_for_user(task_id: int, user_id: int):
    with get_connection() as connection:
        return connection.execute(
            "SELECT * FROM scrape_tasks WHERE id = ? AND user_id = ?",
            (task_id, user_id),
        ).fetchone()


def update_task_status(
    task_id: int,
    status: str,
    *,
    result_status: Optional[str] = None,
    error_message: Optional[str] = None,
    started: bool = False,
    finished: bool = False,
    joined_during_task: Optional[bool] = None,
) -> None:
    now = utc_now()
    assignments = ["status = ?"]
    values: list[Any] = [status]
    if result_status is not None:
        assignments.append("result_status = ?")
        values.append(result_status)
    if error_message is not None:
        assignments.append("error_message = ?")
        values.append(error_message)
    if started:
        assignments.append("started_at = COALESCE(started_at, ?)")
        values.append(now)
    if finished:
        assignments.append("finished_at = ?")
        values.append(now)
    if joined_during_task is not None:
        assignments.append("joined_during_task = ?")
        values.append(1 if joined_during_task else 0)
    values.append(task_id)
    with get_connection() as connection:
        connection.execute(
            f"UPDATE scrape_tasks SET {', '.join(assignments)} WHERE id = ?",
            values,
        )
        connection.commit()


def create_guild_for_user(
    user_id: int,
    kook_guild_id: str,
    name: str = "",
    *,
    description: str = "",
    source_keyword: Optional[str] = None,
    access_status: str = "success",
    raw_json: Optional[str] = None,
) -> int:
    now = utc_now()
    with get_connection() as connection:
        if source_keyword is not None:
            existing = connection.execute(
                """
                SELECT id
                FROM guilds
                WHERE user_id = ? AND kook_guild_id = ? AND source_keyword = ?
                LIMIT 1
                """,
                (user_id, kook_guild_id, source_keyword),
            ).fetchone()
            if existing:
                connection.execute(
                    """
                    UPDATE guilds
                    SET name = ?,
                        description = ?,
                        access_status = ?,
                        raw_json = COALESCE(?, raw_json),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (name, description, access_status, raw_json, now, int(existing["id"])),
                )
                connection.commit()
                return int(existing["id"])
        cursor = connection.execute(
            """
            INSERT INTO guilds
                (user_id, kook_guild_id, name, description, source_keyword, access_status, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, kook_guild_id, name, description, source_keyword, access_status, raw_json, now, now),
        )
        connection.commit()
        return int(cursor.lastrowid)


def record_discovery_candidates(user_id: int, keyword: str, candidates: list[dict[str, Any]]) -> None:
    now = utc_now()
    with get_connection() as connection:
        for candidate in candidates:
            guild_id = str(candidate.get("guild_id") or "").strip()
            if not guild_id:
                continue
            access_status = "redirect_customer_service" if candidate.get("skipped_reason") else "success"
            existing = connection.execute(
                """
                SELECT id
                FROM guilds
                WHERE user_id = ? AND kook_guild_id = ? AND source_keyword = ?
                LIMIT 1
                """,
                (user_id, guild_id, keyword),
            ).fetchone()
            values = (
                str(candidate.get("name") or guild_id),
                str(candidate.get("description") or ""),
                access_status,
                json.dumps(candidate, ensure_ascii=False),
                now,
            )
            if existing:
                connection.execute(
                    """
                    UPDATE guilds
                    SET name = ?, description = ?, access_status = ?, raw_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (*values, int(existing["id"])),
                )
                continue
            connection.execute(
                """
                INSERT INTO guilds
                    (user_id, kook_guild_id, name, description, source_keyword, access_status, raw_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    guild_id,
                    str(candidate.get("name") or guild_id),
                    str(candidate.get("description") or ""),
                    keyword,
                    access_status,
                    json.dumps(candidate, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        connection.commit()


def list_discovered_guilds_for_user(user_id: int, keyword: Optional[str] = None):
    values: list[Any] = [user_id]
    keyword_clause = ""
    if keyword:
        keyword_clause = "AND source_keyword = ?"
        values.append(keyword)
    values.append(user_id)
    if keyword:
        values.append(keyword)
    with get_connection() as connection:
        return connection.execute(
            f"""
            SELECT *
            FROM guilds
            WHERE user_id = ?
              {keyword_clause}
              AND source_keyword IS NOT NULL
              AND id IN (
                  SELECT MAX(id)
                  FROM guilds
                  WHERE user_id = ?
                    {keyword_clause}
                    AND source_keyword IS NOT NULL
                  GROUP BY kook_guild_id, source_keyword
              )
            ORDER BY id DESC
            LIMIT 30
            """,
            values,
        ).fetchall()


def create_batch_scrape_tasks(
    user_id: int,
    guild_ids: list[str],
    *,
    keyword: str = "趣味单",
    limit_count: int = 10,
    page_size: int = 20,
    allow_temporary_join: bool = False,
) -> list[int]:
    task_ids: list[int] = []
    for guild_id in guild_ids:
        cleaned = str(guild_id).strip()
        if not cleaned:
            continue
        task_ids.append(
            create_scrape_task(
                user_id,
                input_mode="discovery_batch",
                keyword=keyword,
                guild_id=cleaned,
                limit_count=limit_count,
                page_size=page_size,
                allow_temporary_join=allow_temporary_join,
            )
        )
    return task_ids


def create_channel(
    guild_row_id: int,
    kook_channel_id: str,
    name: str = "",
    type_: int = 4,
    *,
    is_candidate: bool = True,
    raw_json: Optional[str] = None,
) -> int:
    now = utc_now()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO channels (guild_row_id, kook_channel_id, name, type, is_candidate, raw_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (guild_row_id, kook_channel_id, name, type_, 1 if is_candidate else 0, raw_json, now),
        )
        connection.commit()
        return int(cursor.lastrowid)


def create_thread(
    task_id: int,
    guild_row_id: int,
    channel_row_id: int,
    kook_thread_id: str,
    title: str = "",
    *,
    content: str = "",
    source_url: str = "",
    server_create_time_ms: Optional[int] = None,
    server_update_time_ms: Optional[int] = None,
    server_latest_active_time_ms: Optional[int] = None,
    raw_json: Optional[str] = None,
) -> int:
    now = utc_now()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO threads
                (task_id, guild_row_id, channel_row_id, kook_thread_id, title, content, source_url,
                 server_create_time_ms, server_update_time_ms, server_latest_active_time_ms, raw_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                guild_row_id,
                channel_row_id,
                kook_thread_id,
                title,
                content,
                source_url,
                server_create_time_ms,
                server_update_time_ms,
                server_latest_active_time_ms,
                raw_json,
                now,
            ),
        )
        connection.commit()
        return int(cursor.lastrowid)


def create_media_asset(
    user_id: int,
    thread_row_id: int,
    src_url: str,
    file_path: str,
    file_name: str,
    *,
    content_type: Optional[str] = None,
    sha256: Optional[str] = None,
    size_bytes: Optional[int] = None,
    download_status: str = "success",
) -> int:
    now = utc_now()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO media_assets
                (thread_row_id, user_id, src_url, file_path, file_name, content_type, sha256, size_bytes, download_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (thread_row_id, user_id, src_url, file_path, file_name, content_type, sha256, size_bytes, download_status, now),
        )
        connection.commit()
        return int(cursor.lastrowid)


def list_media_for_user(user_id: int):
    with get_connection() as connection:
        return connection.execute(
            "SELECT * FROM media_assets WHERE user_id = ? ORDER BY id DESC",
            (user_id,),
        ).fetchall()


def find_guild_id_for_channel(user_id: int, channel_id: str) -> Optional[str]:
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT guilds.kook_guild_id
            FROM channels
            JOIN guilds ON guilds.id = channels.guild_row_id
            WHERE guilds.user_id = ? AND channels.kook_channel_id = ?
            ORDER BY channels.id DESC
            LIMIT 1
            """,
            (user_id, channel_id),
        ).fetchone()
        return str(row["kook_guild_id"]) if row else None


def list_task_threads_for_user(task_id: int, user_id: int):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT
                threads.*,
                guilds.name AS guild_name,
                guilds.kook_guild_id,
                channels.name AS channel_name,
                channels.kook_channel_id,
                COUNT(media_assets.id) AS media_count
            FROM threads
            JOIN guilds ON guilds.id = threads.guild_row_id
            JOIN channels ON channels.id = threads.channel_row_id
            LEFT JOIN media_assets ON media_assets.thread_row_id = threads.id
            JOIN scrape_tasks ON scrape_tasks.id = threads.task_id
            WHERE threads.task_id = ? AND scrape_tasks.user_id = ?
            GROUP BY threads.id
            ORDER BY
                CASE WHEN threads.server_create_time_ms IS NULL THEN 1 ELSE 0 END,
                threads.server_create_time_ms DESC,
                threads.id ASC
            """,
            (task_id, user_id),
        ).fetchall()


def list_task_media_for_user(task_id: int, user_id: int):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT media_assets.*, threads.kook_thread_id, threads.title
            FROM media_assets
            JOIN threads ON threads.id = media_assets.thread_row_id
            JOIN scrape_tasks ON scrape_tasks.id = threads.task_id
            WHERE threads.task_id = ? AND media_assets.user_id = ? AND scrape_tasks.user_id = ?
            ORDER BY
                CASE WHEN threads.server_create_time_ms IS NULL THEN 1 ELSE 0 END,
                threads.server_create_time_ms DESC,
                media_assets.id ASC
            """,
            (task_id, user_id, user_id),
        ).fetchall()


def list_completed_tasks_with_media_for_user(user_id: int):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT
                scrape_tasks.*,
                latest_guilds.name AS guild_name,
                COUNT(media_assets.id) AS media_count,
                COALESCE(SUM(CASE WHEN media_assets.download_status = 'success' THEN 1 ELSE 0 END), 0) AS downloaded_count
            FROM scrape_tasks
            LEFT JOIN (
                SELECT guilds.*
                FROM guilds
                JOIN (
                    SELECT user_id, kook_guild_id, MAX(id) AS latest_id
                    FROM guilds
                    GROUP BY user_id, kook_guild_id
                ) grouped_guilds
                  ON grouped_guilds.latest_id = guilds.id
            ) latest_guilds
              ON latest_guilds.user_id = scrape_tasks.user_id
             AND latest_guilds.kook_guild_id = scrape_tasks.guild_id
            LEFT JOIN threads ON threads.task_id = scrape_tasks.id
            LEFT JOIN media_assets
              ON media_assets.thread_row_id = threads.id
             AND media_assets.user_id = scrape_tasks.user_id
             AND media_assets.download_status = 'success'
            WHERE scrape_tasks.user_id = ?
              AND scrape_tasks.status IN ('success', 'partial_success')
            GROUP BY scrape_tasks.id
            HAVING downloaded_count > 0
            ORDER BY scrape_tasks.id DESC
            """,
            (user_id,),
        ).fetchall()


def list_task_media_for_ai_analysis(user_id: int, task_ids: list[int]):
    cleaned_ids = [int(task_id) for task_id in task_ids if int(task_id) > 0]
    if not cleaned_ids:
        return []
    placeholders = ", ".join("?" for _ in cleaned_ids)
    with get_connection() as connection:
        return connection.execute(
            f"""
            SELECT
                media_assets.*,
                threads.task_id,
                threads.kook_thread_id,
                threads.title,
                threads.server_create_time_ms
            FROM media_assets
            JOIN threads ON threads.id = media_assets.thread_row_id
            JOIN scrape_tasks ON scrape_tasks.id = threads.task_id
            WHERE scrape_tasks.user_id = ?
              AND media_assets.user_id = ?
              AND scrape_tasks.status IN ('success', 'partial_success')
              AND media_assets.download_status = 'success'
              AND scrape_tasks.id IN ({placeholders})
            ORDER BY
                CASE WHEN threads.server_create_time_ms IS NULL THEN 1 ELSE 0 END,
                threads.server_create_time_ms DESC,
                media_assets.id ASC
            """,
            [user_id, user_id, *cleaned_ids],
        ).fetchall()


def create_ai_analysis_log(
    user_id: int,
    *,
    model: str,
    task_ids: list[int],
    media_ids: list[int],
    user_prompt: str,
    analysis_text: str,
    image_count: int,
    finish_reason: str = "",
) -> int:
    now = utc_now()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO ai_analysis_logs
                (user_id, model, task_ids_json, media_ids_json, user_prompt, analysis_text,
                 image_count, finish_reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                model,
                json.dumps(task_ids),
                json.dumps(media_ids),
                user_prompt,
                analysis_text,
                image_count,
                finish_reason,
                now,
            ),
        )
        connection.commit()
        return int(cursor.lastrowid)


def list_ai_analysis_logs_for_user(user_id: int, *, limit: int = 20):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT *
            FROM ai_analysis_logs
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, max(1, limit)),
        ).fetchall()


def get_ai_analysis_log_for_user(log_id: int, user_id: int):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT *
            FROM ai_analysis_logs
            WHERE id = ? AND user_id = ?
            """,
            (log_id, user_id),
        ).fetchone()


def delete_ai_analysis_log_for_user(log_id: int, user_id: int) -> int:
    with get_connection() as connection:
        cursor = connection.execute(
            "DELETE FROM ai_analysis_logs WHERE id = ? AND user_id = ?",
            (log_id, user_id),
        )
        connection.commit()
        return int(cursor.rowcount)


def list_ai_analysis_media_for_user(user_id: int, media_ids: list[int]):
    cleaned_ids = [int(media_id) for media_id in media_ids if int(media_id) > 0]
    if not cleaned_ids:
        return []
    placeholders = ", ".join("?" for _ in cleaned_ids)
    with get_connection() as connection:
        rows = connection.execute(
            f"""
            SELECT
                media_assets.*,
                threads.task_id,
                threads.kook_thread_id,
                threads.title,
                threads.server_create_time_ms
            FROM media_assets
            JOIN threads ON threads.id = media_assets.thread_row_id
            JOIN scrape_tasks ON scrape_tasks.id = threads.task_id
            WHERE media_assets.user_id = ?
              AND scrape_tasks.user_id = ?
              AND media_assets.id IN ({placeholders})
            """,
            [user_id, user_id, *cleaned_ids],
        ).fetchall()
    by_id = {int(row["id"]): row for row in rows}
    return [by_id[media_id] for media_id in cleaned_ids if media_id in by_id]


def get_task_media_asset_for_user(task_id: int, media_id: int, user_id: int):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT media_assets.*, threads.task_id, threads.kook_thread_id, threads.title
            FROM media_assets
            JOIN threads ON threads.id = media_assets.thread_row_id
            JOIN scrape_tasks ON scrape_tasks.id = threads.task_id
            WHERE threads.task_id = ?
              AND media_assets.id = ?
              AND media_assets.user_id = ?
              AND scrape_tasks.user_id = ?
            """,
            (task_id, media_id, user_id, user_id),
        ).fetchone()


def list_task_guilds_for_user(task_id: int, user_id: int):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT DISTINCT
                guilds.id,
                guilds.kook_guild_id,
                guilds.name,
                guilds.access_status,
                guilds.description,
                guilds.updated_at
            FROM guilds
            JOIN scrape_tasks
              ON scrape_tasks.user_id = guilds.user_id
             AND (
                    (
                        NOT EXISTS (
                            SELECT 1
                            FROM threads task_threads
                            WHERE task_threads.task_id = scrape_tasks.id
                        )
                        AND scrape_tasks.guild_id = guilds.kook_guild_id
                    )
                 OR EXISTS (
                    SELECT 1
                    FROM threads
                    WHERE threads.task_id = scrape_tasks.id
                      AND threads.guild_row_id = guilds.id
                 )
             )
            WHERE scrape_tasks.id = ? AND scrape_tasks.user_id = ?
            ORDER BY guilds.id DESC
            """,
            (task_id, user_id),
        ).fetchall()


def list_zip_media_for_user(task_id: int, user_id: int):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT
                media_assets.*,
                threads.kook_thread_id,
                threads.title,
                threads.source_url,
                threads.server_create_time_ms,
                guilds.kook_guild_id,
                guilds.name AS guild_name,
                channels.kook_channel_id,
                channels.name AS channel_name
            FROM media_assets
            JOIN threads ON threads.id = media_assets.thread_row_id
            JOIN scrape_tasks ON scrape_tasks.id = threads.task_id
            JOIN guilds ON guilds.id = threads.guild_row_id
            JOIN channels ON channels.id = threads.channel_row_id
            WHERE threads.task_id = ? AND media_assets.user_id = ? AND scrape_tasks.user_id = ?
            ORDER BY
                CASE WHEN threads.server_create_time_ms IS NULL THEN 1 ELSE 0 END,
                threads.server_create_time_ms DESC,
                media_assets.id ASC
            """,
            (task_id, user_id, user_id),
        ).fetchall()


def create_random_task_from_pool(user_id: int, requested_count: int, keyword: str = "趣味单") -> tuple[int, int, str]:
    requested_count = max(1, min(requested_count, 100))
    cleaned_keyword = (keyword or "").strip() or "趣味单"
    now = utc_now()
    with get_connection() as connection:
        pool = connection.execute(
            """
            SELECT
                media_assets.*,
                threads.kook_thread_id,
                threads.title,
                threads.content,
                threads.source_url,
                threads.server_create_time_ms,
                threads.server_update_time_ms,
                threads.server_latest_active_time_ms,
                guilds.kook_guild_id,
                guilds.name AS guild_name,
                guilds.description AS guild_description,
                guilds.source_keyword,
                channels.kook_channel_id,
                channels.name AS channel_name,
                channels.type AS channel_type
            FROM media_assets
            JOIN threads ON threads.id = media_assets.thread_row_id
            JOIN scrape_tasks ON scrape_tasks.id = threads.task_id
            JOIN guilds ON guilds.id = threads.guild_row_id
            JOIN channels ON channels.id = threads.channel_row_id
            WHERE media_assets.user_id = ?
              AND scrape_tasks.user_id = ?
              AND scrape_tasks.status IN ('success', 'partial_success')
              AND media_assets.download_status = 'success'
              AND (
                    ? = ''
                 OR threads.title LIKE ?
                 OR threads.content LIKE ?
                 OR media_assets.file_name LIKE ?
                 OR guilds.name LIKE ?
                 OR channels.name LIKE ?
              )
            ORDER BY
                CASE WHEN threads.server_create_time_ms IS NULL THEN 1 ELSE 0 END,
                threads.server_create_time_ms DESC,
                media_assets.id ASC
            """,
            (
                user_id,
                user_id,
                cleaned_keyword,
                f"%{cleaned_keyword}%",
                f"%{cleaned_keyword}%",
                f"%{cleaned_keyword}%",
                f"%{cleaned_keyword}%",
                f"%{cleaned_keyword}%",
            ),
        ).fetchall()
        unique_pool = []
        seen_assets: set[str] = set()
        for item in pool:
            key = str(item["sha256"] or item["file_path"] or item["src_url"] or item["id"])
            if key in seen_assets:
                continue
            seen_assets.add(key)
            unique_pool.append(item)
        if unique_pool:
            selected = random.sample(unique_pool, k=min(requested_count, len(unique_pool)))
        else:
            selected = []
        selected.sort(
            key=lambda row: (
                row["server_create_time_ms"] is None,
                -(int(row["server_create_time_ms"] or 0)),
                int(row["id"]),
            )
        )
        obtained_count = len(selected)
        status = "success" if obtained_count == requested_count else "partial_success"
        result_status = "success" if status == "success" else "random_pool_insufficient"
        error_message = None
        if obtained_count < requested_count:
            error_message = f"素材池不足：关键词“{cleaned_keyword}”请求 {requested_count} 张，已获得 {obtained_count} 张；请先抓取更多当前账号可访问素材。"
        cursor = connection.execute(
            """
            INSERT INTO scrape_tasks
                (user_id, status, input_mode, keyword, guild_id, channel_id,
                 limit_count, page_size, delay_seconds, result_status, error_message,
                 created_at, started_at, finished_at)
            VALUES (?, ?, 'random', ?, NULL, NULL, ?, 20, 1.0, ?, ?, ?, ?, ?)
            """,
            (user_id, status, f"随机：{cleaned_keyword}", requested_count, result_status, error_message, now, now, now),
        )
        task_id = int(cursor.lastrowid)
        thread_map: dict[tuple[str, str, str], int] = {}
        for item in selected:
            key = (str(item["kook_guild_id"]), str(item["kook_channel_id"]), str(item["kook_thread_id"]))
            thread_row_id = thread_map.get(key)
            if thread_row_id is None:
                existing_guild = connection.execute(
                    """
                    SELECT id
                    FROM guilds
                    WHERE user_id = ? AND kook_guild_id = ? AND (
                        (source_keyword IS NULL AND ? IS NULL) OR source_keyword = ?
                    )
                    LIMIT 1
                    """,
                    (user_id, item["kook_guild_id"], item["source_keyword"], item["source_keyword"]),
                ).fetchone()
                if existing_guild:
                    guild_row_id = int(existing_guild["id"])
                    connection.execute(
                        """
                        UPDATE guilds
                        SET name = COALESCE(?, name),
                            description = COALESCE(?, description),
                            access_status = 'success',
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (item["guild_name"], item["guild_description"], now, guild_row_id),
                    )
                else:
                    guild_cursor = connection.execute(
                    """
                    INSERT INTO guilds
                        (user_id, kook_guild_id, name, description, source_keyword, access_status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 'success', ?, ?)
                    """,
                    (
                        user_id,
                        item["kook_guild_id"],
                        item["guild_name"],
                        item["guild_description"],
                        item["source_keyword"],
                        now,
                        now,
                    ),
                    )
                    guild_row_id = int(guild_cursor.lastrowid)
                channel_cursor = connection.execute(
                    """
                    INSERT INTO channels (guild_row_id, kook_channel_id, name, type, is_candidate, created_at)
                    VALUES (?, ?, ?, ?, 1, ?)
                    """,
                    (guild_row_id, item["kook_channel_id"], item["channel_name"], item["channel_type"], now),
                )
                channel_row_id = int(channel_cursor.lastrowid)
                thread_cursor = connection.execute(
                    """
                    INSERT INTO threads
                        (task_id, guild_row_id, channel_row_id, kook_thread_id, title, content, source_url,
                         server_create_time_ms, server_update_time_ms, server_latest_active_time_ms, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        task_id,
                        guild_row_id,
                        channel_row_id,
                        item["kook_thread_id"],
                        item["title"],
                        item["content"],
                        item["source_url"],
                        item["server_create_time_ms"],
                        item["server_update_time_ms"],
                        item["server_latest_active_time_ms"],
                        now,
                    ),
                )
                thread_row_id = int(thread_cursor.lastrowid)
                thread_map[key] = thread_row_id
            connection.execute(
                """
                INSERT INTO media_assets
                    (thread_row_id, user_id, src_url, file_path, file_name, content_type, sha256,
                     size_bytes, download_status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    thread_row_id,
                    user_id,
                    item["src_url"],
                    item["file_path"],
                    item["file_name"],
                    item["content_type"],
                    item["sha256"],
                    item["size_bytes"],
                    item["download_status"],
                    now,
                ),
            )
        connection.commit()
        return task_id, obtained_count, error_message or ""
