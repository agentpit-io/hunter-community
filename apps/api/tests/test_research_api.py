# -*- coding: utf-8 -*-
"""研究项目 API 集成用例（真库，`TEST_DATABASE_URL` 未设时整体 skip）。

    TEST_DATABASE_URL=postgresql://hunter:hunter@127.0.0.1:5442/hunter \
      cd apps/api && PYTHONPATH=. python -m pytest tests/test_research_api.py -q

覆盖验收清单里最容易静默出错的几条：
  · 自动命名 / 同范围复用 / 同一范围不重复建项；
  · 收藏幂等（同 source_key 返回 duplicated）；
  · 跨用户访问项目 / 条目 / 报告一律 404；
  · 批量收藏 3 条 RONOS + 2 条大盘 → 分到 2 个项目；
  · 大纲按标的 / 市场分组；
  · 报告 HTML 含条目、缺数据显示 —、用户文本被转义。

做法与 test_fin_project_router.py 一致：真 import 路由，挂到最小 FastAPI 上，
用测试中间件按 header 设 `request.state.user_id`；每个用例用随机 user_id，
跑完清掉自己写进去的行与临时资产目录。
"""
from __future__ import annotations

import base64
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

# ── sys.path 归一（同 test_fin_project_router.py）───────────────────────
_API_ROOT = Path(__file__).resolve().parents[1]
for _p in ("", "/", str(_API_ROOT)):
    while _p in sys.path:
        sys.path.remove(_p)
sys.path.insert(0, str(_API_ROOT))
_bad_app = sys.modules.get("app")
if _bad_app is not None and Path(getattr(_bad_app, "__file__", "") or "").parent == _API_ROOT:
    del sys.modules["app"]

psycopg2 = pytest.importorskip("psycopg2")
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.routers import research_project  # noqa: E402
from app.services import database  # noqa: E402

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="需要 TEST_DATABASE_URL 指向已跑过 0059 迁移的 postgres",
)

# 1×1 PNG · 用来验证资产校验 / 落盘 / Base64 内嵌
PNG_DATA_URL = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _tables_ready() -> bool:
    if not TEST_DATABASE_URL:
        return False
    try:
        conn = psycopg2.connect(TEST_DATABASE_URL)
    except Exception:
        return False
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('hunter_research.project')")
            if cur.fetchone()[0] is None:
                return False
            cur.execute(
                """SELECT count(*) FROM information_schema.columns
                    WHERE table_schema='chat_kpred' AND table_name='reports'
                      AND column_name='payload_json'"""
            )
            return cur.fetchone()[0] == 1
    finally:
        conn.close()


_ready = _tables_ready()
if not _ready:
    pytestmark = pytest.mark.skip(reason="库里没有 hunter_research / payload_json —— 先跑 0059 迁移")
else:
    database.DATABASE_URL = TEST_DATABASE_URL
    os.environ["HUNTER_RESEARCH_DIR"] = tempfile.mkdtemp(prefix="hunter-research-test-")


app = FastAPI()


@app.middleware("http")
async def fake_auth(request: Request, call_next):
    request.state.user_id = request.headers.get("x-test-user") or None
    return await call_next(request)


app.include_router(research_project.router, prefix="/api")
client = TestClient(app, raise_server_exceptions=False)


