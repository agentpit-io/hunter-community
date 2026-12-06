"""大盘 K 线周期切换与顶底单字标注 · 后端单测（2026-12-06）。

覆盖：
- 周期别名归一（1分钟 / 10分钟 / 月线 / 45日线 / 季线 / 年线 / custom:n m）；
- 扫描范围回归：告警 / Skill / 定时任务仍然只扫六个核心周期；
- K 线合成正确性：10 根 5m → 5 根 10m、45 根日线 → 1 根 45 日线、跨季度 / 跨年边界；
- 1 分钟主源失败降级东财、两源都失败返回 None（不造数据）；
- chart-bundle 带 period 时只多返回该周期，并返回 available_periods；
- 样本不足返回 UNAVAILABLE（数据不足），不判方向。
"""
from __future__ import annotations

import pytest

from app.services import index_macd_divergence as svc
from app.services.index_macd_divergence import (
    CHART_PERIODS,
    CORE_PERIODS,
    EXTRA_CHART_PERIODS,
    SUPPORTED_PERIODS,
    _resample_by_calendar,
    analyze_period_macd_divergence,
    available_periods_payload,
    build_index_macd_chart_bundle,
    normalize_single_period,
    parse_periods_param,
    resample_bars,
)


@pytest.fixture(autouse=True)
def _clear_cache():
    svc.clear_index_kline_cache()
    yield
    svc.clear_index_kline_cache()


def _bar(t: str, o: float, c: float, h: float, l: float, v: float | None = 10.0) -> dict:
    return {"time": t, "open": o, "close": c, "high": h, "low": l, "volume": v}


# ── 1. 周期别名 ────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1分钟", "1m"), ("1m", "1m"), ("m1", "1m"),
        ("10分钟", "10m"), ("10m", "10m"),
        ("月线", "1M"), ("month", "1M"), ("1M", "1M"),
        ("45日线", "45d"), ("45日", "45d"),
        ("季线", "1q"), ("quarter", "1q"),
        ("年线", "1y"), ("year", "1y"),
        ("日线", "1d"), ("周线", "1w"), ("60分钟", "60m"),
        ("custom:25m", "custom:25m"),
        ("custom:1m", "1m"),      # 撞上已有分钟周期直接复用
        ("custom:15m", "15m"),
        ("custom:120m", "custom:120m"),
        ("custom:0m", None),
        ("custom:121m", None),
        ("5秒", None), ("15s", None),
        ("不存在的周期", None),
    ],
)
def test_normalize_single_period(raw, expected):
    assert normalize_single_period(raw) == expected


def test_1m_and_1M_are_different():
    """大小写不能混：1m 是 1 分钟，1M 是月线。"""
    assert normalize_single_period("1m") == "1m"
    assert normalize_single_period("1M") == "1M"


# ── 2. 周期分层 / 扫描范围回归 ──────────────────────────────────────
def test_period_tiers():
    assert CORE_PERIODS == ("5m", "15m", "30m", "60m", "1d", "1w")
    assert EXTRA_CHART_PERIODS == ("1m", "10m", "1M", "45d", "1q", "1y")
    assert CHART_PERIODS == CORE_PERIODS + EXTRA_CHART_PERIODS
    # 告警 / Skill / 定时任务用的仍是六个核心周期
    assert SUPPORTED_PERIODS == CORE_PERIODS


def test_parse_periods_never_expands_scan_scope():
    assert parse_periods_param(None) == list(CORE_PERIODS)
    # 传额外周期也不会进扫描
    assert parse_periods_param("1m,10m,45d,1q,1y") == list(CORE_PERIODS)
    assert parse_periods_param("1m,5m,30m,日线") == ["5m", "30m", "1d"]
    assert parse_periods_param("all") == list(CORE_PERIODS)


def test_available_periods_payload_contains_extra():
    payload = available_periods_payload()
    keys = [x["period"] for x in payload]
    assert keys == sorted(keys, key=lambda p: (svc.PERIOD_META[p]["gear_order"]))
    assert set(keys) == set(CHART_PERIODS)
    by_key = {x["period"]: x for x in payload}
    assert by_key["1m"]["chart_only"] is True
    assert by_key["10m"]["synthetic"] == "5m"
    assert by_key["1d"]["chart_only"] is False


