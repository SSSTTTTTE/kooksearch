#!/usr/bin/env python3
import argparse
import json
import os
import sys
from pathlib import Path

from app.kook_client import (
    DEFAULT_CHANNEL_ID,
    DEFAULT_GUILD_ID,
    KookClient,
    KookClientError,
    media_extension,
    safe_name,
)


def main():
    parser = argparse.ArgumentParser(
        description="Download KOOK thread media for Delta Force fun-order material."
    )
    parser.add_argument("--auth", default=os.environ.get("KOOK_AUTH"))
    parser.add_argument("--guild-id", default=DEFAULT_GUILD_ID)
    parser.add_argument("--channel-id", default="")
    parser.add_argument("--keyword", default="趣味单")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--page-size", type=int, default=30)
    parser.add_argument("--delay", type=float, default=2.0)
    parser.add_argument("--out", default="downloads/kook_fun_orders")
    args = parser.parse_args()

    if not args.auth:
        print("Missing auth. Set KOOK_AUTH or pass --auth.", file=sys.stderr)
        return 2

    output_dir = Path(args.out)
    output_dir.mkdir(parents=True, exist_ok=True)
    referer_channel = args.channel_id or DEFAULT_CHANNEL_ID
    referer = f"https://www.kookapp.cn/app/channels/{args.guild_id}/{referer_channel}"

    saved = []
    seen_threads = set()
    client = KookClient(args.auth, request_interval_seconds=args.delay)
    try:
        channels = client.find_thread_channels(args.guild_id, referer=referer, channel_id=args.channel_id)
    except KookClientError as exc:
        print(f"KOOK API failed: {exc.status} {exc.message}", file=sys.stderr)
        client.close()
        return 1
    (output_dir / "channels.json").write_text(
        json.dumps(channels, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("candidate channels:")
    for channel in channels:
        print(f"- {channel.get('id')} {channel.get('name')}")

    for channel in channels:
        channel_id = channel["id"]
        channel_referer = f"https://www.kookapp.cn/app/channels/{args.guild_id}/{channel_id}"
        page = 1
        while len(saved) < args.limit:
            try:
                listing = client.fetch_thread_list(
                    args.guild_id,
                    channel_id,
                    page=page,
                    page_size=args.page_size,
                    referer=channel_referer,
                )
            except KookClientError as exc:
                print(f"KOOK API failed: {exc.status} {exc.message}", file=sys.stderr)
                client.close()
                return 1
            items = listing.get("items", [])
            if not items:
                break

            for item in items:
                title = item.get("title", "")
                if item["id"] in seen_threads:
                    continue
                if args.keyword and args.keyword not in title:
                    continue

                try:
                    detail = client.fetch_thread_view(
                        args.guild_id,
                        channel_id,
                        item["id"],
                        referer=channel_referer,
                    )
                except KookClientError as exc:
                    print(f"KOOK API failed: {exc.status} {exc.message}", file=sys.stderr)
                    client.close()
                    return 1
                medias = detail.get("medias") or []
                if not medias:
                    continue

                stem = safe_name(f"{len(saved) + 1:03d}_{title}_{item['id']}")
                thread_dir = output_dir / stem
                thread_dir.mkdir(parents=True, exist_ok=True)
                (thread_dir / "thread.json").write_text(
                    json.dumps(detail, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

                media_paths = []
                for index, media in enumerate(medias, start=1):
                    src = media.get("src")
                    if not src:
                        continue
                    dest = thread_dir / f"media_{index:02d}{media_extension(src)}"
                    try:
                        client.download_media(src, dest, channel_referer)
                    except KookClientError as exc:
                        print(f"KOOK media download failed: {exc.status} {exc.message}", file=sys.stderr)
                        client.close()
                        return 1
                    media_paths.append(str(dest))

                seen_threads.add(item["id"])
                saved.append(
                    {
                        "id": item["id"],
                        "title": title,
                        "guild_id": args.guild_id,
                        "channel_id": channel_id,
                        "channel_name": channel.get("name", ""),
                        "url": f"{channel_referer}/{item['id']}",
                        "media": media_paths,
                    }
                )
                print(f"saved {len(saved)}/{args.limit}: {title}")
                if len(saved) >= args.limit:
                    break

            page += 1
        if len(saved) >= args.limit:
            break

    (output_dir / "index.json").write_text(
        json.dumps(saved, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    client.close()
    print(f"done: {len(saved)} thread(s), output={output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
