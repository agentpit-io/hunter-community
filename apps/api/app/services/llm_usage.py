"""LLM 用量事件 · 建表 / 写入 / 聚合 / 人民币折算。

P0 口径（方案第五节、第八节）：

* 一张统一的 `llm_usage_event` 表，对话引擎的 `done.stats` 由 web BFF
  旁路解析后写入（`source=daemon`）。
* 金额 = Σ(每条事件的 token / 1e6 × 当时模型单价) × 汇率。
  单价来源优先级：**用户为该模型填的单价 → 内置官方单价表 → 没有就不出金额**。
* 没有单价时金额返回 `None`，前端显示「—」；**绝不返回 0 冒充金额**。
* `estimated=true` 的事件在界面上标「估算」，并参与「估算占比」。
* 时区固定上海（Asia/Shanghai），按天切分不随服务器时区变化。
* 所有查询强制按 `user_id` 过滤；管理员显式 `scope=all` 才看全量。

官方网关 `saas_llm_usage` 不在本表重复写入（开源版没有网关，方案 §5.1）。
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Optional

from loguru import logger

from app.services import market_time
from app.services.database import get_conn

# 市场时区单一来源：不要在业务代码里手写 IANA 名（L02 规则，见 market_time.py）
SHANGHAI = market_time.market_tz("CN_A")
SHANGHAI_SQL = f"(ts AT TIME ZONE '{market_time.tz_name('CN_A')}')::date"

# 汇率是**配置值**，不是实时行情。默认 7.2 来自任务书；
# 页面必须同时显示 as_of 日期，避免被当成永久事实。
DEFAULT_USD_CNY_RATE = 7.2
DEFAULT_RATE_AS_OF = "2026-12-05"
K_RATE = "usage.usd_cny_rate"
K_RATE_AS_OF = "usage.usd_cny_rate_as_of"

RANGE_DAYS = {"today": 1, "7d": 7, "30d": 30}

PRICES_PATH = Path(os.getenv(
    "LLM_PRICES_PATH",
    str(Path(__file__).resolve().parents[2] / "config" / "llm_prices.json"),
))

_DDL = """
CREATE TABLE IF NOT EXISTS llm_usage_event (
    id                BIGSERIAL PRIMARY KEY,
    ts                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    user_id           TEXT        NOT NULL DEFAULT '',
    session_id        TEXT        NOT NULL DEFAULT '',
    task_id           TEXT        NOT NULL DEFAULT '',
    source            VARCHAR(16) NOT NULL DEFAULT 'daemon',
    provider          VARCHAR(64) NOT NULL DEFAULT '',
    model             VARCHAR(128) NOT NULL DEFAULT '',
    prompt_tokens     INTEGER     NOT NULL DEFAULT 0,
    completion_tokens INTEGER     NOT NULL DEFAULT 0,
    cached_tokens     INTEGER     NOT NULL DEFAULT 0,
    reasoning_tokens  INTEGER     NOT NULL DEFAULT 0,
    duration_ms       INTEGER     NOT NULL DEFAULT 0,
    status            VARCHAR(16) NOT NULL DEFAULT 'ok',
    estimated         BOOLEAN     NOT NULL DEFAULT FALSE,
    request_id        VARCHAR(64),
    meta              JSONB       NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_lue_user_ts    ON llm_usage_event (user_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_lue_session_ts ON llm_usage_event (session_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_lue_task_ts    ON llm_usage_event (task_id, ts DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_lue_request_id
    ON llm_usage_event (request_id) WHERE request_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS llm_user_price (
    user_id       TEXT        NOT NULL,
    model         TEXT        NOT NULL,
    input_per_1m  NUMERIC(14,6),
    output_per_1m NUMERIC(14,6),
    currency      VARCHAR(8)  NOT NULL DEFAULT 'USD',
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, model)
);
"""

_ddl_done = False


def ensure_table() -> None:
    """幂等建表。初始化迁移没跑到时，第一次读写会自己补上。"""
    global _ddl_done
    if _ddl_done:
        return
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(_DDL)
        conn.commit()
    finally:
        conn.close()
    _ddl_done = True


def _rows(sql: str, params: Iterable[Any]) -> list[tuple]:
    ensure_table()
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, tuple(params))
        return list(cur.fetchall() or [])
    finally:
        conn.close()


# ── 时区 / 区间 ────────────────────────────────────────────────────

def now_shanghai() -> datetime:
    return datetime.now(SHANGHAI)


def range_start(range_key: str, now: Optional[datetime] = None) -> datetime:
    """返回上海时区下该区间的起点（含）。today / 7d / 30d 均含今天。"""
    key = (range_key or "today").strip().lower()
    if key not in RANGE_DAYS:
        raise ValueError(f"不支持的区间 {range_key!r}，可用：today / 7d / 30d")
    now = (now or now_shanghai()).astimezone(SHANGHAI)
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return day0 - timedelta(days=RANGE_DAYS[key] - 1)


def shanghai_date(ts: datetime) -> str:
    """把一个时间点折算成上海日期字符串（测试与补零共用）。"""
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=SHANGHAI)
    return ts.astimezone(SHANGHAI).strftime("%Y-%m-%d")


# ── 单价与汇率 ────────────────────────────────────────────────────

_price_cache: dict = {"mtime": None, "doc": None}


def load_price_table() -> dict:
    """读内置单价表。文件按 mtime 缓存；读不到就返回空表（全部「—」）。"""
    try:
        mtime = PRICES_PATH.stat().st_mtime
    except OSError:
        return {"models": {}, "currency": "USD", "unit": "per_1m_tokens", "error": f"读不到单价表 {PRICES_PATH}"}
    if _price_cache["mtime"] == mtime and _price_cache["doc"] is not None:
        return _price_cache["doc"]
    try:
        doc = json.loads(PRICES_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning("[llm_usage] 读单价表失败：{}", e)
        return {"models": {}, "currency": "USD", "unit": "per_1m_tokens", "error": str(e)}
    if not isinstance(doc, dict):
        doc = {"models": {}}
    doc.setdefault("models", {})
    _price_cache.update(mtime=mtime, doc=doc)
    return doc


def builtin_price(model: str) -> Optional[dict]:
    """内置单价。只有 input/output 都是有限数字时才算「有价」。"""
    item = (load_price_table().get("models") or {}).get(model)
    if not isinstance(item, dict):
        return None
    pin, pout = item.get("input_per_1m"), item.get("output_per_1m")
    if not _is_price(pin) or not _is_price(pout):
        return None
    return {
        "input": float(pin),
        "output": float(pout),
        "currency": (item.get("currency") or "USD").upper(),
        "source": "builtin",
        "checked_at": item.get("checked_at"),
        "source_url": item.get("source_url"),
    }


def _is_price(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


def user_price_map(user_id: str) -> dict[str, dict]:
    """当前用户自填的单价。{model: {input, output, currency}}。"""
    if not user_id:
        return {}
    try:
        rows = _rows(
            """SELECT model, input_per_1m, output_per_1m, currency
               FROM llm_user_price WHERE user_id = %s""",
            (user_id,),
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("[llm_usage] 读用户单价失败：{}", e)
        return {}
    out: dict[str, dict] = {}
    for model, pin, pout, cur in rows:
        if _is_price(pin) and _is_price(pout):
            out[str(model)] = {
                "input": float(pin), "output": float(pout),
                "currency": (cur or "USD").upper(), "source": "user",
            }
    return out


def all_user_price_maps() -> dict[str, dict[str, dict]]:
    """管理员全量视图用：一次取出所有用户的单价。"""
    try:
        rows = _rows(
            """SELECT user_id, model, input_per_1m, output_per_1m, currency
               FROM llm_user_price""",
            (),
        )
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, dict[str, dict]] = {}
    for uid, model, pin, pout, cur in rows:
        if _is_price(pin) and _is_price(pout):
            out.setdefault(str(uid), {})[str(model)] = {
                "input": float(pin), "output": float(pout),
                "currency": (cur or "USD").upper(), "source": "user",
            }
    return out


def resolve_price(model: str, prices: dict[str, dict]) -> Optional[dict]:
    """用户单价优先，其次内置表；都没有返回 None（金额显示「—」）。"""
    if model in prices:
        return prices[model]
    return builtin_price(model)


def get_fx() -> dict:
    """美元兑人民币汇率（配置值，带 as_of）。读不到就用任务书给的默认 7.2。"""
    try:
        from app.services import runtime_config
        raw = (runtime_config.get_str(K_RATE) or "").strip()
        as_of = (runtime_config.get_str(K_RATE_AS_OF) or "").strip()
    except Exception:  # noqa: BLE001
        raw, as_of = "", ""
    try:
        rate = float(raw) if raw else DEFAULT_USD_CNY_RATE
    except ValueError:
        rate = DEFAULT_USD_CNY_RATE
    return {
        "usd_cny": rate,
        "as_of": as_of or DEFAULT_RATE_AS_OF,
        "source": "config" if raw else "default",
        "note": "汇率是配置值，不是实时行情；页面显示 as_of 日期。",
    }


def cost_of_tokens(prompt_tokens: int, completion_tokens: int,
                   price: dict, fx: float) -> Optional[dict]:
    """单条事件费用。没有单价返回 None —— 绝不返回 0 冒充金额。

    单价币种支持 USD / CNY：
      · USD：先算美元，再乘汇率得人民币；
      · CNY：先算人民币，再按汇率折美元。
    cached token 折扣 P0 不处理，调用方在 notes 里注明。
    """
    if not price:
        return None
    pin, pout = price.get("input"), price.get("output")
    if not _is_price(pin) or not _is_price(pout):
        return None
    p = max(int(prompt_tokens or 0), 0)
    c = max(int(completion_tokens or 0), 0)
    amount = p / 1_000_000 * float(pin) + c / 1_000_000 * float(pout)
    cur = (price.get("currency") or "USD").upper()
    if cur == "CNY":
        cny = amount
        usd = amount / fx if fx else None
    else:
        usd = amount
        cny = amount * fx if fx else None
    return {
        "usd": round(usd, 8) if usd is not None else None,
        "cny": round(cny, 8) if cny is not None else None,
        "currency": cur,
        "price_source": price.get("source"),
    }


# ── 写入 ──────────────────────────────────────────────────────────

def dedup_key(session_id: str, stats: dict, stop_reason: str = "") -> str:
    """没有事件唯一 id 时的去重键：会话 + stats 全字段 + 终止原因。

    daemon 重放同一条 `done` 时内容完全一致，哈希相同 → 唯一索引挡住。
    """
    payload = {
        "s": str(session_id or ""),
        "d": int(stats.get("duration_ms") or 0),
        "r": int(stats.get("rounds") or 0),
        "t": int(stats.get("tool_calls") or 0),
        "p": int(stats.get("prompt_tokens") or 0),
        "c": int(stats.get("completion_tokens") or 0),
        "k": int(stats.get("cached_tokens") or 0),
        "stop": str(stop_reason or ""),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def record_event(
    *,
    user_id: str,
    session_id: str,
    source: str = "daemon",
    provider: str = "",
    model: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cached_tokens: int = 0,
    reasoning_tokens: int = 0,
    duration_ms: int = 0,
    status: str = "ok",
    estimated: bool = False,
    request_id: Optional[str] = None,
    task_id: str = "",
    ts: Optional[datetime] = None,
    meta: Optional[dict] = None,
) -> dict:
    """写一条用量事件；重复事件按 request_id 幂等忽略。"""
    ensure_table()
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO llm_usage_event
                 (ts, user_id, session_id, task_id, source, provider, model,
                  prompt_tokens, completion_tokens, cached_tokens, reasoning_tokens,
                  duration_ms, status, estimated, request_id, meta)
               VALUES (COALESCE(%s, NOW()), %s, %s, %s, %s, %s, %s,
                       %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
               ON CONFLICT (request_id) WHERE request_id IS NOT NULL DO NOTHING""",
            (
                ts, str(user_id or ""), str(session_id or ""),
                str(task_id or session_id or ""), (source or "daemon")[:16],
                (provider or "")[:64], (model or "")[:128],
                max(int(prompt_tokens or 0), 0), max(int(completion_tokens or 0), 0),
                max(int(cached_tokens or 0), 0), max(int(reasoning_tokens or 0), 0),
                max(int(duration_ms or 0), 0), (status or "ok")[:16],
                bool(estimated), request_id,
                json.dumps(meta or {}, ensure_ascii=False),
            ),
        )
        inserted = cur.rowcount > 0
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "recorded": inserted, "deduped": not inserted,
            "request_id": request_id}


def owner_of_session(session_id: str) -> Optional[str]:
    try:
        rows = _rows("SELECT user_id FROM chat_session_owner WHERE session_id = %s",
                     (session_id,))
    except Exception as e:  # noqa: BLE001
        logger.warning("[llm_usage] 查会话归属失败：{}", e)
        return None
    return str(rows[0][0]) if rows and rows[0][0] else None


def ingest_daemon_done(
    session_id: str,
    stats: dict,
    *,
    provider: str = "",
    model: str = "",
    stop_reason: str = "",
    ts: Optional[datetime] = None,
) -> dict:
    """对话 `done.stats` 落库。归属由 chat_session_owner 决定。

    写库失败只记日志、返回 ok=false，**绝不向聊天链路抛异常**。
    """
    try:
        sid = str(session_id or "").strip()
        if not sid:
            return {"ok": False, "recorded": False, "reason": "missing_session_id"}
        if not isinstance(stats, dict):
            return {"ok": False, "recorded": False, "reason": "missing_stats"}

        uid = owner_of_session(sid)
        if not uid:
            # 找不到归属就不写 —— 写进去是一条谁也看不到的孤儿数据，
            # 反而会让对账时多出一笔无法解释的 token。
            logger.warning("[llm_usage] 会话 {} 无归属，done.stats 未落库", sid)
            return {"ok": True, "recorded": False, "reason": "no_owner"}

        request_id = dedup_key(sid, stats, stop_reason)
        prompt = int(stats.get("prompt_tokens") or 0)
        completion = int(stats.get("completion_tokens") or 0)
        cached = int(stats.get("cached_tokens") or 0)
        duration = int(stats.get("duration_ms") or 0)

        prices = user_price_map(uid)
        price = resolve_price(model, prices) if model else None
        fx = get_fx()["usd_cny"]
        snapshot = cost_of_tokens(prompt, completion, price, fx) if price else None

        meta = {
            "rounds": int(stats.get("rounds") or 0),
            "tool_calls": int(stats.get("tool_calls") or 0),
            "stop_reason": stop_reason or "",
            "cached_not_discounted": True,
        }
        if snapshot:
            meta["price_snapshot"] = {**price, "fx_usd_cny": fx, "cost": snapshot}

        return record_event(
            user_id=uid,
            session_id=sid,
            task_id=sid,          # P0：一个会话 = 一个一级任务
            source="daemon",
            provider=provider or "",
            model=model or "",
            prompt_tokens=prompt,
            completion_tokens=completion,
            cached_tokens=cached,
            duration_ms=duration,
            status="ok" if (prompt or completion) else "error",
            estimated=False,      # daemon 的 stats 是上游真实返回，不是本地估算
            request_id=request_id,
            ts=ts,
            meta=meta,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("[llm_usage] done.stats 落库失败（不影响聊天）：{}", e)
        return {"ok": False, "recorded": False, "reason": "db_error"}


# ── 查询 ──────────────────────────────────────────────────────────

def _scope(user_id: str, scope_all: bool, start: datetime) -> tuple[str, list]:
    if scope_all:
        return "ts >= %s", [start]
    return "user_id = %s AND ts >= %s", [str(user_id or ""), start]


def _price_for_row(uid: str, model: str, self_user: str,
                   self_prices: dict, all_prices: Optional[dict]) -> Optional[dict]:
    if all_prices is not None:
        return resolve_price(model, all_prices.get(uid, {}))
    if uid == self_user:
        return resolve_price(model, self_prices)
    return builtin_price(model)


def _empty_totals() -> dict:
    return {
        "requests": 0, "prompt_tokens": 0, "completion_tokens": 0,
        "cached_tokens": 0, "estimated_requests": 0, "unknown_price_requests": 0,
        "cost_usd": None, "cost_cny": None,
    }


def _add_cost(tot: dict, cost: Optional[dict]) -> None:
    if not cost:
        return
    if cost.get("usd") is not None:
        tot["cost_usd"] = (tot["cost_usd"] or 0.0) + cost["usd"]
    if cost.get("cny") is not None:
        tot["cost_cny"] = (tot["cost_cny"] or 0.0) + cost["cny"]


def _round_money(tot: dict) -> dict:
    for k in ("cost_usd", "cost_cny"):
        if tot[k] is not None:
            tot[k] = round(tot[k], 6)
    return tot


def _notes(has_unknown: bool, estimated: int, requests: int) -> list[str]:
    notes = ["费用按配置单价核算，不等于服务商账单。"]
    notes.append("cached token 的折扣 P0 未处理，按普通输入价计。")
    if estimated:
        notes.append(f"其中 {estimated}/{requests} 条为估算（Token 由本地估算），已标「估算」。")
    if has_unknown:
        notes.append("部分请求没有可查单价，这部分只统计 Token，金额显示「—」，未用其他模型单价代替。")
    return notes


def summary(user_id: str, range_key: str = "today", scope_all: bool = False,
            now: Optional[datetime] = None) -> dict:
    start = range_start(range_key, now)
    where, params = _scope(user_id, scope_all, start)
    rows = _rows(
        f"""SELECT user_id, model, count(*),
                   COALESCE(sum(prompt_tokens),0), COALESCE(sum(completion_tokens),0),
                   COALESCE(sum(cached_tokens),0),
                   count(*) FILTER (WHERE estimated)
            FROM llm_usage_event WHERE {where}
            GROUP BY user_id, model""",
        params,
    )
    fx = get_fx()["usd_cny"]
    self_prices = {} if scope_all else user_price_map(user_id)
    all_prices = all_user_price_maps() if scope_all else None

    tot = _empty_totals()
    for uid, model, n, pin, pout, pcached, est in rows:
        n, pin, pout, pcached, est = int(n), int(pin), int(pout), int(pcached), int(est)
        tot["requests"] += n
        tot["prompt_tokens"] += pin
        tot["completion_tokens"] += pout
        tot["cached_tokens"] += pcached
        tot["estimated_requests"] += est
        price = _price_for_row(str(uid), str(model), str(user_id), self_prices, all_prices)
        cost = cost_of_tokens(pin, pout, price, fx) if price else None
        if cost is None:
            tot["unknown_price_requests"] += n
        else:
            _add_cost(tot, cost)

    _round_money(tot)
    has_unknown = tot["unknown_price_requests"] > 0
    estimated_ratio = (tot["estimated_requests"] / tot["requests"]) if tot["requests"] else 0.0
    return {
        "range": range_key,
        **tot,
        "estimated_ratio": round(estimated_ratio, 6),
        "fx": get_fx(),
        "scope": "all" if scope_all else "self",
        "notes": _notes(has_unknown, tot["estimated_requests"], tot["requests"]),
    }


def daily(user_id: str, days: int = 7, scope_all: bool = False,
          now: Optional[datetime] = None) -> dict:
    days = 7 if days not in (7, 30) else days
    now = (now or now_shanghai()).astimezone(SHANGHAI)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)
    where, params = _scope(user_id, scope_all, start)
    rows = _rows(
        f"""SELECT {SHANGHAI_SQL} AS d, user_id, model, count(*),
                   COALESCE(sum(prompt_tokens),0), COALESCE(sum(completion_tokens),0),
                   COALESCE(sum(cached_tokens),0),
                   count(*) FILTER (WHERE estimated)
            FROM llm_usage_event WHERE {where}
            GROUP BY d, user_id, model ORDER BY d""",
        params,
    )
    fx = get_fx()["usd_cny"]
    self_prices = {} if scope_all else user_price_map(user_id)
    all_prices = all_user_price_maps() if scope_all else None

    buckets: dict[str, dict] = {}
    for d, uid, model, n, pin, pout, pcached, est in rows:
        key = d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)
        b = buckets.setdefault(key, {**_empty_totals(), "date": key})
        n, pin, pout, pcached, est = int(n), int(pin), int(pout), int(pcached), int(est)
        b["requests"] += n
        b["prompt_tokens"] += pin
        b["completion_tokens"] += pout
        b["cached_tokens"] += pcached
        b["estimated_requests"] += est
        price = _price_for_row(str(uid), str(model), str(user_id), self_prices, all_prices)
        cost = cost_of_tokens(pin, pout, price, fx) if price else None
        if cost is None:
            b["unknown_price_requests"] += n
        else:
            _add_cost(b, cost)

    out = []
    for i in range(days):
        key = (start + timedelta(days=i)).strftime("%Y-%m-%d")
        b = buckets.get(key) or {**_empty_totals(), "date": key}
        _round_money(b)
        b["estimated_ratio"] = round(
            (b["estimated_requests"] / b["requests"]) if b["requests"] else 0.0, 6)
        out.append(b)
    return {"days": days, "fx": get_fx(), "series": out,
            "notes": _notes(False, sum(x["estimated_requests"] for x in out),
                            sum(x["requests"] for x in out))}


