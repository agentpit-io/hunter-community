"""`/api/setup/*` 四条只读接口（issue #33）的用例。

分两层：
  1. `services/setup_facts.py` 的取数口径 —— 读不到必须是 `None` 而不是 0；
     审计日志只读尾部，被字节上限截断时宁可 `None`，不给一个少算的数。
  2. 路由层 —— 四条路径**不带任何身份**就能读，字段齐全。

不起整个 main.py（那会连库、起调度器），只挂 setup 这一个 router。
"""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("JWT_SECRET", "unit-test-secret-for-setup-facts-0123456789")

from app.routers import setup as S              # noqa: E402
from app.services import setup_facts as F       # noqa: E402


# ── 审计日志夹具 ────────────────────────────────────────────────────
def _rec(*, ts: datetime, tool: str, ok=True, duration_ms=None, args_head=None) -> str:
    body = {"ts": ts.isoformat(timespec="milliseconds"), "tool": tool, "ok": ok}
    if duration_ms is not None:
        body["duration_ms"] = duration_ms
    if args_head is not None:
        body["args_head"] = args_head
    return json.dumps(body, ensure_ascii=False)


@pytest.fixture
def audit(tmp_path, monkeypatch):
    """把审计日志指到临时文件；返回「写几行进去」的小工具。"""
    path = tmp_path / "audit.jsonl"
    monkeypatch.setenv(F.AUDIT_LOG_ENV, str(path))

    def write(*lines: str) -> None:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return write


