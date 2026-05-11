from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from app.db import list_zip_media_for_user
from app.kook_client import safe_name


def _archive_path(index: int, asset) -> str:
    guild = safe_name(str(asset["guild_name"] or asset["kook_guild_id"] or "guild"))
    channel = safe_name(str(asset["channel_name"] or asset["kook_channel_id"] or "channel"))
    thread_time = str(asset["server_create_time_ms"] or "unknown")
    thread = safe_name(f"{thread_time}_{asset['title'] or asset['kook_thread_id'] or 'thread'}")
    filename = safe_name(str(asset["file_name"] or f"media_{index:03d}.jpg"))
    return f"{index:03d}_{guild}/{channel}/{thread}/{filename}"


def build_task_zip(task_id: int, user_id: int) -> tuple[bytes, int]:
    assets = list_zip_media_for_user(task_id, user_id)
    buffer = BytesIO()
    manifest: list[dict[str, object]] = []
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for index, asset in enumerate(assets, start=1):
            file_path = Path(str(asset["file_path"]))
            if not file_path.is_file():
                continue
            archive_name = _archive_path(index, asset)
            archive.write(file_path, archive_name)
            manifest.append(
                {
                    "order": index,
                    "archive_path": archive_name,
                    "guild_id": asset["kook_guild_id"],
                    "guild_name": asset["guild_name"],
                    "channel_id": asset["kook_channel_id"],
                    "channel_name": asset["channel_name"],
                    "thread_id": asset["kook_thread_id"],
                    "thread_title": asset["title"],
                    "server_create_time_ms": asset["server_create_time_ms"],
                    "source_url": asset["source_url"],
                    "sha256": asset["sha256"],
                    "size_bytes": asset["size_bytes"],
                }
            )
        archive.writestr(
            "manifest.json",
            json.dumps(
                {
                    "task_id": task_id,
                    "media_count": len(manifest),
                    "sort": "server_create_time_ms desc, media id asc",
                    "items": manifest,
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
    return buffer.getvalue(), len(manifest)
