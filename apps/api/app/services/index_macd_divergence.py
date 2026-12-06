"""大盘指数多周期与分时 MACD 顶底背离确定性计算服务（`apps/api/app/services/index_macd_divergence.py`）。

严格遵循《大盘指数多周期与分时MACD顶底背离自动预警Skill技术方案》与工程铁律：
1. 仅聚焦 6 大核心大盘宽基指数：
   - 上证指数 `000001.SH` (`sh000001`, 东财 `1.000001`)
   - 创业板指 `399006.SZ` (`sz399006`, 东财 `0.399006`)
   - 科创50 `000688.SH` (`sh000688`, 东财 `1.000688`)
   - 深证成指 `399001.SZ` (`sz399001`, 东财 `0.399001`)
   - 沪深300 `000300.SH` (`sh000300`, 东财 `1.000300`)
   - 中证500 `000905.SH` (`sh000905`, 东财 `1.000905`)
2. 支持 6 大周期：`5m`, `15m`, `30m`, `60m`, `1d`, `1w`。
3. 内存级 TTL 缓存（分时 60 秒 TTL，日周线 300 秒 TTL，零磁盘落盘）。
4. 真实多源 K 线获取（腾讯 `ifzq.gtimg.cn` 主源 -> 东方财富 `push2his.eastmoney.com` -> 新浪财经 K 线备源）。
5. 严禁 Mock 兜底、严禁 `|| 0`、严禁假数据！算不出或接口未返回必须显 `"—"` 或 `None`。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import re
import threading
import time
from typing import Any

import httpx
from loguru import logger

from app.services.finance_data_client import (
    CORE_INDEX_META,
    CORE_INDEX_WHITELIST,
    resolve_core_index,
)
from app.services.td_sequential import (
    TD_RULE_VERSION,
    compact_td_result,
    compute_td_sequential,
    td_alert_events,
    td_summary,
)

from app.services.market_time import market_tz

_CN_TZ = market_tz("CN_A")

DEFAULT_THREE_INDICES: tuple[str, ...] = ("000001.SH", "399006.SZ", "000688.SH")
ALL_SIX_INDICES: tuple[str, ...] = (
    "000001.SH",
    "399006.SZ",
    "000688.SH",
    "399001.SZ",
    "000300.SH",
    "000905.SH",
)
# ── 周期分层（2026-12-06）────────────────────────────────────────────
# 告警 / Skill / 定时任务只扫这六个核心周期，范围一个都不扩大；
# 图表另有一批「只看图、不参与告警」的额外周期。
CORE_PERIODS: tuple[str, ...] = ("5m", "15m", "30m", "60m", "1d", "1w")
EXTRA_CHART_PERIODS: tuple[str, ...] = ("1m", "10m", "1M", "45d", "1q", "1y")
CHART_PERIODS: tuple[str, ...] = CORE_PERIODS + EXTRA_CHART_PERIODS
# 兼容旧名：扫描接口、Skill、定时任务引用的仍是六个核心周期
SUPPORTED_PERIODS: tuple[str, ...] = CORE_PERIODS

# 各数据源单次最多返回的根数（实测值，超过会被源直接判 param error）
PROVIDER_MAX_BARS: dict[str, int] = {
    "1m": 640,
    "5m": 640,
    "15m": 640,
    "30m": 640,
    "60m": 640,
    "1d": 2000,
    "1w": 2000,
    "1M": 500,
}

# 周期别名表（图表接口与扫描接口共用同一套归一规则）
# 注意：大小写敏感 —— "1M"（月线）与 "1m"（1 分钟）是两个不同周期。
PERIOD_ALIASES: dict[str, str] = {
    "5m": "5m", "m5": "5m", "5min": "5m", "5分钟": "5m",
    "15m": "15m", "m15": "15m", "15min": "15m", "15分钟": "15m",
    "30m": "30m", "m30": "30m", "30min": "30m", "30分钟": "30m",
    "60m": "60m", "m60": "60m", "1h": "60m", "60min": "60m", "60分钟": "60m",
    "1d": "1d", "day": "1d", "d": "1d", "daily": "1d", "日线": "1d",
    "1w": "1w", "week": "1w", "w": "1w", "weekly": "1w", "周线": "1w",
    # 图表额外周期
    "1m": "1m", "m1": "1m", "1min": "1m", "1分钟": "1m",
    "10m": "10m", "m10": "10m", "10min": "10m", "10分钟": "10m",
    "1M": "1M", "month": "1M", "monthly": "1M", "mon": "1M", "月线": "1M", "月": "1M",
    "45d": "45d", "45day": "45d", "45日": "45d", "45日线": "45d",
    "1q": "1q", "quarter": "1q", "quarterly": "1q", "季线": "1q", "季": "1q",
    "1y": "1y", "year": "1y", "yearly": "1y", "年线": "1y", "年": "1y",
}

# 图表接口 limit 边界（夹在 20..240，默认 120）
CHART_MIN_LIMIT = 20
CHART_MAX_LIMIT = 240
CHART_DEFAULT_LIMIT = 120

# 多周期包：小图根数边界（夹在 30..120，默认 60）
BUNDLE_MINI_MIN_LIMIT = 30
BUNDLE_MINI_MAX_LIMIT = 120
BUNDLE_MINI_DEFAULT_LIMIT = 60
# 多周期包内存缓存 TTL（秒）
BUNDLE_CACHE_TTL_SECONDS = 60

# 周期 → 大白话标签前缀（1w→周 + 顶/底 = 周顶 / 周底）
SIGNAL_PERIOD_TAG: dict[str, str] = {
    "1y": "年",
    "1q": "季",
    "45d": "45日",
    "1M": "月",
    "1w": "周",
    "1d": "日",
    "60m": "60分",
    "30m": "30分",
    "15m": "15分",
    "10m": "10分",
    "5m": "5分",
    "1m": "1分",
}

NEXT_GEAR_MAP: dict[str, str] = {
    "1m": "5m", "5m": "15m", "10m": "15m", "15m": "30m", "30m": "60m",
    "60m": "1d", "1d": "1w", "1w": "1M", "1M": "45d", "45d": "1q", "1q": "1y",
}

PERIOD_META: dict[str, dict[str, Any]] = {
    "5m": {
        "label": "5分钟",
        "tencent_param": "m5",
        "tencent_type": "mkline",
        "sina_scale": "5",
        "em_klt": "5",
        "ttl_seconds": 60,
        "expected_duration": "约 1~2 小时",
        "gear_order": 1,
    },
    "15m": {
        "label": "15分钟",
        "tencent_param": "m15",
        "tencent_type": "mkline",
        "sina_scale": "15",
        "em_klt": "15",
        "ttl_seconds": 60,
        "expected_duration": "约 1~2 个交易日",
        "gear_order": 2,
    },
    "30m": {
        "label": "30分钟",
        "tencent_param": "m30",
        "tencent_type": "mkline",
        "sina_scale": "30",
        "em_klt": "30",
        "ttl_seconds": 60,
        "expected_duration": "约 2~4 个交易日",
        "gear_order": 3,
    },
    "60m": {
        "label": "60分钟",
        "tencent_param": "m60",
        "tencent_type": "mkline",
        "sina_scale": "60",
        "em_klt": "60",
        "ttl_seconds": 60,
        "expected_duration": "约 3~7 个交易日",
        "gear_order": 4,
    },
    "1d": {
        "label": "日线",
        "tencent_param": "day",
        "tencent_type": "fqkline",
        "sina_scale": "240",
        "em_klt": "101",
        "ttl_seconds": 300,
        "expected_duration": "约 15~30 个交易日",
        "gear_order": 5,
    },
    "1w": {
        "label": "周线",
        "tencent_param": "week",
        "tencent_type": "fqkline",
        "sina_scale": "1200",
        "em_klt": "102",
        "ttl_seconds": 300,
        "expected_duration": "约 2~4 个月",
        "gear_order": 6,
    },
    # ── 以下为图表额外周期：只出图，不进告警 / Skill / 定时任务 ──
    "1m": {
        "label": "1分钟",
        "tencent_param": "m1",
        "tencent_type": "mkline",
        "sina_scale": None,  # 新浪不提供 1 分钟 K 线
        "em_klt": "1",
        "ttl_seconds": 30,
        "expected_duration": "约 15~30 分钟",
        "gear_order": 0,
        "chart_only": True,
        "synthetic": None,
    },
    "10m": {
        "label": "10分钟",
        "tencent_param": None,  # 免费源没有原生 10 分钟，用 5 分钟合成
        "tencent_type": None,
        "sina_scale": None,
        "em_klt": None,
        "ttl_seconds": 60,
        "expected_duration": "约 2~4 小时",
        "gear_order": 1.5,
        "chart_only": True,
        "synthetic": "5m",
        "resample": "count:2",
    },
    "1M": {
        "label": "月线",
        "tencent_param": "month",
        "tencent_type": "fqkline",
        "sina_scale": None,
        "em_klt": "103",
        "ttl_seconds": 300,
        "expected_duration": "约 1~2 个季度",
        "gear_order": 6.2,
        "chart_only": True,
        "synthetic": None,
        "synthetic_fallback": "1d",
    },
    "45d": {
        "label": "45日线",
        "tencent_param": None,
        "tencent_type": None,
        "sina_scale": None,
        "em_klt": None,
        "ttl_seconds": 300,
        "expected_duration": "约 6~12 个月",
        "gear_order": 6.4,
        "chart_only": True,
        "synthetic": "1d",
        "resample": "count:45",
    },
    "1q": {
        "label": "季线",
        "tencent_param": None,
        "tencent_type": None,
        "sina_scale": None,
        "em_klt": None,
        "ttl_seconds": 300,
        "expected_duration": "约 1~2 年",
        "gear_order": 6.6,
        "chart_only": True,
        # 用月线合成：OHLCV 的 max/min/sum 可结合，结果与「日线按自然季度合并」完全一致，
        # 而腾讯日线单次最多 2000 根（约 8 年），月线能拿到 1990 年至今的完整历史。
        "synthetic": "1M",
        "resample": "quarter",
        "synthetic_fallback": "1d",
    },
    "1y": {
        "label": "年线",
        "tencent_param": None,
        "tencent_type": None,
        "sina_scale": None,
        "em_klt": None,
        "ttl_seconds": 300,
        "expected_duration": "约 2~5 年",
        "gear_order": 6.8,
        "chart_only": True,
        "synthetic": "1M",
        "resample": "year",
        "synthetic_fallback": "1d",
    },
}

STATUS_LABELS: dict[str, str] = {
    "BULLISH_CONFIRMED": "🟢底背离金叉确认（下坡车踩住刹车并拐头向上）",
    "BULLISH_BREWING": "🟡底背离钝化孕育中（价格创新低但下跌动能减弱，等金叉确认）",
    "BEARISH_CONFIRMED": "🔴顶背离死叉确认（上坡车油门衰减并拐头向下）",
    "BEARISH_BREWING": "🟠顶背离钝化孕育中（价格创新高但上涨动能衰减，防冲高回落）",
    "NEUTRAL_BULL": "⚪正常多头运行（暂无顶底背离）",
    "NEUTRAL_BEAR": "⚪正常空头运行（暂无顶底背离）",
    "UNAVAILABLE": "—（当前周期数据源暂未返回，不作强行推断）",
}

FIB_WINDOWS: tuple[int, ...] = (5, 8, 13, 21, 34, 55, 89)

# 内存级 TTL 缓存：(symbol, period) -> (expire_monotonic, payload_dict)
_KLINE_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
# 多周期包缓存：(symbol, limit, mini_limit) -> (expire_monotonic, bundle_dict)
_BUNDLE_CACHE: dict[tuple[str, int, int], tuple[float, dict[str, Any]]] = {}
_CACHE_LOCK = threading.Lock()


def clear_index_kline_cache() -> None:
    """清理内存缓存（供单元测试或强制刷新使用）。"""
    with _CACHE_LOCK:
        _KLINE_CACHE.clear()
        _BUNDLE_CACHE.clear()


def _safe_float(v: Any) -> float | None:
    if v is None or v == "" or v == "—":
        return None
    try:
        f = float(v)
        if f != f:  # NaN
            return None
        return f
    except (ValueError, TypeError):
        return None


def _format_bar_time(raw_time: str) -> str:
    s = str(raw_time or "").strip()
    if len(s) == 12 and s.isdigit():
        return f"{s[0:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}"
    return s


# ── 自定义分钟周期（custom:<n>m，n=1~120）────────────────────────────
_CUSTOM_PERIOD_RE = re.compile(r"^custom:(\d{1,3})m$")
# 这些分钟数已有原生/固定周期键，自定义时直接复用，避免同一周期出现两个键
_NATIVE_MINUTE_PERIODS: dict[int, str] = {
    1: "1m", 5: "5m", 10: "10m", 15: "15m", 30: "30m", 60: "60m",
}


def _custom_expected_duration(n: int) -> str:
    if n <= 5:
        return "约 1~2 小时"
    if n <= 15:
        return "约 1~2 个交易日"
    if n <= 60:
        return "约 2~4 个交易日"
    return "约 1~2 周"


def _ensure_custom_period(minutes: int) -> str | None:
    """登记一个自定义分钟周期并返回标准键；越界返回 None。

    n 是 5 的倍数且 ≥5 时用 5 分钟合成，其余用 1 分钟合成（保留真实 OHLCV，不插值）。
    """
    if minutes < 1 or minutes > 120:
        return None
    native = _NATIVE_MINUTE_PERIODS.get(minutes)
    if native:
        return native
    key = f"custom:{minutes}m"
    if key in PERIOD_META:
        return key
    base = "5m" if (minutes >= 5 and minutes % 5 == 0) else "1m"
    per_bar = minutes // 5 if base == "5m" else minutes
    PERIOD_META[key] = {
        "label": f"{minutes}分钟",
        "tencent_param": None,
        "tencent_type": None,
        "sina_scale": None,
        "em_klt": None,
        "ttl_seconds": 30,
        "expected_duration": _custom_expected_duration(minutes),
        "gear_order": round(minutes / 15.0, 3),
        "chart_only": True,
        "synthetic": base,
        "resample": f"count:{per_bar}",
        "custom": True,
        "custom_minutes": minutes,
    }
    return key


# ── K 线合成（先合并 K 线，再在完整序列上算 MACD）────────────────────
def _bar_day(bar: dict[str, Any]) -> str:
    s = str(bar.get("time") or "").strip()
    return s[:10] if len(s) >= 10 else s


def _merge_bar_group(group: list[dict[str, Any]]) -> dict[str, Any]:
    """把一组 K 线合并成一根：开=第一根开，收=最后一根收，高=max，低=min，量=求和。

    成交量只要有一根缺失就整根返回 None —— 不做「已知部分求和」这种会缩水的假数字。
    """
    vols = [b.get("volume") for b in group]
    volume = None if any(v is None for v in vols) else round(float(sum(vols)), 2)
    return {
        "time": group[0].get("time"),
        "open": group[0].get("open"),
        "close": group[-1].get("close"),
        "high": round(max(float(b["high"]) for b in group), 2),
        "low": round(min(float(b["low"]) for b in group), 2),
        "volume": volume,
    }


def _resample_by_count(
    bars: list[dict[str, Any]], per_bar: int, reset_daily: bool
) -> list[dict[str, Any]]:
    """按「每 per_bar 根合成一根」合并。

    reset_daily=True 用于分钟周期：每个交易日重新计数，绝不把昨天最后一根
    和今天第一根并成一根。日线及以上的周期跨日连续计数。
    """
    if per_bar <= 1:
        return [dict(b) for b in bars]
    out: list[dict[str, Any]] = []
    buf: list[dict[str, Any]] = []
    cur_day: str | None = None

    def flush() -> None:
        nonlocal buf
        if buf:
            out.append(_merge_bar_group(buf))
            buf = []

    for b in bars:
        day = _bar_day(b)
        if reset_daily and day != cur_day:
            flush()
            cur_day = day
        buf.append(b)
        if len(buf) >= per_bar:
            flush()
    flush()
    return out


def _resample_by_calendar(bars: list[dict[str, Any]], rule: str) -> list[dict[str, Any]]:
    """按自然月 / 自然季度 / 自然年合并（季度=1-3、4-6、7-9、10-12 月）。"""
    out: list[dict[str, Any]] = []
    buf: list[dict[str, Any]] = []
    cur_key: tuple[int, ...] | None = None

    def key_of(t: str) -> tuple[int, ...] | None:
        day = str(t or "")[:10]
        parts = day.split("-")
        if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
            return None
        year, month = int(parts[0]), int(parts[1])
        if rule == "quarter":
            return (year, (month - 1) // 3)
        if rule == "month":
            return (year, month)
        return (year,)

    def flush() -> None:
        nonlocal buf
        if buf:
            out.append(_merge_bar_group(buf))
            buf = []

    for b in bars:
        k = key_of(str(b.get("time") or ""))
        if k is None:
            continue
        if k != cur_key:
            flush()
            cur_key = k
        buf.append(b)
    flush()
    return out


def resample_bars(bars: list[dict[str, Any]], period: str) -> list[dict[str, Any]]:
    """按周期元数据里的 resample 规则合并 K 线；原生周期原样返回。"""
    meta = PERIOD_META.get(period) or {}
    rule = meta.get("resample")
    if not rule or not bars:
        return [dict(b) for b in bars]
    if rule.startswith("count:"):
        try:
            per_bar = int(rule.split(":", 1)[1])
        except (TypeError, ValueError):
            return [dict(b) for b in bars]
        base = meta.get("synthetic")
        reset_daily = base in ("1m", "5m", "15m", "30m", "60m")
        return _resample_by_count(bars, per_bar, reset_daily)
    if rule in ("quarter", "year"):
        return _resample_by_calendar(bars, rule)
    return [dict(b) for b in bars]


def _synthetic_base_count(period: str, out_count: int) -> int:
    """为保证合成后有 out_count 根，需要向基周期要多少根（受数据源上限夹取）。"""
    meta = PERIOD_META.get(period) or {}
    base = meta.get("synthetic")
    ratio = 1
    rule = str(meta.get("resample") or "")
    if rule.startswith("count:"):
        try:
            ratio = max(1, int(rule.split(":", 1)[1]))
        except (TypeError, ValueError):
            ratio = 1
    elif rule == "quarter":
        ratio = 3
    elif rule == "year":
        ratio = 12
    want = max(35 * ratio, out_count * ratio + ratio * 2)
    cap = PROVIDER_MAX_BARS.get(str(base) or "", 2000)
    return max(35, min(cap, want))


def _signal_tag(period: str, kind: str) -> str:
    """信号带 / 报告用的带周期标签（顶 / 底 只用于主图）。"""
    meta = PERIOD_META.get(period) or {}
    if meta.get("custom") and meta.get("custom_minutes"):
        prefix = f"{int(meta['custom_minutes'])}分"
    else:
        prefix = SIGNAL_PERIOD_TAG.get(period, str(meta.get("label") or period))
    return prefix + ("顶" if kind == "top" else "底")


def available_periods_payload(extra: str | None = None) -> list[dict[str, Any]]:
    """周期栏用的清单：核心六周期 + 额外图表周期（+ 本次请求的自定义周期）。"""
    keys = list(CHART_PERIODS)
    if extra and extra not in keys:
        keys.append(extra)
    out: list[dict[str, Any]] = []
    for p in keys:
        meta = PERIOD_META.get(p) or {}
        out.append({
            "period": p,
            "label": meta.get("label") or p,
            "chart_only": bool(meta.get("chart_only")),
            "synthetic": meta.get("synthetic"),
            "gear_order": meta.get("gear_order"),
            "custom": bool(meta.get("custom")),
        })
    out.sort(key=lambda x: float(x.get("gear_order") or 0))
    return out


def _fetch_tencent_kline(index_meta: dict[str, str], period: str, count: int = 250) -> dict[str, Any] | None:
    """从腾讯财经 ifzq.gtimg.cn 获取真实指数分时/日周 K 线及实时点位快照。"""
    pmeta = PERIOD_META[period]
    if not pmeta.get("tencent_param") or not pmeta.get("tencent_type"):
        return None  # 合成周期没有腾讯原生参数
    count = max(35, min(int(count), PROVIDER_MAX_BARS.get(period, int(count))))
    vendor_sym = index_meta["vendor_symbol"]
    t_param = pmeta["tencent_param"]
    if pmeta["tencent_type"] == "mkline":
        url = f"https://ifzq.gtimg.cn/appstock/app/kline/mkline?param={vendor_sym},{t_param},,{count}"
    else:
        url = f"https://ifzq.gtimg.cn/appstock/app/fqkline/get?param={vendor_sym},{t_param},,,{count},"

    resp = httpx.get(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Hunter-Index-MACD-Sentinel/1.0)"},
        timeout=6.0,
    )
    resp.raise_for_status()
    payload = resp.json()
    sym_block = (payload.get("data") or {}).get(vendor_sym)
    if not isinstance(sym_block, dict):
        return None

    raw_bars = sym_block.get(t_param) or []
    bars: list[dict[str, Any]] = []
    for row in raw_bars:
        if not isinstance(row, list) or len(row) < 6:
            continue
        t_str = _format_bar_time(str(row[0]))
        o = _safe_float(row[1])
        c = _safe_float(row[2])
        h = _safe_float(row[3])
        l = _safe_float(row[4])
        vol = _safe_float(row[5])
        if c is None or o is None or h is None or l is None or c <= 0:
            continue
        bars.append({
            "time": t_str,
            "open": round(o, 2),
            "close": round(c, 2),
            "high": round(h, 2),
            "low": round(l, 2),
            "volume": round(vol, 2) if vol is not None else None,
        })

    if len(bars) < 35:
        return None

    qt_arr = (sym_block.get("qt") or {}).get(vendor_sym) or []
    quote_info: dict[str, Any] = {}
    if isinstance(qt_arr, list) and len(qt_arr) >= 35:
        quote_info = {
            "latest_price": _safe_float(qt_arr[3]),
            "prev_close": _safe_float(qt_arr[4]),
            "open": _safe_float(qt_arr[5]),
            "change": _safe_float(qt_arr[31]),
            "change_pct": _safe_float(qt_arr[32]),
            "high": _safe_float(qt_arr[33]),
            "low": _safe_float(qt_arr[34]),
            "quote_time": _format_bar_time(str(qt_arr[30])[:12]) if qt_arr[30] else bars[-1]["time"],
        }

    return {
        "source": "Tencent (ifzq.gtimg.cn)",
        "bars": bars,
        "quote": quote_info,
    }


def _fetch_eastmoney_kline(index_meta: dict[str, str], period: str, count: int = 250) -> dict[str, Any] | None:
    """备用源 1：东方财富 push2his.eastmoney.com 真实 K 线接口。"""
    pmeta = PERIOD_META[period]
    if not pmeta.get("em_klt"):
        return None  # 合成周期没有东财原生参数
    count = max(35, min(int(count), PROVIDER_MAX_BARS.get(period, int(count))))
    secid = index_meta["secid"]
    klt = pmeta["em_klt"]
    url = (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get"
        f"?secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
        "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
        f"&klt={klt}&fqt=1&end=20500101&lmt={count}"
    )
    resp = httpx.get(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Hunter-Index-MACD-Sentinel/1.0)"},
        timeout=6.0,
    )
    resp.raise_for_status()
    data = (resp.json() or {}).get("data") or {}
    klines = data.get("klines") or []
    bars: list[dict[str, Any]] = []
    for line in klines:
        parts = str(line).split(",")
        if len(parts) < 6:
            continue
        o = _safe_float(parts[1])
        c = _safe_float(parts[2])
        h = _safe_float(parts[3])
        l = _safe_float(parts[4])
        vol = _safe_float(parts[5])
        if c is None or o is None or h is None or l is None or c <= 0:
            continue
        bars.append({
            "time": parts[0].strip(),
            "open": round(o, 2),
            "close": round(c, 2),
            "high": round(h, 2),
            "low": round(l, 2),
            "volume": round(vol, 2) if vol is not None else None,
        })
    if len(bars) < 35:
        return None
    return {
        "source": "EastMoney (push2his.eastmoney.com)",
        "bars": bars,
        "quote": {},
    }


def _fetch_sina_kline(index_meta: dict[str, str], period: str, count: int = 250) -> dict[str, Any] | None:
    """备用源 2：新浪财经 CN_MarketDataService.getKLineData 接口。"""
    pmeta = PERIOD_META[period]
    scale = pmeta.get("sina_scale")
    if not scale:
        return None  # 新浪没有 1 分钟 / 月线
    count = max(35, min(int(count), PROVIDER_MAX_BARS.get(period, int(count))))
    vendor_sym = index_meta["vendor_symbol"]
    url = (
        "https://quotes.sina.cn/cn/api/jsonp_v2.php/var/CN_MarketDataService.getKLineData"
        f"?symbol={vendor_sym}&scale={scale}&ma=no&datalen={count}"
    )
    resp = httpx.get(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Hunter-Index-MACD-Sentinel/1.0)"},
        timeout=6.0,
    )
    resp.raise_for_status()
    txt = resp.text.strip()
    m = re.search(r"\((\[.*\])\)", txt, re.DOTALL)
    if not m:
        return None
    arr = json.loads(m.group(1))
    if not isinstance(arr, list):
        return None
    bars: list[dict[str, Any]] = []
    for item in arr:
        if not isinstance(item, dict):
            continue
        o = _safe_float(item.get("open"))
        c = _safe_float(item.get("close"))
        h = _safe_float(item.get("high"))
        l = _safe_float(item.get("low"))
        vol = _safe_float(item.get("volume"))
        if c is None or o is None or h is None or l is None or c <= 0:
            continue
        bars.append({
            "time": str(item.get("day") or "").strip(),
            "open": round(o, 2),
            "close": round(c, 2),
            "high": round(h, 2),
            "low": round(l, 2),
            "volume": round(vol, 2) if vol is not None else None,
        })
    if len(bars) < 35:
        return None
    return {
        "source": "Sina Finance (quotes.sina.cn)",
        "bars": bars,
        "quote": {},
    }


def _native_fetchers(period: str) -> tuple[Any, ...]:
    """原生周期的主备源顺序；1 分钟与月线新浪没有，只用腾讯 + 东财。"""
    if period in ("1m", "1M"):
        return (_fetch_tencent_kline, _fetch_eastmoney_kline)
    return (_fetch_tencent_kline, _fetch_eastmoney_kline, _fetch_sina_kline)


def _fetch_native_period(
    idx_meta: dict[str, str], period: str, count: int
) -> dict[str, Any] | None:
    """原生周期：按主备顺序拉取，单源失败自动换下一个。"""
    std_code = idx_meta["code"]
    result: dict[str, Any] | None = None
    for fn in _native_fetchers(period):
        try:
            res = fn(idx_meta, period, count=count)
            if res and res.get("bars") and len(res["bars"]) >= 35:
                result = res
                break
        except Exception as exc:
            logger.debug("[index_macd] {} fetch {} {} failed: {}", fn.__name__, std_code, period, exc)
    return result


def _fetch_synthetic_period(
    idx_meta: dict[str, str], period: str, count: int
) -> dict[str, Any] | None:
    """合成周期：先取基周期，再在**完整序列**上合并（MACD 由调用方在合并后计算）。"""
    meta = PERIOD_META.get(period) or {}
    base_period = meta.get("synthetic")
    if not base_period or base_period not in PERIOD_META:
        return None
    base_count = _synthetic_base_count(period, count)
    base = _fetch_native_period(idx_meta, str(base_period), base_count)
    source_label = str(meta.get("label") or period)
    base_label = str((PERIOD_META.get(str(base_period)) or {}).get("label") or base_period)

    if base and base.get("bars"):
        bars = resample_bars(base["bars"], period)
        if bars:
            return {
                "source": f"{base.get('source') or '—'} · {source_label}由{base_label}合成",
                "bars": bars,
                "quote": base.get("quote") or {},
                "synthetic_from": str(base_period),
            }

    # 月线原生失败时，用日线合成月线（只有约 8 年，但都是真实数据）；
    # 季线 / 年线再从这个日线合成的月线继续合并。
    fallback = meta.get("synthetic_fallback")
    if fallback and fallback != base_period and fallback in PERIOD_META:
        fb_meta = PERIOD_META[str(fallback)] or {}
        fb_fetchers = _native_fetchers(str(fallback))
        # 日线最多能拿到 2000 根（约 8 年），全要，能合成多少算多少
        fb_count = PROVIDER_MAX_BARS.get(str(fallback), 2000)
        fb: dict[str, Any] | None = None
        for fn in fb_fetchers:
            try:
                res = fn(idx_meta, str(fallback), count=fb_count)
                if res and res.get("bars") and len(res["bars"]) >= 35:
                    fb = res
                    break
            except Exception as exc:  # noqa: BLE001
                logger.debug("[index_macd] fallback {} {} failed: {}", fn.__name__, period, exc)
        if fb and fb.get("bars"):
            fb_label = str(fb_meta.get("label") or fallback)
            month_bars = _resample_by_calendar(fb["bars"], "month")
            bars = resample_bars(month_bars, period) if month_bars else []
            if bars:
                return {
                    "source": f"{fb.get('source') or '—'} · {source_label}由{fb_label}合成",
                    "bars": bars,
                    "quote": fb.get("quote") or {},
                    "synthetic_from": str(fallback),
                }
    return None


def fetch_index_period_klines(code: str, period: str, count: int = 250) -> dict[str, Any] | None:
    """带内存 TTL 缓存与多源主备自动切换的真实指数 K 线获取器。

    - 原生周期：腾讯 → 东财 → 新浪；
    - 合成周期：先取基周期完整序列，再合并 K 线（绝不先算 MACD 再合并）；
    - 1 分钟与自定义分钟周期只缓存 30 秒，避免把盘中数据冻住。
    """
    idx_meta = resolve_core_index(code)
    if not idx_meta:
        return None
    if period not in PERIOD_META:
        # 允许直接传 "custom:25m" 这类原始键：先归一（顺带登记元数据）
        normalized = normalize_single_period(period)
        if not normalized:
            return None
        period = normalized

    std_code = idx_meta["code"]
    cache_key = (std_code, period)
    now_mono = time.monotonic()

    with _CACHE_LOCK:
        cached = _KLINE_CACHE.get(cache_key)
        if cached and now_mono < cached[0]:
            return cached[1]

    meta = PERIOD_META[period]
    try:
        if meta.get("synthetic"):
            result = _fetch_synthetic_period(idx_meta, period, count)
        else:
            result = _fetch_native_period(idx_meta, period, count)
    except Exception as exc:  # noqa: BLE001 - 单源异常按「没拿到」处理，不编数据
        logger.warning("[index_macd] fetch {} {} failed: {}", std_code, period, exc)
        result = None

    if result and result.get("bars"):
        ttl = float(meta.get("ttl_seconds") or 60)
        if period == "1m" or meta.get("custom"):
            ttl = min(ttl, 30.0)
        with _CACHE_LOCK:
            _KLINE_CACHE[cache_key] = (now_mono + ttl, result)
    return result


def compute_macd_series(closes: list[float], fast: int = 12, slow: int = 26, signal: int = 9) -> dict[str, list[float]]:
    """纯 Python 精确计算 EMA12, EMA26, DIF, DEA, MACD_HIST = (DIF - DEA) * 2。"""
    if not closes:
        return {"ema12": [], "ema26": [], "dif": [], "dea": [], "macd_hist": []}

    alpha_fast = 2.0 / (fast + 1.0)
    alpha_slow = 2.0 / (slow + 1.0)
    alpha_sig = 2.0 / (signal + 1.0)

    ema12_list: list[float] = []
    ema26_list: list[float] = []
    dif_list: list[float] = []
    dea_list: list[float] = []
    hist_list: list[float] = []

    ema12 = float(closes[0])
    ema26 = float(closes[0])
    dea = 0.0

    for i, price in enumerate(closes):
        p = float(price)
        if i == 0:
            ema12 = p
            ema26 = p
            dif = 0.0
            dea = 0.0
        else:
            ema12 = p * alpha_fast + ema12 * (1.0 - alpha_fast)
            ema26 = p * alpha_slow + ema26 * (1.0 - alpha_slow)
            dif = ema12 - ema26
            dea = dif * alpha_sig + dea * (1.0 - alpha_sig)
        hist = (dif - dea) * 2.0
        ema12_list.append(ema12)
        ema26_list.append(ema26)
        dif_list.append(dif)
        dea_list.append(dea)
        hist_list.append(hist)

    return {
        "ema12": ema12_list,
        "ema26": ema26_list,
        "dif": dif_list,
        "dea": dea_list,
        "macd_hist": hist_list,
    }


def _find_local_troughs(bars: list[dict[str, Any]], difs: list[float], hists: list[float], start_idx: int, end_idx: int) -> list[dict[str, Any]]:
    """在 [start_idx, end_idx] 区间内寻找显著局部波谷点（含最右侧正在成型的波谷）。"""
    troughs: list[dict[str, Any]] = []
    n = len(bars)
    for i in range(max(2, start_idx), min(n - 2, end_idx - 1)):
        low_i = float(bars[i]["low"])
        close_i = float(bars[i]["close"])
        ref_i = min(low_i, close_i)
        left_min = min(min(float(bars[j]["low"]), float(bars[j]["close"])) for j in range(max(0, i - 2), i))
        right_min = min(min(float(bars[j]["low"]), float(bars[j]["close"])) for j in range(i + 1, min(n, i + 3)))
        if ref_i <= left_min and ref_i <= right_min:
            # 合并过近的相邻波谷（间隔 < 4 根 K 线保留更低者）
            item = {
                "idx": i,
                "time": bars[i]["time"],
                "price": round(close_i, 2),
                "low": round(low_i, 2),
                "ref_price": round(ref_i, 2),
                "dif": round(difs[i], 4),
                "hist": round(hists[i], 4),
                "min_hist_near": round(min(hists[max(0, i - 2):min(n, i + 3)]), 4),
            }
            if troughs and (i - troughs[-1]["idx"]) < 4:
                if item["ref_price"] <= troughs[-1]["ref_price"]:
                    troughs[-1] = item
            else:
                troughs.append(item)

    # 检查最近 3 根 K 线是否构成最新右侧低点 T2
    tail_start = max(start_idx, n - 4)
    tail_idx = min(range(tail_start, n), key=lambda k: min(float(bars[k]["low"]), float(bars[k]["close"])))
    tail_low = min(float(bars[tail_idx]["low"]), float(bars[tail_idx]["close"]))
    prev_window_min = min(
        min(float(bars[k]["low"]), float(bars[k]["close"]))
        for k in range(max(0, tail_idx - 3), tail_idx)
    ) if tail_idx >= 1 else tail_low
    if tail_low <= prev_window_min * 1.002:
        tail_item = {
            "idx": tail_idx,
            "time": bars[tail_idx]["time"],
            "price": round(float(bars[tail_idx]["close"]), 2),
            "low": round(float(bars[tail_idx]["low"]), 2),
            "ref_price": round(tail_low, 2),
            "dif": round(difs[tail_idx], 4),
            "hist": round(hists[tail_idx], 4),
            "min_hist_near": round(min(hists[max(0, tail_idx - 2):n]), 4),
        }
        if not troughs or (tail_idx - troughs[-1]["idx"]) >= 4:
            troughs.append(tail_item)
        elif tail_item["ref_price"] <= troughs[-1]["ref_price"]:
            troughs[-1] = tail_item

    return troughs


def _find_local_peaks(bars: list[dict[str, Any]], difs: list[float], hists: list[float], start_idx: int, end_idx: int) -> list[dict[str, Any]]:
    """在 [start_idx, end_idx] 区间内寻找显著局部波峰点（含最右侧正在成型的波峰）。"""
    peaks: list[dict[str, Any]] = []
    n = len(bars)
    for i in range(max(2, start_idx), min(n - 2, end_idx - 1)):
        high_i = float(bars[i]["high"])
        close_i = float(bars[i]["close"])
        ref_i = max(high_i, close_i)
        left_max = max(max(float(bars[j]["high"]), float(bars[j]["close"])) for j in range(max(0, i - 2), i))
        right_max = max(max(float(bars[j]["high"]), float(bars[j]["close"])) for j in range(i + 1, min(n, i + 3)))
        if ref_i >= left_max and ref_i >= right_max:
            item = {
                "idx": i,
                "time": bars[i]["time"],
                "price": round(close_i, 2),
                "high": round(high_i, 2),
                "ref_price": round(ref_i, 2),
                "dif": round(difs[i], 4),
                "hist": round(hists[i], 4),
                "max_hist_near": round(max(hists[max(0, i - 2):min(n, i + 3)]), 4),
            }
            if peaks and (i - peaks[-1]["idx"]) < 4:
                if item["ref_price"] >= peaks[-1]["ref_price"]:
                    peaks[-1] = item
            else:
                peaks.append(item)

    # 检查最近 3 根 K 线是否构成最新右侧高点 T2
    tail_start = max(start_idx, n - 4)
    tail_idx = max(range(tail_start, n), key=lambda k: max(float(bars[k]["high"]), float(bars[k]["close"])))
    tail_high = max(float(bars[tail_idx]["high"]), float(bars[tail_idx]["close"]))
    prev_window_max = max(
        max(float(bars[k]["high"]), float(bars[k]["close"]))
        for k in range(max(0, tail_idx - 3), tail_idx)
    ) if tail_idx >= 1 else tail_high
    if tail_high >= prev_window_max * 0.998:
        tail_item = {
            "idx": tail_idx,
            "time": bars[tail_idx]["time"],
            "price": round(float(bars[tail_idx]["close"]), 2),
            "high": round(float(bars[tail_idx]["high"]), 2),
            "ref_price": round(tail_high, 2),
            "dif": round(difs[tail_idx], 4),
            "hist": round(hists[tail_idx], 4),
            "max_hist_near": round(max(hists[max(0, tail_idx - 2):n]), 4),
        }
        if not peaks or (tail_idx - peaks[-1]["idx"]) >= 4:
            peaks.append(tail_item)
        elif tail_item["ref_price"] >= peaks[-1]["ref_price"]:
            peaks[-1] = tail_item

    return peaks


def _classify_cross_state(dif: float, dea: float, prev_dif: float, prev_dea: float) -> str:
    crossed_up = prev_dif <= prev_dea and dif > dea
    crossed_down = prev_dif >= prev_dea and dif < dea
    if crossed_up:
        return "水下金叉" if dif < 0 else "水上金叉"
    if crossed_down:
        return "高位死叉" if dif > 0 else "水下死叉"
    if dif >= dea:
        return "多头发散" if dif >= prev_dif else "多头收敛"
    return "空头发散" if dif <= prev_dif else "空头收敛"


def analyze_period_macd_divergence(bars: list[dict[str, Any]], period: str = "60m") -> dict[str, Any]:
    """对单一周期的 K 线序列执行确定性 MACD 与顶底背离计算。"""
    pmeta = PERIOD_META.get(period, PERIOD_META["60m"])
    expected_duration = pmeta["expected_duration"]

    if not bars or len(bars) < 35:
        insufficient = bool(bars)
        return {
            "period": period,
            "period_label": pmeta["label"],
            "close": None,
            "dif": None,
            "dea": None,
            "macd_hist": None,
            "status": "UNAVAILABLE",
            "status_label": (
                "—（样本不足 35 根，暂不判定，不猜方向）"
                if insufficient
                else STATUS_LABELS["UNAVAILABLE"]
            ),
            "reason": "insufficient_samples" if insufficient else "no_data",
            "bar_count": len(bars) if bars else 0,
            "p1_price": None,
            "p1_time": "—",
            "p1_dif": None,
            "p2_price": None,
            "p2_time": "—",
            "p2_dif": None,
            "hist_shrink_pct": None,
            "cross_state": "—",
            "expected_duration": expected_duration,
            "invalidation_price": None,
            "bar_time": "—",
        }

    closes = [float(b["close"]) for b in bars]
    macd_data = compute_macd_series(closes)
    difs = macd_data["dif"]
    deas = macd_data["dea"]
    hists = macd_data["macd_hist"]

    n = len(bars)
    latest_close = round(closes[-1], 2)
    latest_dif = round(difs[-1], 4)
    latest_dea = round(deas[-1], 4)
    latest_hist = round(hists[-1], 4)
    prev_dif = difs[-2] if n >= 2 else difs[-1]
    prev_dea = deas[-2] if n >= 2 else deas[-1]
    prev_hist = hists[-2] if n >= 2 else hists[-1]

    cross_state = _classify_cross_state(latest_dif, latest_dea, prev_dif, prev_dea)

    lookback = min(90, n)
    start_idx = n - lookback

    troughs = _find_local_troughs(bars, difs, hists, start_idx, n)
    peaks = _find_local_peaks(bars, difs, hists, start_idx, n)

    # 检测底背离候选（T2 在最近 18 根 K 线内）
    bull_candidate: dict[str, Any] | None = None
    if len(troughs) >= 2:
        for idx_t2 in range(len(troughs) - 1, 0, -1):
            t2 = troughs[idx_t2]
            if (n - 1 - t2["idx"]) > 18:
                continue
            for idx_t1 in range(idx_t2 - 1, -1, -1):
                t1 = troughs[idx_t1]
                gap = t2["idx"] - t1["idx"]
                if gap < 5 or gap > 75:
                    continue
                # 价格重心创新低或双底持平（P2 <= P1 * 1.003），同时 DIF2 > DIF1
                price_lower = (t2["ref_price"] <= t1["ref_price"] * 1.003) or (t2["price"] <= t1["price"] * 1.003)
                dif_higher = t2["dif"] > t1["dif"]
                hist_shrink_pct = None
                if t1["min_hist_near"] < 0:
                    shrink = (abs(t1["min_hist_near"]) - abs(t2["min_hist_near"])) / max(abs(t1["min_hist_near"]), 1e-6)
                    hist_shrink_pct = round(shrink * 100.0, 1)
                if price_lower and dif_higher:
                    bull_candidate = {
                        "t1": t1,
                        "t2": t2,
                        "hist_shrink_pct": hist_shrink_pct,
                    }
                    break
            if bull_candidate:
                break

    # 检测顶背离候选（T2 在最近 18 根 K 线内）
    bear_candidate: dict[str, Any] | None = None
    if len(peaks) >= 2:
        for idx_p2 in range(len(peaks) - 1, 0, -1):
            p2 = peaks[idx_p2]
            if (n - 1 - p2["idx"]) > 18:
                continue
            for idx_p1 in range(idx_p2 - 1, -1, -1):
                p1 = peaks[idx_p1]
                gap = p2["idx"] - p1["idx"]
                if gap < 5 or gap > 75:
                    continue
                # 价格重心创新高或双顶持平（P2 >= P1 * 0.997），同时 DIF2 < DIF1
                price_higher = (p2["ref_price"] >= p1["ref_price"] * 0.997) or (p2["price"] >= p1["price"] * 0.997)
                dif_lower = p2["dif"] < p1["dif"]
                hist_shrink_pct = None
                if p1["max_hist_near"] > 0:
                    shrink = (p1["max_hist_near"] - max(0.0, p2["max_hist_near"])) / max(p1["max_hist_near"], 1e-6)
                    hist_shrink_pct = round(shrink * 100.0, 1)
                if price_higher and dif_lower:
                    bear_candidate = {
                        "p1": p1,
                        "p2": p2,
                        "hist_shrink_pct": hist_shrink_pct,
                    }
                    break
            if bear_candidate:
                break

    # 若同时存在候选，取离当前 K 线更近的极值结构
    chosen_type: str | None = None
    if bull_candidate and bear_candidate:
        chosen_type = "BULL" if bull_candidate["t2"]["idx"] >= bear_candidate["p2"]["idx"] else "BEAR"
    elif bull_candidate:
        chosen_type = "BULL"
    elif bear_candidate:
        chosen_type = "BEAR"

    status = "NEUTRAL_BULL" if latest_dif >= latest_dea else "NEUTRAL_BEAR"
    p1_price: float | None = None
    p1_time = "—"
    p1_dif: float | None = None
    p2_price: float | None = None
    p2_time = "—"
    p2_dif: float | None = None
    hist_shrink_pct: float | None = None
    invalidation_price: float | None = None

    if chosen_type == "BULL" and bull_candidate:
        t1 = bull_candidate["t1"]
        t2 = bull_candidate["t2"]
        p1_price, p1_time, p1_dif = t1["price"], t1["time"], round(t1["dif"], 3)
        p2_price, p2_time, p2_dif = t2["price"], t2["time"], round(t2["dif"], 3)
        hist_shrink_pct = bull_candidate["hist_shrink_pct"]
        # 是否已出现红柱 / 金叉 / DIF 拐头向上
        turned_up = (latest_hist > 0) or (latest_dif > latest_dea) or (latest_dif > prev_dif and latest_hist > prev_hist)
        status = "BULLISH_CONFIRMED" if turned_up else "BULLISH_BREWING"
        invalidation_price = round(min(t1["low"], t2["low"]) * 0.995, 2)
    elif chosen_type == "BEAR" and bear_candidate:
        p1 = bear_candidate["p1"]
        p2 = bear_candidate["p2"]
        p1_price, p1_time, p1_dif = p1["price"], p1["time"], round(p1["dif"], 3)
        p2_price, p2_time, p2_dif = p2["price"], p2["time"], round(p2["dif"], 3)
        hist_shrink_pct = bear_candidate["hist_shrink_pct"]
        # 是否已出现死叉 / 绿柱 / DIF 拐头向下
        turned_down = (latest_hist < 0) or (latest_dif < latest_dea) or (latest_dif < prev_dif and latest_hist < prev_hist)
        status = "BEARISH_CONFIRMED" if turned_down else "BEARISH_BREWING"
        invalidation_price = round(max(p1["high"], p2["high"]) * 1.005, 2)
    else:
        # 即使未触发背离，也填入最近两个显著同向波段极值供对比，并计算客观防守观察位
        if latest_dif >= latest_dea and len(troughs) >= 2:
            t1, t2 = troughs[-2], troughs[-1]
            p1_price, p1_time, p1_dif = t1["price"], t1["time"], round(t1["dif"], 3)
            p2_price, p2_time, p2_dif = t2["price"], t2["time"], round(t2["dif"], 3)
            invalidation_price = round(t2["low"] * 0.995, 2)
        elif len(peaks) >= 2:
            p1, p2 = peaks[-2], peaks[-1]
            p1_price, p1_time, p1_dif = p1["price"], p1["time"], round(p1["dif"], 3)
            p2_price, p2_time, p2_dif = p2["price"], p2["time"], round(p2["dif"], 3)
            invalidation_price = round(p2["high"] * 1.005, 2)
        elif troughs:
            invalidation_price = round(troughs[-1]["low"] * 0.995, 2)

    return {
        "period": period,
        "period_label": pmeta["label"],
        "close": latest_close,
        "dif": round(latest_dif, 3),
        "dea": round(latest_dea, 3),
        "macd_hist": round(latest_hist, 3),
        "status": status,
        "status_label": STATUS_LABELS[status],
        "p1_price": p1_price,
        "p1_time": p1_time,
        "p1_dif": p1_dif,
        "p2_price": p2_price,
        "p2_time": p2_time,
        "p2_dif": p2_dif,
        "hist_shrink_pct": hist_shrink_pct,
        "cross_state": cross_state,
        "expected_duration": expected_duration,
        "invalidation_price": invalidation_price,
        "bar_time": bars[-1]["time"],
    }


def compute_daily_confluence(daily_bars: list[dict[str, Any]], period_results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """基于日线近 60~120 日真实数据计算三大共振验证维度：黄金分割空间锚点、斐波那契时间窗、量比与左右侧仓位上限。"""
    if not daily_bars or len(daily_bars) < 20:
        return {
            "fibonacci_retracement": {
                "swing_high": None,
                "swing_high_date": "—",
                "swing_low": None,
                "swing_low_date": "—",
                "fib_0382": None,
                "fib_0500": None,
                "fib_0618": None,
                "nearest_level_name": "—",
                "nearest_level_price": None,
                "deviation_pct": None,
                "space_verdict": "—（日线数据暂缺）",
            },
            "fibonacci_time_window": {
                "anchor_type": "—",
                "anchor_date": "—",
                "anchor_price": None,
                "bars_elapsed": None,
                "nearest_fib_window": None,
                "window_distance": None,
                "hit_window": False,
                "kline_pattern": "—",
                "time_verdict": "—（日线数据暂缺）",
            },
            "volume_and_side": {
                "latest_volume": None,
                "avg5_volume": None,
                "volume_ratio": None,
                "trading_side": "—",
                "position_cap": "—",
                "action_guide": "—（量能数据暂缺）",
            },
        }

    window = daily_bars[-90:] if len(daily_bars) >= 90 else daily_bars
    n_win = len(window)
    high_idx = max(range(n_win), key=lambda i: float(window[i]["high"]))
    low_idx = min(range(n_win), key=lambda i: float(window[i]["low"]))

    swing_high = round(float(window[high_idx]["high"]), 2)
    swing_high_date = window[high_idx]["time"]
    swing_low = round(float(window[low_idx]["low"]), 2)
    swing_low_date = window[low_idx]["time"]
    span = max(swing_high - swing_low, 0.01)

    # 黄金分割回撤位（从波段高点向低点回撤 0.382 / 0.500 / 0.618）
    fib_0382 = round(swing_high - span * 0.382, 2)
    fib_0500 = round(swing_high - span * 0.500, 2)
    fib_0618 = round(swing_high - span * 0.618, 2)

    latest_close = float(window[-1]["close"])
    levels = [
        ("0.382黄金分割位", fib_0382),
        ("0.500黄金分割位", fib_0500),
        ("0.618黄金分割位", fib_0618),
        ("前波段高点阻力位", swing_high),
        ("前波段低点支撑位", swing_low),
    ]
    nearest_name, nearest_price = min(levels, key=lambda kv: abs(latest_close - kv[1]))
    deviation_pct = round((latest_close - nearest_price) / max(nearest_price, 1e-6) * 100.0, 2)

    if abs(deviation_pct) <= 1.2:
        space_verdict = f"🟢空间共振到位（紧贴 {nearest_name} {nearest_price}，偏离仅 {deviation_pct:+.2f}%）"
    elif abs(deviation_pct) <= 3.0:
        space_verdict = f"🟡临近黄金分割关键区（距 {nearest_name} {nearest_price} 偏离 {deviation_pct:+.2f}%）"
    else:
        space_verdict = f"⚪处于波段区间运行（最近参考锚点 {nearest_name} {nearest_price}，偏离 {deviation_pct:+.2f}%）"

    # 斐波那契变盘时间窗：以离当前更近的显著波段极值（或最近一次转折极值）为起点计算已运行交易日数
    sub_win = window[-60:] if len(window) >= 60 else window
    m_win = len(sub_win)
    sub_high_idx = max(range(m_win), key=lambda i: float(sub_win[i]["high"]))
    sub_low_idx = min(range(m_win), key=lambda i: float(sub_win[i]["low"]))

    # 选择已完成一段趋势的极值锚点（若最新在冲高则看距前低运行天数；若在回调则看距前高运行天数）
    if sub_high_idx < sub_low_idx and (m_win - 1 - sub_low_idx) >= 3:
        anchor_idx = sub_low_idx
        anchor_type = "近期波段低点"
        anchor_price = round(float(sub_win[sub_low_idx]["low"]), 2)
    elif sub_low_idx < sub_high_idx and (m_win - 1 - sub_high_idx) >= 3:
        anchor_idx = sub_high_idx
        anchor_type = "近期波段高点"
        anchor_price = round(float(sub_win[sub_high_idx]["high"]), 2)
    else:
        # 若当前就是极值，则看前一个反向极值到当前的运行交易日数
        if sub_high_idx >= sub_low_idx:
            anchor_idx = sub_low_idx
            anchor_type = "前波段起涨低点"
            anchor_price = round(float(sub_win[sub_low_idx]["low"]), 2)
        else:
            anchor_idx = sub_high_idx
            anchor_type = "前波段起跌高点"
            anchor_price = round(float(sub_win[sub_high_idx]["high"]), 2)

    anchor_date = sub_win[anchor_idx]["time"]
    bars_elapsed = max(1, (m_win - 1) - anchor_idx)
    nearest_fib = min(FIB_WINDOWS, key=lambda w: abs(bars_elapsed - w))
    window_dist = bars_elapsed - nearest_fib
    hit_window = abs(window_dist) <= 1

    # K 线变盘形态识别
    last_bar = window[-1]
    o_p, c_p, h_p, l_p = float(last_bar["open"]), float(last_bar["close"]), float(last_bar["high"]), float(last_bar["low"])
    body = abs(c_p - o_p)
    full_range = max(h_p - l_p, 1e-6)
    lower_shadow = min(o_p, c_p) - l_p
    upper_shadow = h_p - max(o_p, c_p)

    if body / full_range <= 0.18:
        kline_pattern = "变盘十字星"
    elif lower_shadow / full_range >= 0.55:
        kline_pattern = "长下影探底针"
    elif upper_shadow / full_range >= 0.55:
        kline_pattern = "长上影避雷针"
    elif c_p > o_p and (c_p - o_p) / max(o_p, 1e-6) >= 0.015:
        kline_pattern = "实体突破大阳线"
    elif c_p < o_p and (o_p - c_p) / max(o_p, 1e-6) >= 0.015:
        kline_pattern = "实体下杀大阴线"
    else:
        kline_pattern = "常规震荡K线"

    if hit_window:
        time_verdict = f"🟢命中斐波那契第 {nearest_fib} 日变盘时间窗（距{anchor_type} {anchor_date} 已运行 {bars_elapsed} 个交易日，当前为{kline_pattern}）"
    elif abs(window_dist) <= 2:
        time_verdict = f"🟡临近斐波那契第 {nearest_fib} 日变盘窗（距{anchor_type} {anchor_date} 已运行 {bars_elapsed} 日，相差 {abs(window_dist)} 日）"
    else:
        time_verdict = f"⚪距{anchor_type}({anchor_date})已运行 {bars_elapsed} 个交易日（下一斐波那契变盘窗为第 {next((w for w in FIB_WINDOWS if w >= bars_elapsed), 89)} 日）"

    # 成交量与左右侧定性
    vols = [float(b["volume"]) for b in window[-6:] if b.get("volume") is not None and float(b["volume"]) > 0]
    latest_vol = vols[-1] if vols else None
    prev5_vols = vols[:-1] if len(vols) >= 2 else vols
    avg5_vol = (sum(prev5_vols) / len(prev5_vols)) if prev5_vols else None
    vol_ratio = round(latest_vol / avg5_vol, 2) if (latest_vol and avg5_vol and avg5_vol > 0) else None

    statuses = [p.get("status") for p in period_results.values()]
    has_bull_confirmed = "BULLISH_CONFIRMED" in statuses
    has_bull_brewing = "BULLISH_BREWING" in statuses
    has_bear_confirmed = "BEARISH_CONFIRMED" in statuses
    has_bear_brewing = "BEARISH_BREWING" in statuses

    if has_bear_confirmed or has_bear_brewing:
        trading_side = "右侧防守 / 逢高减仓区" if has_bear_confirmed else "左侧筑顶观察 / 防追高区"
        position_cap = "建议防守仓位 ≤ 30%~40%（顶背离触发，严禁追高）"
        action_guide = "出现周期顶背离信号，上涨动能像上坡车踩空油门，建议逢高收缩战线、锁定利润，切勿在分时冲高时盲目追涨。"
    elif has_bull_confirmed:
        if vol_ratio is not None and vol_ratio >= 1.15:
            trading_side = "右侧放量共振确认"
            position_cap = "建议仓位上限 50%~70%（右侧金叉+量能放大确认）"
            action_guide = f"底背离金叉已确认且量比达 {vol_ratio} 倍（突破近5日均量），市场形成右侧合力，可按对应齿轮有效期参与波段。"
        else:
            trading_side = "右侧初段确认（待补量）"
            position_cap = "建议仓位上限 50%（底背离已金叉，等待进一步放量）"
            action_guide = "底背离金叉结构已成型，但量能尚处于温和状态，宜分批稳健参与，紧盯大一级齿轮是否同步金叉。"
    elif has_bull_brewing:
        trading_side = "左侧磨底观察区（钝化未金叉）"
        position_cap = "建议左侧试探仓位 ≤ 30%（严禁满仓徒手接飞刀）"
        action_guide = "当前处于底背离钝化孕育期（下坡车开始踩刹车但尚未完全停稳），属左侧交易区，切忌重仓盲动，耐心等待 DIF 金叉 DEA 右侧信号。"
    else:
        if period_results.get("1d", {}).get("status") == "NEUTRAL_BULL":
            if vol_ratio is not None and vol_ratio >= 1.2:
                trading_side = "右侧多头放量顺势区"
                position_cap = "建议顺势持仓 50%~70%（多头趋势正常运行）"
                action_guide = f"日线与分时处于正常多头运行且量比达 {vol_ratio} 倍，暂无顶背离衰竭信号，可顺势持有并盯紧 15m/30m 小齿轮会否出现高位钝化。"
            else:
                trading_side = "常态多头震荡运行"
                position_cap = "建议均衡仓位 40%~60%"
                action_guide = "当前各周期处于常态多头运行，未出现明显顶底背离结构，保持逢回踩支撑观察、不追高的稳健节奏。"
        else:
            trading_side = "左侧弱势观望区"
            position_cap = "建议防守仓位 ≤ 30%"
            action_guide = "当前处于空头调整趋势且尚未出现小级别底背离止跌刹车信号，耐心等待 15m/30m 小齿轮率先出现底背离金叉。"

    return {
        "fibonacci_retracement": {
            "swing_high": swing_high,
            "swing_high_date": swing_high_date,
            "swing_low": swing_low,
            "swing_low_date": swing_low_date,
            "fib_0382": fib_0382,
            "fib_0500": fib_0500,
            "fib_0618": fib_0618,
            "nearest_level_name": nearest_name,
            "nearest_level_price": nearest_price,
            "deviation_pct": deviation_pct,
            "space_verdict": space_verdict,
        },
        "fibonacci_time_window": {
            "anchor_type": anchor_type,
            "anchor_date": anchor_date,
            "anchor_price": anchor_price,
            "bars_elapsed": bars_elapsed,
            "nearest_fib_window": nearest_fib,
            "window_distance": window_dist,
            "hit_window": hit_window,
            "kline_pattern": kline_pattern,
            "time_verdict": time_verdict,
        },
        "volume_and_side": {
            "latest_volume": latest_vol,
            "avg5_volume": round(avg5_vol, 2) if avg5_vol is not None else None,
            "volume_ratio": vol_ratio,
            "trading_side": trading_side,
            "position_cap": position_cap,
            "action_guide": action_guide,
        },
    }


def summarize_gear_chain(period_results: dict[str, dict[str, Any]], ordered_periods: list[str]) -> dict[str, Any]:
    """汇总 5m -> 15m -> 30m -> 60m -> 1d -> 1w 多周期齿轮咬合链结论、最高共振级别与总体预警等级。"""
    bull_confirmed: list[str] = []
    bull_brewing: list[str] = []
    bear_confirmed: list[str] = []
    bear_brewing: list[str] = []

    for p in ordered_periods:
        info = period_results.get(p) or {}
        st = info.get("status")
        if st == "BULLISH_CONFIRMED":
            bull_confirmed.append(p)
        elif st == "BULLISH_BREWING":
            bull_brewing.append(p)
        elif st == "BEARISH_CONFIRMED":
            bear_confirmed.append(p)
        elif st == "BEARISH_BREWING":
            bear_brewing.append(p)

    all_bull = bull_confirmed + bull_brewing
    all_bear = bear_confirmed + bear_brewing

    highest_period: str | None = None
    direction = "NEUTRAL"
    alert_level = "NORMAL"

    if all_bull and (len(all_bull) >= len(all_bear)):
        direction = "BULLISH"
        highest_period = max(all_bull, key=lambda p: PERIOD_META[p]["gear_order"])
        if len(bull_confirmed) >= 2 or any(p in ("60m", "1d", "1w") for p in bull_confirmed):
            alert_level = "CRITICAL"
        elif bull_confirmed or any(p in ("30m", "60m", "1d", "1w") for p in bull_brewing):
            alert_level = "WARNING"
        else:
            alert_level = "WATCH"
    elif all_bear:
        direction = "BEARISH"
        highest_period = max(all_bear, key=lambda p: PERIOD_META[p]["gear_order"])
        if len(bear_confirmed) >= 2 or any(p in ("60m", "1d", "1w") for p in bear_confirmed):
            alert_level = "CRITICAL"
        elif bear_confirmed or any(p in ("30m", "60m", "1d", "1w") for p in bear_brewing):
            alert_level = "WARNING"
        else:
            alert_level = "WATCH"

    next_gear_map = {"5m": "15m", "15m": "30m", "30m": "60m", "60m": "1d", "1d": "1w", "1w": "月线大周期"}

    if direction == "BULLISH" and highest_period:
        p_labels = "/".join(PERIOD_META[p]["label"] for p in all_bull)
        next_gear = next_gear_map.get(highest_period, "更大周期")
        next_label = PERIOD_META[next_gear]["label"] if next_gear in PERIOD_META else next_gear
        expected_dur = PERIOD_META[highest_period]["expected_duration"]
        if bull_confirmed:
            chain_text = f"{p_labels} 底背离共振确认（最高级别：{PERIOD_META[highest_period]['label']}，经验有效期{expected_dur}），小齿轮正在向 {next_label} 传导"
        else:
            chain_text = f"{p_labels} 底背离钝化孕育中（最高级别：{PERIOD_META[highest_period]['label']}），等待金叉确认向 {next_label} 咬合传导"
    elif direction == "BEARISH" and highest_period:
        p_labels = "/".join(PERIOD_META[p]["label"] for p in all_bear)
        next_gear = next_gear_map.get(highest_period, "更大周期")
        next_label = PERIOD_META[next_gear]["label"] if next_gear in PERIOD_META else next_gear
        expected_dur = PERIOD_META[highest_period]["expected_duration"]
        if bear_confirmed:
            chain_text = f"{p_labels} 顶背离死叉确认（最高级别：{PERIOD_META[highest_period]['label']}，经验调整周期{expected_dur}），谨防向 {next_label} 级别扩散"
        else:
            chain_text = f"{p_labels} 顶背离钝化孕育中（最高级别：{PERIOD_META[highest_period]['label']}），动能衰减谨防死叉向 {next_label} 传导"
    else:
        bull_gears = [PERIOD_META[p]["label"] for p in ordered_periods if (period_results.get(p) or {}).get("status") == "NEUTRAL_BULL"]
        if len(bull_gears) >= len(ordered_periods) // 2 + 1:
            chain_text = f"多周期常态多头运行（{'/'.join(bull_gears)} 保持多头排列），暂无顶底背离共振"
        else:
            chain_text = "多周期常态震荡运行，暂无顶底背离齿轮共振信号"

    return {
        "gear_chain_summary": chain_text,
        "direction": direction,
        "highest_resonance_period": highest_period,
        "highest_resonance_label": PERIOD_META[highest_period]["label"] if highest_period else "无背离",
        "expected_duration": PERIOD_META[highest_period]["expected_duration"] if highest_period else "常态跟踪",
        "alert_level": alert_level,
        "bullish_confirmed_periods": bull_confirmed,
        "bullish_brewing_periods": bull_brewing,
        "bearish_confirmed_periods": bear_confirmed,
        "bearish_brewing_periods": bear_brewing,
    }


def _scan_single_index(code: str, periods: list[str]) -> dict[str, Any]:
    meta = resolve_core_index(code) or CORE_INDEX_META["000001.SH"]
    std_code = meta["code"]
    name = meta["name"]

    # 确保始终拉取 1d 以计算黄金分割、斐波那契时间窗和量比
    fetch_periods = list(dict.fromkeys(periods + (["1d"] if "1d" not in periods else [])))
    raw_by_period: dict[str, dict[str, Any] | None] = {}
    for p in fetch_periods:
        raw_by_period[p] = fetch_index_period_klines(std_code, p, count=250)

    period_results: dict[str, dict[str, Any]] = {}
    sources_used: set[str] = set()
    latest_quote: dict[str, Any] = {}

    for p in periods:
        fetched = raw_by_period.get(p)
        if fetched and fetched.get("bars"):
            sources_used.add(fetched.get("source") or "Tencent")
            if not latest_quote and fetched.get("quote"):
                latest_quote = fetched["quote"]
            period_results[p] = analyze_period_macd_divergence(fetched["bars"], period=p)
            # 九转摘要随扫描一起返回：告警 / Skill 上下文直接复用，不再重复取数。
            period_results[p]["td_summary"] = td_summary(
                compute_td_sequential(fetched["bars"], p)
            )
        else:
            period_results[p] = analyze_period_macd_divergence([], period=p)

    daily_fetched = raw_by_period.get("1d")
    daily_bars = daily_fetched["bars"] if (daily_fetched and daily_fetched.get("bars")) else []
    if daily_fetched and daily_fetched.get("source"):
        sources_used.add(daily_fetched["source"])
    if not latest_quote and daily_fetched and daily_fetched.get("quote"):
        latest_quote = daily_fetched["quote"]

    # 提取实时点位与涨跌幅（绝不伪造或填 0）
    latest_price = latest_quote.get("latest_price")
    change_pct = latest_quote.get("change_pct")
    change_val = latest_quote.get("change")
    quote_time = latest_quote.get("quote_time")

    if latest_price is None and daily_bars:
        latest_price = daily_bars[-1]["close"]
        quote_time = daily_bars[-1]["time"]
        if len(daily_bars) >= 2 and daily_bars[-2]["close"]:
            prev_c = float(daily_bars[-2]["close"])
            change_val = round(float(latest_price) - prev_c, 2)
            change_pct = round((float(latest_price) - prev_c) / prev_c * 100.0, 2)

    gear_summary = summarize_gear_chain(period_results, periods)
    confluence = compute_daily_confluence(daily_bars, period_results)

    return {
        "code": std_code,
        "name": name,
        "vendor_symbol": meta["vendor_symbol"],
        "latest_price": round(float(latest_price), 2) if latest_price is not None else None,
        "change": round(float(change_val), 2) if change_val is not None else None,
        "change_pct": round(float(change_pct), 2) if change_pct is not None else None,
        "quote_time": quote_time or "—",
        "data_source": " / ".join(sorted(sources_used)) if sources_used else "—",
        "alert_level": gear_summary["alert_level"],
        "direction": gear_summary["direction"],
        "highest_resonance_period": gear_summary["highest_resonance_period"],
        "highest_resonance_label": gear_summary["highest_resonance_label"],
        "expected_duration": gear_summary["expected_duration"],
        "gear_chain_summary": gear_summary["gear_chain_summary"],
        "gear_detail": gear_summary,
        "periods": period_results,
        "confluence": confluence,
    }


def parse_indices_param(indices_param: str | list[str] | None) -> list[str]:
    """解析 indices 参数：默认返回三大核心指数，传 all 返回全部六大指数。"""
    if not indices_param:
        return list(DEFAULT_THREE_INDICES)
    if isinstance(indices_param, list):
        tokens = [str(x).strip() for x in indices_param if str(x).strip()]
    else:
        raw = str(indices_param).strip()
        if not raw:
            return list(DEFAULT_THREE_INDICES)
        if raw.lower() in ("all", "*", "six", "全部", "六大指数"):
            return list(ALL_SIX_INDICES)
        tokens = [t.strip() for t in re.split(r"[,，;；\s]+", raw) if t.strip()]

    resolved: list[str] = []
    for t in tokens:
        if t.lower() in ("all", "*", "全部"):
            for c in ALL_SIX_INDICES:
                if c not in resolved:
                    resolved.append(c)
            continue
        meta = resolve_core_index(t)
        if meta and meta["code"] not in resolved:
            resolved.append(meta["code"])

    return resolved or list(DEFAULT_THREE_INDICES)


def normalize_single_period(period: str | None) -> str | None:
    """把单个周期参数归一为标准周期键；未知周期返回 None。

    - 大小写敏感：``1M`` = 月线，``1m`` = 1 分钟，二者不能混；
    - 支持 ``custom:<n>m``（n=1~120），撞上已有分钟周期时直接复用（如 custom:15m → 15m）；
    - 5 秒 / 15 秒等免费源没有的周期一律返回 None。
    """
    if period is None:
        return None
    raw = str(period).strip()
    if not raw:
        return None
    m = _CUSTOM_PERIOD_RE.match(raw.lower())
    if m:
        return _ensure_custom_period(int(m.group(1)))
    if raw in PERIOD_ALIASES:  # 先按原样查，保住 1M / 1m 的大小写差异
        return PERIOD_ALIASES[raw]
    return PERIOD_ALIASES.get(raw.lower())


def parse_periods_param(periods_param: str | list[str] | None) -> list[str]:
    """解析扫描用 periods 参数：只接受六个核心周期，默认返回核心六周期。

    图表额外周期（1m/10m/1M/45d/1q/1y）不进告警扫描，传进来也会被忽略，
    避免定时任务与 Skill 的扫描量翻倍。
    """
    if not periods_param:
        return list(CORE_PERIODS)
    if isinstance(periods_param, list):
        tokens = [str(x).strip() for x in periods_param if str(x).strip()]
    else:
        raw = str(periods_param).strip().lower()
        if not raw or raw in ("all", "*"):
            return list(CORE_PERIODS)
        tokens = [t.strip() for t in re.split(r"[,，;；\s]+", raw) if t.strip()]

    resolved: list[str] = []
    for t in tokens:
        std_p = normalize_single_period(t)
        if std_p in CORE_PERIODS and std_p not in resolved:
            resolved.append(std_p)
    resolved.sort(key=lambda p: PERIOD_META[p]["gear_order"])
    return resolved or list(CORE_PERIODS)


def _fmt_num(v: Any, digits: int = 2) -> str:
    """把可空数值格式化为展示字符串；拿不到一律返回 `—`（绝不 0 填充）。"""
    if v is None:
        return "—"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "—"
    if f != f:  # NaN
        return "—"
    text = f"{f:.{max(0, digits)}f}"
    return text


def _last_macd_cross(difs: list[float], deas: list[float]) -> tuple[int | None, str]:
    """返回最后一次 DIF/DEA 交叉的位置与类型（golden=金叉 / dead=死叉 / none=无）。"""
    cross_idx: int | None = None
    cross_type = "none"
    for i in range(1, min(len(difs), len(deas))):
        prev_diff = difs[i - 1] - deas[i - 1]
        cur_diff = difs[i] - deas[i]
        if prev_diff <= 0 < cur_diff:
            cross_idx, cross_type = i, "golden"
        elif prev_diff >= 0 > cur_diff:
            cross_idx, cross_type = i, "dead"
    return cross_idx, cross_type


def build_index_macd_chart(code: str = "000001.SH", period: str = "60m", limit: int = 120) -> dict[str, Any]:
    """构建单指数单周期 K 线 + MACD 图表数据（供聊天富卡片使用）。

    - 复用 `fetch_index_period_klines`（自带 TTL 缓存与三源主备）与 `compute_macd_series`。
    - MACD 在**完整序列**上计算后再切最后 `limit` 根，避免 EMA 初始化偏移。
    - P1/P2 与失效位复用 `analyze_period_macd_divergence`，黄金分割位复用 `compute_daily_confluence`。
    - 任何字段拿不到返回 `None` / `—`，`bars` 为空时返回 `error: "no_data"`，严禁 0 填充。
    """
    meta = resolve_core_index(code)
    if not meta:
        return {
            "ok": False,
            "error": "unknown_index",
            "message": f"未知指数代码：{code}",
        }
    std_code = meta["code"]
    name = meta["name"]

    try:
        limit_i = int(limit)
    except (TypeError, ValueError):
        limit_i = CHART_DEFAULT_LIMIT
    limit_i = max(CHART_MIN_LIMIT, min(CHART_MAX_LIMIT, limit_i))

    std_period = normalize_single_period(period)
    if not std_period:
        seconds = str(period).strip().lower()
        message = (
            "免费数据源不提供秒级 K 线（5 秒 / 15 秒都没有），请选 1 分钟及以上周期"
            if seconds in ("1s", "5s", "15s", "30s", "秒", "5秒", "15秒")
            else f"不支持的周期：{period}"
        )
        return {
            "ok": False,
            "error": "unknown_period",
            "code": std_code,
            "name": name,
            "period": period,
            "message": message,
        }

    pmeta = PERIOD_META[std_period]
    fetched = fetch_index_period_klines(std_code, std_period, count=250)
    if not fetched or not fetched.get("bars"):
        return {
            "ok": False,
            "error": "no_data",
            "code": std_code,
            "name": name,
            "period": std_period,
            "period_label": pmeta["label"],
            "source": (fetched or {}).get("source") or "—",
            "message": "该周期数据源暂未返回",
        }

    full_bars: list[dict[str, Any]] = fetched["bars"]
    closes = [float(b["close"]) for b in full_bars]
    macd_full = compute_macd_series(closes)

    # MACD 在完整序列上算完再切片；P1/P2/失效位复用现有判定
    period_result = analyze_period_macd_divergence(full_bars, period=std_period)

    daily_fetched = fetch_index_period_klines(std_code, "1d", count=250)
    daily_bars = daily_fetched["bars"] if (daily_fetched and daily_fetched.get("bars")) else []
    confluence = compute_daily_confluence(daily_bars, {std_period: period_result})
    fib = confluence["fibonacci_retracement"]

    start = max(0, len(full_bars) - limit_i)
    window_bars = full_bars[start:]
    bars_out = [
        {
            "t": b["time"],
            "o": b["open"],
            "h": b["high"],
            "l": b["low"],
            "c": b["close"],
            "v": b.get("volume"),
        }
        for b in window_bars
    ]
    macd_out = {
        "dif": [round(float(x), 4) for x in macd_full["dif"][start:]],
        "dea": [round(float(x), 4) for x in macd_full["dea"][start:]],
        "hist": [round(float(x), 4) for x in macd_full["macd_hist"][start:]],
    }

    cross_idx, cross_type = _last_macd_cross(macd_full["dif"], macd_full["dea"])
    cross_time = full_bars[cross_idx]["time"] if cross_idx is not None else "—"

    gear = summarize_gear_chain({std_period: period_result}, [std_period])
    # 九转（TD 序列）：只吃已收盘 K 线，逐根给出 Setup / Countdown 序号供图上画 1~13。
    # series 只保留图上这 window_bars 内的 K 线；摘要 / 事件仍是完整序列结果。
    td = compact_td_result(compute_td_sequential(full_bars, std_period))
    window_times = {b["t"] for b in bars_out}
    td["series"] = [s for s in td.get("series", []) if s.get("t") in window_times]

    return {
        "ok": True,
        "code": std_code,
        "name": name,
        "period": std_period,
        "period_label": pmeta["label"],
        "synthetic": pmeta.get("synthetic"),
        "bar_count": len(full_bars),
        "signal_status": period_result.get("status"),
        "signal_note": (
            period_result.get("status_label")
            if period_result.get("status") == "UNAVAILABLE"
            else None
        ),
        "source": fetched.get("source") or "—",
        "bars": bars_out,
        "macd": macd_out,
        "markers": {
            "p1": {
                "t": period_result.get("p1_time") or "—",
                "price": period_result.get("p1_price"),
                "dif": period_result.get("p1_dif"),
            },
            "p2": {
                "t": period_result.get("p2_time") or "—",
                "price": period_result.get("p2_price"),
                "dif": period_result.get("p2_dif"),
            },
            "cross": {"t": cross_time, "type": cross_type},
        },
        "levels": {
            "fib_0382": fib.get("fib_0382"),
            "fib_0500": fib.get("fib_0500"),
            "fib_0618": fib.get("fib_0618"),
            "swing_high": fib.get("swing_high"),
            "swing_low": fib.get("swing_low"),
            "invalidation": period_result.get("invalidation_price"),
        },
        "meta": {
            "alert_level": gear.get("alert_level") or "NORMAL",
            "direction": gear.get("direction") or "NEUTRAL",
            "expected_duration": gear.get("expected_duration") or "—",
        },
        "td": td,
        "td_rule_version": TD_RULE_VERSION,
    }


def _build_period_signal(period: str, result: dict[str, Any]) -> dict[str, Any] | None:
    """把单周期背离判定结果翻译成大白话信号（只读取 analyze 结果，绝不二次计算背离）。

    - 已确认（``*_CONFIRMED``）用 P2（确认那根 K 线）；
    - 孕育中（``*_BREWING``）用 P1（第一次钝化的位置）；
    - ``NEUTRAL_*`` / ``UNAVAILABLE`` / 缺时间 / 缺价格 → ``None``（不补 0、不猜位置）。
    """
    status = (result.get("status") or "").upper()
    if status.endswith("_CONFIRMED"):
        state = "confirmed"
    elif status.endswith("_BREWING"):
        state = "brewing"
    else:
        return None
    if status.startswith("BEARISH_"):
        kind = "top"
    elif status.startswith("BULLISH_"):
        kind = "bottom"
    else:
        return None

    confirmed = state == "confirmed"
    t = result.get("p2_time") if confirmed else result.get("p1_time")
    price = result.get("p2_price") if confirmed else result.get("p1_price")
    dif = result.get("p2_dif") if confirmed else result.get("p1_dif")
    p1_t = result.get("p1_time")
    p1_price = result.get("p1_price")
    if not t or t == "—" or price is None:
        return None  # 不补 0、不猜位置

    tag = _signal_tag(period, kind)
    pmeta = PERIOD_META.get(period) or {}
    return {
        "period": period,
        "period_label": pmeta.get("label", period),
        # 主图只画这一个字；信号带 / 报告继续用带周期的 tag
        "label_short": "顶" if kind == "top" else "底",
        "tag": tag,
        "kind": kind,  # top | bottom
        "state": state,  # confirmed | brewing
        "t": t,
        "price": float(price),
        "p1_t": p1_t,
        "p1_price": float(p1_price) if p1_price is not None else None,
        "dif": float(dif) if dif is not None else None,
        "synthetic": pmeta.get("synthetic"),
    }


def _slice_chart_series(
    full_bars: list[dict[str, Any]],
    macd_full: dict[str, list[float]],
    limit: int,
) -> tuple[list[dict[str, Any]], dict[str, list[float]]]:
    """按最后 ``limit`` 根切 K 线 + MACD（MACD 已在完整序列上算完）。"""
    start = max(0, len(full_bars) - int(limit))
    window = full_bars[start:]
    bars_out = [
        {
            "t": b["time"],
            "o": b["open"],
            "h": b["high"],
            "l": b["low"],
            "c": b["close"],
            "v": b.get("volume"),
        }
        for b in window
    ]
    macd_out = {
        "dif": [round(float(x), 4) for x in macd_full["dif"][start:]],
        "dea": [round(float(x), 4) for x in macd_full["dea"][start:]],
        "hist": [round(float(x), 4) for x in macd_full["macd_hist"][start:]],
    }
    return bars_out, macd_out


def build_index_macd_chart_bundle(
    code: str = "000001.SH",
    limit: int = 120,
    mini_limit: int = 60,
    period: str | None = None,
) -> dict[str, Any]:
    """构建单指数 K 线 + MACD + 大白话信号包（供主图徽章 / 信号带 / 多周期小图）。

    - 六个核心周期始终返回（小图与信号带要用）；
    - 可选 ``period``：只额外多算当前主图选中的那一个图表周期（1m/10m/1M/45d/1q/1y
      或 custom:<n>m），不一次返回全部，控制包体积；
    - MACD 在完整序列上算完，再分别切最后 ``limit`` 根（主图）与 ``mini_limit`` 根（小图）；
    - 黄金分割位各周期共用（来自日线），``invalidation`` 用各周期自己的失效位；
    - 单周期失败只标记该周期 ``ok:false``，不影响其他周期；顶层 ``ok`` 仅当至少一个周期成功；
    - 全部内存处理，零落盘；整包默认 60 秒内存缓存，1 分钟 / 自定义周期 30 秒。
    """
    meta = resolve_core_index(code)
    if not meta:
        return {
            "ok": False,
            "error": "unknown_index",
            "message": f"未知指数代码：{code}",
        }
    std_code = meta["code"]
    name = meta["name"]

    try:
        limit_i = int(limit)
    except (TypeError, ValueError):
        limit_i = CHART_DEFAULT_LIMIT
    limit_i = max(CHART_MIN_LIMIT, min(CHART_MAX_LIMIT, limit_i))

    try:
        mini_i = int(mini_limit)
    except (TypeError, ValueError):
        mini_i = BUNDLE_MINI_DEFAULT_LIMIT
    mini_i = max(BUNDLE_MINI_MIN_LIMIT, min(BUNDLE_MINI_MAX_LIMIT, mini_i))

    # 主图额外周期：核心六周期本来就在包里，不用重复取
    extra: str | None = None
    if period:
        resolved = normalize_single_period(period)
        if resolved and resolved not in CORE_PERIODS:
            extra = resolved

    cache_key = (std_code, limit_i, mini_i, extra or "")
    now_mono = time.monotonic()
    with _CACHE_LOCK:
        cached = _BUNDLE_CACHE.get(cache_key)
        if cached and now_mono < cached[0]:
            return cached[1]

    # 日线只拉一次：既作为 1d 周期，也供 compute_daily_confluence 计算各周期共用的黄金分割位
    daily_fetched: dict[str, Any] | None = None
    try:
        daily_fetched = fetch_index_period_klines(std_code, "1d", count=250)
    except Exception as exc:  # noqa: BLE001 - 单源失败不拖垮整包
        logger.debug("[index_macd] bundle daily fetch {} failed: {}", std_code, exc)
    daily_bars: list[dict[str, Any]] = (
        daily_fetched["bars"] if (daily_fetched and daily_fetched.get("bars")) else []
    )

    periods_out: dict[str, dict[str, Any]] = {}
    period_results: dict[str, dict[str, Any]] = {}
    all_signals: list[dict[str, Any]] = []

    target_periods: list[str] = list(CORE_PERIODS)
    if extra:
        target_periods.append(extra)

    for p in target_periods:
        label = (PERIOD_META.get(p) or {}).get("label", p)
        try:
            # 日线只拉一次：1d 周期直接复用上面的 daily_fetched
            fetched = daily_fetched if p == "1d" else fetch_index_period_klines(std_code, p, count=250)
            if not fetched or not fetched.get("bars"):
                periods_out[p] = {
                    "ok": False,
                    "period": p,
                    "period_label": label,
                    "error": "no_data",
                    "message": "该周期数据源暂未返回",
                }
                continue

            full_bars: list[dict[str, Any]] = fetched["bars"]
            closes = [float(b["close"]) for b in full_bars]
            macd_full = compute_macd_series(closes)
            period_result = analyze_period_macd_divergence(full_bars, period=p)
            period_results[p] = period_result

            bars_out, macd_out = _slice_chart_series(full_bars, macd_full, limit_i)
            mini_bars_out, mini_macd_out = _slice_chart_series(full_bars, macd_full, mini_i)

            cross_idx, cross_type = _last_macd_cross(macd_full["dif"], macd_full["dea"])
            cross_time = full_bars[cross_idx]["time"] if cross_idx is not None else "—"

            sig = _build_period_signal(p, period_result)
            if sig:
                all_signals.append(sig)

            # 九转：六周期都带摘要；逐根计数只保留主图窗口内的 K 线，前端直接用。
            td = compute_td_sequential(full_bars, p)
            td_compact = compact_td_result(td)
            td_window_times = {b["t"] for b in bars_out}
            td_compact["series"] = [
                s for s in td_compact.get("series", []) if s.get("t") in td_window_times
            ]

            periods_out[p] = {
                "ok": True,
                "period": p,
                "period_label": label,
                "synthetic": (PERIOD_META.get(p) or {}).get("synthetic"),
                "bar_count": len(full_bars),
                "source": fetched.get("source") or "—",
                "bars": bars_out,
                "macd": macd_out,
                "mini_bars": mini_bars_out,
                "mini_macd": mini_macd_out,
                "signal_status": period_result.get("status"),
                "signal_note": (
                    period_result.get("status_label")
                    if period_result.get("status") == "UNAVAILABLE"
                    else None
                ),
                "markers": {
                    "p1": {
                        "t": period_result.get("p1_time") or "—",
                        "price": period_result.get("p1_price"),
                        "dif": period_result.get("p1_dif"),
                    },
                    "p2": {
                        "t": period_result.get("p2_time") or "—",
                        "price": period_result.get("p2_price"),
                        "dif": period_result.get("p2_dif"),
                    },
                    "cross": {"t": cross_time, "type": cross_type},
                },
                # levels 在六周期跑完后统一填（黄金分割位共用）
                "levels": {},
                "signals": [sig] if sig else [],
                "td": td_compact,
                "td_summary": td_summary(td),
            }
        except Exception as exc:  # noqa: BLE001 - 单周期失败不影响其他周期
            logger.warning("[index_macd] bundle period {} {} failed: {}", std_code, p, exc)
            periods_out[p] = {
                "ok": False,
                "period": p,
                "period_label": label,
                "error": "fetch_failed",
                "message": "该周期数据暂未返回",
            }

    try:
        confluence = compute_daily_confluence(daily_bars, period_results)
        fib = confluence.get("fibonacci_retracement") or {}
    except Exception as exc:  # noqa: BLE001 - 共振位失败也不拖垮信号与 K 线
        logger.warning("[index_macd] bundle confluence {} failed: {}", std_code, exc)
        fib = {}
    for p, entry in periods_out.items():
        if not entry.get("ok"):
            continue
        result = period_results.get(p) or {}
        entry["levels"] = {
            "fib_0382": fib.get("fib_0382"),
            "fib_0500": fib.get("fib_0500"),
            "fib_0618": fib.get("fib_0618"),
            "swing_high": fib.get("swing_high"),
            "swing_low": fib.get("swing_low"),
            "invalidation": result.get("invalidation_price"),
        }

    # 同一周期只保留一个（analyze 本就每周期最多一个，这里做防御性去重）
    seen_periods: set[str] = set()
    signals: list[dict[str, Any]] = []
    for s in all_signals:
        if s["period"] in seen_periods:
            continue
        seen_periods.add(s["period"])
        signals.append(s)
    signals.sort(key=lambda s: str(s.get("t") or ""))

    ok = any(entry.get("ok") for entry in periods_out.values())
    bundle: dict[str, Any] = {
        "ok": ok,
        "code": std_code,
        "name": name,
        "signals": signals,
        "periods": periods_out,
        "extra_period": extra,
        "td_rule_version": TD_RULE_VERSION,
        # 周期栏用：核心六周期 + 额外图表周期（+ 本次请求的自定义周期）
        "available_periods": available_periods_payload(extra),
    }
    if not ok:
        bundle["error"] = "no_data"
        bundle["message"] = "所选周期数据源均未返回"

    if ok:
        ttl = BUNDLE_CACHE_TTL_SECONDS
        if extra and (extra == "1m" or (PERIOD_META.get(extra) or {}).get("custom")):
            ttl = 30
        with _CACHE_LOCK:
            _BUNDLE_CACHE[cache_key] = (now_mono + ttl, bundle)
    return bundle


def _build_render_hints(
    items: list[dict[str, Any]],
    target_periods: list[str],
) -> dict[str, Any]:
    """由扫描结果直出聊天卡片/正文文案（全部 Python 拼，模型只引用不改写）。"""
    level_order = {"CRITICAL": 3, "WARNING": 2, "WATCH": 1, "NORMAL": 0}
    core_rank = {"000001.SH": 3, "399006.SZ": 2, "000688.SH": 1}
    status_short = {
        "BULLISH_CONFIRMED": "底背离确认",
        "BULLISH_BREWING": "底背离孕育",
        "BEARISH_CONFIRMED": "顶背离确认",
        "BEARISH_BREWING": "顶背离孕育",
        "NEUTRAL_BULL": "常态多头",
        "NEUTRAL_BEAR": "常态空头",
        "UNAVAILABLE": "暂无数据",
    }

    confirmed: list[dict[str, Any]] = []
    brewing: list[dict[str, Any]] = []
    for it in items:
        gd = it.get("gear_detail") or {}
        for key, direction in (
            ("bullish_confirmed_periods", "BULL"),
            ("bearish_confirmed_periods", "BEAR"),
        ):
            for p in gd.get(key) or []:
                info = (it.get("periods") or {}).get(p) or {}
                confirmed.append({
                    "it": it,
                    "period": p,
                    "direction": direction,
                    "p2_time": info.get("p2_time") or "—",
                })
        for key, direction in (
            ("bullish_brewing_periods", "BULL"),
            ("bearish_brewing_periods", "BEAR"),
        ):
            for p in gd.get(key) or []:
                brewing.append({"it": it, "period": p, "direction": direction})

    bull_confirmed = [c for c in confirmed if c["direction"] == "BULL"]
    bear_confirmed = [c for c in confirmed if c["direction"] == "BEAR"]
    if bull_confirmed and not bear_confirmed:
        signal_light = "GREEN"
    elif bear_confirmed and not bull_confirmed:
        signal_light = "RED"
    else:
        # 无确认、或多空确认并存（分化）统一黄色
        signal_light = "YELLOW"

    # 聚焦：最早触发确认 → 孕育中级别最高 → 预警等级最高
    focus: dict[str, Any] | None = None
    if confirmed:
        ordered = sorted(
            confirmed,
            key=lambda c: (
                1 if c["p2_time"] in ("", "—") else 0,
                c["p2_time"],
                -PERIOD_META[c["period"]]["gear_order"],
            ),
        )
        focus = ordered[0]
    elif brewing:
        ordered = sorted(
            brewing,
            key=lambda c: (
                -PERIOD_META[c["period"]]["gear_order"],
                -level_order.get((c["it"].get("alert_level") or "NORMAL"), 0),
                -core_rank.get(c["it"].get("code") or "", 0),
            ),
        )
        focus = ordered[0]
    elif items:
        it0 = max(
            items,
            key=lambda x: (
                level_order.get(x.get("alert_level") or "NORMAL", 0),
                core_rank.get(x.get("code") or "", 0),
            ),
        )
        fallback_period = (
            it0.get("highest_resonance_period")
            or ("60m" if "60m" in (it0.get("periods") or {}) else None)
            or ("1d" if "1d" in (it0.get("periods") or {}) else None)
            or (target_periods[0] if target_periods else "60m")
        )
        focus = {"it": it0, "period": fallback_period, "direction": "NONE", "p2_time": "—"}

    if focus:
        focus_it = focus["it"]
        focus_period = focus["period"] if focus["period"] in PERIOD_META else "60m"
    else:
        focus_it = {}
        focus_period = "60m"

    focus_label = PERIOD_META[focus_period]["label"]
    focus_name = focus_it.get("name") or "—"
    focus_code = focus_it.get("code") or "—"
    focus_dir = focus.get("direction") if focus else "NONE"
    focus_info = ((focus_it.get("periods") or {}).get(focus_period) or {}) if focus_it else {}
    fib = ((focus_it.get("confluence") or {}).get("fibonacci_retracement") or {}) if focus_it else {}
    vol_side = ((focus_it.get("confluence") or {}).get("volume_and_side") or {}) if focus_it else {}

    focus_status = focus_info.get("status") or ""
    focus_confirmed = focus_status.endswith("CONFIRMED")
    mixed_direction = bool(bull_confirmed and bear_confirmed)
    focus_kind = "底" if focus_dir == "BULL" else "顶"
    if mixed_direction:
        headline = (
            f"多空背离并存 · {focus_name} {focus_label}{focus_kind}背离"
            f"{'确认' if focus_confirmed else '孕育'} · 分化对待"
        )
    elif focus_dir == "BULL":
        headline = (
            f"{focus_name} {focus_label}底背离确认 · 小齿轮向上传导"
            if focus_confirmed
            else f"{focus_name} {focus_label}底背离孕育 · 等待确认"
        )
    elif focus_dir == "BEAR":
        headline = (
            f"{focus_name} {focus_label}顶背离确认 · 谨防冲高回落"
            if focus_confirmed
            else f"{focus_name} {focus_label}顶背离孕育 · 等待确认"
        )
    else:
        scope = "六大" if len(items) >= 6 else f"{len(items)}大"
        headline = f"{scope}指数暂无多周期背离共振 · 耐心等待"

    # 一句话：空间 + 左右侧 + 有效期（全部取自真值）
    nearest_name = fib.get("nearest_level_name") or "—"
    nearest_price = fib.get("nearest_level_price")
    deviation = fib.get("deviation_pct")
    if nearest_price is None:
        space_short = "空间数据暂缺"
    elif deviation is not None and abs(float(deviation)) <= 1.2:
        space_short = f"贴近{nearest_name} {_fmt_num(nearest_price)}"
    elif deviation is not None and abs(float(deviation)) <= 3.0:
        space_short = f"临近{nearest_name} {_fmt_num(nearest_price)}"
    else:
        space_short = f"处于波段区间（距{nearest_name} {_fmt_num(deviation)}%）"
    side_short = vol_side.get("trading_side") or "量能数据暂缺"
    expected_duration = PERIOD_META[focus_period]["expected_duration"] if focus_dir in ("BULL", "BEAR") else "常态跟踪"
    if focus_dir in ("BULL", "BEAR") or (focus and focus.get("direction") not in (None, "NONE")):
        one_liner = f"{space_short}，{side_short}，先按{expected_duration}看"
    else:
        one_liner = "各周期暂无背离结构，先等小齿轮出现底背离金叉再谈升级"

    # 3 个数字
    vol_ratio = vol_side.get("volume_ratio")
    if vol_ratio is None:
        vol_value = "—"
    elif float(vol_ratio) >= 1.15:
        vol_value = "放大"
    elif float(vol_ratio) >= 0.9:
        vol_value = "温和"
    else:
        vol_value = "未放大"
    metrics = [
        {
            "label": "最高级别",
            "value": focus_label,
            "note": status_short.get(focus_info.get("status"), "结构观察"),
        },
        {
            "label": "最强指数",
            "value": focus_name,
            "note": "DIF 抬高" if focus_dir == "BULL" else ("DIF 走低" if focus_dir == "BEAR" else "结构观察"),
        },
        {
            "label": "量能",
            "value": vol_value,
            "note": (vol_side.get("trading_side") or "—") if vol_ratio is not None else "日线量能暂缺",
        },
    ]

    next_gear = NEXT_GEAR_MAP.get(focus_period, "更大周期")
    next_label = PERIOD_META[next_gear]["label"] if next_gear in PERIOD_META else next_gear
    if focus_dir == "BULL":
        upgrade_condition = f"{focus_label} DIF 上穿 0 轴且{next_label}放量 → 升级{next_label}级别"
    elif focus_dir == "BEAR":
        upgrade_condition = f"{focus_label} DIF 下穿 0 轴且{next_label}放量 → 扩散至{next_label}级别"
    else:
        upgrade_condition = "等待 15m/30m 出现底背离金叉 → 逐步升级至更大周期"

    inv_price = focus_info.get("invalidation_price")
    inv_dif = focus_info.get("p2_dif")
    if focus_dir == "BULL":
        inv_text = (
            f"跌破 {_fmt_num(inv_price)} 且 DIF 跌破 {_fmt_num(inv_dif, 3)} "
            f"则本次底背离{'作废' if focus_confirmed else '结构失效'}"
        )
    elif focus_dir == "BEAR":
        inv_text = (
            f"突破 {_fmt_num(inv_price)} 且 DIF 突破 {_fmt_num(inv_dif, 3)} "
            f"则本次顶背离{'作废' if focus_confirmed else '结构失效'}"
        )
    else:
        inv_text = "暂无有效背离结构，不设失效位"
    invalidation = {"price": inv_price, "dif": inv_dif, "text": inv_text}

    chart_periods = [p for p in SUPPORTED_PERIODS if p in target_periods] or list(SUPPORTED_PERIODS)

    return {
        "signal_light": signal_light,
        "headline": headline,
        "one_liner": one_liner,
        "focus_code": focus_code,
        "focus_period": focus_period,
        "expected_duration": expected_duration,
        "metrics": metrics,
        "upgrade_condition": upgrade_condition,
        "invalidation": invalidation,
        "chart_periods": chart_periods,
    }


def scan_index_macd_divergence(
    indices: str | list[str] | None = None,
    periods: str | list[str] | None = None,
) -> dict[str, Any]:
    """扫描指定大盘宽基指数的多周期 MACD 顶底背离、齿轮咬合链及三维时空共振真值。"""
    target_indices = parse_indices_param(indices)
    target_periods = parse_periods_param(periods)
    now_cn = datetime.now(_CN_TZ).strftime("%Y-%m-%d %H:%M:%S")

    with ThreadPoolExecutor(max_workers=min(6, max(1, len(target_indices)))) as pool:
        futures = [pool.submit(_scan_single_index, code, target_periods) for code in target_indices]
        items = [fut.result() for fut in futures]

    bull_indices = [it["name"] for it in items if it["direction"] == "BULLISH"]
    bear_indices = [it["name"] for it in items if it["direction"] == "BEARISH"]

    if len(bull_indices) >= 2:
        resonance_score = f"多指数底背离同步共振（{'、'.join(bull_indices)} 同步触发）"
    elif len(bear_indices) >= 2:
        resonance_score = f"多指数顶背离同步警示（{'、'.join(bear_indices)} 同步触发）"
    elif bull_indices or bear_indices:
        active = bull_indices + bear_indices
        resonance_score = f"局部指数先行背离（{'、'.join(active)} 触发，其余宽基指数分化）"
    else:
        resonance_score = "六大指数常态趋势运行（当前无多周期顶底背离共振）"

    level_order = {"CRITICAL": 3, "WARNING": 2, "WATCH": 1, "NORMAL": 0}
    highest_alert = max((it["alert_level"] for it in items), key=lambda lv: level_order.get(lv, 0), default="NORMAL")

    return {
        "ok": True,
        "skill_id": "hunter_index_macd_divergence_alert",
        "scan_time": now_cn,
        "indices_queried": target_indices,
        "periods_queried": target_periods,
        "overall_alert_level": highest_alert,
        "render_hints": _build_render_hints(items, target_periods),
        "market_sync_summary": {
            "bottom_divergence_indices": bull_indices,
            "top_divergence_indices": bear_indices,
            "multi_index_resonance_score": resonance_score,
            "overall_alert_level": highest_alert,
        },
        "indices": items,
    }


_TD_EVENT_RANK = {"countdown13": 0, "tdst_break": 1, "risk_break": 2, "setup9": 3}


def _td_direction_label(direction: str) -> str:
    return "买入" if direction == "buy" else "卖出"


def _td_alert_text(name: str, period_label: str, ev: dict[str, Any]) -> str:
    """TD 告警文案：只写事实 + 大白话，不写买卖点、不写胜率。"""
    direction = str(ev.get("direction") or "")
    side = _td_direction_label(direction)
    ev_type = str(ev.get("type") or "")
    if ev_type == "setup9":
        perfect = "完美" if ev.get("perfected") else "普通"
        line_name = "支撑" if direction == "buy" else "阻力"
        return (
            f"{name} {period_label}{side}结构 9 完成（{perfect}），"
            f"TDST {line_name} {_fmt_num(ev.get('tdst'))}。属于预警，不是买卖建议。"
        )
    if ev_type == "countdown13":
        return (
            f"{name} {period_label}{side} Countdown 13 完成，收盘 {_fmt_num(ev.get('price'))}，"
            f"风险线 {_fmt_num(ev.get('risk_level'))}。属于衰竭关注，不是买卖建议。"
        )
    if ev_type == "tdst_break":
        line_name = "支撑" if direction == "buy" else "阻力"
        verb = "跌破" if direction == "buy" else "突破"
        return (
            f"{name} {period_label}{side}结构的 TDST {line_name} "
            f"{_fmt_num(ev.get('tdst'))} 被收盘{verb}，原预警失效。"
        )
    if ev_type == "risk_break":
        verb = "跌破" if direction == "buy" else "突破"
        return (
            f"{name} {period_label}{side} Countdown 13 的风险线 "
            f"{_fmt_num(ev.get('risk_level'))} 被收盘{verb}，原 13 信号失效。"
        )
    return f"{name} {period_label}九转事件：{ev_type}。"


def _td_alert_payload(
    item: dict[str, Any],
    period: str,
    period_label: str,
    last_day: str,
    ev: dict[str, Any],
) -> dict[str, Any]:
    ev_type = str(ev.get("type") or "")
    direction = str(ev.get("direction") or "")
    return {
        "code": item.get("code"),
        "name": item.get("name"),
        "period": period,
        "period_label": period_label,
        "type": ev_type,
        "event": ev_type,
        "direction": direction,
        "direction_label": _td_direction_label(direction),
        "t": ev.get("t"),
        "price": ev.get("price"),
        "tdst": ev.get("tdst"),
        "risk_level": ev.get("risk_level"),
        "perfected": ev.get("perfected"),
        # setup9 只进每日摘要，不即时刷屏；13 与两种失效事件即时。
        "immediate": ev_type in ("countdown13", "tdst_break", "risk_break"),
        "rule_version": TD_RULE_VERSION,
        # 同一指数 + 周期 + 事件 + 方向 + 交易日，只发一次。
        "dedupe_key": f"td:{last_day}:{item.get('code')}:{period}:{ev_type}:{direction}",
        "text": _td_alert_text(
            str(item.get("name") or ""), period_label, ev
        ),
    }


def build_td_alerts_from_scan(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """从扫描结果里取「最后一个已收盘交易日」的九转事件。

    返回 ``(即时告警, 每日摘要)``：Countdown 13 / TDST 失效 / Risk 失效即时；
    Setup 9 只进每日摘要。只读六个核心周期，绝不把 1m/10m/45d 等图表周期算进来。
    """
    immediate: list[dict[str, Any]] = []
    digest: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        periods = item.get("periods") or {}
        for p in CORE_PERIODS:
            td = (periods.get(p) or {}).get("td_summary")
            if not isinstance(td, dict) or td.get("status") != "ok":
                continue
            last_day = str(td.get("last_bar_t") or "")[:10]
            if not last_day:
                continue
            label = (PERIOD_META.get(p) or {}).get("label", p)
            for ev in td_alert_events(td, include_setup9=True):
                payload = _td_alert_payload(item, p, label, last_day, ev)
                if payload["dedupe_key"] in seen:
                    continue
                seen.add(payload["dedupe_key"])
                if payload["immediate"]:
                    immediate.append(payload)
                else:
                    digest.append(payload)
    rank = {"countdown13": 0, "tdst_break": 1, "risk_break": 2, "setup9": 3}

    def _period_rank(p: str) -> int:
        return int((PERIOD_META.get(p) or {}).get("gear_order") or 0)

    # 同类型事件里大周期优先（日/周在前），避免 5 分钟失效刷在最上面。
    immediate.sort(key=lambda a: (rank.get(a["type"], 9), -_period_rank(a["period"]), str(a.get("t") or "")))
    digest.sort(key=lambda a: (-_period_rank(a["period"]), str(a.get("t") or "")))
    return immediate, digest


def mark_td_alerts_sent(events: list[dict[str, Any]], ttl_seconds: int = 86400) -> list[dict[str, Any]]:
    """推送链路专用的「同一交易日只发一次」闸门。

    拉取式告警面板不调用它（否则用户刷新一次就再也看不到当天事件）。
    Redis 不可用时全部放行：宁可不漏，也不因缓存故障把告警吞掉。
    """
    if not events:
        return []
    try:
        import os

        import redis as _redis_mod

        client = _redis_mod.Redis.from_url(
            os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True
        )
        out: list[dict[str, Any]] = []
        for ev in events:
            key = str(ev.get("dedupe_key") or "")
            if not key:
                out.append(ev)
                continue
            if client.set(key, "1", nx=True, ex=ttl_seconds):
                out.append(ev)
        return out
    except Exception as exc:  # noqa: BLE001 - 缓存故障不阻断告警
        logger.warning("[index_macd] TD 告警去重失败，全部放行: {}", exc)
        return list(events)


def build_index_macd_alerts(include_watch: bool = True) -> dict[str, Any]:
    """扫描全部 6 大核心大盘指数，构建前端 `/chat` 自动预警提示卡与三大核心指数实时哨兵状态胶囊。"""
    full_scan = scan_index_macd_divergence(indices="all", periods=["5m", "15m", "30m", "60m", "1d", "1w"])
    items = full_scan["indices"]
    by_code = {it["code"]: it for it in items}

    # 九转事件：只扫六个核心周期，只取最后一个已收盘交易日；Setup 9 进摘要。
    td_immediate, td_digest = build_td_alerts_from_scan(items)
    td_by_code: dict[str, list[dict[str, Any]]] = {}
    for ev in td_immediate + td_digest:
        td_by_code.setdefault(str(ev.get("code") or ""), []).append(ev)

    alerts: list[dict[str, Any]] = []
    for it in items:
        gd = it["gear_detail"]
        active_periods = (
            gd["bullish_confirmed_periods"]
            + gd["bearish_confirmed_periods"]
            + gd["bullish_brewing_periods"]
            + gd["bearish_brewing_periods"]
        )
        has_divergence = len(active_periods) > 0
        if not has_divergence and not include_watch:
            continue

        # 选出最具代表性的周期（优先背离最高周期，否则选 60m 或 1d）
        focus_p = it["highest_resonance_period"] or ("60m" if "60m" in it["periods"] else "1d")
        p_info = it["periods"].get(focus_p) or it["periods"].get("1d") or {}
        fib = it["confluence"]["fibonacci_retracement"]
        time_win = it["confluence"]["fibonacci_time_window"]
        vol_side = it["confluence"]["volume_and_side"]

        if has_divergence:
            trig_labels = [PERIOD_META[p]["label"] for p in active_periods]
            sig_type = "底背离" if it["direction"] == "BULLISH" else "顶背离"
            title = f"【大盘背离哨兵 · {'/'.join(trig_labels)}{sig_type}触发】"
            prompt_text = (
                f"请调用大盘多周期 MACD 背离工具，深度拆解【{it['name']}({it['code']})】当前触发的 "
                f"{'/'.join(trig_labels)} MACD {sig_type}信号（最新点位 {it['latest_price']}，"
                f"{p_info.get('period_label', '')}极值 DIF: {p_info.get('p1_dif') if p_info.get('p1_dif') is not None else '—'} → {p_info.get('p2_dif') if p_info.get('p2_dif') is not None else p_info.get('dif')}，最新 DIF: {p_info.get('dif')}），"
                f"并结合上证指数、创业板指、科创50的 15分钟/30分钟/60分钟/日线/周线齿轮咬合状态，"
                f"告诉我这波信号能管几天、黄金分割支撑阻力位（0.382/0.5/0.618）及失效防守点位在哪？"
            )
        else:
            title = f"【大盘多周期哨兵 · {it['name']}实时多周期雷达】"
            prompt_text = (
                f"帮我扫描当前上证指数、创业板指和科创50（重点拆解【{it['name']}({it['code']})】最新点位 {it['latest_price']}）"
                f"的 15分钟/30分钟/60分钟/日线/周线 MACD 是否出现底背离或顶背离共振，并告诉我能管几天、黄金分割支撑阻力位在哪"
            )

        alerts.append({
            "code": it["code"],
            "name": it["name"],
            "latest_price": it["latest_price"],
            "change_pct": it["change_pct"],
            "quote_time": it["quote_time"],
            "triggered": has_divergence,
            "alert_level": it["alert_level"],
            "direction": it["direction"],
            "title": title,
            "triggered_periods": active_periods,
            "triggered_period_labels": [PERIOD_META[p]["label"] for p in active_periods],
            "focus_period": focus_p,
            "focus_period_label": PERIOD_META.get(focus_p, {}).get("label", focus_p),
            "status": p_info.get("status"),
            "status_label": p_info.get("status_label"),
            "dif": p_info.get("dif"),
            "dea": p_info.get("dea"),
            "macd_hist": p_info.get("macd_hist"),
            "p1_price": p_info.get("p1_price"),
            "p1_time": p_info.get("p1_time"),
            "p1_dif": p_info.get("p1_dif"),
            "p2_price": p_info.get("p2_price"),
            "p2_time": p_info.get("p2_time"),
            "p2_dif": p_info.get("p2_dif"),
            "expected_duration": it["expected_duration"],
            "invalidation_price": p_info.get("invalidation_price"),
            "gear_chain_summary": it["gear_chain_summary"],
            "fibonacci_key_level_name": fib.get("nearest_level_name"),
            "fibonacci_key_level_price": fib.get("nearest_level_price"),
            "fib_0382": fib.get("fib_0382"),
            "fib_0500": fib.get("fib_0500"),
            "fib_0618": fib.get("fib_0618"),
            "time_window_verdict": time_win.get("time_verdict"),
            "trading_side": vol_side.get("trading_side"),
            "position_cap": vol_side.get("position_cap"),
            "volume_ratio": vol_side.get("volume_ratio"),
            "action_prompt": prompt_text,
            "td_events": td_by_code.get(str(it["code"]), []),
            "capsule_periods": {
                cp: {
                    "label": PERIOD_META[cp]["label"],
                    "status": (it["periods"].get(cp) or {}).get("status", "UNAVAILABLE"),
                    "status_label": (it["periods"].get(cp) or {}).get("status_label", "—"),
                    "dif": (it["periods"].get(cp) or {}).get("dif"),
                    "dea": (it["periods"].get(cp) or {}).get("dea"),
                    "cross_state": (it["periods"].get(cp) or {}).get("cross_state", "—"),
                }
                for cp in ("15m", "30m", "60m", "1d")
            },
        })

    # 排序：先排已触发背离的指数（按 CRITICAL > WARNING > WATCH），再排三大核心指数
    level_rank = {"CRITICAL": 3, "WARNING": 2, "WATCH": 1, "NORMAL": 0}
    core_rank = {"000001.SH": 3, "399006.SZ": 2, "000688.SH": 1}
    alerts.sort(
        key=lambda a: (
            1 if a["triggered"] else 0,
            level_rank.get(a["alert_level"], 0),
            core_rank.get(a["code"], 0),
        ),
        reverse=True,
    )

    triggered_count = sum(1 for a in alerts if a["triggered"])

    # 三大核心指数（上证指数 / 创业板指 / 科创50）的 15m / 30m / 60m / 1d 实时状态胶囊
    core_capsules: list[dict[str, Any]] = []
    for c_code in DEFAULT_THREE_INDICES:
        it = by_code.get(c_code)
        if not it:
            continue
        core_capsules.append({
            "code": it["code"],
            "name": it["name"],
            "latest_price": it["latest_price"],
            "change_pct": it["change_pct"],
            "alert_level": it["alert_level"],
            "direction": it["direction"],
            "gear_chain_summary": it["gear_chain_summary"],
            "expected_duration": it["expected_duration"],
            "fib_0382": it["confluence"]["fibonacci_retracement"].get("fib_0382"),
            "fib_0500": it["confluence"]["fibonacci_retracement"].get("fib_0500"),
            "fib_0618": it["confluence"]["fibonacci_retracement"].get("fib_0618"),
            "nearest_fib_name": it["confluence"]["fibonacci_retracement"].get("nearest_level_name"),
            "nearest_fib_price": it["confluence"]["fibonacci_retracement"].get("nearest_level_price"),
            "periods": {
                cp: {
                    "label": PERIOD_META[cp]["label"],
                    "status": (it["periods"].get(cp) or {}).get("status", "UNAVAILABLE"),
                    "status_label": (it["periods"].get(cp) or {}).get("status_label", "—"),
                    "dif": (it["periods"].get(cp) or {}).get("dif"),
                    "dea": (it["periods"].get(cp) or {}).get("dea"),
                    "macd_hist": (it["periods"].get(cp) or {}).get("macd_hist"),
                    "p1_dif": (it["periods"].get(cp) or {}).get("p1_dif"),
                    "p2_dif": (it["periods"].get(cp) or {}).get("p2_dif"),
                    "cross_state": (it["periods"].get(cp) or {}).get("cross_state", "—"),
                    "expected_duration": (it["periods"].get(cp) or {}).get("expected_duration", "—"),
                    "invalidation_price": (it["periods"].get(cp) or {}).get("invalidation_price"),
                }
                for cp in ("15m", "30m", "60m", "1d")
            },
        })

    market_banner = {
        "scan_time": full_scan["scan_time"],
        "overall_alert_level": full_scan["overall_alert_level"],
        "triggered_count": triggered_count,
        "has_active_divergence": triggered_count > 0,
        "resonance_summary": full_scan["market_sync_summary"]["multi_index_resonance_score"],
        "bottom_divergence_indices": full_scan["market_sync_summary"]["bottom_divergence_indices"],
        "top_divergence_indices": full_scan["market_sync_summary"]["top_divergence_indices"],
        "default_deep_dive_prompt": (
            alerts[0]["action_prompt"]
            if alerts
            else "帮我扫描当前上证指数、创业板指和科创50的 15分钟/30分钟/60分钟/日线 MACD 是否出现底背离或顶背离共振，并告诉我能管几天、黄金分割支撑阻力位在哪"
        ),
    }

    return {
        "ok": True,
        "skill_id": "hunter_index_macd_divergence_alert",
        "scan_time": full_scan["scan_time"],
        "triggered_count": triggered_count,
        "market_banner": market_banner,
        "core_capsules": core_capsules,
        "alerts": alerts,
        # 九转（TD 序列）事件：即时 / 每日摘要分开，规则版本随包返回。
        "td_rule_version": TD_RULE_VERSION,
        "td_alerts": td_immediate,
        "td_daily_digest": td_digest,
    }


def format_truth_context_for_llm(indices: str | list[str] | None = "all") -> str:
    """生成注入聊天大模型的「结论优先」确定性真值文本（≤ 1500 字符）。

    旧版把 6 指数 × 6 周期逐格展开（约 7000 字符），模型倾向于整段复述。
    新版只给结论、有信号指数各一行、聚焦指数详情与末尾硬约束；逐格数字
    仍由工具返回的 render_hints 携带，正文一律禁止复述。
    """
    data = scan_index_macd_divergence(indices=indices, periods=["5m", "15m", "30m", "60m", "1d", "1w"])
    items = data.get("indices") or []
    hints = data.get("render_hints") or {}
    status_short = {
        "BULLISH_CONFIRMED": "底背离确认",
        "BULLISH_BREWING": "底背离孕育",
        "BEARISH_CONFIRMED": "顶背离确认",
        "BEARISH_BREWING": "顶背离孕育",
        "NEUTRAL_BULL": "常态多头",
        "NEUTRAL_BEAR": "常态空头",
        "UNAVAILABLE": "暂无数据",
    }
    light_cn = {"GREEN": "🟢机会观察", "RED": "🔴风险防范", "YELLOW": "🟡耐心等待"}.get(
        hints.get("signal_light") or "", "🟡耐心等待"
    )

    header = [
        "【结论优先真值 · 大盘多周期MACD背离】",
        f"- 扫描时间：{data.get('scan_time') or '—'}（真实K线确定性计算）",
        f"- 全市场：{(data.get('market_sync_summary') or {}).get('multi_index_resonance_score') or '—'}",
        f"- 信号灯：{light_cn} | {hints.get('headline') or '—'}",
        f"- 操作口径：{hints.get('one_liner') or '—'}",
        f"- 有效期：{hints.get('expected_duration') or '—'} | 升级条件：{hints.get('upgrade_condition') or '—'}",
        "- 扫描范围：" + "、".join(f"{it['name']} ({it['code']})" for it in items),
    ]

    signal_lines: list[str] = []
    no_signal: list[str] = []
    for it in items:
        gd = it.get("gear_detail") or {}
        active = (
            (gd.get("bullish_confirmed_periods") or [])
            + (gd.get("bearish_confirmed_periods") or [])
            + (gd.get("bullish_brewing_periods") or [])
            + (gd.get("bearish_brewing_periods") or [])
        )
        if not active:
            no_signal.append(f"{it['name']} ({it['code']})")
            continue
        p = max(active, key=lambda x: PERIOD_META[x]["gear_order"])
        info = (it.get("periods") or {}).get(p) or {}
        sig_cn = status_short.get(info.get("status"), "状态未知")
        signal_lines.append(
            f"- {it['name']} ({it['code']}) {PERIOD_META[p]['label']}{sig_cn} | "
            f"DIF {_fmt_num(info.get('dif'), 3)} | "
            f"P1 {_fmt_num(info.get('p1_price'))}/DIF {_fmt_num(info.get('p1_dif'), 3)} → "
            f"P2 {_fmt_num(info.get('p2_price'))}/DIF {_fmt_num(info.get('p2_dif'), 3)} | "
            f"失效位 {_fmt_num(info.get('invalidation_price'))}"
        )

    no_signal_line = "- 无信号：" + ("、".join(no_signal) if no_signal else "无")

    # 九转：每个指数只挑「周期级别最高、且有事件」的一条，避免把 6×6 逐格摊开。
    td_lines: list[str] = []
    for it in items:
        best: tuple[int, str, dict[str, Any]] | None = None
        for p in CORE_PERIODS:
            td = ((it.get("periods") or {}).get(p) or {}).get("td_summary")
            if not isinstance(td, dict) or td.get("status") != "ok":
                continue
            has_event = bool(td.get("events")) or td.get("setup_completed") or (td.get("setup_count") or 0) > 0
            if not has_event:
                continue
            rank = int((PERIOD_META.get(p) or {}).get("gear_order") or 0)
            if best is None or rank > best[0]:
                best = (rank, p, td)
        if not best:
            continue
        _, p, td = best
        direction = str(td.get("direction") or "")
        side = "买入" if direction == "buy" else "卖出" if direction == "sell" else ""
        if td.get("countdown_completed"):
            phase = "Countdown 13 完成"
        elif td.get("setup_completed"):
            phase = "Setup 9 完成"
        else:
            phase = f"Setup {int(td.get('setup_count') or 0)}/9 进行中"
        bits = [f"{it['name']} {PERIOD_META[p]['label']}{side}结构：{phase}"]
        if td.get("setup_completed"):
            bits.append("完美" if td.get("setup_perfected") else "普通")
            bits.append(f"Countdown {int(td.get('countdown_count') or 0)}/13")
        if td.get("tdst") is not None:
            bits.append(f"TDST {_fmt_num(td.get('tdst'))}")
        if td.get("risk_level") is not None:
            bits.append(f"风险线 {_fmt_num(td.get('risk_level'))}")
        if td.get("invalidated"):
            reason = "TDST 被突破" if td.get("invalid_reason") == "tdst_break" else "风险线被突破"
            bits.append(f"已失效（{reason}）")
        td_lines.append("- 九转：" + " · ".join(bits))
    td_lines = td_lines[:4]

    focus_code = hints.get("focus_code")
    focus_period = hints.get("focus_period") or "60m"
    focus_item = next((it for it in items if it.get("code") == focus_code), None)
    focus_label = PERIOD_META.get(focus_period, {}).get("label", focus_period)
    finfo = ((focus_item or {}).get("periods") or {}).get(focus_period) or {}
    focus_lines = [
        f"- 聚焦：{focus_item['name'] if focus_item else '—'} ({focus_code or '—'}) {focus_label} | "
        f"P1 {_fmt_num(finfo.get('p1_price'))}/DIF {_fmt_num(finfo.get('p1_dif'), 3)} → "
        f"P2 {_fmt_num(finfo.get('p2_price'))}/DIF {_fmt_num(finfo.get('p2_dif'), 3)} | "
        f"失效位 {_fmt_num(finfo.get('invalidation_price'))}",
    ]
    if focus_item:
        vol_side = ((focus_item.get("confluence") or {}).get("volume_and_side") or {})
        focus_lines.append(
            f"- 量能：日线量比 {_fmt_num(vol_side.get('volume_ratio'))} | {vol_side.get('trading_side') or '—'}"
        )

    suffix = (
        "- 硬约束：正文≤200字；禁止复述本表；数字只引用 render_hints；无数据写—；"
        "九转只写预警/关注/失效，不写买点、卖点、胜率或概率。"
    )
    tail = [no_signal_line] + focus_lines + [suffix]

    # 逐行收缩，保证总长度 ≤ 1500 字符（优先保留结论、九转事实、聚焦与硬约束）
    for n in range(len(signal_lines), -1, -1):
        for t in range(len(td_lines), -1, -1):
            body = list(signal_lines[:n]) + list(td_lines[:t])
            if n < len(signal_lines):
                body.append(f"- 其余 {len(signal_lines) - n} 个有信号指数详见 render_hints")
            if t < len(td_lines):
                body.append(f"- 其余 {len(td_lines) - t} 个指数九转详见 render_hints")
            text = "\n".join(header + body + tail)
            if len(text) <= 1500:
                return text
    # 理论上不会走到这里；兜底仍保证硬约束在末尾
    return "\n".join(header + tail)

