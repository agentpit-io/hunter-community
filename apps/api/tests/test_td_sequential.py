"""TD 序列（九转）v1-cn 纯函数单测。

不联网、不落盘。所有 K 线都是手工 fixture，时间放在 2020 年以前，
``now`` 固定为 2026-12-06，确保「已收盘」判断稳定。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.services.td_sequential import (
    MIN_BARS,
    TD_RULE_VERSION,
    closed_bars,
    compact_td_result,
    compute_td_sequential,
    td_alert_events,
)

CN = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=CN)


def _bars(closes, lows=None, highs=None, start="2019-01-01", step_days=1):
    """按收盘价造日线；默认 low=close-2、high=close+2、open=close。"""
    base = datetime.fromisoformat(start)
    out = []
    for i, c in enumerate(closes):
        lo = lows[i] if lows is not None else c - 2
        hi = highs[i] if highs is not None else c + 2
        out.append({
            "time": (base + timedelta(days=i * step_days)).strftime("%Y-%m-%d"),
            "open": float(c),
            "high": float(hi),
            "low": float(lo),
            "close": float(c),
            "volume": 1000.0,
        })
    return out


def _buy_setup_bars(total=40, lows=None):
    """4 根 100 → 连续下跌 9 根（99..91）完成买入结构 → 后面用 [94,93,92,91] 循环断开。"""
    closes = [100, 100, 100, 100, 99, 98, 97, 96, 95, 94, 93, 92, 91]
    cycle = [94, 93, 92, 91]
    while len(closes) < total:
        closes.append(cycle[(len(closes) - 13) % 4])
    return _bars(closes, lows=lows)


def _sell_setup_bars(total=40, highs=None):
    closes = [100, 100, 100, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109]
    cycle = [106, 107, 108, 109]
    while len(closes) < total:
        closes.append(cycle[(len(closes) - 13) % 4])
    return _bars(closes, highs=highs)


# ── Setup ──────────────────────────────────────────────────────────
def test_buy_setup_nine_and_tdst():
    res = compute_td_sequential(_buy_setup_bars(), "1d", NOW)
    assert res["status"] == "ok"
    assert res["rule_version"] == TD_RULE_VERSION
    assert res["setup_completed"] is True
    assert res["direction"] == "buy"
    assert res["setup_count"] == 9
    assert res["setup_completed_at"] == "2019-01-13"  # 第 13 根（索引 12）
    assert res["tdst"] == 89.0  # min(真实最低价) = low[12]=89
    # series 第 4~12 根依次是 1..9
    counts = [s["setup"] for s in res["series"][4:13]]
    assert counts == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    assert any(e["type"] == "setup9" and e["direction"] == "buy" for e in res["events"])


def test_sell_setup_nine_and_tdst():
    res = compute_td_sequential(_sell_setup_bars(), "1d", NOW)
    assert res["status"] == "ok"
    assert res["setup_completed"] is True
    assert res["direction"] == "sell"
    assert res["setup_count"] == 9
    assert res["tdst"] == 111.0  # max(真实最高价) = high[12]=111
    assert [s["setup"] for s in res["series"][4:13]] == [1, 2, 3, 4, 5, 6, 7, 8, 9]


def test_setup_resets_when_interrupted():
    # 4 根成立 → 第 5 根与前第 4 根持平（不满足）→ 归零；随后只再走 8 根，不应完成。
    closes = [100, 100, 100, 100, 99, 98, 97, 96, 99, 97, 96, 95, 94, 93, 92, 91, 90]
    # 之后的每根都与前第 4 根持平，避免再形成结构
    pad = [93, 92, 91, 90]
    while len(closes) < 40:
        closes.append(pad[(len(closes) - 17) % 4])
    res = compute_td_sequential(_bars(closes), "1d", NOW)
    assert res["series"][7]["setup"] == 4  # 中断前已有 4 根
    assert res["series"][8]["setup"] == 0  # 中断归零
    assert res["series"][16]["setup"] == 8  # 之后只有 8 根，未到 9
    assert res["setup_completed"] is False
    assert not [e for e in res["events"] if e["type"] == "setup9"]


# ── 完美结构 ────────────────────────────────────────────────────────
def test_perfected_eighth_bar():
    # 第 8 根（索引 11）最低价同时低于第 6、7 根；第 9 根不满足。
    lows = [97, 97, 97, 97, 97, 97, 96, 95, 94, 93, 92, 80, 93]
    lows += [90] * 27
    res = compute_td_sequential(_buy_setup_bars(lows=lows), "1d", NOW)
    assert res["setup_perfected"] is True


def test_perfected_ninth_bar():
    # 第 8 根不满足（高于第 6 根），第 9 根（索引 12）同时低于第 6、7 根。
    lows = [97, 97, 97, 97, 97, 97, 96, 95, 94, 93, 92, 95, 80]
    lows += [90] * 27
    res = compute_td_sequential(_buy_setup_bars(lows=lows), "1d", NOW)
    assert res["setup_perfected"] is True


def test_not_perfected():
    # 第 8、9 根都没有同时低于第 6、7 根。
    lows = [97, 97, 97, 97, 97, 97, 96, 95, 94, 93, 92, 94, 94]
    lows += [90] * 27
    res = compute_td_sequential(_buy_setup_bars(lows=lows), "1d", NOW)
    assert res["setup_perfected"] is False


# ── Countdown ──────────────────────────────────────────────────────
def _countdown_bars(hit_indices, total=40, total_hits=13):
    """构造买入结构 + 指定索引命中 Countdown 的 fixture。

    ``low[10]=50`` 把 TDST 锚在 50，避免收盘价意外突破结构线。
    """
    bars = _buy_setup_bars(total=total)
    for b in bars:
        b["low"] = b["close"] - 2
    bars[10]["low"] = 50.0
    for j in hit_indices:
        bars[j - 2]["low"] = bars[j]["close"] + 1
    return bars


def test_countdown_accumulates_non_consecutively_to_13():
    hit_indices = [13, 15, 17, 19, 21, 23, 25, 27, 29, 31, 33, 35, 37]
    res = compute_td_sequential(_countdown_bars(hit_indices), "1d", NOW)
    assert res["countdown_completed"] is True
    assert res["countdown_count"] == 13
    assert res["countdown_completed_at"] == "2019-02-07"  # 索引 37
    # 命中的 K 线依次标 1..13，未命中的不标
    marked = [(i, s["countdown"]) for i, s in enumerate(res["series"]) if s["countdown"]]
    assert [m[0] for m in marked] == hit_indices
    assert [m[1] for m in marked] == list(range(1, 14))
    assert any(e["type"] == "countdown13" for e in res["events"])
    assert res["risk_level"] == 92.0  # 第 13 根（索引 37）的最低价 = 94-2


def test_countdown_not_reset_by_miss():
    # 前 6 次命中之间夹着大量不满足的 K 线，计数仍应保持。
    hit_indices = [13, 18, 23, 28, 33, 38]
    res = compute_td_sequential(_countdown_bars(hit_indices, total=45), "1d", NOW)
    assert res["countdown_count"] == 6
    marked = [s["countdown"] for s in res["series"] if s["countdown"]]
    assert marked == [1, 2, 3, 4, 5, 6]


def test_reverse_setup_cancels_countdown():
    # 买入 9 后在索引 13、15 命中两次，随后出现卖出结构 9。
    bars = _countdown_bars([13, 15], total=60)
    # 索引 16 起连续上涨 9 根，完成卖出结构（索引 24）。
    for k in range(16, 25):
        bars[k]["close"] = 120 + (k - 16)
        bars[k]["high"] = bars[k]["close"] + 2
        bars[k]["low"] = bars[k]["close"] - 2
    res = compute_td_sequential(bars, "1d", NOW)
    setup9s = [e for e in res["events"] if e["type"] == "setup9"]
    assert [e["direction"] for e in setup9s] == ["buy", "sell"]
    assert res["direction"] == "sell"
    assert res["setup_completed_at"] == bars[24]["time"]
    assert res["countdown_count"] <= 0  # 新结构从下一根重新开始


def test_same_direction_new_setup_restarts_countdown():
    bars = _countdown_bars([13, 15], total=60)
    # 索引 16 起重新下跌 9 根，完成第二个买入结构（索引 24）。
    for k in range(16, 25):
        bars[k]["close"] = 80 - (k - 16)
        bars[k]["low"] = bars[k]["close"] - 2
        bars[k]["high"] = bars[k]["close"] + 2
    res = compute_td_sequential(bars, "1d", NOW)
    setup9s = [e for e in res["events"] if e["type"] == "setup9"]
    assert [e["direction"] for e in setup9s] == ["buy", "buy"]
    assert res["setup_completed_at"] == bars[24]["time"]
    # 旧结构的 1、2 次计数不作数，新结构从 0 开始
    assert res["countdown_count"] == 0


def test_tdst_break_cancels_countdown():
    bars = _countdown_bars([13, 15], total=40)
    # 结构 TDST 锚在 50；索引 18 收盘跌破 50。
    bars[18]["close"] = 40.0
    bars[18]["low"] = 39.0
    bars[18]["high"] = 41.0
    res = compute_td_sequential(bars, "1d", NOW)
    assert res["invalidated"] is True
    assert res["invalid_reason"] == "tdst_break"
    assert any(e["type"] == "tdst_break" for e in res["events"])
    assert res["countdown_completed"] is False


# ── Risk Level ─────────────────────────────────────────────────────
def test_risk_level_generated_then_broken():
    hit_indices = [13, 15, 17, 19, 21, 23, 25, 27, 29, 31, 33, 35, 37]
    bars = _countdown_bars(hit_indices, total=45)
    # 第 13 根（索引 37）最低价 = 89；索引 39 收盘跌破 89。
    bars[39]["close"] = 80.0
    bars[39]["low"] = 79.0
    bars[39]["high"] = 81.0
    res = compute_td_sequential(bars, "1d", NOW)
    assert res["countdown_completed"] is True
    assert res["risk_level"] == 92.0
    assert res["invalidated"] is True
    assert res["invalid_reason"] == "risk_break"
    assert any(e["type"] == "risk_break" for e in res["events"])


# ── 边界 ───────────────────────────────────────────────────────────
def test_insufficient_bars():
    res = compute_td_sequential(_bars([100.0] * (MIN_BARS - 1)), "1d", NOW)
    assert res["status"] == "insufficient"
    assert res["bar_count"] == MIN_BARS - 1
    assert res["series"] == []
    assert "数据不足" in res["message"]


def test_last_unclosed_daily_bar_excluded():
    bars = _buy_setup_bars(total=40)
    # 把最后一根改成「今天」，当前时间 14:00 → 未收盘，不计入。
    today = NOW.strftime("%Y-%m-%d")
    bars.append({
        "time": today, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": None,
    })
    assert len(closed_bars(bars, "1d", NOW)) == 40
    assert len(closed_bars(bars, "1d", NOW.replace(hour=15, minute=1))) == 41


def test_last_unclosed_minute_bar_excluded():
    base = datetime(2019, 1, 2, 9, 30, tzinfo=CN)
    bars = []
    for i in range(40):
        t = base + timedelta(minutes=5 * i)
        bars.append({
            "time": t.strftime("%Y-%m-%d %H:%M"),
            "open": 100.0, "high": 102.0, "low": 98.0, "close": 100.0, "volume": 1.0,
        })
    last_end = base + timedelta(minutes=5 * 39)
    # 最后一根结束于 12:45；12:45 整不算收盘（多留 1 分钟），12:46 才算。
    assert len(closed_bars(bars, "5m", last_end)) == 39
    assert len(closed_bars(bars, "5m", last_end + timedelta(minutes=1))) == 40


def test_gap_and_suspended_bars_do_not_break_rules():
    # 跳空 + 成交量为 0 / None 不影响按收盘价计数。
    bars = _buy_setup_bars()
    for i, b in enumerate(bars):
        if i in (5, 6):
            b["volume"] = None if i == 5 else 0.0
            b["open"] = b["close"] + 3  # 跳空
    res = compute_td_sequential(bars, "1d", NOW)
    assert res["setup_completed"] is True
    assert res["direction"] == "buy"


def test_invalid_ohlc_returns_invalid_data():
    bars = _buy_setup_bars()
    bars[3]["close"] = None
    res = compute_td_sequential(bars, "1d", NOW)
    assert res["status"] == "invalid_data"


# ── 合成周期 ────────────────────────────────────────────────────────
def _synthetic_case(period, times, closes, lows=None):
    bars = []
    for i, t in enumerate(times):
        c = closes[i]
        bars.append({
            "time": t,
            "open": float(c),
            "high": float(c + 2),
            "low": float(lows[i] if lows is not None else c - 2),
            "close": float(c),
            "volume": 1.0,
        })
    return compute_td_sequential(bars, period, NOW)


def test_synthetic_10m_uses_same_rules_and_drops_partial_last_bar():
    base = datetime(2019, 1, 2, 9, 30, tzinfo=CN)
    times = [(base + timedelta(minutes=10 * i)).strftime("%Y-%m-%d %H:%M") for i in range(45)]
    closes = [100, 100, 100, 100] + list(range(99, 91, -1))
    cycle = [94, 93, 92, 91]
    while len(closes) < 45:
        closes.append(cycle[(len(closes) - 13) % 4])
    res = _synthetic_case("10m", times, closes)
    assert res["status"] == "ok"
    assert res["bar_count"] == 44  # 最后一根合成桶丢弃
    assert res["setup_completed"] is True
    assert res["setup_completed_at"] == times[12]


def test_synthetic_45d_uses_same_rules():
    times = [(datetime(2018, 1, 1) + timedelta(days=45 * i)).strftime("%Y-%m-%d") for i in range(45)]
    closes = [100, 100, 100, 100] + list(range(99, 91, -1))
    cycle = [94, 93, 92, 91]
    while len(closes) < 45:
        closes.append(cycle[(len(closes) - 13) % 4])
    res = _synthetic_case("45d", times, closes)
    assert res["status"] == "ok"
    assert res["bar_count"] == 44
    assert res["setup_completed"] is True


def test_synthetic_quarter_and_year_use_same_rules():
    # 季线：40 个季度
    q_times = []
    y, q = 2000, 1
    for _ in range(45):
        q_times.append(f"{y}-{q * 3:02d}-28")
        q += 1
        if q > 4:
            q = 1
            y += 1
    closes = [100, 100, 100, 100] + list(range(99, 91, -1))
    cycle = [94, 93, 92, 91]
    while len(closes) < 45:
        closes.append(cycle[(len(closes) - 13) % 4])
    q_res = _synthetic_case("1q", q_times, closes)
    assert q_res["status"] == "ok"
    assert q_res["setup_completed"] is True

    # 年线：40 年
    y_times = [f"{1980 + i}-12-31" for i in range(45)]
    y_res = _synthetic_case("1y", y_times, closes)
    assert y_res["status"] == "ok"
    assert y_res["setup_completed"] is True


def test_alert_classification_and_same_day_dedupe():
    from app.services.index_macd_divergence import build_td_alerts_from_scan

    # 1) Countdown 13 正好落在最后一根已收盘 K 线上 → 即时告警。
    hit_indices = [13, 15, 17, 19, 21, 23, 25, 27, 29, 31, 33, 35, 37]
    bars13 = _countdown_bars(hit_indices, total=38)[:38]
    res13 = compute_td_sequential(bars13, "1d", NOW)
    assert res13["countdown_completed"] is True
    assert res13["last_bar_t"] == res13["countdown_completed_at"]

    item13 = {"code": "000001.SH", "name": "上证指数", "periods": {"1d": {"td_summary": res13}}}
    immediate, digest = build_td_alerts_from_scan([item13, item13])  # 重复输入模拟重复扫描
    assert [e["type"] for e in immediate] == ["countdown13"]
    assert immediate[0]["immediate"] is True
    assert immediate[0]["dedupe_key"] == "td:2019-02-07:000001.SH:1d:countdown13:buy"
    assert "不是买卖建议" in immediate[0]["text"]
    assert digest == []

    # 2) Setup 9 正好落在最后一根 → 只进每日摘要，不即时。
    closes = [100.0] * 26 + list(range(99, 90, -1))
    assert len(closes) == 35
    res9 = compute_td_sequential(_bars(closes), "1d", NOW)
    assert res9["setup_completed"] is True
    assert res9["setup_completed_at"] == res9["last_bar_t"]
    item9 = {"code": "399006.SZ", "name": "创业板指", "periods": {"1d": {"td_summary": res9}}}
    immediate9, digest9 = build_td_alerts_from_scan([item9])
    assert immediate9 == []
    assert [e["type"] for e in digest9] == ["setup9"]
    assert digest9[0]["immediate"] is False
    assert "属于预警" in digest9[0]["text"]


def test_compact_and_alert_event_helpers():
    res = compute_td_sequential(_buy_setup_bars(), "1d", NOW)
    compact = compact_td_result(res)
    assert len(compact["series"]) == 9  # 只有 1..9，未命中的不保留
    assert "series" not in {k for k in res if k == "series"} - {"series"}

    # setup9 默认不进即时告警；只剩最后一个交易日的事件才会返回。
    assert td_alert_events(res) == []
    last_day = res["last_bar_t"]
    setup_ev = next(e for e in res["events"] if e["type"] == "setup9")
    assert setup_ev["t"] != last_day
