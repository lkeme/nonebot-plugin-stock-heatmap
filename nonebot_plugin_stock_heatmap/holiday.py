"""中国股票交易日判断，数据源为 holiday-cn 的年度数据。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from nonebot import logger

HOLIDAY_CACHE_TTL = timedelta(hours=6)
USER_AGENT = "nonebot-plugin-stock-heatmap/1.0"

# year -> (抓取时间, {日期: 是否休市})
_holiday_cache: dict[int, tuple[datetime, dict[str, bool]]] = {}


async def is_stock_open_day(day: date, *, data_url_template: str) -> bool:
    """根据 holiday-cn 数据判断交易日；周末即使补班也不算股票交易日。"""
    if day.weekday() >= 5:
        return False

    try:
        holiday_days = await _holiday_days(day.year, data_url_template)
    except Exception as exc:  # noqa: BLE001
        # 无法确认节假日时安全跳过，避免在法定休市日误发。
        logger.error(f"获取 {day.year} 年节假日数据失败，将跳过今日推送: {exc}")
        return False

    # 未出现在 holiday-cn 列表中的工作日视为正常开盘日。
    return not holiday_days.get(day.isoformat(), False)


async def _holiday_days(year: int, data_url_template: str) -> dict[str, bool]:
    cached = _holiday_cache.get(year)
    now = datetime.now(timezone.utc)
    if cached and now - cached[0] < HOLIDAY_CACHE_TTL:
        return cached[1]

    try:
        url = data_url_template.format(year=year)
    except (KeyError, ValueError) as exc:
        raise ValueError(
            "STOCK_HEATMAP_HOLIDAY_DATA_URL 必须包含 {year} 占位符"
        ) from exc

    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        response = await client.get(url, headers={"User-Agent": USER_AGENT})

    if response.status_code != 200:
        raise RuntimeError(
            f"节假日接口返回 HTTP {response.status_code}: {response.text[:200]}"
        )

    payload: Any = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("days"), list):
        raise TypeError("节假日接口返回的数据格式无效")

    result: dict[str, bool] = {}
    for item in payload["days"]:
        if not isinstance(item, dict):
            continue
        item_date = item.get("date")
        if not isinstance(item_date, str):
            continue
        is_off_day = item.get("isOffDay", False)
        if isinstance(is_off_day, str):
            is_off_day = is_off_day.strip().lower() == "true"
        result[item_date] = bool(is_off_day)

    _holiday_cache[year] = (now, result)
    return result
