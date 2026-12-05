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
