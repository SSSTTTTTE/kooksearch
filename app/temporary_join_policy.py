from __future__ import annotations

from dataclasses import dataclass


BLOCKED_CHANNEL_WORDS = ("客服", "接待", "24H接待", "接待大厅", "语音", "开麦", "麦克风")
DENIED_DIALOG_ACTIONS = ("否", "取消", "关闭")
ACCESS_STATUS_MESSAGES = {
    "preview_only": "当前账号仅可预览该服务器，未发现可读取的目标素材，系统未自动加入服务器。",
    "need_join": "目标频道或帖子需要加入服务器后才能访问；未勾选临时加入时已跳过。",
    "redirect_customer_service": "疑似进入客服、接待、语音或麦克风引导，系统已跳过。",
    "cleanup_required": "已抓取完成，但退出服务器失败，请手动检查 KOOK。",
    "unauthorized": "KOOK 登录态无效或已过期，请重新绑定。",
    "rate_limited": "KOOK API 限流，请稍后重试。",
}


@dataclass(frozen=True)
class TemporaryJoinDecision:
    allowed: bool
    reason: str = ""


def is_blocked_channel_name(name: str) -> bool:
    lowered = name.lower()
    return any(word.lower() in lowered for word in BLOCKED_CHANNEL_WORDS)


def can_enter_channel(name: str, channel_type: int | None = None) -> TemporaryJoinDecision:
    if channel_type not in (None, 4):
        return TemporaryJoinDecision(False, "非帖子频道禁止进入")
    if is_blocked_channel_name(name):
        return TemporaryJoinDecision(False, "接待、客服、语音或麦克风相关频道禁止进入")
    return TemporaryJoinDecision(True)


def browser_context_options() -> dict[str, object]:
    return {
        "permissions": [],
        "args": [
            "--deny-permission-prompts",
            "--disable-features=MediaStream",
            "--disable-features=AudioServiceOutOfProcess",
        ],
    }


def dialog_dismiss_action(message: str) -> str:
    return DENIED_DIALOG_ACTIONS[1] if any(word in message for word in ("进入", "频道", "语音", "开麦", "麦克风")) else DENIED_DIALOG_ACTIONS[2]


def access_status_message(status: str) -> str:
    return ACCESS_STATUS_MESSAGES.get(status, "")
