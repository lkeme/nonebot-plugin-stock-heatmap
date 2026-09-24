"""NoneBot2 股票热力图定时推送插件。"""

from nonebot import require

require("nonebot_plugin_localstore")
require("nonebot_plugin_saa")
require("nonebot_plugin_apscheduler")

try:
    # httpx 不是 nonebot2 的核心依赖（只在 httpx / all extra 里），缺了会直接
    # ModuleNotFoundError，这里提前给出可执行的提示。
    import httpx  # noqa: F401
except ImportError as exc:
    raise ImportError(
        "股票热力图需要 httpx（nonebot2 并不自带），请先执行：pip install httpx"
    ) from exc

import asyncio
from datetime import date, datetime

import nonebot_plugin_localstore as store
from nonebot import get_driver, get_plugin_config, logger, on_command
from nonebot.plugin import PluginMetadata, inherit_supported_adapters
from nonebot_plugin_apscheduler import scheduler
from nonebot_plugin_saa import Image, MessageFactory

from .config import Config, resolve_timezone
from .push import parse_targets, run_push
from .screenshot import capture_with_retries, cleanup_old_screenshots, save_screenshot

__plugin_meta__ = PluginMetadata(
    name="股票热力图",
    description="在中国股票有效开盘日定时截图并推送股票热力图",
    usage=(
        "发送【A股热力图】立即截图并发送到当前会话；\n"
        "定时推送目标通过 .env 中的 STOCK_HEATMAP_TARGETS 配置"
    ),
    type="application",
    # 若发布到 PyPI，请替换为自己的项目主页。
    homepage="https://github.com/wenyuanw/a-share-heatmap",
    config=Config,
    supported_adapters=inherit_supported_adapters("nonebot_plugin_saa"),
)

plugin_config = get_plugin_config(Config)
plugin_data_dir = store.get_plugin_data_dir()

JOB_ID = "nonebot_plugin_stock_heatmap:daily_capture"


def _now_date() -> date:
    return datetime.now(resolve_timezone(plugin_config.stock_heatmap_timezone)).date()


async def _register_scheduled_job() -> None:
    """驱动启动后注册定时任务；replace_existing 保证重载插件不会重复推送。"""
    _check_config()
    tz = resolve_timezone(plugin_config.stock_heatmap_timezone)
    scheduler.add_job(
        run_push,
        "cron",
        id=JOB_ID,
        hour=plugin_config.stock_heatmap_push_hour,
        minute=plugin_config.stock_heatmap_push_minute,
        timezone=tz,
        args=[plugin_config, plugin_data_dir],
        replace_existing=True,
        coalesce=True,
        misfire_grace_time=600,
    )
    logger.info(
        "股票热力图定时任务已注册："
        f"{plugin_config.stock_heatmap_push_hour:02d}:"
        f"{plugin_config.stock_heatmap_push_minute:02d}（"
        f"{plugin_config.stock_heatmap_timezone}），"
        f"共 {len(plugin_config.stock_heatmap_targets)} 个推送目标。"
    )


def _check_config() -> None:
    """启动时检查配置，让缺漏在第一次定时任务之前就暴露出来。"""
    if not plugin_config.stock_heatmap_targets:
        logger.warning(
            "股票热力图还没有配置推送目标，定时推送会被跳过；"
            "请在 .env 中配置 STOCK_HEATMAP_TARGETS。"
        )
    elif not parse_targets(plugin_config.stock_heatmap_targets):
        # 提前解析一次，格式写错的目标在启动时就会报出来，而不是等到 15:00。
        logger.error(
            "STOCK_HEATMAP_TARGETS 中没有任何一个目标解析成功，定时推送会被跳过；"
            "请对照上面的报错修正配置。"
        )
    if not plugin_config.stock_heatmap_screenshot_api_key.strip():
        logger.warning(
            "股票热力图还没有配置 STOCK_HEATMAP_SCREENSHOT_API_KEY，定时推送会被跳过。"
        )
    if "{year}" not in plugin_config.stock_heatmap_holiday_data_url:
        logger.error(
            "STOCK_HEATMAP_HOLIDAY_DATA_URL 缺少 {year} 占位符，交易日判断会失败并跳过推送。"
        )


get_driver().on_startup(_register_scheduled_job)


manual_push = on_command(
    "A股热力图",
    aliases={"a-share-heatmap"},
    priority=plugin_config.stock_heatmap_command_priority,
    block=True,
)


@manual_push.handle()
async def _handle_manual_push() -> None:
    """手动触发一次截图，仅发送到当前会话，不受交易日限制。"""
    if not plugin_config.stock_heatmap_allow_manual_command:
        await manual_push.finish(
            "手动推送已被 STOCK_HEATMAP_ALLOW_MANUAL_COMMAND 关闭。"
        )
    if not plugin_config.stock_heatmap_screenshot_api_key.strip():
        await manual_push.finish(
            "尚未配置 STOCK_HEATMAP_SCREENSHOT_API_KEY，无法调用截图服务。"
        )

    try:
        image_bytes = await capture_with_retries(plugin_config)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error(f"股票热力图手动截图失败: {exc}")
        await manual_push.finish(f"股票热力图截图失败：{exc}")
        return

    image_path = await save_screenshot(image_bytes, _now_date(), plugin_data_dir)
    # 只用手动命令的部署也要清理历史截图，不然数据目录会一直涨。
    await cleanup_old_screenshots(
        plugin_data_dir, plugin_config.stock_heatmap_keep_days, keep=image_path
    )
    # 直接发送图片字节：OneBot 实现读不到本机文件（跨容器 / 权限不足）时，
    # 会把 file:// 形式的图片段当成纯文本原样发出去。
    await MessageFactory(Image(image_bytes)).finish()