def test_daily_metrics_counts_and_nulls(audit, monkeypatch):
    today = datetime.now(F.TZ).replace(hour=9, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    audit(
        _rec(ts=yesterday, tool="get_quote"),
        _rec(ts=today, tool="mcp__uzi__uzi_stock_deep_analysis"),
        _rec(ts=today, tool="get_quote", ok=True, duration_ms=120,
             args_head='{"code": "600519", "days": 5}'),
        _rec(ts=today, tool="mcp__uzi__uzi_stock_deep_analysis", ok=False),
        # 走 skill 时 tool 只是 use_skill，名字在参数里
        _rec(ts=today, tool="use_skill", args_head='{"name": "deep_analysis"}'),
    )
    monkeypatch.setattr(F, "_count", lambda sql, params=(): 7)

    d = F.daily_metrics()

    assert d["date"] == datetime.now(F.TZ).date().isoformat()
    assert d["conversations"] == 7
    # 只数今天的深度分析；昨天那条不同日、get_quote 不算
    assert d["deep_analyses"] == 3


def test_daily_metrics_null_when_db_unreadable(audit, monkeypatch):
    audit(_rec(ts=datetime.now(F.TZ), tool="get_quote"))

    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(F, "get_conn", boom)

    d = F.daily_metrics()

    assert d["conversations"] is None      # 不是 0
    assert d["deep_analyses"] == 0         # 日志读全了，今天确实没有深度分析


def test_deep_analyses_null_when_scan_incomplete(audit, monkeypatch):
    """只扫到一段（没扫到昨天之前）时不给数字 —— 少算比「—」更糟。"""
    today = datetime.now(F.TZ)
    audit(*[_rec(ts=today, tool="get_quote") for _ in range(20)])
    monkeypatch.setattr(F, "AUDIT_SCAN_BYTES", 60)

    assert F._deep_analyses_today(today.date()) is None


def test_last_tool_call_reads_newest_record(audit):
    today = datetime.now(F.TZ)
    audit(
        _rec(ts=today - timedelta(minutes=5), tool="get_kline", ok=True,
             duration_ms=88, args_head='{"code": "000001"}'),
        _rec(ts=today, tool="mcp__uzi__uzi_stock_deep_analysis", ok=False,
             duration_ms=4321, args_head='{"code": "600519", "days": 5}'),
    )

    d = F.last_tool_call()

    assert d["tool"] == "mcp__uzi__uzi_stock_deep_analysis"
    assert d["symbol"] == "600519"
    assert d["ok"] is False
    assert d["elapsed_ms"] == 4321
    assert d["at"].startswith(today.date().isoformat())


def test_last_tool_call_all_null_without_audit_log(tmp_path, monkeypatch):
    monkeypatch.setenv(F.AUDIT_LOG_ENV, str(tmp_path / "nope.jsonl"))

    d = F.last_tool_call()

    assert d == {"tool": None, "symbol": None, "ok": None,
                 "elapsed_ms": None, "at": None}


def test_symbol_from_truncated_args_head():
    """`args_head` 截断成半截 JSON 时仍能正则拣出代码。"""
    rec = {"args_head": '{"code": "600519", "da'}
    assert F._symbol_from(rec) == "600519"
    assert F._symbol_from({"args_head": "no-json-here"}) is None


def test_user_sources_count(monkeypatch):
    original = F._count
    monkeypatch.setattr(F, "_count", lambda sql, params=(): 4)
    assert F.user_sources_count() == 4

    monkeypatch.setattr(F, "_count", original)

    def boom():
        raise RuntimeError("no table")

    monkeypatch.setattr(F, "get_conn", boom)
    assert F.user_sources_count() is None      # 读不到就是 None


def test_brief_status_shape_is_all_null():
    """开源版没有晨报调度/发送方：四项如实为空，字段本身必须齐全。"""
    d = F.brief_status()
    assert set(d) == {"enabled", "schedule", "channel", "last_sent_at"}
    assert all(v is None for v in d.values())


# ── 路由层：不带任何身份能读 ────────────────────────────────────────
@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(S.setup_facts, "daily_metrics",
                        lambda: {"date": "2026-12-30", "conversations": 3,
                                 "deep_analyses": 1})
    monkeypatch.setattr(S.setup_facts, "last_tool_call",
                        lambda: {"tool": "get_quote", "symbol": "600519",
                                 "ok": True, "elapsed_ms": 120,
                                 "at": "2026-12-30T09:00:00+08:00"})
    app = FastAPI()
    app.include_router(S.router, prefix="/api")
    return TestClient(app)


@pytest.mark.parametrize("path,keys", [
    ("/api/setup/metrics/daily", {"date", "conversations", "deep_analyses"}),
    ("/api/setup/brief/status", {"enabled", "schedule", "channel", "last_sent_at"}),
    ("/api/setup/last-tool-call", {"tool", "symbol", "ok", "elapsed_ms", "at"}),
])
def test_readonly_routes_need_no_login(client, path, keys):
    r = client.get(path)          # 不带 Cookie / Authorization
    assert r.status_code == 200
    assert set(r.json()) == keys


def test_status_exposes_user_sources_count_without_login(client, monkeypatch):
    def _deny(request):
        raise HTTPException(401, {"reason": "token_required",
                                 "message": "请先输入口令"})

    monkeypatch.setattr(S, "_guard", _deny)
    monkeypatch.setattr(S, "_single_user", lambda: True)
    monkeypatch.setattr(S.setup_facts, "user_sources_count", lambda: 2)

    class _Cfg:
        source, configured = "db", True

    monkeypatch.setattr(S.runtime_config, "llm", lambda: _Cfg())
    monkeypatch.setattr(S.runtime_config, "get_str", lambda k: "")
    monkeypatch.setattr(S.runtime_config, "K_SETUP_DONE", "setup.done")
    monkeypatch.setattr(S.setup_guard, "token_configured", lambda: False)
    monkeypatch.setattr(S.setup_guard, "lock_remaining", lambda: 0)
    monkeypatch.setattr(S.setup_guard, "source_of",
                        lambda request: type("Src", (), {"ip": "127.0.0.1",
                                                         "kind": "local"})())

    r = client.get("/api/setup/status")

    assert r.status_code == 200
    body = r.json()
    assert body["authed"] is False            # 走的是未鉴权分支
    assert body["user_sources_count"] == 2    # 启动器读的就是这一支
