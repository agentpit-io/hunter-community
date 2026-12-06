"""大盘指数多周期与分时 MACD 顶底背离共振哨兵单元测试与真实线上 K 线验收（`apps/api/tests/test_index_macd_divergence.py`）。"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import chat_skill, market
from app.services.finance_data_client import CORE_INDEX_WHITELIST, to_symbol
from app.services.index_macd_divergence import (
    ALL_SIX_INDICES,
    analyze_period_macd_divergence,
    build_index_macd_alerts,
    compute_macd_series,
    format_truth_context_for_llm,
    scan_index_macd_divergence,
)


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(market.router, prefix="/api")
    app.include_router(chat_skill.router, prefix="/api")
    return app


def test_to_symbol_core_indices_and_pingan_compat():
    """验证 to_symbol() 对六大核心大盘宽基指数及普通个股 000001(平安银行) 的解析 100% 准确。"""
    # 1. 上证指数
    assert to_symbol("000001.SH") == "000001.SH"
    assert to_symbol("sh000001") == "000001.SH"
    assert to_symbol("SH000001") == "000001.SH"
    assert to_symbol("上证指数") == "000001.SH"
    assert to_symbol("沪指") == "000001.SH"
    assert to_symbol("大盘") == "000001.SH"

    # 2. 创业板指
    assert to_symbol("399006.SZ") == "399006.SZ"
    assert to_symbol("sz399006") == "399006.SZ"
    assert to_symbol("399006") == "399006.SZ"
    assert to_symbol("创业板指") == "399006.SZ"
    assert to_symbol("创业板") == "399006.SZ"

    # 3. 科创50
    assert to_symbol("000688.SH") == "000688.SH"
    assert to_symbol("sh000688") == "000688.SH"
    assert to_symbol("科创50") == "000688.SH"

    # 4. 深证成指
    assert to_symbol("399001.SZ") == "399001.SZ"
    assert to_symbol("sz399001") == "399001.SZ"
    assert to_symbol("399001") == "399001.SZ"
    assert to_symbol("深证成指") == "399001.SZ"
    assert to_symbol("深成指") == "399001.SZ"

    # 5. 沪深300
    assert to_symbol("000300.SH") == "000300.SH"
    assert to_symbol("sh000300") == "000300.SH"
    assert to_symbol("沪深300") == "000300.SH"

    # 6. 中证500
    assert to_symbol("000905.SH") == "000905.SH"
    assert to_symbol("sh000905") == "000905.SH"
    assert to_symbol("中证500") == "000905.SH"

    # 7. 普通个股 000001（平安银行）在未指定 .SH/sh000001/上证指数 时保持 000001.SZ 兼容
    assert to_symbol("000001") == "000001.SZ"
    assert to_symbol("000001.SZ") == "000001.SZ"
    assert "000001.SH" in CORE_INDEX_WHITELIST


def test_synthetic_bullish_and_bearish_macd_divergence():
    """验证 MACD 与顶底背离检测算法对标准合成底背离/顶背离波形的计算准确无误。"""
    # 构造标准底背离波形：先急速下跌形成深波谷 T1（DIF 极低），随后反弹，再缓慢阴跌创出价格新低 T2（但 DIF 明显高于 T1），最后 2 根 K 线拉升拐头
    prices_bull: list[float] = [100.0 - i * 0.2 for i in range(30)]  # 100 -> 94.2
    # T1 急跌到 85
    prices_bull += [92.0, 89.0, 86.0, 85.0, 86.5, 88.5, 90.0, 91.0, 91.5, 91.2, 90.8, 90.5]
    # 缓慢滑落至 T2 = 84.5（价格低于 T1=85.0，但斜率平缓使 DIF 高于 T1），最后拐头回升到 86.8
    prices_bull += [89.8, 89.0, 88.4, 87.8, 87.2, 86.6, 86.0, 85.4, 84.8, 84.5, 85.6, 86.8]

    bars_bull = [
        {
            "time": f"2026-11-{i + 1:02d}",
            "open": p,
            "close": p,
            "high": p + 0.5,
            "low": p - 0.5,
            "volume": 10000.0,
        }
        for i, p in enumerate(prices_bull)
    ]

    macd_s = compute_macd_series(prices_bull)
    assert len(macd_s["dif"]) == len(prices_bull)

    res_bull = analyze_period_macd_divergence(bars_bull, period="60m")
    assert res_bull["status"] in ("BULLISH_CONFIRMED", "BULLISH_BREWING")
    assert res_bull["p2_price"] <= res_bull["p1_price"] * 1.003
    assert res_bull["p2_dif"] > res_bull["p1_dif"]
    assert res_bull["expected_duration"] == "约 3~7 个交易日"
    assert res_bull["invalidation_price"] is not None

    # 构造标准顶背离波形：对称反转
    prices_bear: list[float] = [100.0 + i * 0.2 for i in range(30)]
    prices_bear += [108.0, 111.0, 114.0, 115.0, 113.5, 111.5, 110.0, 109.0, 108.5, 108.8, 109.2, 109.5]
    prices_bear += [110.2, 111.0, 111.6, 112.2, 112.8, 113.4, 114.0, 114.6, 115.2, 115.5, 114.4, 113.2]

    bars_bear = [
        {
            "time": f"2026-11-{i + 1:02d}",
            "open": p,
            "close": p,
            "high": p + 0.5,
            "low": p - 0.5,
            "volume": 10000.0,
        }
        for i, p in enumerate(prices_bear)
    ]

    res_bear = analyze_period_macd_divergence(bars_bear, period="30m")
    assert res_bear["status"] in ("BEARISH_CONFIRMED", "BEARISH_BREWING")
    assert res_bear["p2_price"] >= res_bear["p1_price"] * 0.997
    assert res_bear["p2_dif"] < res_bear["p1_dif"]
    assert res_bear["expected_duration"] == "约 2~4 个交易日"
    assert res_bear["invalidation_price"] is not None


def test_live_six_indices_multi_period_api_and_alerts():
    """验证 /api/market/index-macd-divergence?indices=all 与 /alerts 返回 200 且包含 6 大指数真实多周期数据。"""
    client = TestClient(_build_test_app())

    r1 = client.get("/api/market/index-macd-divergence?indices=all")
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["ok"] is True
    assert len(body1["indices"]) == 6
    returned_codes = [it["code"] for it in body1["indices"]]
    assert tuple(returned_codes) == ALL_SIX_INDICES

    for it in body1["indices"]:
        assert it["latest_price"] is not None and it["latest_price"] > 100
        assert "gear_chain_summary" in it and it["gear_chain_summary"]
        for p in ("5m", "15m", "30m", "60m", "1d", "1w"):
            p_data = it["periods"][p]
            assert p_data["close"] is not None and p_data["close"] > 100
            assert p_data["dif"] is not None
            assert p_data["dea"] is not None
            assert p_data["macd_hist"] is not None
            assert p_data["status"] in (
                "BULLISH_CONFIRMED",
                "BULLISH_BREWING",
                "BEARISH_CONFIRMED",
                "BEARISH_BREWING",
                "NEUTRAL_BULL",
                "NEUTRAL_BEAR",
            )
        fib = it["confluence"]["fibonacci_retracement"]
        assert fib["fib_0382"] is not None and fib["fib_0500"] is not None and fib["fib_0618"] is not None

    r2 = client.get("/api/market/index-macd-divergence/alerts")
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["ok"] is True
    assert len(body2["core_capsules"]) == 3
    assert len(body2["alerts"]) >= 3
    assert "market_banner" in body2

    # 验证真值上下文生成与 /api/v1/skills 列表包含 hunter_index_macd_divergence_alert
    ctx_str = format_truth_context_for_llm("000001.SH,399006.SZ")
    assert "上证指数 (000001.SH)" in ctx_str
    assert "创业板指 (399006.SZ)" in ctx_str

    r_sk = client.get("/api/v1/skills/hunter_index_macd_divergence_alert")
    assert r_sk.status_code == 200
    sk_data = r_sk.json()
    assert sk_data["key"] == "hunter_index_macd_divergence_alert"
    # 侧栏用短名（4~6 字，避免胶囊按钮截断），完整名称在 full_name 字段。
    assert sk_data["name"] == "大盘背离哨兵"
    assert sk_data["full_name"] == "大盘多周期MACD背离哨兵"