def _insert_kpred(user: str, symbol: str = "RONOS", name: str = "RONOS",
                  task_id: str | None = None, score: int = 72,
                  rating: str = "偏多", days: int = 5,
                  payload: dict | None = None) -> str:
    tid = task_id or ("kpd_" + uuid.uuid4().hex[:12])
    conn = psycopg2.connect(TEST_DATABASE_URL)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO chat_kpred.reports
                   (task_id, user_id, session_id, stock_code, stock_name, days,
                    composite_score, rating, adj_return_pct, content_html,
                    summary_md, question, elapsed_sec, payload_json)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                   ON CONFLICT (task_id) DO NOTHING""",
                (
                    tid, user, "ses_test", symbol, name, days, score, rating, 3.21,
                    "<html><body><h1>Kronos 预测</h1><p>数据截至 2026-12-05 15:00</p></body></html>",
                    "RONOS 综合评分 72，评级偏多。", "预测 RONOS", 12,
                    __import__("json").dumps(payload or {}, ensure_ascii=False),
                ),
            )
        conn.commit()
    finally:
        conn.close()
    return tid


def _cleanup(user: str) -> None:
    conn = psycopg2.connect(TEST_DATABASE_URL)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """DELETE FROM hunter_research.report_item WHERE report_id IN
                     (SELECT id FROM hunter_research.report WHERE owner_user_id=%s)""",
                (user,),
            )
            cur.execute("DELETE FROM hunter_research.report WHERE owner_user_id=%s", (user,))
            cur.execute("DELETE FROM hunter_research.item_asset WHERE owner_user_id=%s", (user,))
            cur.execute("DELETE FROM hunter_research.item WHERE owner_user_id=%s", (user,))
            cur.execute("DELETE FROM hunter_research.project WHERE owner_user_id=%s", (user,))
            cur.execute("DELETE FROM chat_kpred.reports WHERE user_id=%s", (user,))
        conn.commit()
    finally:
        conn.close()


@pytest.fixture()
def user():
    u = "u-" + uuid.uuid4().hex
    yield u
    _cleanup(u)


def H(user: str) -> dict:
    return {"x-test-user": user}


def _collect_kpred(user: str, tid: str, **extra) -> dict:
    body = {
        "source_kind": "kpred",
        "source": {"task_id": tid, "session_id": "ses_test",
                   "message_id": f"kpred_{tid}"},
        "snapshot": {"title": "RONOS · Kronos 5 日预测"},
        **extra,
    }
    r = client.post("/api/v1/research/collect", json=body, headers=H(user))
    assert r.status_code == 200, r.text
    return r.json()


def test_collect_kpred_auto_creates_project_and_facts(user):
    tid = _insert_kpred(user, payload={"factors": [{"name": "趋势", "score": 0.8}],
                                       "predictions": [{"date": "2026-12-08", "close": 10.5}]})
    r = client.post("/api/v1/research/collect", json={
        "source_kind": "kpred",
        "source": {"task_id": tid, "session_id": "ses_test",
                   "message_id": f"kpred_{tid}"},
        "snapshot": {"title": "RONOS · Kronos 5 日预测"},
        "assets": [{"role": "kline", "data_url": PNG_DATA_URL, "caption": "日 K 线"}],
    }, headers=H(user))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["created_project"] is True
    assert data["scope_key"] == "symbol:RONOS"
    assert data["duplicated"] is False
    assert data["asset_count"] == 1

    projects = client.get("/api/v1/research/projects", headers=H(user)).json()
    assert projects["total"] == 1
    project = projects["items"][0]
    assert project["title"] == "RONOS · 个股研究"
    assert project["item_count"] == 1
    assert project["scope_key"] == "symbol:RONOS"
    assert project["auto_created"] is True

    detail = client.get(f"/api/v1/research/projects/{project['id']}", headers=H(user)).json()
    item = detail["items"][0]
    assert item["symbol"] == "RONOS"
    assert item["facts"]["composite_score"] == 72
    assert item["facts"]["rating"] == "偏多"
    assert item["artifact_type"] == "html"
    assert item["assets"][0]["role"] == "kline"
    assert "Kronos 预测" in (item["content_html"] or "")


def test_collect_is_idempotent_per_project(user):
    tid = _insert_kpred(user)
    first = _collect_kpred(user, tid)
    second = _collect_kpred(user, tid)
    assert first["item_id"] == second["item_id"]
    assert second["duplicated"] is True
    projects = client.get("/api/v1/research/projects", headers=H(user)).json()
    assert projects["items"][0]["item_count"] == 1


def test_suggest_reuses_same_scope(user):
    tid = _insert_kpred(user)
    _collect_kpred(user, tid)
    r = client.post("/api/v1/research/projects/suggest", json={
        "source_kind": "kpred",
        "source": {"task_id": tid, "session_id": "ses_test"},
        "snapshot": {"title": "RONOS · 支撑位分析", "symbol": "RONOS"},
    }, headers=H(user))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["scope_key"] == "symbol:RONOS"
    assert data["action"] == "use_existing"
    assert len(data["candidates"]) == 1
    assert data["candidates"][0]["title"] == "RONOS · 个股研究"


def test_multiple_candidates_returns_409(user):
    tid = _insert_kpred(user)
    first = _collect_kpred(user, tid)
    # 同一范围再手工建一个不同名的项目
    r = client.post("/api/v1/research/projects", json={
        "title": "RONOS 跟踪", "scope_key": "symbol:RONOS",
        "scope_label": "RONOS 个股",
    }, headers=H(user))
    assert r.status_code == 200, r.text

    tid2 = _insert_kpred(user)
    r = client.post("/api/v1/research/collect", json={
        "source_kind": "kpred",
        "source": {"task_id": tid2},
        "snapshot": {"title": "RONOS · 新一轮"},
        "auto_create": True,
    }, headers=H(user))
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["error"] == "multiple_candidates"
    assert len(detail["candidates"]) == 2


def test_cross_user_returns_404(user):
    tid = _insert_kpred(user)
    data = _collect_kpred(user, tid)
    project_id = data["project_id"]
    item_id = data["item_id"]

    other = "u-" + uuid.uuid4().hex
    try:
        assert client.get(f"/api/v1/research/projects/{project_id}",
                          headers=H(other)).status_code == 404
        assert client.patch(f"/api/v1/research/items/{item_id}",
                            json={"user_note": "hack"}, headers=H(other)).status_code == 404
        assert client.delete(f"/api/v1/research/projects/{project_id}",
                             headers=H(other)).status_code == 404
    finally:
        _cleanup(other)


def test_batch_splits_ronos_and_market_into_two_projects(user):
    tids = [_insert_kpred(user) for _ in range(3)]
    items = [
        {"source_kind": "kpred", "source": {"task_id": tid},
         "snapshot": {"title": f"RONOS · 第 {i} 次预测"}}
        for i, tid in enumerate(tids)
    ]
    items += [
        {"source_kind": "chat_message",
         "source": {"session_id": "ses_market", "message_id": f"msg_m{i}"},
         "snapshot": {"title": f"12 月大盘复盘 {i}", "market": "CN",
                      "content_md": "今日大盘缩量整理。"}}
        for i in range(2)
    ]
    body = {"items": items, "auto_route": True, "auto_create": True}

    # 预览不写库
    preview = client.post(
        "/api/v1/research/projects/00000000-0000-0000-0000-000000000000/items:batch",
        json={**body, "preview": True}, headers=H(user),
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["project_count"] == 2
    assert client.get("/api/v1/research/projects", headers=H(user)).json()["total"] == 0

    # 正式写入：3 条 RONOS + 2 条大盘 → 2 个项目
    r = client.post(
        "/api/v1/research/projects/00000000-0000-0000-0000-000000000000/items:batch",
        json=body, headers=H(user),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["project_count"] == 2
    assert len(data["assignments"]) == 5
    assert all(x["status"] == "ok" for x in data["results"])

    projects = client.get("/api/v1/research/projects", headers=H(user)).json()
    assert projects["total"] == 2
    counts = sorted(p["item_count"] for p in projects["items"])
    assert counts == [2, 3]


def test_outline_groups_by_symbol_and_market(user):
    tid = _insert_kpred(user, symbol="RONOS", name="RONOS")
    _collect_kpred(user, tid)
    r = client.post("/api/v1/research/collect", json={
        "source_kind": "chat_message",
        "source": {"session_id": "ses_x", "message_id": "msg_market"},
        "snapshot": {"title": "大盘复盘", "market": "CN",
                     "content_md": "指数缩量。"},
    }, headers=H(user))
    assert r.status_code == 200, r.text
    market_project = r.json()["project_id"]

    r = client.post(f"/api/v1/research/projects/{market_project}/outline",
                    json={"template": "equity_research_v1"}, headers=H(user))
    assert r.status_code == 200, r.text
    sections = r.json()["outline"]
    keys = [s["key"] for s in sections]
    assert "symbol:RONOS" not in keys      # 这个项目只有大盘条目
    assert "market:CN" in keys
    assert keys[0] == "summary"
    assert keys[-1] == "appendix"
    assert r.json()["stats"]["items"] == 1

    # RONOS 项目的大纲按标的分组
    projects = client.get("/api/v1/research/projects", headers=H(user)).json()["items"]
    ronos = next(p for p in projects if p["scope_key"] == "symbol:RONOS")
    r = client.post(f"/api/v1/research/projects/{ronos['id']}/outline",
                    json={}, headers=H(user))
    assert r.status_code == 200, r.text
    keys = [s["key"] for s in r.json()["outline"]]
    assert "symbol:RONOS" in keys


def test_report_html_contains_items_escapes_text_and_marks_missing(user):
    tid = _insert_kpred(user, payload={"factors": [{"name": "趋势", "score": 0.8}]})
    first = _collect_kpred(user, tid, assets=[
        {"role": "kline", "data_url": PNG_DATA_URL, "caption": "日 K 线"}
    ])
    project_id = first["project_id"]

    # 同一项目里再加一条没有数据时间、标题含脚本的对话条目
    r = client.post(f"/api/v1/research/projects/{project_id}/items", json={
        "source_kind": "chat_message",
        "source": {"session_id": "ses_x", "message_id": "msg_xss"},
        "snapshot": {
            "title": "<script>alert(1)</script> 支撑位",
            "content_md": "**重点**\n\n<script>alert(1)</script>\n\n支撑位在 9.8。",
        },
    }, headers=H(user))
    assert r.status_code == 200, r.text

    r = client.post(f"/api/v1/research/projects/{project_id}/reports",
                    json={"template": "equity_research_v1",
                          "options": {"include_cover": True, "include_toc": True,
                                      "disclaimer": True}},
                    headers=H(user))
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["status"] == "ready"
    assert report["stats"]["items"] == 2

    dl = client.get(report["download_url"], headers=H(user))
    assert dl.status_code == 200
    assert "text/html" in dl.headers["content-type"]
    html = dl.content.decode("utf-8")
    assert "RONOS" in html
    assert "研究摘要" in html and "风险与反证" in html and "免责声明" in html
    assert "—（原报告未提供" in html              # 缺失数据显示 — 并写原因
    assert "#F7F3EC" in html and "#B06A32" in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>alert(1)</script>" not in html
    assert "data:image/webp;base64," in html       # 图片重新编码后内嵌

    # 跨用户下载报告 → 404
    other = "u-" + uuid.uuid4().hex
    try:
        assert client.get(report["download_url"], headers=H(other)).status_code == 404
    finally:
        _cleanup(other)


def test_unauthenticated_returns_401(user):
    assert client.get("/api/v1/research/projects").status_code == 401
