"""调用第三方截图服务抓取网页截图，并把结果保存到插件数据目录。"""

from __future__ import annotations

import asyncio
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import httpx
from nonebot import logger

from .config import DEFAULT_SCREENSHOT_API_URL, DEFAULT_TARGET_URL, Config

USER_AGENT = "nonebot-plugin-stock-heatmap/1.0"

# base64 编码后体积约为原图的 4/3，超过这个大小后不少 OneBot 实现会拒收图片。
MAX_IMAGE_BYTES = 4 * 1024 * 1024


class ScreenshotError(RuntimeError):
    """截图失败；retryable 为 False 表示重试没有意义。"""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


async def capture_screenshot(config: Config) -> bytes:
    """调用一次截图接口，失败时抛出 ScreenshotError。"""
    api_key = config.stock_heatmap_screenshot_api_key.strip()
    if not api_key:
        raise ScreenshotError(
            "未配置 STOCK_HEATMAP_SCREENSHOT_API_KEY", retryable=False
        )

    api_url = (
        config.stock_heatmap_screenshot_api_url.strip() or DEFAULT_SCREENSHOT_API_URL
    )
    parsed_api_url = urlparse(api_url)
    if parsed_api_url.scheme not in {"http", "https"} or not parsed_api_url.netloc:
        raise ScreenshotError(
            "STOCK_HEATMAP_SCREENSHOT_API_URL 必须是有效的 HTTP(S) 地址",
            retryable=False,
        )

    target_url = config.stock_heatmap_target_url.strip() or DEFAULT_TARGET_URL
    parsed_target_url = urlparse(target_url)
    if (
        parsed_target_url.scheme not in {"http", "https"}
        or not parsed_target_url.netloc
    ):
        raise ScreenshotError(
            "STOCK_HEATMAP_TARGET_URL 必须是有效的 HTTP(S) 地址", retryable=False
        )

    browser_timeout = config.stock_heatmap_timeout_ms
    selector = config.stock_heatmap_selector.strip()
    params = {
        "api_key": api_key,
        "url": target_url,
        "width": str(config.stock_heatmap_width),
        "height": str(config.stock_heatmap_height),
        "scale": str(config.stock_heatmap_scale),
        "delay": str(config.stock_heatmap_delay_ms),
        "timeout": str(browser_timeout),
        # 指定选择器时是元素截图，整页参数会互相干扰，直接关掉。
        "full_page": (
            "false" if selector else str(config.stock_heatmap_full_page).lower()
        ),
        "format": "png",
        "response_type": "binary",
        "use_cache": "false",
    }
    if selector:
        params["selector"] = selector

    # 浏览器渲染超时之外，再留出延迟时间（页面加载后还要等 delay 才截图）和 30 秒用于上传图片。
    timeout = httpx.Timeout(
        (browser_timeout + config.stock_heatmap_delay_ms) / 1000 + 30
    )
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        response = await client.get(
            api_url, params=params, headers={"User-Agent": USER_AGENT}
        )

    content_type = response.headers.get("Content-Type", "")
    if not 200 <= response.status_code < 300:
        # 5xx / 408 / 429 可能是临时的，值得重试；其余 4xx 是请求本身的问题
        # （Key 无效、配额用尽、选择器没匹配到元素），重试只会白白消耗配额。
        retryable = response.status_code >= 500 or response.status_code in {408, 429}
        raise ScreenshotError(
            f"截图接口返回 HTTP {response.status_code}: {response.text[:300]}",
            retryable=retryable,
        )
    if "json" in content_type.lower():
        raise ScreenshotError(f"截图接口返回错误: {response.text[:300]}")

    image_bytes = response.content
    if len(image_bytes) < 100:
        raise ScreenshotError("截图接口返回的图片内容为空或过小")
    if image_bytes.lstrip()[:1] in {b"<", b"{", b"["}:
        # 有些网关会用 200 返回 HTML/JSON 错误页，避免这种内容被当图片推送出去。
        raise ScreenshotError(
            "截图接口返回的是文本内容: " + image_bytes[:200].decode(errors="replace")
        )
    return image_bytes


async def capture_with_retries(config: Config) -> bytes:
    """按配置重试截图，全部失败时抛出最后一次的异常。"""
    attempts = config.stock_heatmap_retry_count
    interval = config.stock_heatmap_retry_interval
    last_error: Exception | None = None

    for attempt in range(1, attempts + 1):
        try:
            image_bytes = await capture_screenshot(config)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt >= attempts or not getattr(exc, "retryable", True):
                break
            logger.warning(
                f"股票热力图截图失败，将在 {interval} 秒后重试 "
                f"（{attempt}/{attempts}）: {exc}"
            )
            await asyncio.sleep(interval)
        else:
            _warn_if_oversized(image_bytes)
            return image_bytes

    raise ScreenshotError(
        f"股票热力图截图失败，已尝试 {attempts} 次：{last_error}", retryable=False
    ) from last_error


def _warn_if_oversized(image_bytes: bytes) -> None:
    """图片太大时提前提示，避免推送阶段才因为实现端拒收而失败。"""
    if len(image_bytes) <= MAX_IMAGE_BYTES:
        return
    logger.warning(
        f"股票热力图本次截图 {len(image_bytes) / 1024 / 1024:.1f}MB，"
        "base64 编码发送后还会更大，部分 OneBot 实现会拒收；"
        "如发送失败可调小 STOCK_HEATMAP_WIDTH / STOCK_HEATMAP_HEIGHT / "
        "STOCK_HEATMAP_SCALE。"
    )


async def save_screenshot(
    image_bytes: bytes, capture_date: date, data_dir: Path
) -> Path:
    """把截图原子写入数据目录并返回文件路径。"""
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
    """删除超过保留天数的历史截图，keep_days <= 0 时不做清理。"""
    if keep_days <= 0:
        return
    cutoff = time.time() - keep_days * 24 * 60 * 60
    removed = await asyncio.to_thread(_remove_expired, data_dir, cutoff, keep)
    if removed:
        logger.info(f"股票热力图已清理 {removed} 个超过 {keep_days} 天的历史截图。")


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
                logger.warning(f"清理历史截图 {path} 失败: {exc}")
    return removed
