"""股票热力图插件配置项。"""

from __future__ import annotations

from datetime import timedelta, timezone, tzinfo
from functools import cache
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from nonebot import logger
from pydantic import BaseModel, Field

# 与 AstrBot 版保持一致的默认值。
DEFAULT_TARGET_URL = "https://dapan.app/"
DEFAULT_HOLIDAY_DATA_URL = (
    "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/{year}.json"
)

# 热力图参数取值范围。
CanvasSize = Annotated[int, Field(ge=320, le=8192)]
HttpTimeoutMs = Annotated[int, Field(ge=1000, le=300000)]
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
    stock_heatmap_target_url: str = Field(
        default=DEFAULT_TARGET_URL,
        description=(
            "热力图站点地址，插件会请求该站点的 /api/heatmap/treemap 接口取行情数据；"
            "自托管时改成自己的站点地址即可"
        ),
    )
    stock_heatmap_market: Literal[
        "all", "sse", "szse", "hs300", "zza50", "zza500", "main", "cyb", "kcb"
    ] = Field(default="all", description="市场范围：全部、沪市、深市、沪深300 等")
    stock_heatmap_period: Literal["day", "week", "month", "year"] = Field(
        default="day",
        description="涨跌周期：当日、近 5 日、近 20 日、今年以来",
    )
    stock_heatmap_width: CanvasSize = Field(
        default=3840,
        description=(
            "图片宽度（像素）。字号与间距按宽度等比缩放，宽度越大越清晰，"
            "小格子里能显示名称的股票也越多；1920 为站点默认视口"
        ),
    )
    stock_heatmap_height: CanvasSize = Field(
        default=2160, description="图片高度（像素），建议保持与宽度相同的 16:9 比例"
    )
    stock_heatmap_font_path: str = Field(
        default="",
        description=(
            "绘制中文使用的字体文件路径；留空时自动探测系统字体，"
            "Linux 服务器可安装 fonts-noto-cjk"
        ),
    )
    stock_heatmap_timeout_ms: HttpTimeoutMs = Field(
        default=60000, description="请求行情接口的超时（毫秒）"
    )
    stock_heatmap_retry_count: RetryCount = Field(
        default=3, description="获取数据失败后的最多尝试次数"
    )
    stock_heatmap_retry_interval: RetryIntervalSeconds = Field(
        default=60, description="两次尝试之间的间隔（秒）"
    )
    stock_heatmap_keep_days: KeepDays = Field(
        default=30, description="历史图片保留天数，0 表示不清理"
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
        description="是否允许用户通过【A股热力图】命令手动触发一次生成与推送",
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
