# -*- coding: utf-8 -*-
"""收藏主流程 · 快照回源 / 幂等 / 自动分拣 / 批量 / 研报生成。

收藏顺序（方案 5.2）：
  1. 校验来源归属；
  2. 回源取权威内容（kpred / debate 直接查库，普通消息用前端快照）；
  3. 抽取 facts、计算 content_hash、生成 source_key；
  4. 解析目标项目（同范围候选 → 复用；多个 → 409；没有且 auto_create → 建项）；
  5. 事务内插入 item / item_asset，更新项目计数；
  6. 唯一键冲突 → 返回已有条目（duplicated=true）。

快照字段收藏后不可修改；展示层（标题 / 批注 / 标签 / 排序 / 是否导出）可改。
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from typing import Any, Optional

from psycopg2.extras import RealDictCursor

from loguru import logger

from app.services.research import assets, facts as facts_mod, outline as outline_mod
from app.services.research import projects as projects_mod
from app.services.research import capture as capture_mod
from app.services.research import markdown_renderer
from app.services.research import pdf as pdf_mod
from app.services.research import report_renderer, routing

_VALID_KINDS = {"chat_message", "kpred", "debate", "artifact", "upload", "manual"}


class CollectError(ValueError):
    """请求内容不合法 → 路由 422。"""


class SourceNotFound(CollectError):
    """来源报告不存在或不属于当前用户 → 路由 404（不泄露存在性）。"""


class CandidateConflict(Exception):
    """同一范围命中多个项目，需要用户选择 → 路由 409 + 候选列表。"""

    def __init__(self, scope: dict, suggested_name: str, candidates: list[dict]):
        super().__init__("同一研究范围存在多个项目")
        self.scope = scope
        self.suggested_name = suggested_name
        self.candidates = candidates


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _source_key(kind: str, source: dict) -> str:
    if kind == "kpred":
        tid = (source.get("task_id") or "").strip()
        if not tid and (source.get("message_id") or "").startswith("kpred_"):
            tid = source["message_id"][len("kpred_"):]
        if not tid:
            raise CollectError("kpred 收藏缺少 task_id")
        return f"kpred:{tid}"
    if kind == "debate":
        tid = (source.get("task_id") or "").strip()
        if not tid and (source.get("message_id") or "").startswith("debate_"):
            tid = source["message_id"][len("debate_"):]
        if not tid:
            raise CollectError("debate 收藏缺少 task_id")
        return f"debate:{tid}"
    if kind == "chat_message":
        sid = (source.get("session_id") or "").strip()
        mid = (source.get("message_id") or "").strip()
        if not sid or not mid:
            raise CollectError("对话消息收藏缺少 session_id / message_id")
        return f"chat:{sid}:{mid}"
    if kind == "artifact":
        aid = (source.get("artifact_short_id") or source.get("short_id") or "").strip()
        if not aid:
            raise CollectError("artifact 收藏缺少 short_id")
        return f"artifact:{aid}"
    if kind == "upload":
        fid = (source.get("file_id") or "").strip()
        if not fid:
            raise CollectError("上传文件收藏缺少 file_id")
        return f"upload:{fid}:{source.get('page_or_sheet') or '1'}"
    if kind == "manual":
        return f"manual:{uuid.uuid4()}"
    raise CollectError(f"不支持的收藏来源：{kind}")


def _fetch_row(cur, sql: str, args: tuple):
    try:
        cur.execute(sql, args)
        return cur.fetchone()
    except Exception:
        # 来源表在极老部署里可能没迁移：不把它当致命错误，交给快照兜底。
        return None


def _check_chat_session(cur, owner: str, session_id: str) -> None:
    """会话归属校验。

    老部署可能没有 chat_session_owner 行（历史会话 / 匿名会话）：
    有行且不是本人 → 404；没有行 → 允许用前端快照收藏（内容本来就在
    当前用户浏览器里），不让历史数据一夜之间失效。
    """
    row = _fetch_row(
        cur,
        "SELECT user_id FROM chat_session_owner WHERE session_id = %s",
        (session_id,),
    )
    if row:
        uid = row["user_id"] if isinstance(row, dict) else row[0]
        if str(uid) != str(owner):
            raise SourceNotFound("会话不存在")


def _load_source(cur, owner: str, kind: str, source: dict) -> Optional[dict]:
    """按来源取权威行；不存在返回 None（由快照内容兜底）。"""
    if kind == "kpred":
        tid = source.get("task_id") or (
            source.get("message_id") or ""
        ).removeprefix("kpred_")
        if not tid:
            raise CollectError("kpred 收藏缺少 task_id")
        return _fetch_row(
            cur,
            "SELECT * FROM chat_kpred.reports WHERE task_id = %s AND user_id = %s",
            (tid, owner),
        )
    if kind == "debate":
        tid = source.get("task_id") or (
            source.get("message_id") or ""
        ).removeprefix("debate_")
        if not tid:
            raise CollectError("debate 收藏缺少 task_id")
        return _fetch_row(
            cur,
            "SELECT * FROM chat_debate.reports WHERE task_id = %s AND user_id = %s",
            (tid, owner),
        )
    if kind == "artifact":
        short_id = source.get("artifact_short_id") or source.get("short_id")
        if not short_id:
            raise CollectError("artifact 收藏缺少 short_id")
        row = _fetch_row(
            cur,
            """SELECT * FROM hunter_artifacts.published_artifact
                WHERE short_id = %s AND owner_user_id = %s""",
            (short_id, owner),
        )
        if not row:
            raise SourceNotFound("Artifact 不存在")
        return row
    if kind == "chat_message":
        sid = source.get("session_id")
        if sid:
            _check_chat_session(cur, owner, sid)
        return None
    return None


def _row_get(row: Any, key: str, default=None):
    if row is None:
        return default
    if isinstance(row, dict):
        return row.get(key, default)
    return default


def _default_title(kind: str, row: Any, snap: dict) -> str:
    title = (snap.get("title") or "").strip()
    if title:
        return title[:200]
    if kind == "kpred" and row:
        name = _row_get(row, "stock_name") or _row_get(row, "stock_code") or ""
        days = _row_get(row, "days")
        suffix = f"Kronos {days} 日预测" if days else "Kronos 预测"
        return f"{name} · {suffix}".strip()
    if kind == "debate" and row:
        name = _row_get(row, "stock_name") or _row_get(row, "stock_code") or ""
        return f"{name} · 多空辩论".strip()
    if kind == "artifact" and row:
        return (_row_get(row, "title") or "Artifact 研究").strip()
    content = snap.get("content_md") or snap.get("content_html") or ""
    first = next((ln.strip() for ln in str(content).splitlines() if ln.strip()), "")
    return (first.lstrip("#>*- ").strip()[:60] or "未命名研究")


def prepare(owner: str, body: dict, cur=None, require_content: bool = True) -> dict:
    """回源 + 事实抽取 + 范围键，返回可直接入库的规范化快照。

    cur 为空时自己开连接（suggest 等只读场景）。
    """
    kind = str(body.get("source_kind") or "").strip()
    if kind not in _VALID_KINDS:
        raise CollectError("source_kind 不合法")
    source = dict(body.get("source") or {})
    snap = dict(body.get("snapshot") or {})

    own_conn = False
    conn = None
    if cur is None:
        conn = projects_mod.connect()
        own_conn = True
        cur = conn.cursor(cursor_factory=RealDictCursor)
    try:
        row = _load_source(cur, owner, kind, source)
    finally:
        if own_conn:
            try:
                cur.close()
            finally:
                conn.close()

    # ── 用权威行补齐 / 覆盖快照内容 ─────────────────────────
    if kind == "kpred" and row:
        if not snap.get("content_html"):
            snap["content_html"] = _row_get(row, "content_html")
        if not snap.get("content_md"):
            snap["content_md"] = _row_get(row, "summary_md")
        if not snap.get("content_json"):
            payload = _row_get(row, "payload_json") or {}
            snap["content_json"] = payload if isinstance(payload, dict) else {}
        snap.setdefault("symbol", _row_get(row, "stock_code"))
        snap.setdefault("symbol_name", _row_get(row, "stock_name"))
        model = (snap.get("content_json") or {}).get("model") if isinstance(
            snap.get("content_json"), dict) else None
        if model:
            snap.setdefault("source_model", model)
        facts = facts_mod.extract_kpred_facts(row, snap)
    elif kind == "debate" and row:
        if not snap.get("content_md"):
            snap["content_md"] = _row_get(row, "content_md")
        if not snap.get("content_json"):
            rj = _row_get(row, "report_json") or {}
            snap["content_json"] = rj if isinstance(rj, dict) else {}
        snap.setdefault("symbol", _row_get(row, "stock_code"))
        snap.setdefault("symbol_name", _row_get(row, "stock_name"))
        facts = facts_mod.extract_debate_facts(row, snap)
    elif kind == "artifact" and row:
        if not snap.get("content_md"):
            snap["content_md"] = _row_get(row, "content_md")
        if not snap.get("content_html"):
            snap["content_html"] = _row_get(row, "content_html")
        if not snap.get("title"):
            snap["title"] = _row_get(row, "title")
        facts = facts_mod.extract_facts(snap, kind, source)
    else:
        facts = facts_mod.extract_facts(snap, kind, source)

    # 调用方显式给的 facts 覆盖自动抽取（例如前端已识别出 symbol）
    if isinstance(snap.get("facts"), dict):
        facts = {**facts, **snap["facts"]}

    title = _default_title(kind, row, snap)
    content_md = snap.get("content_md")
    content_html = snap.get("content_html")
    content_json = snap.get("content_json")
    if not isinstance(content_json, (dict, list)):
        content_json = {}

    if require_content:
        if kind in ("kpred", "debate", "artifact"):
            if not content_html and not content_md:
                raise CollectError("未找到对应的报告内容，且请求里没有提供快照")
        if kind == "chat_message" and not (content_md or content_html):
            raise CollectError("对话消息收藏缺少正文内容")
    if not title:
        raise CollectError("收藏标题不能为空")

    artifact_type = snap.get("artifact_type")
    if artifact_type not in ("markdown", "html"):
        # 有完整 HTML 时优先按 HTML 保存：那才是“当时看到的样子”。
        artifact_type = "html" if content_html else "markdown"
    if artifact_type == "html" and not content_html:
        artifact_type = "markdown"

    tags = list(body.get("tags") or snap.get("tags") or [])
    tags = [str(t).strip() for t in tags if str(t).strip()][:30]

    # 报告类来源预期有图；前端明确说没截到就记录原因，不造假图。
    if not snap.get("capture") and kind in ("kpred", "debate", "artifact"):
        snap["capture"] = "missing" if not (body.get("assets") or []) else "client"

    scope = routing.build_scope(snap, facts, tags)
    # 用 facts 回填归一化后的标的 / 市场，落库供索引与分组
    if scope.get("symbol"):
        facts["symbol"] = scope["symbol"]
    if scope.get("market"):
        facts["market"] = scope["market"]
    if scope.get("symbol_name") and not facts.get("symbol_name"):
        facts["symbol_name"] = scope["symbol_name"]

    facts = facts_mod._json_safe(facts)
    content_hash = facts_mod.content_hash(
        title, content_md, content_html,
        facts_mod.facts_json(facts),
    )

    data_as_of = facts.get("data_as_of")
    if data_as_of is not None:
        try:
            data_as_of = datetime.fromisoformat(str(data_as_of).replace("Z", "+00:00"))
        except ValueError:
            data_as_of = None

    return {
        "source_kind": kind,
        "source_key": _source_key(kind, source),
        "source": source,
        "title": title,
        "artifact_type": artifact_type,
        "content_md": content_md,
        "content_html": content_html,
        "content_json": content_json,
        "facts": facts,
        "tags": tags,
        "symbol": scope.get("symbol"),
        "symbol_name": scope.get("symbol_name") or facts.get("symbol_name"),
        "market": scope.get("market"),
        "data_as_of": data_as_of,
        "source_model": snap.get("source_model"),
        "scope": scope,
        "suggested_name": routing.suggested_project_name(scope),
        "content_hash": content_hash,
        "user_note": str(body.get("user_note") or "")[:2000],
        "section_key": body.get("section_key"),
        "display_title": str(body.get("display_title") or "")[:200],
        "sort_index": body.get("sort_index"),
        "assets": body.get("assets") or [],
    }


def _fetch_project(cur, owner: str, project_id) -> Optional[dict]:
    cur.execute(
        """SELECT * FROM hunter_research.project
            WHERE id = %s AND owner_user_id = %s AND deleted_at IS NULL""",
        (project_id, owner),
    )
    return cur.fetchone()


def _insert_project(cur, owner: str, title: str, scope: dict,
                    auto_created: bool) -> dict:
    cur.execute(
        """INSERT INTO hunter_research.project
             (owner_user_id, title, description, scope_key, scope_label, auto_created)
           VALUES (%s, %s, '', %s, %s, %s)
           RETURNING *""",
        (owner, title[:120], scope.get("scope_key") or "",
         scope.get("scope_label") or "", bool(auto_created)),
    )
    return cur.fetchone()


def _resolve_target(cur, owner: str, prepared: dict, body: dict,
                    auto_create: bool) -> tuple[Optional[dict], bool, list[dict]]:
    """返回 (project_row | None, created, candidates)。None = 需要用户确认新建。"""
    explicit = body.get("project_id")
    if explicit:
        row = _fetch_project(cur, owner, explicit)
        if not row:
            raise projects_mod.NotFound()
        return row, False, []

    scope = prepared["scope"]
    candidates = routing.find_candidates(cur, owner, scope["scope_key"])
    if len(candidates) == 1:
        return _fetch_project(cur, owner, candidates[0]["project_id"]), False, candidates
    if len(candidates) > 1:
        raise CandidateConflict(scope, prepared["suggested_name"], candidates)

    same = routing.find_same_title(
        cur, owner, prepared["suggested_name"], scope["scope_key"]
    )
    if same:
        return _fetch_project(cur, owner, same["project_id"]), False, []

    if not auto_create:
        return None, False, []

    row = _insert_project(cur, owner, prepared["suggested_name"], scope, True)
    return row, True, []


def _insert_item(cur, owner: str, project_row: dict, prepared: dict,
                 body: dict) -> dict:
    pid = project_row["id"]
    skey = prepared["source_key"]
    cur.execute(
        """SELECT * FROM hunter_research.item
            WHERE project_id = %s AND source_key = %s AND deleted_at IS NULL""",
        (pid, skey),
    )
    existing = cur.fetchone()
    if existing:
        cur.execute(
            "SELECT count(*) AS n FROM hunter_research.item_asset WHERE item_id = %s",
            (existing["id"],),
        )
        existing_assets = int(cur.fetchone()["n"])
        return {
            "item_id": str(existing["id"]),
            "project_id": str(pid),
            "duplicated": True,
            "title": existing.get("display_title") or existing.get("original_title"),
            "asset_count": existing_assets,
            "captured_at": _iso(existing.get("captured_at")),
            "created_project": False,
            "scope_key": prepared["scope"]["scope_key"],
        }

    cur.execute(
        "SELECT COALESCE(MAX(sort_index), -1) + 1 AS n FROM hunter_research.item "
        "WHERE project_id = %s",
        (pid,),
    )
    next_sort = int(cur.fetchone()["n"])
    src = prepared["source"]
    cur.execute(
        """
        INSERT INTO hunter_research.item
          (project_id, owner_user_id, source_kind, source_key,
           source_session_id, source_message_id, source_task_id,
           source_artifact_short_id, source_file_id,
           display_title, user_note, section_key, sort_index, is_included, tags,
           original_title, artifact_type, content_md, content_html, content_json,
           facts, renderer_version, symbol, symbol_name, market, data_as_of,
           source_model, content_hash)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE, %s,
                %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id, captured_at
        """,
        (
            pid, owner, prepared["source_kind"], skey,
            src.get("session_id"), src.get("message_id"), src.get("task_id"),
            src.get("artifact_short_id") or src.get("short_id"), src.get("file_id"),
            prepared["display_title"] or "", prepared["user_note"],
            prepared["section_key"],
            prepared["sort_index"] if prepared["sort_index"] is not None else next_sort,
            prepared["tags"],
            prepared["title"], prepared["artifact_type"],
            prepared["content_md"], prepared["content_html"],
            json.dumps(prepared["content_json"], ensure_ascii=False),
            facts_mod.facts_json(prepared["facts"]),
            "kpred-v1" if prepared["source_kind"] == "kpred" else "",
            prepared["symbol"], prepared["symbol_name"], prepared["market"],
            prepared["data_as_of"], prepared["source_model"],
            prepared["content_hash"],
        ),
    )
    row = cur.fetchone()
    item_id = row["id"]

    saved_assets = assets.save_assets(
        cur, owner, str(pid), str(item_id), prepared["assets"]
    )
    projects_mod.touch_project(cur, pid, owner, 1)
    facts = prepared.get("facts") or {}
    return {
        "item_id": str(item_id),
        "project_id": str(pid),
        "duplicated": False,
        "title": prepared["display_title"] or prepared["title"],
        "asset_count": len(saved_assets),
        "assets": saved_assets,
        "asset_capture": facts.get("asset_capture"),
        "asset_capture_error": facts.get("asset_capture_error"),
        "captured_at": _iso(row["captured_at"]),
        "created_project": False,
        "scope_key": prepared["scope"]["scope_key"],
        "scope_label": prepared["scope"]["scope_label"],
        "suggested_project_name": prepared["suggested_name"],
    }


def collect(owner: str, body: dict, project_id: Optional[str] = None) -> dict:
    """收藏一条。project_id 为空时按 scope_key 自动分拣。

    补图在事务外、插入前完成：先回源 + 截图，再开写事务，避免收藏期间
    长时间占着数据库连接。
    """
    if project_id:
        body = {**body, "project_id": project_id}
    auto_create = body.get("auto_create")
    if auto_create is None:
        auto_create = True

    prepared = prepare(owner, body)
    prepared = capture_mod.enrich_prepared(prepared)

    conn = projects_mod.connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                project_row, created, _ = _resolve_target(
                    cur, owner, prepared, body, bool(auto_create)
                )
                if project_row is None:
                    return {
                        "action": "create_new",
                        "scope_key": prepared["scope"]["scope_key"],
                        "scope_label": prepared["scope"]["scope_label"],
                        "suggested_project_name": prepared["suggested_name"],
                        "candidates": [],
                    }
                result = _insert_item(cur, owner, project_row, prepared, body)
                result["created_project"] = created
                result["project_title"] = project_row.get("title")
                result["scope_key"] = prepared["scope"]["scope_key"]
                result["scope_label"] = prepared["scope"]["scope_label"]
                result["suggested_project_name"] = prepared["suggested_name"]
        return result
    finally:
        conn.close()


def suggest(owner: str, body: dict) -> dict:
    """收藏前推荐项目：同一范围 1 个 → use_existing；多个 → choose；0 个 → create_new。"""
    conn = projects_mod.connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            prepared = prepare(owner, body, cur=cur, require_content=False)
            candidates = routing.find_candidates(
                cur, owner, prepared["scope"]["scope_key"]
            )
            same = routing.find_same_title(
                cur, owner, prepared["suggested_name"], prepared["scope"]["scope_key"]
            )
            if same and not any(c["project_id"] == same["project_id"] for c in candidates):
                candidates.insert(0, {
                    "project_id": same["project_id"],
                    "title": same["title"],
                    "item_count": 0,
                    "scope_key": prepared["scope"]["scope_key"],
                    "scope_label": prepared["scope"]["scope_label"],
                    "auto_created": False,
                    "match": "title",
                    "score": 1.0,
                })
            for c in candidates:
                c.setdefault("match", "scope")
                if c["project_id"] == same["project_id"] if same else False:
                    c["score"] = 1.0
                else:
                    c.setdefault("score", 0.98)
        if not candidates:
            action = "create_new"
        elif len(candidates) == 1:
            action = "use_existing"
        else:
            action = "choose"
        return {
            "scope_key": prepared["scope"]["scope_key"],
            "scope_label": prepared["scope"]["scope_label"],
            "suggested_project_name": prepared["suggested_name"],
            "candidates": candidates,
            "action": action,
            "snapshot_title": prepared["title"],
            "data_as_of": _iso(prepared["data_as_of"]),
            "asset_count": len(prepared["assets"]),
        }
    finally:
        conn.close()


def collect_batch(owner: str, body: dict, project_id: Optional[str] = None) -> dict:
    """批量收藏 · 默认按每条内容的范围键自动分拣。

    返回 assignments（预览用）与 results（逐条结果）。
    部分成功也返回 200 —— 一条失败不回滚用户已选中的其他条目。
    """
    items = body.get("items") or []
    if not isinstance(items, list) or not items:
        raise CollectError("批量收藏至少需要 1 条内容")
    if len(items) > 50:
        raise CollectError("单次最多批量收藏 50 条")
    auto_route = bool(body.get("auto_route", True))
    auto_create = bool(body.get("auto_create", True))
    preview = bool(body.get("preview", False))

    assignments: list[dict] = []
    results: list[dict] = []

    # 预阶段：回源 + 补图（事务外完成，避免每条截图都占着数据库连接）。
    prepared_rows: list[tuple[int, dict, Optional[dict], Optional[Exception]]] = []
    for idx, item in enumerate(items):
        item = dict(item or {})
        if not auto_route:
            item["project_id"] = project_id
        try:
            prepared = prepare(owner, item)
            if not preview:
                prepared = capture_mod.enrich_prepared(prepared)
            prepared_rows.append((idx, item, prepared, None))
        except CollectError as e:
            prepared_rows.append((idx, item, None, e))

    conn = projects_mod.connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                for idx, item, prepared, prepare_error in prepared_rows:
                    if prepare_error is not None or prepared is None:
                        results.append({
                            "index": idx, "status": "failed",
                            "reason": str(prepare_error),
                        })
                        continue
                    scope = prepared["scope"]
                    # 预览阶段绝不写库：即使 auto_create=true，也只把“将新建”写进 assignment。
                    resolve_auto_create = auto_create and not preview
                    try:
                        project_row, created, candidates = _resolve_target(
                            cur, owner, prepared, item, resolve_auto_create
                        )
                    except CandidateConflict as e:
                        assignments.append({
                            "source_key": prepared["source_key"],
                            "scope_key": scope["scope_key"],
                            "project_id": None,
                            "created_project": False,
                            "needs_choice": True,
                            "candidates": e.candidates,
                            "suggested_project_name": prepared["suggested_name"],
                        })
                        results.append({
                            "index": idx, "status": "failed",
                            "reason": "同一研究范围有多个项目，请指定 project_id",
                        })
                        continue

                    if project_row is None:
                        if preview and auto_create:
                            assignments.append({
                                "source_key": prepared["source_key"],
                                "scope_key": scope["scope_key"],
                                "scope_label": scope["scope_label"],
                                "project_id": None,
                                "created_project": True,
                                "planned_create": True,
                                "suggested_project_name": prepared["suggested_name"],
                                "project_title": prepared["suggested_name"],
                            })
                            results.append({
                                "index": idx, "status": "planned",
                                "source_key": prepared["source_key"],
                                "reason": "将自动新建项目",
                            })
                            continue
                        assignments.append({
                            "source_key": prepared["source_key"],
                            "scope_key": scope["scope_key"],
                            "project_id": None,
                            "created_project": False,
                            "needs_confirmation": True,
                            "suggested_project_name": prepared["suggested_name"],
                            "project_title": prepared["suggested_name"],
                        })
                        results.append({
                            "index": idx, "status": "failed",
                            "reason": "没有匹配项目，且 auto_create=false",
                        })
                        continue

                    assignment = {
                        "source_key": prepared["source_key"],
                        "scope_key": scope["scope_key"],
                        "scope_label": scope["scope_label"],
                        "project_id": str(project_row["id"]),
                        "project_title": project_row.get("title"),
                        "created_project": bool(created),
                    }
                    if preview:
                        assignments.append(assignment)
                        results.append({
                            "index": idx, "status": "planned",
                            "source_key": prepared["source_key"],
                            "project_id": str(project_row["id"]),
                        })
                        continue
                    result = _insert_item(cur, owner, project_row, prepared, item)
                    result["created_project"] = bool(created)
                    assignment["duplicated"] = result["duplicated"]
                    assignment["item_id"] = result["item_id"]
                    assignments.append(assignment)
                    results.append({
                        "index": idx,
                        "status": "duplicated" if result["duplicated"] else "ok",
                        "source_key": prepared["source_key"],
                        "item_id": result["item_id"],
                        "project_id": str(project_row["id"]),
                    })
        return {
            "assignments": assignments,
            "results": results,
            "preview": preview,
            "project_count": len({
                a.get("project_id") or f"new:{a.get('scope_key')}"
                for a in assignments
                if (a.get("project_id") or a.get("created_project"))
            }),
        }
    finally:
        conn.close()


# ── 研报生成 ────────────────────────────────────────────────────────────

def create_report(owner: str, project_id: str, template: Optional[str] = None,
                  options: Optional[dict] = None) -> dict:
    """同步生成 HTML / Markdown 研报并落库；PDF 首次下载时生成。"""
    options = dict(options or {})
    pid = projects_mod._uuid(project_id)

    # 兜底补图：最多 3 条、每条最多 8 秒，失败不阻塞报告生成。
    try:
        capture_mod.backfill_missing_for_project(
            owner, str(pid), limit=3, timeout_ms=8000
        )
    except Exception as e:      # noqa: BLE001 — 补图失败不能让报告生不出来
        logger.warning("[research] 报告前补图跳过: {}", e)

    conn = projects_mod.connect()
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """SELECT * FROM hunter_research.project
                        WHERE id = %s AND owner_user_id = %s AND deleted_at IS NULL""",
                    (pid, owner),
                )
                proj_row = cur.fetchone()
                if not proj_row:
                    raise projects_mod.NotFound()
                project = projects_mod.project_dict(proj_row)

                items = projects_mod._items_for_project(cur, owner, proj_row["id"])
                items = [i for i in items if i.get("is_included")]
                if not items:
                    raise CollectError("项目里没有可导出的条目")

                # 读取资产文件 → data URL（报告自包含）
                item_ids = [uuid.UUID(i["id"]) for i in items]
                cur.execute(
                    """SELECT * FROM hunter_research.item_asset
                        WHERE item_id = ANY(%s) AND owner_user_id = %s
                        ORDER BY sort_index ASC, created_at ASC""",
                    (item_ids, owner),
                )
                asset_rows = cur.fetchall() or []
                by_item: dict[str, list[dict]] = {}
                for a in asset_rows:
                    data = assets.load_asset_bytes(a.get("storage_key") or "")
                    if data is None:
                        continue
                    by_item.setdefault(str(a["item_id"]), []).append({
                        "id": str(a["id"]),
                        "role": a.get("role"),
                        "mime": a.get("mime"),
                        "caption": a.get("caption") or "",
                        "data_url": assets.to_data_url(a.get("mime"), data),
                    })
                for it in items:
                    it["assets"] = by_item.get(str(it["id"]), [])

                ol = outline_mod.build_outline(project, items)
                generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
                doc, stats_doc = report_renderer.render_report_html({
                    "project": project,
                    "items": items,
                    "outline": ol,
                    "options": options,
                    "generated_at": generated_at,
                })

                report_id = uuid.uuid4()
                rel_dir = os.path.join(
                    assets._safe_seg(owner), str(proj_row["id"]), "reports"
                ).replace(os.sep, "/")
                storage_key = f"{rel_dir}/{report_id}.html"
                html_bytes = report_renderer.write_report_file(storage_key, doc)

                md_doc, _ = markdown_renderer.render_report_markdown({
                    "project": project,
                    "items": items,
                    "outline": ol,
                    "options": options,
                    "generated_at": generated_at,
                })
                md_key = f"{rel_dir}/{report_id}.md"
                md_bytes = report_renderer.write_report_bytes(
                    md_key, md_doc.encode("utf-8")
                )

                title = f"{project.get('title')} · 研报"
                cur.execute(
                    """INSERT INTO hunter_research.report
                         (id, project_id, owner_user_id, title, template, status,
                          outline, stats, html_storage_key, html_bytes,
                          md_storage_key, md_bytes, audit_passed,
                          audit_detail, generated_at, updated_at)
                       VALUES (%s, %s, %s, %s, %s, 'ready', %s::jsonb, %s::jsonb,
                               %s, %s, %s, %s, TRUE, %s::jsonb, NOW(), NOW())
                       RETURNING *""",
                    (
                        report_id, proj_row["id"], owner, title,
                        template or project.get("default_template") or "equity_research_v1",
                        json.dumps(ol, ensure_ascii=False),
                        json.dumps(stats_doc, ensure_ascii=False),
                        storage_key, html_bytes, md_key, md_bytes,
                        json.dumps({
                            "model_generated_numbers": False,
                            "note": "报告未调用模型生成数字，全部取自条目 facts / content_json",
                        }, ensure_ascii=False),
                    ),
                )
                report_row = cur.fetchone()

                # report_item：锁定这一版报告用了哪些条目、排在几号
                section_of: dict[str, str] = {}
                for sec in ol.get("sections") or []:
                    for iid in sec.get("item_ids") or []:
                        if sec.get("key") in ("summary", "scope", "risks", "appendix"):
                            section_of.setdefault(str(iid), "appendix")
                        else:
                            section_of[str(iid)] = sec.get("key") or "other"
                cmap = ol.get("citation_map") or {}
                for it in sorted(items, key=lambda x: cmap.get(str(x["id"]), 9999)):
                    iid = str(it["id"])
                    cur.execute(
                        """INSERT INTO hunter_research.report_item
                             (report_id, item_id, section_key, sort_index, citation_no)
                           VALUES (%s, %s, %s, %s, %s)
                           ON CONFLICT (report_id, item_id) DO NOTHING""",
                        (report_id, uuid.UUID(iid), section_of.get(iid, "other"),
                         cmap.get(iid, 0), cmap.get(iid, 0)),
                    )
        return report_response(report_row)
    finally:
        conn.close()


def report_response(row: dict) -> dict:
    rid = str(row["id"])
    return {
        "report_id": rid,
        "id": rid,
        "project_id": str(row["project_id"]),
        "title": row.get("title") or "",
        "template": row.get("template") or "equity_research_v1",
        "status": row.get("status"),
        "outline": row.get("outline") or [],
        "stats": row.get("stats") or {},
        "audit_passed": row.get("audit_passed"),
        "audit_detail": row.get("audit_detail") or {},
        "html_bytes": row.get("html_bytes"),
        "md_bytes": row.get("md_bytes"),
        "pdf_bytes": row.get("pdf_bytes"),
        "generated_at": _iso(row.get("generated_at")),
        "created_at": _iso(row.get("created_at")),
        "download_url": f"/api/v1/research/reports/{rid}/download",
        "downloads": {
            "html": f"/api/v1/research/reports/{rid}/download?format=html",
            "pdf": f"/api/v1/research/reports/{rid}/download?format=pdf",
            "md": f"/api/v1/research/reports/{rid}/download?format=md",
        },
        "pdf_available": pdf_mod.pdf_available(),
        "share_short_id": row.get("share_short_id"),
        "share_published_at": _iso(row.get("share_published_at")),
        "share_expires_at": _iso(row.get("share_expires_at")),
        "share_view_count": row.get("share_view_count") or 0,
    }