# ── 3. 合成正确性 ──────────────────────────────────────────────────
def test_ten_5m_bars_to_five_10m_bars():
    bars = [
        _bar(f"2026-12-04 09:{35 + i * 5:02d}", 100 + i, 101 + i, 102 + i, 99 + i, 10 + i)
        for i in range(10)
    ]
    out = resample_bars(bars, "10m")
    assert len(out) == 5
    # 第一根：开=第1根开，收=第2根收，高=max，低=min，量=和
    assert out[0] == {
        "time": "2026-12-04 09:35",
        "open": 100,
        "close": 102,
        "high": 103.0,
        "low": 99.0,
        "volume": 21.0,
    }
    assert out[-1]["open"] == 108
    assert out[-1]["close"] == 110


def test_45_daily_bars_to_one_45d_bar():
    bars = [
        _bar(f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}", 10 + i, 11 + i, 12 + i, 9 + i, 1)
        for i in range(90)
    ]
    out = resample_bars(bars, "45d")
    assert len(out) == 2
    assert out[0]["open"] == 10
    assert out[0]["close"] == 55
    assert out[0]["high"] == 56.0
    assert out[0]["low"] == 9.0
    assert out[0]["volume"] == 45.0
    # 第二根只有 45 根，如实保留，不补 0
    assert out[1]["volume"] == 45.0


def test_missing_volume_stays_none():
    bars = [
        _bar("2026-12-04 09:35", 1, 2, 3, 0.5, 10),
        _bar("2026-12-04 09:40", 2, 3, 4, 1.5, None),
    ]
    out = resample_bars(bars, "10m")
    assert out[0]["volume"] is None  # 不拿已知部分求和冒充总量


def test_intraday_resample_resets_at_day_boundary():
    bars = [
        _bar("2026-12-03 14:55", 1, 2, 3, 0.5),
        _bar("2026-12-03 15:00", 2, 3, 4, 1.5),
        _bar("2026-12-04 09:35", 10, 11, 12, 9),
        _bar("2026-12-04 09:40", 11, 12, 13, 10),
    ]
    out = resample_bars(bars, "10m")
    # 绝不把昨天最后一根和今天第一根并成一根
    assert len(out) == 2
    assert out[0]["time"] == "2026-12-03 14:55"
    assert out[1]["time"] == "2026-12-04 09:35"
    assert out[1]["open"] == 10


def test_quarter_and_year_boundaries():
    months = [
        _bar(f"2026-{m:02d}-28", 100 + m, 110 + m, 120 + m, 90 + m, m)
        for m in range(1, 13)
    ]
    quarters = _resample_by_calendar(months, "quarter")
    assert len(quarters) == 4
    assert [b["time"] for b in quarters] == [
        "2026-01-28", "2026-04-28", "2026-07-28", "2026-10-28",
    ]
    assert [b["volume"] for b in quarters] == [6.0, 15.0, 24.0, 33.0]
    # Q4 只到 12 月，收 = 12 月收
    assert quarters[-1]["close"] == 122

    years = _resample_by_calendar(months, "year")
    assert len(years) == 1
    assert years[0]["open"] == 101
    assert years[0]["close"] == 122
    assert years[0]["high"] == 132.0
    assert years[0]["low"] == 91.0
    assert years[0]["volume"] == 78.0


def test_quarter_splits_across_years():
    months = [
        _bar("2025-11-28", 1, 2, 3, 0.5, 1),
        _bar("2025-12-31", 2, 3, 4, 1.5, 2),
        _bar("2026-01-30", 3, 4, 5, 2.5, 4),
    ]
    out = _resample_by_calendar(months, "quarter")
    assert len(out) == 2
    assert out[0]["volume"] == 3.0   # 2025 Q4：11+12 月
    assert out[1]["volume"] == 4.0   # 2026 Q1