def models(user_id: str, range_key: str = "today", scope_all: bool = False,
           now: Optional[datetime] = None) -> dict:
    start = range_start(range_key, now)
    where, params = _scope(user_id, scope_all, start)
    rows = _rows(
        f"""SELECT user_id, model, count(*),
                   COALESCE(sum(prompt_tokens),0), COALESCE(sum(completion_tokens),0),
                   COALESCE(sum(cached_tokens),0),
                   count(*) FILTER (WHERE estimated)
            FROM llm_usage_event WHERE {where}
            GROUP BY user_id, model ORDER BY count(*) DESC""",
        params,
    )
    fx = get_fx()["usd_cny"]
    self_prices = {} if scope_all else user_price_map(user_id)
    all_prices = all_user_price_maps() if scope_all else None

    agg: dict[str, dict] = {}
    for uid, model, n, pin, pout, pcached, est in rows:
        m = str(model or "（未记录）")
        item = agg.setdefault(m, {**_empty_totals(), "model": m, "priced": False})
        n, pin, pout, pcached, est = int(n), int(pin), int(pout), int(pcached), int(est)
        item["requests"] += n
        item["prompt_tokens"] += pin
        item["completion_tokens"] += pout
        item["cached_tokens"] += pcached
        item["estimated_requests"] += est
        price = _price_for_row(str(uid), str(model), str(user_id), self_prices, all_prices)
        cost = cost_of_tokens(pin, pout, price, fx) if price else None
        if cost is None:
            item["unknown_price_requests"] += n
        else:
            item["priced"] = True
            _add_cost(item, cost)
            p = item.setdefault("price", {"input": price["input"], "output": price["output"],
                                          "currency": price.get("currency"), "source": price.get("source")})

    out = []
    for item in agg.values():
        _round_money(item)
        item["estimated_ratio"] = round(
            (item["estimated_requests"] / item["requests"]) if item["requests"] else 0.0, 6)
        out.append(item)
    out.sort(key=lambda x: x["requests"], reverse=True)
    return {"range": range_key, "fx": get_fx(), "models": out,
            "notes": _notes(any(x["unknown_price_requests"] for x in out),
                            sum(x["estimated_requests"] for x in out),
                            sum(x["requests"] for x in out))}


