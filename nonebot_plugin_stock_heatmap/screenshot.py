"""从热力图站点获取行情数据，并在本地绘制热力图图片。

站点自身只提供 JSON 数据接口（``/api/heatmap/treemap``），不提供可直接下载的
图片，因此插件拉取数据后用 Pillow 在本地复刻站点的 Treemap 布局与配色，
既不需要浏览器，也不依赖任何第三方截图服务。
"""

from __future__ import annotations

import asyncio
import json
import math
import time
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from nonebot import logger
from PIL import Image, ImageDraw, ImageFont

from .config import DEFAULT_TARGET_URL, Config

USER_AGENT = "nonebot-plugin-stock-heatmap/2.0"

# base64 编码后体积约为原图的 4/3，超过这个大小后不少 OneBot 实现会拒收图片。
MAX_IMAGE_BYTES = 4 * 1024 * 1024

# 复刻站点 classic 暗色主题的色阶（见 a-share-heatmap 的 heatmap-themes.ts）。
_FLAT = (72, 79, 92)
_POSITIVE_SOFT = (140, 72, 76)
_POSITIVE_STRONG = (255, 30, 34)
_NEGATIVE_SOFT = (40, 126, 76)
_NEGATIVE_STRONG = (26, 214, 66)

_BACKGROUND_TOP = (23, 27, 34)
_BACKGROUND_BOTTOM = (16, 20, 27)
_BOARD_BORDER = (50, 56, 66)
_TEXT = (240, 244, 250)

# 布局尺寸，尽量贴合站点的视觉效果。
_BOARD_HEADER_RATIO = 0.03
_BOARD_HEADER_MAX = 26
_BOARD_HEADER_MIN = 14
_BOARD_GAP = 2.0
_SUB_BOARD_GAP = 1.5
_STOCK_GAP = 0.6

# 个股文字的最小格子尺寸和字号区间，均以 1920 像素宽为基准；
# 渲染时会按实际宽度等比放大，保证高分辨率出图里的文字同样清晰。
_STOCK_TEXT_MIN_WIDTH = 20
_STOCK_TEXT_MIN_HEIGHT = 14
_STOCK_TEXT_MIN_SIZE = 7.0
_STOCK_TEXT_MAX_SIZE = 13.0

# 候选字体，按顺序取第一个存在的；Windows/macOS/Linux 常见路径都在里面。
_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


class HeatmapError(RuntimeError):
    """生成热力图失败；retryable 为 False 表示重试没有意义。"""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class HeatmapData:
    """treemap 接口返回的数据，字段与站点保持一致。"""

    market: str
    period: str
    updated_at: str
    stock_count: int
    board_count: int
    boards: list[dict[str, Any]]


# ---------------------------------------------------------------- 获取数据


def _validate_base_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HeatmapError(
            "STOCK_HEATMAP_TARGET_URL 必须是有效的 HTTP(S) 地址", retryable=False
        )
    return url.rstrip("/")


async def fetch_heatmap_data(config: Config) -> HeatmapData:
    """请求站点的行情接口，返回解析后的数据。"""
    base_url = _validate_base_url(
        config.stock_heatmap_target_url.strip() or DEFAULT_TARGET_URL
    )
    api_url = f"{base_url}/api/heatmap/treemap"
    params = {"market": config.stock_heatmap_market, "period": config.stock_heatmap_period}
    timeout = httpx.Timeout(config.stock_heatmap_timeout_ms / 1000)

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        response = await client.get(
            api_url, params=params, headers={"User-Agent": USER_AGENT}
        )

    if response.status_code == 400:
        # 参数写错（市场 / 周期不在枚举内）重试也没用。
        raise HeatmapError(
            f"行情接口拒绝了请求参数: {response.text[:200]}", retryable=False
        )
    if not 200 <= response.status_code < 300:
        retryable = response.status_code >= 500 or response.status_code in {408, 429}
        raise HeatmapError(
            f"行情接口返回 HTTP {response.status_code}: {response.text[:200]}",
            retryable=retryable,
        )

    try:
        payload: Any = response.json()
    except (json.JSONDecodeError, ValueError) as exc:
        raise HeatmapError(f"行情接口返回的不是合法 JSON: {exc}") from exc

    if not isinstance(payload, dict) or not isinstance(payload.get("nodes"), list):
        raise HeatmapError("行情接口返回的数据结构不符合预期", retryable=False)

    boards = [board for board in payload["nodes"] if isinstance(board, dict)]
    if not boards:
        raise HeatmapError("行情接口没有返回任何板块数据", retryable=False)

    return HeatmapData(
        market=str(payload.get("market") or config.stock_heatmap_market),
        period=str(payload.get("period") or config.stock_heatmap_period),
        updated_at=str(payload.get("updatedAt") or ""),
        stock_count=int(payload.get("stockCount") or 0),
        board_count=int(payload.get("boardCount") or len(boards)),
        boards=boards,
    )


