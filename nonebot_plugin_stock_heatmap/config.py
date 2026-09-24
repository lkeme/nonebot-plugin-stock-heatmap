"""股票热力图插件配置项。"""

from __future__ import annotations

from datetime import timedelta, timezone, tzinfo
from functools import cache
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from nonebot import logger
from pydantic import BaseModel, Field

# 与 AstrBot 版保持一致的默认值。
DEFAULT_TARGET_URL = "https://map.wenyuanw.me/"
DEFAULT_SCREENSHOT_API_URL = "https://screen.redbin.cn/screenshot"
DEFAULT_HOLIDAY_DATA_URL = (
    "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/{year}.json"
)

# 截图服务对参数的取值范围限制。
ViewportSize = Annotated[int, Field(ge=1, le=4096)]
Scale = Annotated[int, Field(ge=1, le=3)]
DelayMs = Annotated[int, Field(ge=0, le=60000)]
BrowserTimeoutMs = Annotated[int, Field(ge=1000, le=120000)]
RetryCount = Annotated[int, Field(ge=1, le=10)]
RetryIntervalSeconds = Annotated[int, Field(ge=0, le=3600)]
KeepDays = Annotated[int, Field(ge=0, le=3650)]
Hour = Annotated[int, Field(ge=0, le=23)]
Minute = Annotated[int, Field(ge=0, le=59)]
Priority = Annotated[int, Field(ge=1)]

FALLBACK_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")


class Config(BaseModel):
    """对应 .env 中的 STOCK_HEATMAP_* 配置项。"""

    stock_heatmap_targets: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "接收推送的目标会话列表，元素为 nonebot-plugin-send-anything-anywhere "
            "的 Target 序列化结果（JSON 对象）"
        ),
    )
    stock_heatmap_screenshot_api_key: str = Field(
        default="",
        description="截图服务 API Key，在 screenshots.redbin.cn 控制台创建",
    )
    stock_heatmap_screenshot_api_url: str = Field(
        default=DEFAULT_SCREENSHOT_API_URL,
        description="截图服务接口地址",
    )
    stock_heatmap_target_url: str = Field(
        default=DEFAULT_TARGET_URL,
        description="待截图的网页地址",
    )
    stock_heatmap_width: ViewportSize = Field(default=1920, description="截图视口宽度")
    stock_heatmap_height: ViewportSize = Field(default=1080, description="截图视口高度")
    stock_heatmap_scale: Scale = Field(
        default=1,
        description=(
            "截图缩放倍数，1-3；调大是用更高分辨率渲染，热力图小方块更清晰，"
            "但图片体积（以及推送的 base64 体积）成倍增加"
        ),
    )
    stock_heatmap_delay_ms: DelayMs = Field(
        default=8000,
        description="页面加载完成后、截图前再等待的时间（毫秒）；数据量大的页面需要调大",
    )
    stock_heatmap_timeout_ms: BrowserTimeoutMs = Field(
        default=120000, description="截图服务的页面超时（毫秒）"
    )
    stock_heatmap_full_page: bool = Field(default=True, description="是否截取完整网页")
    stock_heatmap_selector: str = Field(
        default="",
        description=(
            "只截取匹配该 CSS 选择器的元素，例如 canvas；"
            "留空则按 STOCK_HEATMAP_FULL_PAGE 截取整个页面"
        ),
    )
    stock_heatmap_retry_count: RetryCount = Field(
        default=3, description="截图失败后的最多尝试次数"
    )
    stock_heatmap_retry_interval: RetryIntervalSeconds = Field(
        default=60, description="两次截图尝试之间的间隔（秒）"
    )
    stock_heatmap_keep_days: KeepDays = Field(
        default=30, description="历史截图保留天数，0 表示不清理"
    )
    stock_heatmap_push_hour: Hour = Field(
        default=15, description="定时推送的小时（24 小时制）"
    )
    stock_heatmap_push_minute: Minute = Field(default=0, description="定时推送的分钟")
    stock_heatmap_timezone: str = Field(
        default="Asia/Shanghai",
        description="定时推送与交易日判断使用的时区",
    )
    stock_heatmap_holiday_data_url: str = Field(
        default=DEFAULT_HOLIDAY_DATA_URL,
        description="法定节假日数据地址，必须保留 {year} 占位符",
    )
    stock_heatmap_allow_manual_command: bool = Field(
        default=True,
        description="是否允许用户通过【A股热力图】命令手动触发一次截图推送",
    )
    stock_heatmap_command_priority: Priority = Field(
        default=5, description="命令响应器的优先级"
    )


@cache
def resolve_timezone(name: str) -> tzinfo:
    """解析配置中的时区名；Windows 缺少 IANA 时区库时退回固定偏移。

    结果带缓存，避免每次调用都重复输出同一条回退警告。
    """
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        logger.warning(
            f"无法加载时区 {name!r}，将使用固定 UTC+8（北京时间）计算定时与交易日。"
            "如需完整时区支持可安装 tzdata：pip install tzdata"
        )
        return FALLBACK_TZ
