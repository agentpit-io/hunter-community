#!/usr/bin/env python3
"""`broker_market` —— P0 券商行情与交易日历只读 MCP 服务。

提供 8 个只读工具：
1. `get_quote`：获取实时或延时报价快照（含最新价、昨收、开高低、成交量额、涨跌停价、停复牌状态）
2. `get_kline`：获取日/周/月/分钟历史 K 线（强制显式声明复权方式：前复权/后复权/不复权）
3. `get_orderbook`：获取五档/十档买卖盘口深度与委比
4. `get_market_status`：获取市场当前交易阶段（盘前/交易中/午休/已收盘/休市）
5. `get_market_overview`：获取核心宽基指数、两市成交额、涨跌家数与领涨领跌行业概览
6. `get_market_calendar`：获取交易日历（区分交易日、节假日、半日市）
7. `get_technical_indicators`：确定性计算 7 大类 56 项技术指标
8. `scan_index_macd_divergence`：扫描六大宽基指数多周期 MACD 顶底背离（紧凑 payload，供聊天富卡片渲染）

前 7 个返回 `BrokerDataEnvelope`；`scan_index_macd_divergence` 返回内部扫描接口的紧凑化结果。
全部经过 `hca_size_guard` 16KB 三档大小闸。
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _shared import dump_guarded_envelope, get_router, run_stdio_mcp_server  # noqa: E402
from hca_size_guard import fit as _size_guard_fit  # noqa: E402
from app.providers.broker.envelope import BrokerDataEnvelope, format_iso_dt  # noqa: E402
from app.services.indicators import calculate_all_56_indicators  # noqa: E402
from app.services.market_time import market_tz  # noqa: E402
from datetime import datetime  # noqa: E402

SERVER_NAME = "broker_market"
SERVER_VERSION = "3.2.0"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_quote",
        "description": "查询股票/ETF实时或收盘报价快照（严格区分行情时间 as_of 与抓取时间 retrieved_at，停牌字段返回 null 绝不填 0）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "证券代码，如 600000.SH / 600036.SH / 510300.SH"},
                "market": {"type": "string", "enum": ["CN_A", "HK", "US"], "default": "CN_A"},
                "as_of": {"type": "string", "description": "指定历史行情时点（ISO-8601，可选）"},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_kline",
        "description": "查询历史 K 线序列（必须显式指定 adjustment 复权方式：前复权 / 后复权 / 不复权）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "证券代码，如 600036.SH"},
                "market": {"type": "string", "enum": ["CN_A", "HK", "US"], "default": "CN_A"},
                "period": {"type": "string", "default": "1d", "description": "K线周期：1d / 1w / 1m / 60m"},
                "start": {"type": "string", "description": "起始日期 YYYY-MM-DD（可选）"},
                "end": {"type": "string", "description": "结束日期 YYYY-MM-DD（可选）"},
                "adjustment": {
                    "type": "string",
                    "enum": ["前复权", "后复权", "不复权", "qfq", "hfq", "none"],
                    "default": "前复权",
                    "description": "复权方式（必填，默认前复权）",
                },
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_orderbook",
        "description": "查询五档/十档买卖盘口深度、买卖价差与委比",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "证券代码，如 600000.SH"},
                "market": {"type": "string", "enum": ["CN_A", "HK", "US"], "default": "CN_A"},
                "levels": {"type": "integer", "default": 5, "description": "盘口档位数（5 或 10）"},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_market_status",
        "description": "查询市场当前交易状态（是否交易日、当前所处时段：盘前/集合竞价/连续竞价/已收盘/休市）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "market": {"type": "string", "enum": ["CN_A", "HK", "US"], "default": "CN_A"},
                "as_of": {"type": "string", "description": "查询时点（ISO-8601，可选）"},
            },
        },
    },
    {
        "name": "get_market_overview",
        "description": "查询全市场概览（核心宽基指数表现、两市总成交额、涨跌停家数、领涨领跌行业）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "market": {"type": "string", "enum": ["CN_A", "HK", "US"], "default": "CN_A"},
                "as_of": {"type": "string", "description": "查询时点（ISO-8601，可选）"},
            },
        },
    },
    {
        "name": "get_market_calendar",
        "description": "查询市场交易日历（区分交易日、节假日休市与半日市）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "market": {"type": "string", "enum": ["CN_A", "HK", "US"], "default": "CN_A"},
                "start_date": {"type": "string", "description": "起始日期 YYYY-MM-DD"},
                "end_date": {"type": "string", "description": "结束日期 YYYY-MM-DD"},
            },
        },
    },
    {
        "name": "get_technical_indicators",
        "description": "调用确定性计算引擎（app/services/indicators/）计算 7 大类 56 项技术指标与多空冲突告警（严禁大模型心算 MA/MACD/RSI/KDJ）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "证券代码，如 600588.SH / 600036.SH"},
                "market": {"type": "string", "enum": ["CN_A", "HK", "US"], "default": "CN_A"},
                "adjustment": {
                    "type": "string",
                    "enum": ["前复权", "后复权", "不复权", "qfq", "hfq", "none"],
                    "default": "前复权",
                    "description": "复权方式（必填，默认前复权）",
                },
                "bars": {"type": "integer", "default": 260, "description": "K 线根数（默认 260）"},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "scan_index_macd_divergence",
        "description": (
            "扫描上证/创业板/科创50/深证成指/沪深300/中证500 等宽基指数的多周期 MACD 顶底背离，"
            "返回紧凑结构化结果（render_hints 结论 + 6 指数 × 周期矩阵 + 黄金分割/时间窗/量能共振）。"
            "聊天富卡片直接消费本工具的返回值。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "indices": {
                    "type": "string",
                    "default": "all",
                    "description": "指数代码，逗号分隔；all = 六大宽基指数",
                },
                "periods": {
                    "type": "string",
                    "default": "5m,15m,30m,60m,1d,1w",
                    "description": "周期，逗号分隔：5m / 15m / 30m / 60m / 1d / 1w",
                },
            },
        },
    },
]


# ── scan_index_macd_divergence · 内部扫描接口 → 紧凑 payload ─────────────
# 完整扫描结果 30KB+，远超 MCP 16KB 大小闸；这里只保留富卡片与结论条所需字段：
#   · 去掉 truth_context（BFF 已单独注入，工具返回不需要重复）
#   · periods 只留矩阵状态与 P1/P2 关键数值
#   · confluence 只留卡片实际读取的字段（长段判词不进聊天 payload）
_SCAN_TOP_KEYS = (
    "ok",
    "skill_id",
    "scan_time",
    "overall_alert_level",
    "render_hints",
    "market_sync_summary",
)
_SCAN_INDEX_KEYS = (
    "code",
    "name",
    "latest_price",
    "change_pct",
    "alert_level",
    "direction",
    "gear_chain_summary",
    "expected_duration",
)
_SCAN_PERIOD_KEYS = (
    "status",
    "status_label",
    "dif",
    "dea",
    "macd_hist",
    "p1_price",
    "p1_time",
    "p1_dif",
    "p2_price",
    "p2_time",
    "p2_dif",
    "invalidation_price",
)
_SCAN_CONFLUENCE_KEYS = {
    "fibonacci_retracement": (
        "fib_0382",
        "fib_0500",
        "fib_0618",
        "swing_high",
        "swing_low",
        "nearest_level_name",
        "nearest_level_price",
        "deviation_pct",
    ),
    "fibonacci_time_window": ("hit_window", "window_distance", "nearest_fib_window"),
    "volume_and_side": ("volume_ratio", "trading_side"),
}
_TIME_RE = re.compile(r"^(\d{4})-(\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?$")


def _short_time(value: Any) -> Any:
    """`2026-12-04 15:00` → `12-04 15:00`；带时区的原样返回。"""
    if not isinstance(value, str):
        return value
    m = _TIME_RE.match(value)
    if not m:
        return value
    return m.group(2) + (f" {m.group(3)}" if m.group(3) else "")


def _short_status_label(value: Any) -> Any:
    """去掉状态标签里的括号解释，只留矩阵 tooltip 需要的短标签。"""
    if isinstance(value, str) and "（" in value:
        return value.split("（", 1)[0]
    return value


def _compact_scan(raw: dict[str, Any], *, drop_times: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {k: raw.get(k) for k in _SCAN_TOP_KEYS if k in raw}
    indices: list[dict[str, Any]] = []
    for item in raw.get("indices") or []:
        entry = {k: item.get(k) for k in _SCAN_INDEX_KEYS if k in item}
        periods: dict[str, Any] = {}
        for period, info in (item.get("periods") or {}).items():
            if not isinstance(info, dict):
                continue
            cell: dict[str, Any] = {}
            for key in _SCAN_PERIOD_KEYS:
                if key not in info:
                    continue
                if drop_times and key in ("p1_time", "p2_time"):
                    continue
                value = info.get(key)
                if key in ("p1_time", "p2_time"):
                    value = _short_time(value)
                elif key == "status_label":
                    value = _short_status_label(value)
                cell[key] = value
            periods[period] = cell
        entry["periods"] = periods
        confluence = item.get("confluence") or {}
        entry["confluence"] = {
            group: {k: (confluence.get(group) or {}).get(k) for k in keys}
            for group, keys in _SCAN_CONFLUENCE_KEYS.items()
        }
        indices.append(entry)
    out["indices"] = indices
    return out


def _call_internal_scan(indices: str, periods: str) -> dict[str, Any]:
    base = (os.getenv("HERMES_API_URL") or "http://172.17.0.1:8000").rstrip("/")
    query = urllib.parse.urlencode({"indices": indices, "periods": periods})
    url = f"{base}/api/internal/market/index_macd_divergence_scan?{query}"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    internal_key = os.getenv("HUNTER_INTERNAL_KEY", "")
    if internal_key:
        req.add_header("X-Hunter-Internal-Key", internal_key)
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def _scan_index_macd_divergence(arguments: dict[str, Any]) -> str:
    indices = arguments.get("indices") or "all"
    periods = arguments.get("periods") or "5m,15m,30m,60m,1d,1w"
    if isinstance(indices, (list, tuple)):
        indices = ",".join(str(x) for x in indices)
    if isinstance(periods, (list, tuple)):
        periods = ",".join(str(x) for x in periods)
    try:
        raw = _call_internal_scan(str(indices), str(periods))
        if not isinstance(raw, dict):
            raise ValueError(f"扫描接口返回非对象: {type(raw).__name__}")
        if raw.get("ok") is False:
            payload = {"ok": False, "error": raw.get("error") or raw.get("detail") or "scan failed"}
        else:
            compact = _compact_scan(raw)
            text = json.dumps(compact, ensure_ascii=False)
            if len(text.encode("utf-8")) > 16384:
                # 超预算时优先裁掉 p1_time / p2_time，不动矩阵状态。
                compact = _compact_scan(raw, drop_times=True)
                text = json.dumps(compact, ensure_ascii=False)
            return _size_guard_fit(
                text,
                tool=f"{SERVER_NAME}.scan_index_macd_divergence",
                max_bytes=16384,
            )
    except Exception as exc:  # noqa: BLE001 —— 任何异常都必须变成 ok:false，不能抛给 MCP 循环
        payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return json.dumps(payload, ensure_ascii=False)


def call_tool_sync(name: str, arguments: dict[str, Any], *, max_bytes: int | None = None) -> str:
    """同步调用 `broker_market` 工具并返回经 16KB 大小闸保护的 JSON 字符串。"""
    router = get_router()
    if name == "get_quote":
        env = router.get_quote(
            symbol=str(arguments["symbol"]),
            market=arguments.get("market", "CN_A"),
            as_of=arguments.get("as_of"),
        )
    elif name == "get_kline":
        adj = arguments.get("adjustment", "前复权")
        env = router.get_kline(
            symbol=str(arguments["symbol"]),
            market=arguments.get("market", "CN_A"),
            period=str(arguments.get("period", "1d")),
            start=arguments.get("start"),
            end=arguments.get("end"),
            adjustment=adj,
        )
    elif name == "get_orderbook":
        env = router.get_orderbook(
            symbol=str(arguments["symbol"]),
            market=arguments.get("market", "CN_A"),
            levels=int(arguments.get("levels", 5)),
        )
    elif name == "get_market_status":
        env = router.get_market_status(
            market=arguments.get("market", "CN_A"),
            as_of=arguments.get("as_of"),
        )
    elif name == "get_market_overview":
        env = router.get_market_overview(
            market=arguments.get("market", "CN_A"),
            as_of=arguments.get("as_of"),
        )
    elif name == "get_market_calendar":
        env = router.get_market_calendar(
            market=arguments.get("market", "CN_A"),
            start_date=arguments.get("start_date"),
            end_date=arguments.get("end_date"),
        )
    elif name == "get_technical_indicators":
        adj = arguments.get("adjustment", "前复权")
        mkt = arguments.get("market", "CN_A")
        k_env = router.get_kline(
            symbol=str(arguments["symbol"]),
            market=mkt,
            adjustment=adj,
        )
        bars_list = k_env.data if isinstance(k_env.data, list) else []
        res56 = calculate_all_56_indicators(bars_list, adjustment=adj, symbol=k_env.meta.symbol or str(arguments["symbol"]))
        res56.pop("by_category", None)
        compact_ind: dict[str, dict[str, Any]] = {}
        for i_code, i_item in (res56.get("indicators") or {}).items():
            entry: dict[str, Any] = {
                "name": i_item.get("name"),
                "category": i_item.get("category"),
                "value": i_item.get("value"),
                "unit": i_item.get("unit"),
                "percentile_20d": i_item.get("percentile_20d"),
                "signal_state": i_item.get("signal_state"),
            }
            if i_item.get("missing_reason"):
                entry["missing_reason"] = i_item["missing_reason"]
            compact_ind[i_code] = entry
        res56["indicators"] = compact_ind
        env = BrokerDataEnvelope.build(
            provider=k_env.meta.provider,
            market=mkt,
            symbol=k_env.meta.symbol or str(arguments["symbol"]),
            as_of=k_env.meta.as_of or "2026-11-13T15:00:00+08:00",
            retrieved_at=format_iso_dt(datetime.now(market_tz("CN_A"))),
            adjustment=adj,
            data=res56,
        )
    elif name == "scan_index_macd_divergence":
        return _scan_index_macd_divergence(arguments)
    else:
        raise ValueError(f"未知工具名: {name}")

    return dump_guarded_envelope(env, tool_name=f"{SERVER_NAME}.{name}", max_bytes=max_bytes)


if __name__ == "__main__":
    run_stdio_mcp_server(SERVER_NAME, SERVER_VERSION, TOOLS, call_tool_sync)
