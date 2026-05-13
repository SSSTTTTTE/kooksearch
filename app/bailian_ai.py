import base64
import json
import mimetypes
from pathlib import Path
from typing import Any, Iterable, Optional

import httpx


BAILIAN_COMPATIBLE_CHAT_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
AI_ANALYSIS_MODEL = "qwen3.5-omni-plus"
MAX_ANALYSIS_IMAGES = 10


class BailianAIError(Exception):
    def __init__(self, message: str, *, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _headers(api_key: str) -> dict[str, str]:
    cleaned = api_key.strip()
    if not cleaned:
        raise BailianAIError("请先输入百炼 API Key", status_code=400)
    return {
        "Authorization": f"Bearer {cleaned}",
        "Content-Type": "application/json",
    }


def _post_chat_completion(api_key: str, payload: dict[str, Any], *, timeout: float = 60.0) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(BAILIAN_COMPATIBLE_CHAT_URL, headers=_headers(api_key), json=payload)
    except httpx.RequestError as exc:
        raise BailianAIError(f"百炼接口连接失败：{exc.__class__.__name__}") from exc
    if response.status_code in (401, 403):
        raise BailianAIError("API Key 校验失败，请检查 Key 是否正确且模型已开通", status_code=401)
    if response.status_code >= 400:
        detail = ""
        try:
            body = response.json()
            detail = str(body.get("message") or body.get("error", {}).get("message") or "")
        except ValueError:
            detail = response.text[:200]
        message = f"百炼接口返回错误 {response.status_code}"
        if detail:
            message = f"{message}：{detail}"
        raise BailianAIError(message, status_code=502)
    try:
        return response.json()
    except ValueError as exc:
        raise BailianAIError("百炼接口返回了无法解析的响应") from exc


def validate_bailian_key(api_key: str) -> dict[str, str]:
    payload = {
        "model": AI_ANALYSIS_MODEL,
        "messages": [
            {
                "role": "user",
                "content": "请只回复 OK，用于 API Key 连通性校验。",
            }
        ],
        "max_tokens": 10,
        "temperature": 0,
    }
    _post_chat_completion(api_key, payload, timeout=30)
    return {"status": "active", "model": AI_ANALYSIS_MODEL}


def _image_data_url(path: Path, content_type: Optional[str] = None) -> str:
    mime = content_type or mimetypes.guess_type(path.name)[0] or "image/jpeg"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _analysis_instruction(user_prompt: str = "", idea_count: int = 5) -> str:
    extra = user_prompt.strip()
    extra_text = f"\n\n用户本次额外要求：\n{extra}" if extra else ""
    cleaned_idea_count = max(1, min(int(idea_count or 5), 10))
    return (
        "你是资深趣味单策划与陪玩产品分析师。你正在分析一组趣味单图片，目标不是泛泛总结，"
        "而是先逐张图片还原玩法，再基于玩法、价格、门槛、奖励、风险和视觉包装生成新的详尽玩法方案。\n\n"
        "必须严格按以下 Markdown 结构输出中文：\n"
        "# 趣味单 AI 分析报告\n"
        "## 图片 1｜玩法拆解\n"
        "对第 1 张图片单独分析，必须包含：识别到的游戏/场景、玩法名称、玩法目标、参与条件、"
        "任务流程、胜负/完成判定、价格或价格区间、奖励或惩罚、适合人群、视觉和文案特点、可借鉴点。\n"
        "如果价格看不清，要明确写“价格未能可靠识别”，不要编造。\n"
        "## 图片 2｜玩法拆解\n"
        "按同样结构继续。后续每张图都必须有独立章节，不要合并。\n"
        "## 横向归纳｜已有玩法规律\n"
        "归纳这些趣味单在玩法机制、价格设计、付费动机、情绪价值、风险控制、素材风格上的共同规律。\n"
        "## 新玩法方案｜可直接落地\n"
        f"生成 {cleaned_idea_count} 个新的趣味单玩法。每个玩法必须非常详尽，包含：玩法标题、核心卖点、适用游戏/场景、"
        "目标用户、详细规则、分阶段流程、计价建议、加价项、奖励/惩罚、所需素材、海报文案、客服解释话术、"
        "风控边界、可替换变量、为什么它比原玩法更有新鲜感。\n"
        "## 执行清单｜制作下一批趣味单\n"
        "列出落地制作清单，包含素材准备、海报版式、价格验证、上架测试、复盘指标。\n\n"
        "要求：不要输出问候语；不要只给抽象建议；不要照搬图片里的个人信息、联系方式或敏感内容；"
        "不确定的价格、数字、规则要标注不确定；新玩法必须足够细，可以直接交给运营执行；"
        "控制总长度，必须完整输出到“执行清单”结尾，不要在某个方案中途停止。"
        f"{extra_text}"
    )


def _build_analysis_payload(
    media_rows: Iterable[Any],
    user_prompt: str = "",
    *,
    idea_count: int = 5,
    max_output_tokens: int = 12000,
) -> tuple[dict[str, Any], int, bool]:
    selected = []
    for row in media_rows:
        path = Path(str(row["file_path"]))
        if not path.exists() or not path.is_file():
            continue
        if len(selected) >= MAX_ANALYSIS_IMAGES:
            raise BailianAIError(f"最多一次分析 {MAX_ANALYSIS_IMAGES} 张图片，请减少选择后重试", status_code=400)
        selected.append(row)
    if not selected:
        raise BailianAIError("选中的任务没有可分析的本地图片", status_code=400)

    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": _analysis_instruction(user_prompt, idea_count),
        }
    ]
    for index, row in enumerate(selected, start=1):
        title = str(row["title"] or row["file_name"] or f"图片 {index}")
        content.append({"type": "text", "text": f"图片 {index} 来源帖子：{title}"})
        content.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": _image_data_url(Path(str(row["file_path"])), row["content_type"]),
                },
            }
        )

    payload = {
        "model": AI_ANALYSIS_MODEL,
        "messages": [{"role": "user", "content": content}],
        "temperature": 0.75,
        "max_tokens": max(1000, min(int(max_output_tokens or 12000), 24000)),
    }
    return payload, len(selected), False