# ---------------------------------------------------------------- 色彩


def _mix(start: tuple[int, int, int], end: tuple[int, int, int], t: float):
    return tuple(round(start[i] + (end[i] - start[i]) * t) for i in range(3))


def _darken(color: tuple[int, int, int], ratio: float):
    return tuple(round(value * (1 - ratio)) for value in color)


def heat_color(change_pct: float | None) -> tuple[int, int, int]:
    """按涨跌幅取色，与站点 classic 主题的 heatColorFromTheme 一致。"""
    if change_pct is None or abs(change_pct) < 0.1:
        return _FLAT
    amplitude = min(1.0, abs(change_pct) / 10)
    strength = amplitude**0.82
    if change_pct > 0:
        return _mix(_POSITIVE_SOFT, _POSITIVE_STRONG, strength)
    return _mix(_NEGATIVE_SOFT, _NEGATIVE_STRONG, strength)


# ---------------------------------------------------------------- 布局


def _prepare(items: list[dict[str, Any]], key: str = "value") -> list[dict[str, Any]]:
    """过滤掉没有規模的数据，并按面积从大到小排序（与站点一致）。"""
    usable = [item for item in items if _number(item.get(key)) > 0]
    usable.sort(key=lambda item: _number(item.get(key)), reverse=True)
    return usable