def _session_groups(user_id: str, range_key: str, scope_all: bool,
                    session_id: Optional[str] = None,
                    now: Optional[datetime] = None) -> list[dict]:
    start = range_start(range_key, now)
    where, params = _scope(user_id, scope_all, start)
    # 下面 JOIN 了 chat_session_owner，它也有 user_id 列；
    # 不限定表别名会报 AmbiguousColumn。
    where = where.replace("user_id =", "e.user_id =")
    where = where.replace("ts >=", "e.ts >=")
    if session_id:
        where += " AND e.session_id = %s"
        params.append(session_id)
    rows = _rows(
        f"""SELECT e.session_id, e.user_id, e.model, count(*),
                   COALESCE(sum(e.prompt_tokens),0), COALESCE(sum(e.completion_tokens),0),
                   COALESCE(sum(e.cached_tokens),0),
                   count(*) FILTER (WHERE e.estimated),
                   COALESCE(sum(e.duration_ms),0),
                   min(e.ts), max(e.ts), COALESCE(o.title,''), COALESCE(o.archived,false)
            FROM llm_usage_event e
            LEFT JOIN chat_session_owner o ON o.session_id = e.session_id
            WHERE {where}
            GROUP BY e.session_id, e.user_id, e.model, o.title, o.archived
            ORDER BY max(e.ts) DESC""",
        params,
    )
    fx = get_fx()["usd_cny"]
    self_prices = {} if scope_all else user_price_map(user_id)
    all_prices = all_user_price_maps() if scope_all else None

    agg: dict[str, dict] = {}
    for (sid, uid, model, n, pin, pout, pcached, est, dur,
         first_ts, last_ts, title, archived) in rows:
        sid = str(sid)
        item = agg.setdefault(sid, {
            "task_id": sid, "session_id": sid, "title": title or "",
            "archived": bool(archived), "requests": 0,
            "prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0,
            "estimated_requests": 0, "unknown_price_requests": 0,
            "cost_usd": None, "cost_cny": None,
            "model_duration_ms": 0, "_first": None, "_last": None,
        })
        n, pin, pout, pcached, est, dur = (int(n), int(pin), int(pout),
                                           int(pcached), int(est), int(dur))
        item["requests"] += n
        item["prompt_tokens"] += pin
        item["completion_tokens"] += pout
        item["cached_tokens"] += pcached
        item["estimated_requests"] += est
        item["model_duration_ms"] += dur
        if item["_first"] is None or first_ts < item["_first"]:
            item["_first"] = first_ts
        if item["_last"] is None or last_ts > item["_last"]:
            item["_last"] = last_ts
        price = _price_for_row(str(uid), str(model), str(user_id), self_prices, all_prices)
        cost = cost_of_tokens(pin, pout, price, fx) if price else None
        if cost is None:
            item["unknown_price_requests"] += n
        else:
            _add_cost(item, cost)

    out = []
    for item in agg.values():
        first, last = item.pop("_first"), item.pop("_last")
        # 会话耗时 = 首条事件到末条事件的墙钟时间；与「模型耗时合计」分列。
        item["wall_duration_ms"] = (
            int((last - first).total_seconds() * 1000) if first and last else 0
        )
        item["first_seen"] = first.isoformat() if first else ""
        item["last_active"] = last.isoformat() if last else ""
        _round_money(item)
        item["estimated_ratio"] = round(
            (item["estimated_requests"] / item["requests"]) if item["requests"] else 0.0, 6)
        out.append(item)
    return out


