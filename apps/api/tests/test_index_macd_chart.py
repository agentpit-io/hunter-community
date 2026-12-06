"""大盘指数 MACD 背离图表接口 / render_hints / 结论优先真值上下文测试。

覆盖：
- `/api/market/index-macd-divergence/chart` 字段契约、空值口径、limit 边界
- `scan_index_macd_divergence()` 返回的 `render_hints` 字段齐全
- `format_truth_context_for_llm()` 长度 ≤ 1500 且末尾带硬约束
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import market
from app.services.index_macd_divergence import (
    ALL_SIX_INDICES,
    CHART_MAX_LIMIT,
    CHART_MIN_LIMIT,
    format_truth_context_for_llm,
    scan_index_macd_divergence,
)

RENDER_HINT_KEYS = {
    "signal_light",
    "headline",
    "one_liner",
    "focus_code",
    "focus_period",
    "expected_duration",
    "metrics",
    "upgrade_condition",
    "invalidation",
    "chart_periods",
}


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(market.router, prefix="/api")
    return app


def test_chart_endpoint_contract_live():
    """图表接口：字段齐全、bars 与 MACD 序列等长、P1/P2/黄金分割/失效位契约。"""
    client = TestClient(_build_test_app())
    r = client.get("/api/market/index-macd-divergence/chart?code=000001.SH&period=60m&limit=120")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True, body.get("message")
    assert body["code"] == "000001.SH"
    assert body["period"] == "60m"
    assert body["period_label"] == "60分钟"
    assert isinstance(body["source"], str) and body["source"]

    bars = body["bars"]
    assert len(bars) > 0 and len(bars) <= 120
    for b in bars:
        assert set(b.keys()) == {"t", "o", "h", "l", "c", "v"}
        assert b["c"] is not None and b["c"] > 0
        # 拿不到的量必须是 None，绝不 0 填充
        assert b["v"] is None or b["v"] >= 0

    macd = body["macd"]
    assert len(macd["dif"]) == len(bars)
    assert len(macd["dea"]) == len(bars)
    assert len(macd["hist"]) == len(bars)

    markers = body["markers"]
    assert set(markers.keys()) == {"p1", "p2", "cross"}
    assert markers["cross"]["type"] in ("golden", "dead", "none")
    for k in ("p1", "p2"):
        assert set(markers[k].keys()) == {"t", "price", "dif"}

    levels = body["levels"]
    assert set(levels.keys()) == {
        "fib_0382",
        "fib_0500",
        "fib_0618",
        "swing_high",
        "swing_low",
        "invalidation",
    }

    meta = body["meta"]
    assert set(meta.keys()) == {"alert_level", "direction", "expected_duration"}


def test_chart_limit_bounds_live():
    """limit 边界：小于 20 夹到 20，大于 240 夹到 240。"""
    client = TestClient(_build_test_app())

    low = client.get("/api/market/index-macd-divergence/chart?code=000001.SH&period=60m&limit=5").json()
    assert low["ok"] is True
    assert len(low["bars"]) == CHART_MIN_LIMIT

    high = client.get("/api/market/index-macd-divergence/chart?code=000001.SH&period=60m&limit=999").json()
    assert high["ok"] is True
    assert len(high["bars"]) <= CHART_MAX_LIMIT
    assert len(high["bars"]) > CHART_MIN_LIMIT


def test_chart_unknown_index_and_period():
    """未知指数 / 未知周期返回明确错误，不伪造数据。"""
    client = TestClient(_build_test_app())

    bad_code = client.get("/api/market/index-macd-divergence/chart?code=NOT_AN_INDEX").json()
    assert bad_code["ok"] is False
    assert bad_code["error"] == "unknown_index"

    bad_period = client.get("/api/market/index-macd-divergence/chart?code=000001.SH&period=7m").json()
    assert bad_period["ok"] is False
    assert bad_period["error"] == "unknown_period"


def test_scan_render_hints_fields_live():
    """扫描结果必须携带完整 render_hints，metrics 固定 3 项且文案非空。"""
    data = scan_index_macd_divergence(indices="000001.SH", periods=["5m", "15m", "30m", "60m", "1d", "1w"])
    assert data["ok"] is True
    hints = data.get("render_hints")
    assert isinstance(hints, dict)
    assert set(hints.keys()) == RENDER_HINT_KEYS

    assert hints["signal_light"] in ("GREEN", "RED", "YELLOW")
    for key in ("headline", "one_liner", "focus_code", "focus_period", "expected_duration", "upgrade_condition"):
        assert isinstance(hints[key], str) and hints[key]
    assert hints["focus_code"] == "000001.SH"

    metrics = hints["metrics"]
    assert isinstance(metrics, list) and len(metrics) == 3
    assert [m["label"] for m in metrics] == ["最高级别", "最强指数", "量能"]
    for m in metrics:
        assert isinstance(m["value"], str) and m["value"]
        assert "note" in m

    invalidation = hints["invalidation"]
    assert set(invalidation.keys()) == {"price", "dif", "text"}
    assert isinstance(invalidation["text"], str) and invalidation["text"]
    # 拿不到必须是 None，绝不 0 填充
    assert invalidation["price"] is None or invalidation["price"] > 0
    assert invalidation["dif"] is None or isinstance(invalidation["dif"], float)

    assert len(hints["chart_periods"]) >= 1
    assert all(p in ("5m", "15m", "30m", "60m", "1d", "1w") for p in hints["chart_periods"])


def test_truth_context_length_and_hard_constraint_live():
    """注入文案结论优先：≤ 1500 字符、覆盖全部指数、末尾带硬约束。"""
    text = format_truth_context_for_llm("all")
    assert len(text) <= 1500, f"truth_context 长度 {len(text)} 超过 1500"
    assert "正文≤200字" in text
    assert "禁止复述本表" in text
    assert "数字只引用 render_hints" in text
    for code in ALL_SIX_INDICES:
        assert code in text

    client = TestClient(_build_test_app())
    r = client.get("/api/market/index-macd-divergence/context?indices=all")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert len(body["truth_context"]) <= 1500


# ─────────────────────────────────────────────────────────────────────
# 多周期信号包（P0）：_build_period_signal 状态映射 + chart-bundle 契约
# ─────────────────────────────────────────────────────────────────────

from datetime import date, timedelta

import pytest

from app.services import index_macd_divergence as imd
from app.services.index_macd_divergence import (
    SUPPORTED_PERIODS,
    _build_period_signal,
    build_index_macd_chart_bundle,
)


def _make_result(
    status: str,
    *,
    p1_time: str = "2026-10-31",
    p1_price: float | None = 3880.12,
    p1_dif: float | None = 1.234,
    p2_time: str = "2026-11-28",
    p2_price: float | None = 3912.34,
    p2_dif: float | None = -2.345,
):
    return {
        "status": status,
        "p1_time": p1_time,
        "p1_price": p1_price,
        "p1_dif": p1_dif,
        "p2_time": p2_time,
        "p2_price": p2_price,
        "p2_dif": p2_dif,
    }


def test_period_signal_status_to_tag():
    """状态 → 大白话标签：顶/底 × 周期；已确认落在 P2。"""
    weekly_top = _build_period_signal("1w", _make_result("BEARISH_CONFIRMED"))
    assert weekly_top is not None
    assert weekly_top["tag"] == "周顶"
    assert weekly_top["kind"] == "top"
    assert weekly_top["state"] == "confirmed"
    assert weekly_top["t"] == "2026-11-28"
    assert weekly_top["price"] == pytest.approx(3912.34)
    assert weekly_top["dif"] == pytest.approx(-2.345)

    daily_bottom = _build_period_signal("1d", _make_result("BULLISH_CONFIRMED"))
    assert daily_bottom is not None
    assert daily_bottom["tag"] == "日底"
    assert daily_bottom["kind"] == "bottom"
    assert daily_bottom["t"] == "2026-11-28"

    hourly_top = _build_period_signal("60m", _make_result("BEARISH_CONFIRMED"))
    assert hourly_top is not None
    assert hourly_top["tag"] == "60分顶"


def test_period_signal_brewing_uses_p1():
    """孕育中：用 P1 时间与价位，state=brewing。"""
    sig = _build_period_signal("1d", _make_result("BEARISH_BREWING"))
    assert sig is not None
    assert sig["state"] == "brewing"
    assert sig["tag"] == "日顶"
    assert sig["t"] == "2026-10-31"
    assert sig["price"] == pytest.approx(3880.12)
    assert sig["dif"] == pytest.approx(1.234)
    assert sig["p1_t"] == "2026-10-31"


def test_period_signal_neutral_and_unavailable_is_none():
    """NEUTRAL_* / UNAVAILABLE 一律不产出信号。"""
    assert _build_period_signal("1d", _make_result("NEUTRAL_BULL")) is None
    assert _build_period_signal("1d", _make_result("NEUTRAL_BEAR")) is None
    assert _build_period_signal("1d", _make_result("UNAVAILABLE")) is None


def test_period_signal_missing_p2_time_is_none():
    """确认信号缺 P2 时间 / 为 `—` / 缺价格时不硬贴。"""
    assert _build_period_signal("1w", _make_result("BEARISH_CONFIRMED", p2_time="")) is None
    assert _build_period_signal("1w", _make_result("BEARISH_CONFIRMED", p2_time="—")) is None
    assert _build_period_signal("1w", _make_result("BEARISH_CONFIRMED", p2_price=None)) is None
    # 孕育缺 P1 同理
    assert _build_period_signal("1w", _make_result("BEARISH_BREWING", p1_time="—")) is None
    assert _build_period_signal("1w", _make_result("BEARISH_BREWING", p1_price=None)) is None


def _fake_bars(n: int = 60) -> list[dict]:
    base = date(2026, 1, 1)
    bars = []
    for i in range(n):
        d = base + timedelta(days=i)
        bars.append(
            {
                "time": d.isoformat(),
                "open": 100.0 + i,
                "high": 101.5 + i,
                "low": 99.0 + i,
                "close": 100.8 + i,
                "volume": 1000.0 + i,
            }
        )
    return bars


def test_bundle_period_keys_and_failure_isolation(monkeypatch):
    """六周期键齐全；单周期失败不拖垮其他周期；signals 不含中性。"""
    imd.clear_index_kline_cache()

    def fake_fetch(code, period, count=250):
        if period == "5m":
            return None  # 模拟该周期数据源未返回
        return {"source": "fake-source", "bars": _fake_bars(), "quote": {}}

    def fake_analyze(bars, period="60m"):
        status = "BEARISH_CONFIRMED" if period == "1d" else "NEUTRAL_BULL"
        return {
            "period": period,
            "period_label": period,
            "status": status,
            "p1_time": "2026-02-01",
            "p1_price": 100.0,
            "p1_dif": 1.0,
            "p2_time": "2026-02-20",
            "p2_price": 110.0,
            "p2_dif": 0.5,
            "invalidation_price": 90.0,
        }

    monkeypatch.setattr(imd, "fetch_index_period_klines", fake_fetch)
    monkeypatch.setattr(imd, "analyze_period_macd_divergence", fake_analyze)

    bundle = build_index_macd_chart_bundle("000001.SH", limit=120, mini_limit=60)
    assert bundle["ok"] is True
    assert bundle["code"] == "000001.SH"
    assert bundle["name"]
    assert set(bundle["periods"].keys()) == set(SUPPORTED_PERIODS)

    # 失败周期只标记自己
    assert bundle["periods"]["5m"]["ok"] is False
    assert bundle["periods"]["5m"]["message"]
    # 其他周期照常返回，且 MACD 与 K 线等长
    for p in SUPPORTED_PERIODS:
        entry = bundle["periods"][p]
        if p == "5m":
            continue
        assert entry["ok"] is True
        assert len(entry["bars"]) == len(entry["macd"]["dif"]) == len(entry["macd"]["dea"]) == len(entry["macd"]["hist"])
        assert len(entry["mini_bars"]) <= 60
        assert len(entry["mini_bars"]) == len(entry["mini_macd"]["dif"])

    # 中性周期不产出信号；只有 1d 的顶背离确认
    assert [s["period"] for s in bundle["signals"]] == ["1d"]
    assert bundle["signals"][0]["tag"] == "日顶"
    assert bundle["signals"][0]["state"] == "confirmed"
    assert bundle["periods"]["1d"]["signals"][0]["tag"] == "日顶"
    assert bundle["periods"]["1w"]["signals"] == []

    imd.clear_index_kline_cache()


def test_bundle_unknown_index():
    """未知指数不返回假数据。"""
    bundle = build_index_macd_chart_bundle("NOT_AN_INDEX")
    assert bundle["ok"] is False
    assert bundle["error"] == "unknown_index"
