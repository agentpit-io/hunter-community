"""TD 序列（九转）确定性计算 · v1-cn 口径。

纯函数实现，无网络、无数据库、无全局状态。输入**已收盘** K 线，
输出结构状态、Countdown 计数、TDST、Risk Level、事件清单，以及
供图表逐根标注的 ``series``。

规则版本固定为 ``v1-cn``（与《TD 序列（九转）与现有 MACD 背离体系的整合方案》一致）：

1. 买入 Setup：连续 9 根，每根收盘价 < 前第 4 根收盘价；中断归零。
2. 卖出 Setup：连续 9 根，每根收盘价 > 前第 4 根收盘价。
3. 完美结构：买入看第 8 / 第 9 根最低价是否同时低于第 6、7 根最低价；
   卖出看第 8 / 第 9 根最高价是否同时高于第 6、7 根最高价。
4. TDST：买入结构取 9 根里真实最低价的最小值；卖出结构取真实最高价的最大值。
   真实最低价 = min(最低价, 前一根收盘价)，真实最高价 = max(最高价, 前一根收盘价)。
   收盘反向突破 TDST → 结构失效。
5. Countdown：从 Setup 9 的下一根开始；买入看收盘 < 前第 2 根最低价，
   卖出看收盘 > 前第 2 根最高价；不要求连续，累计到 13。
6. Countdown 取消：反向 Setup 9 / 同向新 Setup 9 / 未完成前反向突破 TDST。
7. Risk Level：买入 13 = 第 13 根最低价；卖出 13 = 第 13 根最高价；
   收盘反向突破 → 该 13 失效。

本模块只描述技术结构，不输出任何买卖建议、胜率或概率。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Any

TD_RULE_VERSION = "v1-cn"
MIN_BARS = 35
_CN_TZ = timezone(timedelta(hours=8))

# 由「每 N 根基周期合成一根」得到的周期：最后一根可能是残桶，一律丢弃。
_COUNT_SYNTHETIC_PERIODS = {"10m"}
_CUSTOM_PERIOD_RE = re.compile(r"^custom:(\d{1,3})m$")
_DT_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_COMPACT_RE = re.compile(r"^(\d{8})(\d{4})?$")


# ── 小工具 ──────────────────────────────────────────────────────────
def _as_cn(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(_CN_TZ)
    if now.tzinfo is None:
        return now.replace(tzinfo=_CN_TZ)
    return now.astimezone(_CN_TZ)


def _num(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _bar_time(bar: dict[str, Any]) -> str:
    return str(bar.get("time") or bar.get("t") or "")


def _bar_ohlc(bar: dict[str, Any]) -> tuple[float, float, float, float] | None:
    """兼容 `time/open/high/low/close` 与 `t/o/h/l/c` 两种字段名。"""
    o = _num(bar.get("open", bar.get("o")))
    h = _num(bar.get("high", bar.get("h")))
    l = _num(bar.get("low", bar.get("l")))
    c = _num(bar.get("close", bar.get("c")))
    if o is None or h is None or l is None or c is None:
        return None
    return o, h, l, c


def _parse_dt(raw: Any) -> tuple[datetime | None, bool]:
    """解析 K 线时间，返回 (CST 时间, 是否带时分)。"""
    s = str(raw or "").strip()
    if not s:
        return None, False
    m = _DT_RE.match(s)
    if m:
        y, mo, d, hh, mm = (int(x) for x in m.groups())
        return datetime(y, mo, d, hh, mm, tzinfo=_CN_TZ), True
    m = _DATE_RE.match(s)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        return datetime(y, mo, d, tzinfo=_CN_TZ), False
    m = _COMPACT_RE.match(s)
    if m:
        day, hhmm = m.groups()
        y, mo, d = int(day[:4]), int(day[4:6]), int(day[6:8])
        if hhmm:
            return datetime(y, mo, d, int(hhmm[:2]), int(hhmm[2:]), tzinfo=_CN_TZ), True
        return datetime(y, mo, d, tzinfo=_CN_TZ), False
    return None, False


def _is_minute_period(period: str) -> bool:
    # 注意大小写：`1M` 是月线，不是 1 分钟。
    return period.endswith("m")


def _count_synthetic_minutes(period: str) -> int | None:
    if period == "10m":
        return 10
    m = _CUSTOM_PERIOD_RE.match(period)
    if m:
        return int(m.group(1))
    return None


def _bar_closed(bar: dict[str, Any], period: str, now: datetime) -> bool:
    """判断一根 K 线是否已经收盘。拿不到时间的一律视为未收盘（不猜）。"""
    dt, has_time = _parse_dt(_bar_time(bar))
    if dt is None:
        return False

    custom_minutes = _count_synthetic_minutes(period)
    if custom_minutes is not None:
        # 合成周期的时间戳是「桶内第一根基周期」的开始时间，按整桶时长判断。
        end = dt + timedelta(minutes=custom_minutes)
        return now >= end + timedelta(minutes=1)

    if _is_minute_period(period):
        # 原生分钟线的时间戳是「本根结束时间」。多留 1 分钟，避免最后一秒闪烁。
        end = dt if has_time else dt.replace(hour=15, minute=0)
        return now >= end + timedelta(minutes=1)

    if period == "45d":
        # 滚动 45 日桶按日期判断；最后一桶的残桶在 _closed_bars 里另行丢弃。
        return dt.date() < now.date()

    if period == "1w":
        # 周线时间戳是本周最后一个交易日。周五收盘后算完成；周中不算。
        if dt.date() < now.date():
            return True
        return (
            dt.date() == now.date()
            and now.weekday() == 4
            and (now.hour, now.minute) >= (15, 0)
        )

    if period == "1M":
        return (dt.year, dt.month) < (now.year, now.month)

    if period == "1q":
        return (dt.year, (dt.month - 1) // 3) < (now.year, (now.month - 1) // 3)

    if period == "1y":
        return dt.year < now.year

    # 日线 / 未知周期：按交易日 15:00 收盘判断。
    if dt.date() < now.date():
        return True
    if dt.date() > now.date():
        return False
    if not has_time:
        return (now.hour, now.minute) >= (15, 0)
    return (now.hour, now.minute) >= (15, 0)


def closed_bars(
    bars: list[dict[str, Any]] | None,
    period: str,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """剔除未收盘 K 线；合成周期还会丢掉可能的残桶。"""
    out = list(bars or [])
    if not out:
        return []
    period = str(period or "")
    if period in _COUNT_SYNTHETIC_PERIODS or _count_synthetic_minutes(period) is not None:
        out = out[:-1]  # 最后一根可能只合成了半根
    elif period == "45d":
        out = out[:-1]  # 滚动 45 日桶的最后一桶通常不满 45 根
    cn_now = _as_cn(now)
    while out and not _bar_closed(out[-1], period, cn_now):
        out.pop()
    return out


# ── TD 规则 ────────────────────────────────────────────────────────
def _is_perfected(bars: list[dict[str, Any]], end_idx: int, direction: str) -> bool:
    """第 8 根或第 9 根满足「同时越过第 6、7 根极值」即为完美结构。"""
    if end_idx < 8:
        return False
    sixth = _bar_ohlc(bars[end_idx - 3])
    seventh = _bar_ohlc(bars[end_idx - 2])
    eighth = _bar_ohlc(bars[end_idx - 1])
    ninth = _bar_ohlc(bars[end_idx])
    if not all((sixth, seventh, eighth, ninth)):
        return False
    if direction == "buy":
        l6, l7, l8, l9 = sixth[2], seventh[2], eighth[2], ninth[2]
        return (l8 < l6 and l8 < l7) or (l9 < l6 and l9 < l7)
    h6, h7, h8, h9 = sixth[1], seventh[1], eighth[1], ninth[1]
    return (h8 > h6 and h8 > h7) or (h9 > h6 and h9 > h7)


def _compute_tdst(bars: list[dict[str, Any]], end_idx: int, direction: str) -> float | None:
    """9 根结构里的真实极值：买入取真实最低价最小值，卖出取真实最高价最大值。"""
    start = end_idx - 8
    if start < 0:
        return None
    values: list[float] = []
    for k in range(start, end_idx + 1):
        cur = _bar_ohlc(bars[k])
        if not cur:
            return None
        prev_close = _bar_ohlc(bars[k - 1])[3] if k > 0 and _bar_ohlc(bars[k - 1]) else cur[3]
        if direction == "buy":
            values.append(min(cur[2], prev_close))
        else:
            values.append(max(cur[1], prev_close))
    if not values:
        return None
    return round(min(values) if direction == "buy" else max(values), 4)


def _empty_result(period: str, status: str, message: str, bar_count: int) -> dict[str, Any]:
    return {
        "status": status,
        "rule_version": TD_RULE_VERSION,
        "period": period,
        "message": message,
        "bar_count": bar_count,
        "last_bar_t": None,
        "direction": None,
        "setup_count": 0,
        "setup_completed": False,
        "setup_perfected": False,
        "setup_completed_at": None,
        "countdown_count": 0,
        "countdown_completed": False,
        "countdown_completed_at": None,
        "tdst": None,
        "risk_level": None,
        "invalidated": False,
        "invalid_reason": "",
        "events": [],
        "series": [],
    }


def compute_td_sequential(
    bars: list[dict[str, Any]] | None,
    period: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """计算 TD 序列状态。

    :param bars: K 线序列，字段至少包含 time/open/high/low/close。
    :param period: 周期键（1m/5m/.../1d/1w/1M/45d/1q/1y/custom:Nm）。
    :param now: 当前时间（测试可注入）；不传用上海时区当前时间。
    :return: 状态对象；数据不足返回 ``status="insufficient"``，不抛异常。
    """
    period = str(period or "")
    closed = closed_bars(bars, period, now)
    n = len(closed)

    # 校验 OHLC：有一根不完整就不硬算（跳空/停牌但 OHLC 完整不受影响）。
    for b in closed:
        if _bar_ohlc(b) is None:
            return _empty_result(period, "invalid_data", "K 线存在缺失的开高低收，暂不判定", n)

    if n < MIN_BARS:
        return _empty_result(
            period,
            "insufficient",
            f"数据不足：已收盘 K 线 {n} 根，至少需要 {MIN_BARS} 根",
            n,
        )

    events: list[dict[str, Any]] = []
    series: list[dict[str, Any]] = [
        {
            "t": _bar_time(b),
            "setup": 0,
            "setup_dir": None,
            "countdown": None,
            "countdown_dir": None,
        }
        for b in closed
    ]

    run_dir: str | None = None
    run_count = 0
    active: dict[str, Any] | None = None

    def check_breaks(struct: dict[str, Any], i: int) -> None:
        """结构完成后的失效检查；一旦失效就不再重复检查。"""
        if struct.get("invalidated"):
            return
        cur = _bar_ohlc(closed[i])
        if not cur:
            return
        close = cur[3]
        direction = struct["direction"]

        # 13 完成后先看 Risk Level（风险线），再看 TDST（结构线）。
        if struct["countdown_done"]:
            risk = struct.get("risk_level")
            if risk is not None:
                if (direction == "buy" and close < risk) or (direction == "sell" and close > risk):
                    struct["invalidated"] = True
                    struct["invalid_reason"] = "risk_break"
                    events.append({
                        "type": "risk_break",
                        "t": _bar_time(closed[i]),
                        "price": round(close, 4),
                        "direction": direction,
                        "risk_level": risk,
                    })
                    return

        tdst = struct.get("tdst")
        if tdst is not None:
            if (direction == "buy" and close < tdst) or (direction == "sell" and close > tdst):
                struct["invalidated"] = True
                struct["invalid_reason"] = "tdst_break"
                if not struct["countdown_done"]:
                    struct["countdown_cancelled"] = True
                events.append({
                    "type": "tdst_break",
                    "t": _bar_time(closed[i]),
                    "price": round(close, 4),
                    "direction": direction,
                    "tdst": tdst,
                })

    for i in range(n):
        cur = _bar_ohlc(closed[i])
        assert cur is not None  # 前面已校验
        close = cur[3]

        # 1) 已有结构的失效检查（在 Setup 更新前做，避免被同一根新结构覆盖后漏报）。
        if active is not None and i > active["setup_end"]:
            check_breaks(active, i)

        # 2) Setup 计数。
        setup_for_bar = 0
        setup_dir_bar: str | None = None
        completed_this_bar = False
        if i >= 4:
            prev4 = _bar_ohlc(closed[i - 4])
            assert prev4 is not None
            base_close = prev4[3]
            buy = close < base_close
            sell = close > base_close
            if buy and run_dir == "buy":
                run_count += 1
            elif sell and run_dir == "sell":
                run_count += 1
            elif buy:
                run_dir, run_count = "buy", 1
            elif sell:
                run_dir, run_count = "sell", 1
            else:
                run_dir, run_count = None, 0

            if run_count > 0:
                setup_for_bar = run_count
                setup_dir_bar = run_dir

            if run_count == 9 and run_dir is not None:
                direction = run_dir
                tdst = _compute_tdst(closed, i, direction)
                perfected = _is_perfected(closed, i, direction)
                # 旧结构（如果还没走完 13）被新结构取代：Countdown 取消。
                if active is not None and not active.get("countdown_done"):
                    active["countdown_cancelled"] = True
                active = {
                    "direction": direction,
                    "setup_start": i - 8,
                    "setup_end": i,
                    "tdst": tdst,
                    "perfected": perfected,
                    "countdown_count": 0,
                    "countdown_done": False,
                    "countdown_cancelled": False,
                    "countdown_at": None,
                    "risk_level": None,
                    "invalidated": False,
                    "invalid_reason": "",
                }
                events.append({
                    "type": "setup9",
                    "t": _bar_time(closed[i]),
                    "price": round(close, 4),
                    "direction": direction,
                    "perfected": perfected,
                    "tdst": tdst,
                })
                completed_this_bar = True
                run_dir, run_count = None, 0

        # 3) Countdown：只对「本根之前已完成」的结构计数；同一根完成的新结构从下一根开始。
        if (
            active is not None
            and not completed_this_bar
            and i > active["setup_end"]
            and not active["invalidated"]
            and not active["countdown_done"]
            and not active["countdown_cancelled"]
        ):
            direction = active["direction"]
            prev2 = _bar_ohlc(closed[i - 2]) if i >= 2 else None
            hit = False
            if prev2 is not None:
                if direction == "buy":
                    hit = close < prev2[2]
                else:
                    hit = close > prev2[1]
            if hit:
                active["countdown_count"] += 1
                cnt = active["countdown_count"]
                series[i]["countdown"] = cnt
                series[i]["countdown_dir"] = direction
                if cnt == 13:
                    active["countdown_done"] = True
                    active["countdown_at"] = _bar_time(closed[i])
                    active["risk_level"] = (
                        round(cur[2], 4) if direction == "buy" else round(cur[1], 4)
                    )
                    events.append({
                        "type": "countdown13",
                        "t": _bar_time(closed[i]),
                        "price": round(close, 4),
                        "direction": direction,
                        "risk_level": active["risk_level"],
                    })

        series[i]["setup"] = setup_for_bar
        series[i]["setup_dir"] = setup_dir_bar

    # ── 汇总：以最近一个已完成结构为准；没有就报当前正在形成的 Setup 计数。
    direction = active["direction"] if active else (run_dir if run_count > 0 else None)
    setup_count = 9 if active else run_count
    setup_completed = active is not None
    return {
        "status": "ok",
        "rule_version": TD_RULE_VERSION,
        "period": period,
        "message": "",
        "bar_count": n,
        "last_bar_t": _bar_time(closed[-1]),
        "direction": direction,
        "setup_count": setup_count,
        "setup_completed": setup_completed,
        "setup_perfected": bool(active["perfected"]) if active else False,
        "setup_completed_at": _bar_time(closed[active["setup_end"]]) if active else None,
        "countdown_count": active["countdown_count"] if active else 0,
        "countdown_completed": bool(active["countdown_done"]) if active else False,
        "countdown_completed_at": active.get("countdown_at") if active else None,
        "tdst": active.get("tdst") if active else None,
        "risk_level": active.get("risk_level") if active else None,
        "invalidated": bool(active["invalidated"]) if active else False,
        "invalid_reason": active.get("invalid_reason", "") if active else "",
        "events": events,
        "series": series,
    }


def compact_td_result(result: dict[str, Any]) -> dict[str, Any]:
    """给接口/图表用的精简版：``series`` 只保留有计数的 K 线，避免包体膨胀。"""
    out = dict(result)
    series = result.get("series") or []
    out["series"] = [
        s for s in series if (s.get("setup") or 0) > 0 or s.get("countdown") is not None
    ]
    return out


def td_summary(result: dict[str, Any]) -> dict[str, Any]:
    """不带逐根序列的摘要（六周期小图 / Skill 上下文 / 告警共用）。"""
    return {k: v for k, v in result.items() if k != "series"}


def td_alert_events(result: dict[str, Any], include_setup9: bool = False) -> list[dict[str, Any]]:
    """取「最后一个已收盘交易日」发生的 TD 事件。

    - ``setup9`` 默认不返回（只进每日摘要，不即时刷屏）；
    - 同一事件类型 + 方向，同一天只保留一条（即使分钟周期一天内出现多次结构）。
    """
    last_day = str(result.get("last_bar_t") or "")[:10]
    if not last_day:
        return []
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for ev in result.get("events") or []:
        if not isinstance(ev, dict):
            continue
        if not include_setup9 and ev.get("type") == "setup9":
            continue
        if str(ev.get("t") or "")[:10] != last_day:
            continue
        key = (str(ev.get("type") or ""), str(ev.get("direction") or ""))
        if key in seen:
            continue
        seen.add(key)
        out.append(ev)
    return out