def tasks(user_id: str, range_key: str = "today", scope_all: bool = False,
          now: Optional[datetime] = None) -> dict:
    rows = _session_groups(user_id, range_key, scope_all, now=now)
    # P0 口径：一个会话 = 一个一级任务。
    for r in rows:
        r["sessions_count"] = 1
    return {"range": range_key, "tasks": rows, "fx": get_fx(),
            "definition": "P0：一个会话 = 一个一级任务（task_id = session_id）。",
            "notes": _notes(any(x["unknown_price_requests"] for x in rows),
                            sum(x["estimated_requests"] for x in rows),
                            sum(x["requests"] for x in rows))}


def sessions(user_id: str, range_key: str = "today", scope_all: bool = False,
             task_id: Optional[str] = None, now: Optional[datetime] = None) -> dict:
    rows = _session_groups(user_id, range_key, scope_all, session_id=task_id, now=now)
    return {"range": range_key, "sessions": rows, "fx": get_fx(),
            "notes": _notes(any(x["unknown_price_requests"] for x in rows),
                            sum(x["estimated_requests"] for x in rows),
                            sum(x["requests"] for x in rows))}


def session_events(user_id: str, session_id: str, scope_all: bool = False) -> dict:
    where = "session_id = %s"
    params: list = [session_id]
    if not scope_all:
        where += " AND user_id = %s"
        params.append(str(user_id or ""))
    rows = _rows(
        f"""SELECT ts, source, provider, model, prompt_tokens, completion_tokens,
                   cached_tokens, reasoning_tokens, duration_ms, status, estimated,
                   request_id, meta
            FROM llm_usage_event WHERE {where} ORDER BY ts ASC""",
        params,
    )
    fx = get_fx()["usd_cny"]
    prices = user_price_map(user_id)
    events = []
    for (ts, source, provider, model, pin, pout, pcached, preason, dur, status,
         estimated, request_id, meta) in rows:
        price = resolve_price(str(model), prices)
        cost = cost_of_tokens(int(pin or 0), int(pout or 0), price, fx) if price else None
        events.append({
            "ts": ts.isoformat() if hasattr(ts, "isoformat") else str(ts),
            "source": source, "provider": provider, "model": model,
            "prompt_tokens": int(pin or 0), "completion_tokens": int(pout or 0),
            "cached_tokens": int(pcached or 0), "reasoning_tokens": int(preason or 0),
            "duration_ms": int(dur or 0), "status": status,
            "estimated": bool(estimated), "request_id": request_id,
            "cost_usd": cost["usd"] if cost else None,
            "cost_cny": cost["cny"] if cost else None,
            "price_known": cost is not None,
            "meta": meta or {},
        })
    return {"session_id": session_id, "events": events, "fx": get_fx(),
            "notes": _notes(any(not e["price_known"] for e in events),
                            sum(1 for e in events if e["estimated"]), len(events))}


