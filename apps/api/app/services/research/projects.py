# -*- coding: utf-8 -*-
"""研究项目 CRUD · 所有查询必须带 owner_user_id。

安全约定（方案 9.1）：
  · 项目 / 条目 / 报告的任何读写都同时校验 owner；
  · 跨用户访问统一抛 NotFound（路由 404），不返回 403，避免泄露存在性；
  · 删除是软删（deleted_at），物理清理留给后台任务。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Optional

from psycopg2.extras import RealDictCursor, register_uuid

from app.services import database

# psycopg2 默认不认识 uuid.UUID。研究项目所有主键都是 UUID，
# 在模块导入时注册一次适配器（幂等），避免每处手写 str()。
register_uuid()
from app.services.research import routing


class NotFound(Exception):
    """对象不存在或不属于当前用户 —— 路由统一 404。"""


class ProjectConflict(Exception):
    """同范围已存在同名项目 —— 路由 409 并带回已有项目。"""

    def __init__(self, existing: dict):
        super().__init__("同名项目已存在")
        self.existing = existing


def connect():
    """统一连接入口。

    通过 `database.get_conn` 的模块属性调用（而不是 from … import get_conn），
    测试里可以替换 `database.get_conn` 或 `database.DATABASE_URL`。
    """
    return database.get_conn()


def cursor(conn):
    return conn.cursor(cursor_factory=RealDictCursor)


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def project_dict(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "title": row.get("title") or "",
        "description": row.get("description") or "",
        "status": row.get("status") or "active",
        "default_template": row.get("default_template") or "equity_research_v1",
        "scope_key": row.get("scope_key") or "",
        "scope_label": row.get("scope_label") or "",
        "auto_created": bool(row.get("auto_created")),
        "item_count": int(row.get("item_count") or 0),
        "asset_count": int(row["asset_count"]) if row.get("asset_count") is not None else None,
        "last_captured_at": _iso(row.get("last_captured_at")),
        "last_report_status": row.get("last_report_status"),
        "last_report_id": str(row["last_report_id"]) if row.get("last_report_id") else None,
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
    }


def item_dict(row: dict, assets: Optional[list[dict]] = None) -> dict:
    facts = row.get("facts") or {}
    if not isinstance(facts, dict):
        facts = {}
    content_json = row.get("content_json") or {}
    return {
        "id": str(row["id"]),
        "project_id": str(row["project_id"]),
        "source_kind": row.get("source_kind"),
        "source_key": row.get("source_key"),
        "source_session_id": row.get("source_session_id"),
        "source_message_id": row.get("source_message_id"),
        "source_task_id": row.get("source_task_id"),
        "display_title": row.get("display_title") or "",
        "title": row.get("display_title") or row.get("original_title") or "",
        "original_title": row.get("original_title") or "",
        "user_note": row.get("user_note") or "",
        "section_key": row.get("section_key"),
        "sort_index": int(row.get("sort_index") or 0),
        "is_included": bool(row.get("is_included")),
        "tags": list(row.get("tags") or []),
        "artifact_type": row.get("artifact_type") or "markdown",
        "content_md": row.get("content_md"),
        "content_html": row.get("content_html"),
        "content_json": content_json if isinstance(content_json, dict) else {},
        "facts": facts,
        "renderer_version": row.get("renderer_version") or "",
        "symbol": row.get("symbol"),
        "symbol_name": row.get("symbol_name"),
        "market": row.get("market"),
        "data_as_of": _iso(row.get("data_as_of")),
        "source_model": row.get("source_model"),
        "content_hash": row.get("content_hash"),
        "captured_at": _iso(row.get("captured_at")),
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
        "assets": assets or [],
    }


def asset_dict(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "role": row.get("role"),
        "mime": row.get("mime"),
        "width": row.get("width"),
        "height": row.get("height"),
        "bytes": row.get("bytes"),
        "caption": row.get("caption") or "",
        "sort_index": int(row.get("sort_index") or 0),
        "meta": row.get("meta") or {},
        "url": f"/api/v1/research/assets/{row['id']}",
    }


def create(owner: str, title: str, description: str = "",
           scope_key: str = "", scope_label: str = "",
           auto_created: bool = False,
           default_template: str = "equity_research_v1") -> dict:
    title = (title or "").strip()
    if not title:
        raise ValueError("项目名不能为空")
    if len(title) > 120:
        title = title[:120]
    conn = connect()
    try:
        with conn:
            with cursor(conn) as cur:
                # 同范围同名 → 复用而不是再建一个（方案 7.2.1 第 2 条）
                same = routing.find_same_title(cur, owner, title, scope_key or None)
                if same:
                    raise ProjectConflict(same)
                cur.execute(
                    """
                    INSERT INTO hunter_research.project
                      (owner_user_id, title, description, scope_key, scope_label,
                       auto_created, default_template)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING *
                    """,
                    (owner, title, description or "", scope_key or "",
                     scope_label or "", bool(auto_created), default_template),
                )
                row = cur.fetchone()
        return project_dict(row)
    finally:
        conn.close()


def list_for_user(owner: str, offset: int = 0, limit: int = 20,
                  status: Optional[str] = None, q: Optional[str] = None) -> dict:
    limit = max(1, min(int(limit or 20), 50))
    offset = max(0, int(offset or 0))
    where = ["p.owner_user_id = %s", "p.deleted_at IS NULL"]
    args: list[Any] = [owner]
    if status in ("active", "archived"):
        where.append("p.status = %s")
        args.append(status)
    if q:
        where.append("p.title ILIKE %s")
        args.append(f"%{q.strip()}%")
    where_sql = " AND ".join(where)
    conn = connect()
    try:
        with cursor(conn) as cur:
            cur.execute(f"SELECT count(*) AS n FROM hunter_research.project p WHERE {where_sql}", args)
            total = int(cur.fetchone()["n"])
            cur.execute(
                f"""
                SELECT p.*,
                       (SELECT count(*) FROM hunter_research.item i
                         JOIN hunter_research.item_asset a ON a.item_id = i.id
                        WHERE i.project_id = p.id AND i.deleted_at IS NULL) AS asset_count,
                       lr.status AS last_report_status,
                       lr.id     AS last_report_id
                  FROM hunter_research.project p
                  LEFT JOIN LATERAL (
                        SELECT r.id, r.status
                          FROM hunter_research.report r
                         WHERE r.project_id = p.id
                         ORDER BY r.created_at DESC LIMIT 1
                  ) lr ON TRUE
                 WHERE {where_sql}
                 ORDER BY COALESCE(p.last_captured_at, p.updated_at) DESC,
                          p.updated_at DESC
                 LIMIT %s OFFSET %s
                """,
                args + [limit, offset],
            )
            rows = cur.fetchall() or []
        return {"items": [project_dict(r) for r in rows], "total": total,
                "offset": offset, "limit": limit}
    finally:
        conn.close()


def get(owner: str, project_id: str, include_items: bool = True) -> dict:
    pid = _uuid(project_id)
    conn = connect()
    try:
        with cursor(conn) as cur:
            cur.execute(
                """
                SELECT p.*,
                       (SELECT count(*) FROM hunter_research.item_asset a
                         JOIN hunter_research.item i ON i.id = a.item_id
                        WHERE i.project_id = p.id AND i.deleted_at IS NULL) AS asset_count
                  FROM hunter_research.project p
                 WHERE p.id = %s AND p.owner_user_id = %s AND p.deleted_at IS NULL
                """,
                (pid, owner),
            )
            row = cur.fetchone()
            if not row:
                raise NotFound()
            out = project_dict(row)
            if include_items:
                out["items"] = _items_for_project(cur, owner, pid)
                out["assets_total"] = int(row.get("asset_count") or 0)
                out["excluded_count"] = sum(
                    1 for i in out["items"] if not i["is_included"]
                )
        return out
    finally:
        conn.close()


def update(owner: str, project_id: str, fields: dict) -> dict:
    pid = _uuid(project_id)
    allowed = {
        "title": "title", "description": "description", "status": "status",
        "default_template": "default_template", "scope_key": "scope_key",
        "scope_label": "scope_label",
    }
    sets: list[str] = []
    args: list[Any] = []
    for key, col in allowed.items():
        if key in fields and fields[key] is not None:
            value = fields[key]
            if key == "title":
                value = str(value).strip()[:120]
                if not value:
                    raise ValueError("项目名不能为空")
            if key == "status" and value not in ("active", "archived"):
                raise ValueError("status 只能是 active / archived")
            sets.append(f"{col} = %s")
            args.append(value)
    if not sets:
        return get(owner, project_id, include_items=False)
    sets.append("updated_at = NOW()")
    args.extend([pid, owner])
    conn = connect()
    try:
        with conn:
            with cursor(conn) as cur:
                cur.execute(
                    f"""UPDATE hunter_research.project SET {', '.join(sets)}
                         WHERE id = %s AND owner_user_id = %s AND deleted_at IS NULL
                         RETURNING *""",
                    args,
                )
                row = cur.fetchone()
                if not row:
                    raise NotFound()
        return project_dict(row)
    finally:
        conn.close()


def soft_delete(owner: str, project_id: str) -> None:
    pid = _uuid(project_id)
    conn = connect()
    try:
        with conn:
            with cursor(conn) as cur:
                cur.execute(
                    """UPDATE hunter_research.project
                          SET deleted_at = NOW(), updated_at = NOW()
                        WHERE id = %s AND owner_user_id = %s AND deleted_at IS NULL
                        RETURNING id""",
                    (pid, owner),
                )
                if not cur.fetchone():
                    raise NotFound()
    finally:
        conn.close()


def get_items(owner: str, project_id: str, include_excluded: bool = True,
              limit: int = 200, offset: int = 0) -> dict:
    pid = _uuid(project_id)
    conn = connect()
    try:
        with cursor(conn) as cur:
            _ensure_project(cur, owner, pid)
            items = _items_for_project(cur, owner, pid,
                                       include_excluded=include_excluded,
                                       limit=limit, offset=offset)
        return {"items": items, "count": len(items)}
    finally:
        conn.close()


def _fill_symbol_names(items: list[dict]) -> list[dict]:
    """同一项目内同一标的，只要有一条抓到名称，就给缺失的兄弟条目补上。

    对话类收藏经常只识别出代码（688111），名称在另一条深度报告里。
    页面与导出的所有编码位置都应带名称，读取时按项目内事实补齐；
    不写回数据库，快照本身保持原样。
    """
    names: dict[str, str] = {}
    for it in items:
        facts = it.get("facts") or {}
        sym = str(it.get("symbol") or facts.get("symbol") or "").strip().upper()
        name = str(it.get("symbol_name") or facts.get("symbol_name") or "").strip()
        if sym and name and name.upper() != sym:
            names.setdefault(sym, name)
    for it in items:
        facts = it.get("facts") or {}
        sym = str(it.get("symbol") or facts.get("symbol") or "").strip().upper()
        name = str(it.get("symbol_name") or facts.get("symbol_name") or "").strip()
        if sym and sym in names and (not name or name.upper() == sym):
            it["symbol_name"] = names[sym]
            if isinstance(it.get("facts"), dict):
                it["facts"]["symbol_name"] = names[sym]
    return items


def _items_for_project(cur, owner: str, pid, include_excluded: bool = True,
                       limit: int = 200, offset: int = 0) -> list[dict]:
    where = ["i.project_id = %s", "i.owner_user_id = %s", "i.deleted_at IS NULL"]
    args: list[Any] = [pid, owner]
    if not include_excluded:
        where.append("i.is_included = TRUE")
    cur.execute(
        f"""SELECT i.* FROM hunter_research.item i
             WHERE {' AND '.join(where)}
             ORDER BY i.sort_index ASC, i.captured_at ASC
             LIMIT %s OFFSET %s""",
        args + [max(1, min(int(limit), 500)), max(0, int(offset))],
    )
    items = cur.fetchall() or []
    if not items:
        return []
    ids = [i["id"] for i in items]
    cur.execute(
        """SELECT * FROM hunter_research.item_asset
            WHERE item_id = ANY(%s) AND owner_user_id = %s
            ORDER BY sort_index ASC, created_at ASC""",
        (ids, owner),
    )
    by_item: dict[str, list[dict]] = {}
    for a in cur.fetchall() or []:
        by_item.setdefault(str(a["item_id"]), []).append(asset_dict(a))
    return _fill_symbol_names(
        [item_dict(i, by_item.get(str(i["id"]), [])) for i in items]
    )


def get_item(owner: str, item_id: str) -> dict:
    iid = _uuid(item_id)
    conn = connect()
    try:
        with cursor(conn) as cur:
            cur.execute(
                """SELECT i.* FROM hunter_research.item i
                     JOIN hunter_research.project p ON p.id = i.project_id
                    WHERE i.id = %s AND i.owner_user_id = %s
                      AND i.deleted_at IS NULL AND p.deleted_at IS NULL""",
                (iid, owner),
            )
            row = cur.fetchone()
            if not row:
                raise NotFound()
            cur.execute(
                """SELECT * FROM hunter_research.item_asset
                    WHERE item_id = %s AND owner_user_id = %s
                    ORDER BY sort_index ASC, created_at ASC""",
                (iid, owner),
            )
            assets = [asset_dict(a) for a in cur.fetchall() or []]
        return item_dict(row, assets)
    finally:
        conn.close()


def update_item(owner: str, item_id: str, fields: dict) -> dict:
    iid = _uuid(item_id)
    allowed = {
        "display_title": "display_title",
        "user_note": "user_note",
        "section_key": "section_key",
        "sort_index": "sort_index",
        "is_included": "is_included",
        "tags": "tags",
    }
    sets: list[str] = []
    args: list[Any] = []
    for key, col in allowed.items():
        if key not in fields:
            continue
        value = fields[key]
        if key == "tags":
            value = list(value or [])
        if key == "is_included":
            value = bool(value)
        if key == "sort_index":
            value = int(value or 0)
        if isinstance(value, str):
            value = value[:2000]
        sets.append(f"{col} = %s")
        args.append(value)
    if not sets:
        return get_item(owner, item_id)
    sets.append("updated_at = NOW()")
    args.extend([iid, owner])
    conn = connect()
    try:
        with conn:
            with cursor(conn) as cur:
                cur.execute(
                    f"""UPDATE hunter_research.item SET {', '.join(sets)}
                         WHERE id = %s AND owner_user_id = %s AND deleted_at IS NULL
                         RETURNING project_id""",
                    args,
                )
                row = cur.fetchone()
                if not row:
                    raise NotFound()
                _ensure_project(cur, owner, row["project_id"])
        return get_item(owner, item_id)
    finally:
        conn.close()


def delete_item(owner: str, item_id: str) -> None:
    iid = _uuid(item_id)
    conn = connect()
    try:
        with conn:
            with cursor(conn) as cur:
                cur.execute(
                    """UPDATE hunter_research.item
                          SET deleted_at = NOW(), updated_at = NOW()
                        WHERE id = %s AND owner_user_id = %s AND deleted_at IS NULL
                        RETURNING project_id""",
                    (iid, owner),
                )
                row = cur.fetchone()
                if not row:
                    raise NotFound()
                cur.execute(
                    """UPDATE hunter_research.project
                          SET item_count = GREATEST(item_count - 1, 0), updated_at = NOW()
                        WHERE id = %s AND owner_user_id = %s""",
                    (row["project_id"], owner),
                )
    finally:
        conn.close()


def collected(owner: str, session_id: Optional[str], message_ids: list[str]) -> dict:
    """查询某会话 / 某批消息是否已收藏，供对话页显示实心星标。"""
    ids = [x for x in (message_ids or []) if x]
    if not ids:
        return {"items": {}}
    if not session_id:
        return {"items": {}}
    conn = connect()
    try:
        with cursor(conn) as cur:
            cur.execute(
                """SELECT source_message_id, source_task_id, project_id::text AS project_id
                     FROM hunter_research.item
                    WHERE owner_user_id = %s AND deleted_at IS NULL
                      AND source_session_id = %s
                      AND (source_message_id = ANY(%s) OR source_task_id = ANY(%s))""",
                (owner, session_id, ids, ids),
            )
            rows = cur.fetchall() or []
        out: dict[str, list[str]] = {i: [] for i in ids}
        for r in rows:
            for key in (r.get("source_message_id"), r.get("source_task_id")):
                if key and key in out:
                    out[key].append(r["project_id"])
        # 允许前端传 kpred_kpd_x / debate_dbg_x；用前缀还原 task_id 再查一遍
        for mid in ids:
            if out.get(mid):
                continue
            for prefix in ("kpred_", "debate_"):
                if mid.startswith(prefix):
                    tid = mid[len(prefix):]
                    if tid in out:
                        out[mid] = out[tid]
        return {"items": {k: sorted(set(v)) for k, v in out.items() if v}}
    finally:
        conn.close()


def asset_for_user(owner: str, asset_id: str) -> dict:
    aid = _uuid(asset_id)
    conn = connect()
    try:
        with cursor(conn) as cur:
            cur.execute(
                """SELECT a.* FROM hunter_research.item_asset a
                     JOIN hunter_research.item i ON i.id = a.item_id
                     JOIN hunter_research.project p ON p.id = i.project_id
                    WHERE a.id = %s AND a.owner_user_id = %s
                      AND i.deleted_at IS NULL AND p.deleted_at IS NULL""",
                (aid, owner),
            )
            row = cur.fetchone()
            if not row:
                raise NotFound()
        return dict(row)
    finally:
        conn.close()


def report_for_user(owner: str, report_id: str) -> dict:
    rid = _uuid(report_id)
    conn = connect()
    try:
        with cursor(conn) as cur:
            cur.execute(
                """SELECT r.* FROM hunter_research.report r
                     JOIN hunter_research.project p ON p.id = r.project_id
                    WHERE r.id = %s AND r.owner_user_id = %s
                      AND p.deleted_at IS NULL""",
                (rid, owner),
            )
            row = cur.fetchone()
            if not row:
                raise NotFound()
        return dict(row)
    finally:
        conn.close()


def touch_project(cur, project_id, owner: str, delta: int = 1) -> None:
    cur.execute(
        """UPDATE hunter_research.project
              SET item_count = GREATEST(item_count + %s, 0),
                  last_captured_at = NOW(),
                  updated_at = NOW()
            WHERE id = %s AND owner_user_id = %s""",
        (delta, project_id, owner),
    )


def _ensure_project(cur, owner: str, pid) -> None:
    cur.execute(
        """SELECT id FROM hunter_research.project
            WHERE id = %s AND owner_user_id = %s AND deleted_at IS NULL""",
        (pid, owner),
    )
    if not cur.fetchone():
        raise NotFound()


def _uuid(value: str):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise NotFound()