def _number(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return 0.0


def _balanced_split_index(items: list[dict[str, Any]]) -> int:
    """找面积最接近一半的切分点，让各个色块尽量方正。"""
    if len(items) <= 1:
        return len(items)
    total = sum(_number(item.get("value")) for item in items)
    target = total / 2
    cumulative = 0.0
    best_index = 1
    best_diff = math.inf
    for index in range(1, len(items)):
        cumulative += _number(items[index - 1].get("value"))
        diff = abs(target - cumulative)
        if diff < best_diff:
            best_diff = diff
            best_index = index
    return best_index


@dataclass(frozen=True)
class Rect:
    item: dict[str, Any]
    x: float
    y: float
    width: float
    height: float


def binary_treemap(
    items: list[dict[str, Any]], width: float, height: float, gap: float = 0.0
) -> list[Rect]:
    """二分 Treemap：每次沿长边切分，累加面积最接近一半的位置。"""
    result: list[Rect] = []
    _layout(items, 0.0, 0.0, width, height, gap, result)
    return result


def _layout(
    items: list[dict[str, Any]],
    x: float,
    y: float,
    width: float,
    height: float,
    gap: float,
    out: list[Rect],
) -> None:
    if not items or width <= 1 or height <= 1:
        return
    if len(items) == 1:
        inset = gap / 2
        out.append(
            Rect(
                items[0],
                x + inset,
                y + inset,
                max(0.0, width - gap),
                max(0.0, height - gap),
            )
        )
        return

    split = _balanced_split_index(items)
    first, second = items[:split], items[split:]
    total = sum(_number(item.get("value")) for item in items)
    if not first or not second or total <= 0:
        return

    ratio = sum(_number(item.get("value")) for item in first) / total
    if width >= height:
        first_width = width * ratio
        _layout(first, x, y, first_width, height, gap, out)
        _layout(second, x + first_width, y, width - first_width, height, gap, out)
    else:
        first_height = height * ratio
        _layout(first, x, y, width, first_height, gap, out)
        _layout(second, x, y + first_height, width, height - first_height, gap, out)


# ---------------------------------------------------------------- 绘制


class _Renderer:
    """持有画笔、字体缓存和尺寸换算，避免每画一个格子都重新加载字体。"""

    def __init__(self, width: int, height: int, font_path: str) -> None:
        self.width = width
        self.height = height
        # 所有字号和间隙都以 1920 像素宽为基准等比放大，这样输出分辨率
        # 翻倍时文字跟着翻倍，而不是变成一堆看不清的小字。
        self.scale = width / 1920
        self._font_path = font_path or _detect_font()
        self.image = Image.new("RGB", (width, height), _BACKGROUND_BOTTOM)
        self.draw = ImageDraw.Draw(self.image)
        self._fonts: dict[int, ImageFont.FreeTypeFont] = {}
        self._paint_background()

    def px(self, value: float, minimum: float = 1.0) -> float:
        """把 1920 基准的尺寸换算成当前分辨率的像素值。"""
        return max(minimum, value * self.scale)

    def _paint_background(self) -> None:
        for y in range(self.height):
            ratio = y / max(1, self.height - 1)
            self.draw.line(
                [(0, y), (self.width, y)], fill=_mix(_BACKGROUND_TOP, _BACKGROUND_BOTTOM, ratio)
            )

    def font(self, size: float) -> ImageFont.FreeTypeFont:
        pixel_size = max(6, int(round(size)))
        cached = self._fonts.get(pixel_size)
        if cached is None:
            try:
                cached = ImageFont.truetype(self._font_path, pixel_size)
            except OSError:
                cached = ImageFont.load_default()
            self._fonts[pixel_size] = cached
        return cached

    def rect(
        self, rect: Rect, fill: tuple[int, int, int], outline: tuple[int, int, int] | None = None
    ) -> None:
        left = int(round(rect.x))
        top = int(round(rect.y))
        right = int(round(rect.x + rect.width)) - 1
        bottom = int(round(rect.y + rect.height)) - 1
        if right < left or bottom < top:
            return
        self.draw.rectangle(
            [left, top, right, bottom],
            fill=fill,
            outline=outline,
            width=max(1, int(round(self.scale))),
        )

    def centered_text(
        self, center_x: float, top: float, text: str, size: float, fill=_TEXT
    ) -> None:
        font = self.font(size)
        text_width = self.draw.textlength(text, font=font)
        self.draw.text((center_x - text_width / 2, top), text, font=font, fill=fill)


def _detect_font() -> str:
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    logger.warning(
        "没有找到可用的中文字体，热力图里的文字可能显示为方框；"
        "请通过 STOCK_HEATMAP_FONT_PATH 指定字体文件，或安装 fonts-noto-cjk。"
    )
    return ""


def _weighted_average(children: list[dict[str, Any]]) -> float:
    total = sum(_number(child.get("value")) for child in children)
    if total <= 0:
        return 0.0
    return sum(_number(child.get("changePct")) * _number(child.get("value")) for child in children) / total


def _format_pct(change_pct: float | None) -> str:
    return f"{change_pct:+.2f}%" if change_pct is not None else ""


def render_heatmap(data: HeatmapData, config: Config) -> bytes:
    """把行情数据绘制成 PNG 图片，返回图片字节。"""
    boards = _prepare(data.boards)
    if not boards:
        raise HeatmapError("没有可绘制的板块数据", retryable=False)

    renderer = _Renderer(
        config.stock_heatmap_width, config.stock_heatmap_height, config.stock_heatmap_font_path
    )

    for board_rect in binary_treemap(
        boards, renderer.width, renderer.height, renderer.px(_BOARD_GAP)
    ):
        _draw_board(renderer, board_rect)

    buffer = BytesIO()
    # compress_level 9 比默认值多花一点 CPU，但能明显压小大尺寸纯色块的 PNG。
    renderer.image.save(buffer, format="PNG", optimize=True, compress_level=9)
    image_bytes = buffer.getvalue()
    if len(image_bytes) < 100:
        raise HeatmapError("生成的图片为空", retryable=False)
    return image_bytes


def _draw_board(renderer: _Renderer, board_rect: Rect) -> None:
    board = board_rect.item
    if board_rect.width < 4 or board_rect.height < 4:
        return

    stocks = _prepare(board.get("children") or [])
    if not stocks:
        return

    header = min(
        renderer.px(_BOARD_HEADER_MAX),
        max(
            renderer.px(_BOARD_HEADER_MIN),
            board_rect.height * _BOARD_HEADER_RATIO,
            board_rect.width / 24,
        ),
    )
    header = min(header, board_rect.height * 0.18)
    name = str(board.get("name") or "")
    renderer.rect(
        Rect(board, board_rect.x, board_rect.y, board_rect.width, header),
        _darken(heat_color(_weighted_average(stocks)), 0.08),
    )
    renderer.rect(board_rect, (0, 0, 0), _BOARD_BORDER)

    font_size = min(header * 0.62, board_rect.width / max(4, len(name) * 0.9))
    font_size = max(renderer.px(9), font_size)
    renderer.draw.text(
        (
            board_rect.x + renderer.px(5),
            board_rect.y + (header - font_size * 1.25) / 2,
        ),
        name,
        font=renderer.font(font_size),
        fill=_TEXT,
    )

    inner_y = board_rect.y + header
    inner_height = board_rect.height - header
    if inner_height < renderer.px(8):
        return

    # 先按二级板块分组，再在每个板块内画个股，和站点的层次一致。
    grouped: dict[str, list[dict[str, Any]]] = {}
    for stock in stocks:
        grouped.setdefault(str(stock.get("subBoardName") or "其他"), []).append(stock)
    sub_boards = [
        {"name": name_, "value": sum(_number(s.get("value")) for s in group), "children": group}
        for name_, group in grouped.items()
    ]

    for sub_rect in binary_treemap(
        _prepare(sub_boards),
        board_rect.width,
        inner_height,
        renderer.px(_SUB_BOARD_GAP),
    ):
        sub_rect = Rect(
            sub_rect.item,
            sub_rect.x + board_rect.x,
            sub_rect.y + inner_y,
            sub_rect.width,
            sub_rect.height,
        )
        _draw_sub_board(renderer, sub_rect)


def _draw_sub_board(renderer: _Renderer, sub_rect: Rect) -> None:
    stocks = _prepare(sub_rect.item.get("children") or [])
    if not stocks:
        return
    for stock_rect in binary_treemap(
        stocks, sub_rect.width, sub_rect.height, renderer.px(_STOCK_GAP)
    ):
        stock_rect = Rect(
            stock_rect.item,
            stock_rect.x + sub_rect.x,
            stock_rect.y + sub_rect.y,
            stock_rect.width,
            stock_rect.height,
        )
        _draw_stock(renderer, stock_rect)


def _draw_stock(renderer: _Renderer, stock_rect: Rect) -> None:
    stock = stock_rect.item
    if stock_rect.width < 1 or stock_rect.height < 1:
        return
    change_pct = stock.get("changePct")
    change_pct = _number(change_pct) if change_pct is not None else None
    renderer.rect(stock_rect, heat_color(change_pct))

    # 太小的格子放不下文字，纯色块即可。
    if stock_rect.width < renderer.px(_STOCK_TEXT_MIN_WIDTH) or stock_rect.height < renderer.px(
        _STOCK_TEXT_MIN_HEIGHT
    ):
        return

    name = str(stock.get("name") or "")
    pct_text = _format_pct(change_pct)
    # 字号同时受宽、高和面积约束：格子越小字越小，放不下就整段不画，
    # 避免相邻格子的文字互相压到对方区域。
    name_size = min(
        renderer.px(_STOCK_TEXT_MAX_SIZE),
        stock_rect.width / (len(name) + 1.2),
        stock_rect.height * 0.34,
        math.sqrt(stock_rect.width * stock_rect.height) * 0.2,
    )
    if name_size < renderer.px(_STOCK_TEXT_MIN_SIZE):
        return
    name_font = renderer.font(name_size)
    name_width = renderer.draw.textlength(name, font=name_font)
    if name_width > stock_rect.width - renderer.px(4):
        return

    has_pct = bool(pct_text) and stock_rect.height >= name_size * 2.6
    line_height = name_size * 1.3
    total_height = line_height * (2 if has_pct else 1)
    if total_height > stock_rect.height - renderer.px(2):
        # 高度不够就只画名称。
        has_pct = False
        total_height = line_height
    if total_height > stock_rect.height:
        return

    top = stock_rect.y + (stock_rect.height - total_height) / 2
    renderer.centered_text(
        stock_rect.x + stock_rect.width / 2, top + (line_height - name_size) / 2, name, name_size
    )

    if has_pct:
        pct_size = max(renderer.px(_STOCK_TEXT_MIN_SIZE) * 0.9, name_size * 0.85)
        pct_width = renderer.draw.textlength(pct_text, font=renderer.font(pct_size))
        if pct_width <= stock_rect.width - renderer.px(4):
            renderer.centered_text(
                stock_rect.x + stock_rect.width / 2,
                top + line_height + (line_height - pct_size) / 2,
                pct_text,
                pct_size,
            )


# ---------------------------------------------------------------- 对外入口


async def generate_heatmap(config: Config) -> bytes:
    """获取数据并绘制图片，一次尝试。"""
    data = await fetch_heatmap_data(config)
    # 绘制是 CPU 密集的，放到线程里避免阻塞事件循环。
    image_bytes = await asyncio.to_thread(render_heatmap, data, config)
    _warn_if_oversized(image_bytes)
    return image_bytes


async def generate_with_retries(config: Config) -> bytes:
    """按配置重试，全部失败时抛出最后一次的异常。"""
    attempts = config.stock_heatmap_retry_count
    interval = config.stock_heatmap_retry_interval
    last_error: Exception | None = None
    tried = 0

    for attempt in range(1, attempts + 1):
        tried = attempt
        try:
            return await generate_heatmap(config)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt >= attempts or not getattr(exc, "retryable", True):
                break
            logger.warning(
                f"股票热力图生成失败，将在 {interval} 秒后重试 "
                f"（{attempt}/{attempts}）: {exc}"
            )
            await asyncio.sleep(interval)

    raise HeatmapError(
        f"股票热力图生成失败（已尝试 {tried} 次）：{last_error}", retryable=False
    ) from last_error


def _warn_if_oversized(image_bytes: bytes) -> None:
    """图片太大时提前提示，避免推送阶段才因为实现端拒收而失败。"""
    if len(image_bytes) <= MAX_IMAGE_BYTES:
        return
    logger.warning(
        f"股票热力图本次图片 {len(image_bytes) / 1024 / 1024:.1f}MB，"
        "base64 编码发送后还会更大，部分 OneBot 实现会拒收；"
        "如发送失败可调小 STOCK_HEATMAP_WIDTH / STOCK_HEATMAP_HEIGHT。"
    )


async def save_screenshot(
    image_bytes: bytes, capture_date: date, data_dir: Path
) -> Path:
    """把图片原子写入数据目录并返回文件路径。"""
    await asyncio.to_thread(data_dir.mkdir, parents=True, exist_ok=True)
    image_path = data_dir / f"stock-heatmap-{capture_date.isoformat()}.png"
    temporary_path = image_path.with_suffix(".tmp")
    try:
        await asyncio.to_thread(temporary_path.write_bytes, image_bytes)
        await asyncio.to_thread(temporary_path.replace, image_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
    return image_path


async def cleanup_old_screenshots(
    data_dir: Path, keep_days: int, *, keep: Path | None = None
) -> None:
    """删除超过保留天数的历史图片，keep_days <= 0 时不做清理。"""
    if keep_days <= 0:
        return
    cutoff = time.time() - keep_days * 24 * 60 * 60
    removed = await asyncio.to_thread(_remove_expired, data_dir, cutoff, keep)
    if removed:
        logger.info(f"股票热力图已清理 {removed} 个超过 {keep_days} 天的历史图片。")


def _remove_expired(data_dir: Path, cutoff: float, keep: Path | None) -> int:
    if not data_dir.is_dir():
        return 0

    removed = 0
    # 同时清掉进程被强杀时留下的半成品 .tmp，否则它会一直躺在数据目录里。
    for pattern in ("stock-heatmap-*.png", "stock-heatmap-*.tmp"):
        for path in data_dir.glob(pattern):
            if keep is not None and path == keep:
                continue
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError as exc:
                logger.warning(f"清理历史图片 {path} 失败: {exc}")
    return removed