# ── 4. 1 分钟主源降级 ──────────────────────────────────────────────
def _fake_bars(n: int = 40) -> list[dict]:
    return [
        _bar(f"2026-12-04 09:{i:02d}", 1, 2, 3, 0.5, 1)
        for i in range(n)
    ]


def test_1m_falls_back_to_eastmoney(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("tencent down")

    called = {}

    def fake_em(_meta, period, count=250):
        called["period"] = period
        return {"source": "EastMoney", "bars": _fake_bars(), "quote": {}}

    monkeypatch.setattr(svc, "_fetch_tencent_kline", boom)
    monkeypatch.setattr(svc, "_fetch_eastmoney_kline", fake_em)
    # 防止真实缓存污染
    svc.clear_index_kline_cache()

    res = svc.fetch_index_period_klines("000001.SH", "1m", count=250)
    assert res is not None
    assert res["source"] == "EastMoney"
    assert called["period"] == "1m"


def test_1m_both_sources_fail_returns_none(monkeypatch):
    monkeypatch.setattr(svc, "_fetch_tencent_kline", lambda *_a, **_k: None)
    monkeypatch.setattr(svc, "_fetch_eastmoney_kline", lambda *_a, **_k: None)
    svc.clear_index_kline_cache()

    assert svc.fetch_index_period_klines("000001.SH", "1m", count=250) is None


# ── 5. chart-bundle 额外周期 ───────────────────────────────────────
def _fake_fetch(_code, period, count=250):
    bars = [
        _bar(f"2026-12-04 09:{i:02d}", 100 + i, 101 + i, 102 + i, 99 + i, 10)
        for i in range(40)
    ]
    return {"source": "FAKE", "bars": bars, "quote": {}}


def test_bundle_with_period_returns_only_that_extra_period(monkeypatch):
    monkeypatch.setattr(svc, "fetch_index_period_klines", _fake_fetch)
    bundle = build_index_macd_chart_bundle("000001.SH", 120, 60, "10m")
    assert bundle["ok"] is True
    assert bundle["extra_period"] == "10m"
    assert set(bundle["periods"].keys()) == set(CORE_PERIODS) | {"10m"}
    assert bundle["periods"]["10m"]["ok"] is True
    assert bundle["periods"]["10m"]["bar_count"] == 40
    keys = [x["period"] for x in bundle["available_periods"]]
    assert "10m" in keys and "1y" in keys
    # 不能一次把所有额外周期都带回来
    for p in ("1m", "1M", "45d", "1q", "1y"):
        assert p not in bundle["periods"]


def test_bundle_core_period_does_not_add_extra(monkeypatch):
    monkeypatch.setattr(svc, "fetch_index_period_klines", _fake_fetch)
    bundle = build_index_macd_chart_bundle("000001.SH", 120, 60, "30m")
    assert bundle["extra_period"] is None
    assert set(bundle["periods"].keys()) == set(CORE_PERIODS)
    assert len(bundle["available_periods"]) == len(CHART_PERIODS)


def test_bundle_custom_period(monkeypatch):
    monkeypatch.setattr(svc, "fetch_index_period_klines", _fake_fetch)
    bundle = build_index_macd_chart_bundle("000001.SH", 120, 60, "custom:25m")
    assert bundle["extra_period"] == "custom:25m"
    assert "custom:25m" in bundle["periods"]
    custom = [x for x in bundle["available_periods"] if x["period"] == "custom:25m"]
    assert custom and custom[0]["custom"] is True


# ── 6. 样本不足 ────────────────────────────────────────────────────
def test_insufficient_samples_is_unavailable_and_not_judged():
    bars = [_bar(f"2026-12-04 09:{i:02d}", 1, 2, 3, 0.5) for i in range(10)]
    res = analyze_period_macd_divergence(bars, "1y")
    assert res["status"] == "UNAVAILABLE"
    assert res["reason"] == "insufficient_samples"
    assert "样本不足" in res["status_label"]
    assert res["p1_price"] is None and res["p2_price"] is None
