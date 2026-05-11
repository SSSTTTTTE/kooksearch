from __future__ import annotations

from dataclasses import dataclass
import html
import random
import re
from typing import Iterable, Optional
from urllib.parse import unquote


BLOCKED_ENTRY_WORDS = ("直达接待频道", "客服", "接待", "24H接待", "接待大厅", "语音", "开麦", "麦克风")


@dataclass(frozen=True)
class DiscoveryCandidate:
    guild_id: str
    name: str
    description: str = ""
    entry_url: str = ""
    matched_reason: str = ""
    skipped_reason: str = ""

    @property
    def is_usable(self) -> bool:
        return bool(self.guild_id) and not self.skipped_reason


FIXTURE_CANDIDATES: tuple[DiscoveryCandidate, ...] = (
    DiscoveryCandidate(
        guild_id="3018573481951318",
        name="EVE 电竞",
        description="趣味单、游戏价目与陪玩素材",
        entry_url="https://www.kookapp.cn/app/channels/3018573481951318/3012874834036601",
    ),
    DiscoveryCandidate(
        guild_id="9577911194650617",
        name="方块电竞俱乐部",
        description="Club 价目表与趣味单",
        entry_url="https://www.kookapp.cn/app/channels/9577911194650617/1317060390573007",
    ),
    DiscoveryCandidate(
        guild_id="1795452114049387",
        name="冷冷电竞",
        description="俱乐部游戏价目、体验单",
        entry_url="https://www.kookapp.cn/app/channels/1795452114049387/8798384377399072",
    ),
    DiscoveryCandidate(
        guild_id="7249056812304112",
        name="星河电竞 Club",
        description="电竞陪玩、趣味单与素材价目",
        entry_url="https://www.kookapp.cn/app/channels/7249056812304112/1173904385520011",
    ),
    DiscoveryCandidate(
        guild_id="8162047935102864",
        name="Neko Club 趣味单",
        description="Club 订单展示、游戏素材与趣味单",
        entry_url="https://www.kookapp.cn/app/channels/8162047935102864/1510039284756621",
    ),
    DiscoveryCandidate(
        guild_id="6381159204763005",
        name="霜月电竞俱乐部",
        description="电竞热门单、体验单与价格图",
        entry_url="https://www.kookapp.cn/app/channels/6381159204763005/2250169487321006",
    ),
    DiscoveryCandidate(
        guild_id="5092476118369027",
        name="Delta 游戏 Club",
        description="三角洲、瓦洛兰特、英雄联盟趣味单",
        entry_url="https://www.kookapp.cn/app/channels/5092476118369027/4083119236508175",
    ),
    DiscoveryCandidate(
        guild_id="4829017364512098",
        name="方糖电竞 Club",
        description="俱乐部价目表、趣味单、陪玩素材",
        entry_url="https://www.kookapp.cn/app/channels/4829017364512098/7236180492501376",
    ),
    DiscoveryCandidate(
        guild_id="7719032846501126",
        name="夜航电竞",
        description="电竞开黑、游戏陪玩、趣味单素材",
        entry_url="https://www.kookapp.cn/app/channels/7719032846501126/2901184375209411",
    ),
    DiscoveryCandidate(
        guild_id="6953104287619054",
        name="Luna Club",
        description="Club 服务、趣味单与图片素材",
        entry_url="https://www.kookapp.cn/app/channels/6953104287619054/9917246083310573",
    ),
    DiscoveryCandidate(
        guild_id="5801763294412509",
        name="Spark 电竞工坊",
        description="电竞订单、首单体验、趣味单",
        entry_url="https://www.kookapp.cn/app/channels/5801763294412509/6401827359011632",
    ),
    DiscoveryCandidate(
        guild_id="9128403671550286",
        name="Zero Club",
        description="Club 游戏价目、趣味单合集",
        entry_url="https://www.kookapp.cn/app/channels/9128403671550286/8049732516884201",
    ),
    DiscoveryCandidate(
        guild_id="kasa",
        name="Kasa电竞俱乐部",
        description="字母公开 ID：kasa；可解析为当前账号中的真实 KOOK 服务器",
        entry_url="https://www.kookapp.cn/app/channels/kasa",
    ),
)


def has_blocked_entry_text(value: str) -> bool:
    lowered = value.lower()
    return any(word.lower() in lowered for word in BLOCKED_ENTRY_WORDS)


def _strip_tags(value: str) -> str:
    value = re.sub(r"<script\b.*?</script>", " ", value, flags=re.I | re.S)
    value = re.sub(r"<style\b.*?</style>", " ", value, flags=re.I | re.S)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def _candidate_from_chunk(chunk: str, keyword: str) -> Optional[DiscoveryCandidate]:
    guild_match = re.search(r"/app/channels/([A-Za-z0-9_-]+)(?:/([A-Za-z0-9_-]+))?", chunk)
    if not guild_match:
        guild_match = re.search(r"(?:guild_id|guildId|guild-id)[\"'=:\s]+([A-Za-z0-9_-]+)", chunk)
    if not guild_match:
        return None

    guild_id = guild_match.group(1)
    entry_url = f"https://www.kookapp.cn/app/channels/{guild_id}"
    channel_id = guild_match.group(2) if guild_match.lastindex and len(guild_match.groups()) >= 2 else None
    if channel_id:
        entry_url = f"{entry_url}/{channel_id}"

    text = _strip_tags(chunk)
    if not text:
        text = guild_id
    name_match = re.search(r"(?:title|name|data-name)[\"'=:\s]+[\"']([^\"']+)", chunk)
    name = html.unescape(name_match.group(1)).strip() if name_match else text[:48]
    description = text[:180]
    skipped_reason = "疑似接待/客服/语音入口，已跳过" if has_blocked_entry_text(text) else ""
    matched_reason = f"名称或描述命中“{keyword}”" if keyword and keyword.lower() in text.lower() else "发现页候选"
    return DiscoveryCandidate(
        guild_id=guild_id,
        name=name or guild_id,
        description=description,
        entry_url=entry_url,
        matched_reason=matched_reason,
        skipped_reason=skipped_reason,
    )


