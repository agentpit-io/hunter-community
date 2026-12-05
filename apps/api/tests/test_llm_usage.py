"""用量事件 / 费用折算 / 用户隔离 / 上海时区边界（P0）。

这些用例**不需要真库**：
  · 纯函数（费用、区间、去重、单价优先级）直接断言；
  · 聚合查询用假 cursor 喂一组「已按模型分组」的行；
  · 路由隔离用 TestClient + 只设置 request.state.user_id 的中间件。
真库端到端用例在文件末尾，没有 TEST_DATABASE_URL 时自动 skip。
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import llm_usage as u


# ── 费用计算 ──────────────────────────────────────────────────────

def test_cost_known_price_usd_then_cny():
    price = {"input": 0.75, "output": 3.75, "currency": "USD", "source": "builtin"}
    c = u.cost_of_tokens(1_000_000, 1_000_000, price, 7.2)
    assert c["usd"] == pytest.approx(4.5)
    assert c["cny"] == pytest.approx(32.4)


def test_cost_small_tokens_precise():
    price = {"input": 2.0, "output": 12.0, "currency": "USD", "source": "user"}
    c = u.cost_of_tokens(16_324, 21, price, 7.2)
    # 16324/1e6*2 + 21/1e6*12
    assert c["usd"] == pytest.approx((16324 * 2 + 21 * 12) / 1_000_000)
    assert c["cny"] == pytest.approx(c["usd"] * 7.2)


def test_cost_cny_currency():
    price = {"input": 1.0, "output": 2.0, "currency": "CNY", "source": "user"}
    c = u.cost_of_tokens(1_000_000, 1_000_000, price, 7.2)
    assert c["cny"] == pytest.approx(3.0)
    assert c["usd"] == pytest.approx(3.0 / 7.2)


def test_unknown_price_returns_none_not_zero():
    """红线：没有单价必须返回 None（界面显示「—」），不能返回 0。"""
    assert u.cost_of_tokens(12345, 678, None, 7.2) is None
    assert u.cost_of_tokens(1, 1, {"input": None, "output": None}, 7.2) is None
    assert u.cost_of_tokens(1, 1, {"input": 1.0}, 7.2) is None


def test_user_price_overrides_builtin():
    builtin = u.builtin_price("gemini-3.8-flash")
    assert builtin and builtin["source"] == "builtin"
    user = {"gemini-3.8-flash": {"input": 9.0, "output": 9.0,
                                 "currency": "USD", "source": "user"}}
    assert u.resolve_price("gemini-3.8-flash", user)["input"] == 9.0
    # 用户没填的模型走内置；内置也没有 → None
    assert u.resolve_price("hunter-chat", user) is None


def test_partial_user_price_does_not_fall_back_to_builtin():
    """用户填了但只填一半 → 视为没有单价，不拿内置价偷偷补。"""
    user = {"gemini-3.8-flash": {"input": 9.0}}
    # resolve_price 只做「用户优先」；校验在 cost_of_tokens 里
    p = u.resolve_price("gemini-3.8-flash", user)
    assert u.cost_of_tokens(1_000_000, 1_000_000, p, 7.2) is None


# ── 上海时区按天边界 ──────────────────────────────────────────────

def test_range_today_uses_shanghai_midnight():
    late = datetime(2026, 12, 5, 23, 59, tzinfo=u.SHANGHAI)
    assert u.range_start("today", late) == datetime(2026, 12, 5, 0, 0, tzinfo=u.SHANGHAI)
    early = datetime(2026, 12, 6, 0, 1, tzinfo=u.SHANGHAI)
    assert u.range_start("today", early) == datetime(2026, 12, 6, 0, 0, tzinfo=u.SHANGHAI)


def test_range_7d_includes_today():
    now = datetime(2026, 12, 5, 12, 0, tzinfo=u.SHANGHAI)
    assert u.range_start("7d", now) == datetime(2026, 11, 29, 0, 0, tzinfo=u.SHANGHAI)
    assert u.range_start("30d", now) == datetime(2026, 11, 6, 0, 0, tzinfo=u.SHANGHAI)


def test_shanghai_date_boundary_against_utc():
    # UTC 15:59 = 上海 23:59（同一天）；UTC 16:00 = 上海次日 00:00
    d1 = datetime(2026, 12, 5, 15, 59, tzinfo=timezone.utc)
    d2 = datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc)
    assert u.shanghai_date(d1) == "2026-12-05"
    assert u.shanghai_date(d2) == "2026-12-06"


def test_invalid_range_rejected():
    with pytest.raises(ValueError):
        u.range_start("1y")


# ── 去重 ──────────────────────────────────────────────────────────

def test_dedup_key_is_stable_and_content_addressed():
    stats = {"duration_ms": 7416, "rounds": 1, "tool_calls": 0,
             "prompt_tokens": 16324, "completion_tokens": 21, "cached_tokens": 0}
    a = u.dedup_key("s1", stats, "stopped")
    b = u.dedup_key("s1", dict(reversed(list(stats.items()))), "stopped")
    assert a == b, "字段顺序不应影响去重键"
    assert a != u.dedup_key("s2", stats, "stopped")
    assert a != u.dedup_key("s1", {**stats, "completion_tokens": 22}, "stopped")
    assert len(a) == 64


# ── 聚合（假 cursor） ─────────────────────────────────────────────

def _fake_conn(rows):
    class Cur:
        def execute(self, sql, params=None):
            self.sql, self.params = sql, params

        def fetchall(self):
            return list(rows)

        def close(self):
            pass

    class Conn:
        def cursor(self):
            return Cur()

        def commit(self):
            pass

        def close(self):
            pass

    return Conn()


@pytest.fixture
def no_db(monkeypatch):
    monkeypatch.setattr(u, "ensure_table", lambda: None)
    monkeypatch.setattr(u, "user_price_map", lambda uid: {})
    monkeypatch.setattr(u, "get_fx", lambda: {
        "usd_cny": 7.2, "as_of": "2026-12-05", "source": "default", "note": ""})


def test_summary_sums_known_cost_and_flags_unknown(no_db, monkeypatch):
    rows = [
        ("alice", "gemini-3.8-flash", 3, 1_000_000, 1_000_000, 0, 1),
        ("alice", "no-price-model", 2, 500, 100, 0, 0),
    ]
    monkeypatch.setattr(u, "get_conn", lambda: _fake_conn(rows))
    out = u.summary("alice", "today", now=datetime(2026, 12, 5, 12, tzinfo=u.SHANGHAI))
    assert out["requests"] == 5
    assert out["prompt_tokens"] == 1_000_500
    assert out["completion_tokens"] == 1_000_100
    # 只有有价的那一组产生金额
    assert out["cost_usd"] == pytest.approx(4.5)
    assert out["cost_cny"] == pytest.approx(32.4)
    assert out["unknown_price_requests"] == 2
    assert out["estimated_requests"] == 1
    assert out["estimated_ratio"] == pytest.approx(1 / 5)
    assert any("估算" in n for n in out["notes"])
    assert any("没有可查单价" in n for n in out["notes"])


def test_summary_no_priced_rows_returns_none_not_zero(no_db, monkeypatch):
    rows = [("alice", "no-price-model", 2, 500, 100, 0, 0)]
    monkeypatch.setattr(u, "get_conn", lambda: _fake_conn(rows))
    out = u.summary("alice", "today", now=datetime(2026, 12, 5, 12, tzinfo=u.SHANGHAI))
    assert out["cost_usd"] is None and out["cost_cny"] is None
    assert out["requests"] == 2


def test_daily_fills_empty_days_and_marks_estimated(no_db, monkeypatch):
    rows = [
        (datetime(2026, 12, 5, 10, tzinfo=u.SHANGHAI).date(), "alice",
         "gemini-3.8-flash", 1, 1_000_000, 1_000_000, 0, 1),
    ]
    monkeypatch.setattr(u, "get_conn", lambda: _fake_conn(rows))
    out = u.daily("alice", 7, now=datetime(2026, 12, 5, 12, tzinfo=u.SHANGHAI))
    assert len(out["series"]) == 7
    assert out["series"][-1]["date"] == "2026-12-05"
    assert out["series"][-1]["cost_cny"] == pytest.approx(32.4)
    assert out["series"][-1]["estimated_ratio"] == 1.0
    # 空白天：请求 0、金额 None（不是 0）
    assert out["series"][0]["requests"] == 0
    assert out["series"][0]["cost_cny"] is None


# ── 写入 ──────────────────────────────────────────────────────────

def test_ingest_without_owner_does_not_write(monkeypatch):
    monkeypatch.setattr(u, "owner_of_session", lambda sid: None)
    called = []
    monkeypatch.setattr(u, "record_event", lambda **kw: called.append(kw) or {"ok": True})
    res = u.ingest_daemon_done("s-no-owner", {"prompt_tokens": 1, "completion_tokens": 1})
    assert res["recorded"] is False and res["reason"] == "no_owner"
    assert called == []


def test_ingest_writes_daemon_event_with_owner(monkeypatch):
    monkeypatch.setattr(u, "owner_of_session", lambda sid: "alice")
    monkeypatch.setattr(u, "user_price_map", lambda uid: {})
    monkeypatch.setattr(u, "get_fx", lambda: {"usd_cny": 7.2, "as_of": "x", "source": "default"})
    captured = {}

    def fake_record(**kw):
        captured.update(kw)
        return {"ok": True, "recorded": True}

    monkeypatch.setattr(u, "record_event", fake_record)
    stats = {"duration_ms": 7416, "rounds": 1, "tool_calls": 0,
             "prompt_tokens": 16324, "completion_tokens": 21, "cached_tokens": 4}
    res = u.ingest_daemon_done("s1", stats, provider="hunter", model="hunter-chat",
                               stop_reason="stopped")
    assert res["recorded"] is True
    assert captured["user_id"] == "alice"
    assert captured["session_id"] == "s1"
    assert captured["task_id"] == "s1"
    assert captured["source"] == "daemon"
    assert captured["prompt_tokens"] == 16324
    assert captured["completion_tokens"] == 21
    assert captured["cached_tokens"] == 4
    assert captured["duration_ms"] == 7416
    assert captured["estimated"] is False
    assert captured["request_id"] == u.dedup_key("s1", stats, "stopped")
    # hunter-chat 没有官方单价 → 不写 price_snapshot
    assert "price_snapshot" not in captured["meta"]


# ── 路由：用户隔离 / 管理员全量 ───────────────────────────────────

@pytest.fixture
def client(monkeypatch):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    from app.routers import llm_usage as router_mod

    seen = {}

    def fake_summary(uid, range_key, scope_all):
        seen["uid"], seen["range"], seen["scope_all"] = uid, range_key, scope_all
        return {"requests": 0, "notes": []}

    monkeypatch.setattr(router_mod.llm_usage, "summary", fake_summary)
    app = FastAPI()

    @app.middleware("http")
    async def identity(request: Request, call_next):
        request.state.user_id = request.headers.get("x-test-user")
        request.state.user_role = request.headers.get("x-test-role", "user")
        return await call_next(request)

    app.include_router(router_mod.router, prefix="/api")
    return TestClient(app), seen


def test_summary_filters_by_current_user(client):
    c, seen = client
    r = c.get("/api/usage/summary?range=7d", headers={"x-test-user": "alice"})
    assert r.status_code == 200
    assert seen == {"uid": "alice", "range": "7d", "scope_all": False}


def test_non_admin_cannot_request_all_scope(client):
    c, _ = client
    r = c.get("/api/usage/summary?all=1", headers={"x-test-user": "alice", "x-test-role": "user"})
    assert r.status_code == 403


def test_admin_can_request_all_scope(client):
    c, seen = client
    r = c.get("/api/usage/summary?all=1", headers={"x-test-user": "root", "x-test-role": "admin"})
    assert r.status_code == 200
    assert seen["scope_all"] is True


def test_usage_requires_login(client):
    c, _ = client
    assert c.get("/api/usage/summary").status_code == 401


def test_bad_range_rejected(client):
    c, _ = client
    r = c.get("/api/usage/summary?range=1y", headers={"x-test-user": "alice"})
    assert r.status_code == 400


# ── 真库端到端（可选） ────────────────────────────────────────────

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "").strip()


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="需要 TEST_DATABASE_URL 指向一次性 postgres")
def test_real_db_insert_dedup_and_isolation(monkeypatch):
    import psycopg2
    from app.services import database

    monkeypatch.setattr(database, "DATABASE_URL", TEST_DATABASE_URL)
    u._ddl_done = False
    u.ensure_table()
    conn = psycopg2.connect(TEST_DATABASE_URL)
    cur = conn.cursor()
    cur.execute("DELETE FROM llm_usage_event WHERE session_id LIKE 'test-usage-%'")
    cur.execute(
        """INSERT INTO chat_session_owner (session_id, user_id, title)
           VALUES ('test-usage-a', 'alice', 'A'), ('test-usage-b', 'bob', 'B')
           ON CONFLICT (session_id) DO NOTHING""")
    conn.commit()
    conn.close()

    stats = {"duration_ms": 1000, "rounds": 1, "tool_calls": 0,
             "prompt_tokens": 100, "completion_tokens": 50, "cached_tokens": 0}
    assert u.ingest_daemon_done("test-usage-a", stats, model="gemini-3.8-flash")["recorded"]
    # 重放同一事件 → 幂等
    again = u.ingest_daemon_done("test-usage-a", stats, model="gemini-3.8-flash")
    assert again["recorded"] is False and again["deduped"] is True

    s = u.summary("alice", "30d")
    assert s["requests"] >= 1
    assert s["cost_usd"] is not None

    # bob 看不到 alice 的会话
    bob = u.session_events("bob", "test-usage-a")
    assert bob["events"] == []