def analyze_fun_order_images(
    api_key: str,
    media_rows: Iterable[Any],
    user_prompt: str = "",
    *,
    idea_count: int = 5,
    max_output_tokens: int = 12000,
) -> dict[str, Any]:
    payload, image_count, truncated = _build_analysis_payload(
        media_rows,
        user_prompt,
        idea_count=idea_count,
        max_output_tokens=max_output_tokens,
    )
    data = _post_chat_completion(api_key, payload, timeout=180)
    try:
        text = str(data["choices"][0]["message"]["content"]).strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise BailianAIError("百炼接口响应中没有可用的分析结果") from exc
    return {
        "model": AI_ANALYSIS_MODEL,
        "image_count": image_count,
        "truncated": truncated,
        "analysis": text,
    }


def stream_fun_order_analysis(
    api_key: str,
    media_rows: Iterable[Any],
    user_prompt: str = "",
    *,
    idea_count: int = 5,
    max_output_tokens: int = 12000,
):
    payload, image_count, truncated = _build_analysis_payload(
        media_rows,
        user_prompt,
        idea_count=idea_count,
        max_output_tokens=max_output_tokens,
    )
    payload["stream"] = True
    yield {"type": "meta", "model": AI_ANALYSIS_MODEL, "image_count": image_count, "truncated": truncated}
    try:
        with httpx.Client(timeout=180) as client:
            with client.stream("POST", BAILIAN_COMPATIBLE_CHAT_URL, headers=_headers(api_key), json=payload) as response:
                if response.status_code in (401, 403):
                    raise BailianAIError("API Key 校验失败，请检查 Key 是否正确且模型已开通", status_code=401)
                if response.status_code >= 400:
                    detail = response.read().decode("utf-8", errors="ignore")[:300]
                    raise BailianAIError(f"百炼接口返回错误 {response.status_code}：{detail}")
                finish_reason = ""
                for line in response.iter_lines():
                    if not line:
                        continue
                    if not line.startswith("data:"):
                        continue
                    raw = line.removeprefix("data:").strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    finish_reason = choices[0].get("finish_reason") or finish_reason
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        yield {"type": "delta", "text": content}
        yield {"type": "done", "finish_reason": finish_reason}
    except httpx.RequestError as exc:
        raise BailianAIError(f"百炼接口连接失败：{exc.__class__.__name__}") from exc


def stream_followup_reply(api_key: str, context: str, question: str, user_prompt: str = ""):
    cleaned_question = question.strip()
    if not cleaned_question:
        raise BailianAIError("请输入追问内容", status_code=400)
    payload = {
        "model": AI_ANALYSIS_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是趣味单策划助手。请基于已有分析报告和用户原始提示继续回答，"
                    "回答要具体、可执行，必要时补充规则、价格、海报文案和风控建议。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"用户原始提示：{user_prompt.strip() or '无'}\n\n"
                    f"已有分析报告：\n{context[:12000]}\n\n"
                    f"用户追问：{cleaned_question}"
                ),
            },
        ],
        "temperature": 0.7,
        "max_tokens": 1800,
        "stream": True,
    }
    try:
        with httpx.Client(timeout=120) as client:
            with client.stream("POST", BAILIAN_COMPATIBLE_CHAT_URL, headers=_headers(api_key), json=payload) as response:
                if response.status_code in (401, 403):
                    raise BailianAIError("API Key 校验失败，请检查 Key 是否正确且模型已开通", status_code=401)
                if response.status_code >= 400:
                    detail = response.read().decode("utf-8", errors="ignore")[:300]
                    raise BailianAIError(f"百炼接口返回错误 {response.status_code}：{detail}")
                for line in response.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line.removeprefix("data:").strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    content = (choices[0].get("delta") or {}).get("content")
                    if isinstance(content, str) and content:
                        yield {"type": "delta", "text": content}
        yield {"type": "done"}
    except httpx.RequestError as exc:
        raise BailianAIError(f"百炼接口连接失败：{exc.__class__.__name__}") from exc
