"""定时任务主体：截图并把热力图主动推送到配置的目标会话。"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import nonebot
from nonebot import logger
from nonebot.adapters import Bot
from nonebot_plugin_saa import Image, MessageFactory, PlatformTarget

try:  # nonebot-plugin-send-anything-anywhere 的常量与工具模块
    from nonebot_plugin_saa.utils import SupportedPlatform, extract_adapter_type
except ImportError:  # pragma: no cover - 兼容上游模块调整
    SupportedPlatform = None  # type: ignore[assignment]
    extract_adapter_type = None  # type: ignore[assignment]

from .config import Config, resolve_timezone
from .holiday import is_stock_open_day
from .screenshot import capture_with_retries, cleanup_old_screenshots, save_screenshot

# SAA 只给部分适配器注册了 arg_dict 转换函数，Telegram / QQ 官方 / 飞书 这三个
# 适配器一个都没注册，因此 arg_dict 失败时要用下表兜底判断（键取自 SAA 的
# SupportedAdapters 枚举值，值取自 SupportedPlatform 枚举值）。
ADAPTER_PLATFORM_HINTS: dict[str, set[str]] = {
    "Telegram": {"Telegram Common", "Telegram Forum"},
    "QQ": {
        "QQ Group OpenID",
        "QQ Private OpenID",
        "QQ Guild Channel",
        "QQ Guild Direct",
    },
    "Feishu": {"Feishu Private", "Feishu Group"},
}


@dataclass(frozen=True)
class PushTarget:
    """一个推送目标，可选地绑定到指定的 Bot。"""

    target: PlatformTarget
    bot_id: str | None = None


def parse_targets(raw_targets: Sequence[dict[str, Any]]) -> list[PushTarget]:
    """把配置中的目标字典解析为推送目标，跳过无法解析的项。"""
    push_targets: list[PushTarget] = []

    for raw in raw_targets:
        if not isinstance(raw, dict):
            logger.error(f"推送目标必须是 JSON 对象，已跳过: {raw!r}")
            continue
        item = _normalize_platform_type(raw)
        try:
            target = PlatformTarget.deserialize(item)
        except Exception as exc:  # noqa: BLE001
            logger.error(f"无法解析推送目标 {item!r}: {exc}")
            continue
        push_target = PushTarget(target, _extract_bot_id(target, raw))
        if push_target not in push_targets:  # 去重，避免重复推送
            push_targets.append(push_target)

    return push_targets


def _normalize_platform_type(raw: dict[str, Any]) -> dict[str, Any]:
    """允许使用 qq_group 这类枚举成员名，代替 "QQ Group" 这类枚举值。"""
    platform_type = raw.get("platform_type")
    if SupportedPlatform is None or not isinstance(platform_type, str):
        return raw
    if platform_type in SupportedPlatform:
        return raw
    try:
        return {**raw, "platform_type": SupportedPlatform[platform_type]}
    except KeyError:
        return raw


def _extract_bot_id(target: PlatformTarget, raw: dict[str, Any]) -> str | None:
    """读取目标绑定的 Bot：优先用 SAA 自己的 bot_id 字段，其次用配置里额外的 bot_id。"""
    bot_id = getattr(target, "bot_id", None)
    if isinstance(bot_id, str) and bot_id:
        return bot_id
    configured = raw.get("bot_id")
    if isinstance(configured, str) and configured.strip():
        return configured.strip()
    return None


def _bot_can_send(bot: Bot, target: PlatformTarget) -> bool:
    """判断这个 Bot 的适配器能否把消息发送到该目标。"""
    try:
        target.arg_dict(bot)  # SAA 注册过转换函数时可以直接确定
    except RuntimeError:
        pass  # 该适配器没有注册转换函数，改用适配器提示表兜底
    except Exception:  # noqa: BLE001 - 适配器不受 SAA 支持，或参数不匹配
        return False
    else:
        return True

    if extract_adapter_type is None:
        return False
    try:
        adapter = extract_adapter_type(bot)
    except Exception:  # noqa: BLE001 - 该适配器不在 SAA 支持列表内
        return False
    platforms = ADAPTER_PLATFORM_HINTS.get(str(adapter))
    return platforms is not None and str(target.platform_type) in platforms


def select_bot(push_target: PushTarget) -> Bot | None:
    """为推送目标挑选一个可用的 Bot。"""
    target = push_target.target
    bots = nonebot.get_bots()
    if not bots:
        logger.error("当前没有已连接的 Bot，无法推送股票热力图。")
        return None

    if push_target.bot_id is not None:
        bot = bots.get(push_target.bot_id)
        if bot is None:
            logger.error(f"目标 {target!r} 指定的 Bot {push_target.bot_id} 未连接")
        return bot

    candidates = [
        bot
        for bot in sorted(bots.values(), key=lambda item: item.self_id)
        if _bot_can_send(bot, target)
    ]
    if not candidates:
        logger.error(f"没有可以发送到 {target!r} 的 Bot，请检查对应适配器是否已连接。")
        return None
    if len(candidates) > 1:
        logger.warning(
            f"有多个 Bot 可以发送到 {target!r}，本次使用 {candidates[0].self_id}；"
            "如需固定，可在该目标的配置里加上 bot_id。"
        )
    return candidates[0]


async def send_image(image_bytes: bytes, push_targets: Sequence[PushTarget]) -> int:
    """把图片发送到所有目标会话，返回成功的数量。

    这里发送图片字节而不是本地文件路径：OneBot 实现读不到本机文件
    （跨容器 / 权限不足）时，会把 file:// 形式的图片段当成纯文本发出去。
    """
    sent = 0
    message = MessageFactory(Image(image_bytes))

    for push_target in push_targets:
        bot = select_bot(push_target)
        if bot is None:
            continue
        try:
            await message.send_to(push_target.target, bot)
            sent += 1
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error(f"股票热力图发送到会话失败（{push_target.target!r}）: {exc}")

    return sent


async def run_push(config: Config, data_dir: Path) -> None:
    """定时任务入口：判断交易日后截图并推送。"""
    push_targets = parse_targets(config.stock_heatmap_targets)
    if not push_targets:
        logger.warning("股票热力图未配置 STOCK_HEATMAP_TARGETS，跳过本次定时任务。")
        return

    today: date = datetime.now(resolve_timezone(config.stock_heatmap_timezone)).date()
    if not await is_stock_open_day(
        today, data_url_template=config.stock_heatmap_holiday_data_url
    ):
        logger.info(f"{today.isoformat()} 不是股票开盘日，跳过股票热力图推送。")
        return

    if not config.stock_heatmap_screenshot_api_key.strip():
        logger.error(
            "股票热力图未配置 STOCK_HEATMAP_SCREENSHOT_API_KEY，跳过本次推送。"
        )
        return

    try:
        image_bytes = await capture_with_retries(config)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        # 继续往上抛的话，日志里只有 APScheduler 的堆栈，搜插件名搜不到。
        logger.error(f"股票热力图本次推送放弃：{exc}")
        return

    image_path = await save_screenshot(image_bytes, today, data_dir)
    sent = await send_image(image_bytes, push_targets)
    if sent:
        logger.info(f"股票热力图已发送到 {sent}/{len(push_targets)} 个会话。")
    else:
        logger.warning(
            f"股票热力图截图成功，但 {len(push_targets)} 个推送目标都没有收到，"
            "请检查对应适配器的 Bot 是否已连接。"
        )

    await cleanup_old_screenshots(
        data_dir, config.stock_heatmap_keep_days, keep=image_path
    )