def prices(user_id: str) -> dict:
    doc = load_price_table()
    return {
        "currency": doc.get("currency", "USD"),
        "unit": doc.get("unit", "per_1m_tokens"),
        "checked_at": doc.get("checked_at", ""),
        "checked_by": doc.get("checked_by", ""),
        "models": doc.get("models", {}),
        "aliases": doc.get("aliases", {}),
        "fx": get_fx(),
        "user_prices": user_price_map(user_id),
        "notes": [
            "内置单价只收录查得到的官方报价；null 表示查不到，看板金额显示「—」。",
            "用户自填单价优先于内置单价；按你填的单价核算，不等于服务商账单。",
            "汇率是配置值，不是实时行情。",
        ],
    }


def save_user_prices(user_id: str, items: dict) -> dict:
    """保存当前用户自填单价。只接受模型名 → {input_per_1m, output_per_1m, currency}。"""
    if not user_id:
        raise ValueError("需要登录")
    if not isinstance(items, dict):
        raise ValueError("models 必须是一个对象")
    ensure_table()
    conn = get_conn()
    try:
        cur = conn.cursor()
        for model, p in items.items():
            name = str(model or "").strip()
            if not name:
                raise ValueError("模型名不能为空")
            if not isinstance(p, dict):
                raise ValueError(f"{name} 的单价格式不对")
            pin, pout = p.get("input_per_1m"), p.get("output_per_1m")
            if pin is None and pout is None:
                cur.execute("DELETE FROM llm_user_price WHERE user_id=%s AND model=%s",
                            (user_id, name))
                continue
            if not _is_price(pin) or not _is_price(pout):
                raise ValueError(f"{name} 的输入/输出单价必须是非负数字（或都留空）")
            currency = str(p.get("currency") or "USD").upper()
            if currency not in ("USD", "CNY"):
                raise ValueError(f"{name} 的币种只能是 USD 或 CNY")
            cur.execute(
                """INSERT INTO llm_user_price
                     (user_id, model, input_per_1m, output_per_1m, currency, updated_at)
                   VALUES (%s, %s, %s, %s, %s, NOW())
                   ON CONFLICT (user_id, model) DO UPDATE SET
                     input_per_1m = EXCLUDED.input_per_1m,
                     output_per_1m = EXCLUDED.output_per_1m,
                     currency = EXCLUDED.currency,
                     updated_at = NOW()""",
                (user_id, name, float(pin), float(pout), currency),
            )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "user_prices": user_price_map(user_id)}


def save_fx(rate: float, as_of: str) -> dict:
    """管理员设置汇率（全局配置，带生效日期）。"""
    try:
        rate = float(rate)
    except (TypeError, ValueError):
        raise ValueError("汇率必须是数字")
    if rate <= 0 or rate > 100:
        raise ValueError("汇率看起来不合理（应在 0–100 之间）")
    as_of = (as_of or "").strip()
    if not as_of:
        raise ValueError("必须填写汇率生效日期 as_of")
    from app.services import runtime_config
    runtime_config.set_str(K_RATE, f"{rate:.6g}")
    runtime_config.set_str(K_RATE_AS_OF, as_of)
    return {"ok": True, "fx": get_fx()}