def parse_discovery_candidates(html_text: str, keyword: str = "") -> list[DiscoveryCandidate]:
    normalized = unquote(html_text)
    chunks = re.split(r"(?=https://www\.kookapp\.cn/app/channels/|/app/channels/|data-guild|guild_id|guildId)", normalized)
    candidates: dict[str, DiscoveryCandidate] = {}
    for chunk in chunks:
        candidate = _candidate_from_chunk(chunk[:2500], keyword)
        if not candidate:
            continue
        if keyword:
            haystack = f"{candidate.name} {candidate.description}".lower()
            if keyword.lower() not in haystack and candidate.guild_id not in keyword:
                continue
        existing = candidates.get(candidate.guild_id)
        if existing is None or (existing.skipped_reason and not candidate.skipped_reason):
            candidates[candidate.guild_id] = candidate
    return list(candidates.values())


def fixture_discovery_candidates(keyword: str, *, refresh_seed: str = "") -> list[DiscoveryCandidate]:
    query = keyword.strip().lower()
    if not query:
        return []
    exact_matches = []
    for candidate in FIXTURE_CANDIDATES:
        haystack = f"{candidate.guild_id} {candidate.name} {candidate.description}".lower()
        if query in haystack:
            exact_matches.append(
                DiscoveryCandidate(
                    guild_id=candidate.guild_id,
                    name=candidate.name,
                    description=candidate.description,
                    entry_url=candidate.entry_url,
                    matched_reason=f"fixture 命中“{keyword}”（未实时联调）",
                )
            )

    result = list(exact_matches)
    exact_ids = {candidate.guild_id for candidate in exact_matches}
    for candidate in FIXTURE_CANDIDATES:
        if candidate.guild_id in exact_ids:
            continue
        result.append(
            DiscoveryCandidate(
                guild_id=candidate.guild_id,
                name=candidate.name,
                description=candidate.description,
                entry_url=candidate.entry_url,
                matched_reason=f"模拟候选（模糊扩展）：与“{keyword}”同类搜索结果",
            )
        )
    if refresh_seed and len(result) > 1:
        rng = random.Random(f"{query}:{refresh_seed}")
        rng.shuffle(result)
    return result


def filter_discovery_candidates(candidates: Iterable[DiscoveryCandidate], keyword: str) -> list[DiscoveryCandidate]:
    result = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate.guild_id in seen:
            continue
        seen.add(candidate.guild_id)
        if candidate.skipped_reason:
            result.append(candidate)
            continue
        haystack = f"{candidate.guild_id} {candidate.name} {candidate.description}".lower()
        is_fuzzy_fixture = "模糊扩展" in candidate.matched_reason
        if keyword and keyword.lower() not in haystack and not is_fuzzy_fixture:
            result.append(
                DiscoveryCandidate(
                    guild_id=candidate.guild_id,
                    name=candidate.name,
                    description=candidate.description,
                    entry_url=candidate.entry_url,
                    matched_reason=candidate.matched_reason,
                    skipped_reason=f"未命中关键词“{keyword}”",
                )
            )
            continue
        result.append(candidate)
    return result


def _first_text(item: dict, *keys: str) -> str:
    for key in keys:
        value = item.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def candidates_from_kook_guilds(guilds: Iterable[dict], keyword: str) -> list[DiscoveryCandidate]:
    candidates = []
    for guild in guilds:
        guild_id = _first_text(guild, "guild_id", "id", "server_id")
        if not guild_id:
            continue
        name = _first_text(guild, "name", "guild_name", "server_name") or guild_id
        description = _first_text(guild, "description", "desc", "summary", "topic")
        rare_id = _first_text(guild, "rare_id", "custom_id", "open_id")
        if rare_id and rare_id != guild_id:
            description = f"公开 ID：{rare_id}；{description}" if description else f"公开 ID：{rare_id}"
        entry_url = f"https://www.kookapp.cn/app/channels/{guild_id}"
        candidates.append(
            DiscoveryCandidate(
                guild_id=guild_id,
                name=name,
                description=description,
                entry_url=entry_url,
                matched_reason=f"KOOK 实时搜索命中“{keyword}”",
            )
        )
    return candidates


def discover_guild_candidates(
    keyword: str,
    *,
    html_text: str = "",
    limit: int = 10,
    refresh_seed: str = "",
) -> list[DiscoveryCandidate]:
    limit = max(1, min(int(limit), 20))
    parsed = parse_discovery_candidates(html_text, keyword) if html_text else []
    candidates = parsed or fixture_discovery_candidates(keyword, refresh_seed=refresh_seed)
    return filter_discovery_candidates(candidates, keyword)[:limit]
