# -*- coding: utf-8 -*-
"""从已存档的报告 HTML 服务端补图。

方案 2.3 / 2.4：
  · 只处理 kpred / debate / artifact —— 服务端手里本来就有完整 HTML；
  · `#chart` → kline、`.score-panel` → score、`table.daily` → prediction_table；
  · 截图失败写 `facts.asset_capture = "missing"` 与错误码，绝不生成占位图；
  · 收藏时（事务外）自动补、旧条目手动补、生成研报前兜底补，共用本模块。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Optional

from loguru import logger

from app.services.research import assets as assets_mod
from app.services.research import browser as browser_mod
from app.services.research import projects as projects_mod

CAPTURE_KINDS = {"kpred", "debate", "artifact"}

# 与 kpred_html_renderer 的 DOM 结构对应（方案 2.3 表格）
SELECTORS: list[tuple[str, str]] = [
    ("#chart", "kline"),
    (".score-panel", "score"),
    ("table.daily", "prediction_table"),
]

_ROLE_CAPTION = {
    "kline": "K 线",
    "score": "综合评分与因子收益",
    "prediction_table": "每日预测表",
}


def capture_enabled() -> bool:
    return os.getenv("RESEARCH_CAPTURE_ENABLED", "true").strip().lower() not in (
        "0", "false", "no", "off",
    )


def _caption(role: str, title: str) -> str:
    suffix = _ROLE_CAPTION.get(role, "图表")
    base = (title or "").strip()
    return f"{base} · {suffix}".strip(" ·")


def capture_from_html(
    html: Optional[str],
    source_kind: str,
    title: str = "",
    timeout_ms: int = 12000,
) -> tuple[list[dict], Optional[str]]:
    """返回 (资产列表, 错误码)。资产列表里的 data_url 可直接交给 assets.save_assets。"""
    if not capture_enabled():
        return [], "capture_disabled"
    if not html:
        return [], "no_html"
    try:
        shots = browser_mod.screenshot_selectors(
            html, SELECTORS, timeout_ms=timeout_ms
        )
    except browser_mod.BrowserUnavailable:
        return [], "playwright_unavailable"
    except browser_mod.CaptureFailed as e:
        return [], e.code
    except Exception as e:  # pragma: no cover - 环境相关，仍要留痕
        logger.warning("[research.capture] 截图异常 kind={} err={}", source_kind, e)
        return [], "capture_exception"

    captured_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out: list[dict] = []
    for idx, shot in enumerate(shots):
        role = shot.get("role") or "other"
        out.append({
            "role": role,
            "data_url": assets_mod.to_data_url("image/png", shot["png"]),
            "caption": _caption(role, title),
            "sort_index": idx,
            "meta": {
                "capture": "server",
                "selector": shot.get("selector"),
                "source_kind": source_kind,
                "captured_at": captured_at,
            },
        })
    return out, None


def _set_facts(prepared: dict, capture: str, error: Optional[str]) -> None:
    facts = prepared.get("facts")
    if not isinstance(facts, dict):
        facts = {}
        prepared["facts"] = facts
    facts["asset_capture"] = capture
    if error:
        facts["asset_capture_error"] = error
    else:
        facts.pop("asset_capture_error", None)


def enrich_prepared(prepared: dict, timeout_ms: int = 12000) -> dict:
    """收藏前补图。已有前端上传的图时不重复截；纯文字来源直接跳过。"""
    kind = prepared.get("source_kind") or ""
    if kind not in CAPTURE_KINDS:
        return prepared
    if prepared.get("assets"):
        return prepared

    captured, error = capture_from_html(
        prepared.get("content_html"), kind,
        title=prepared.get("title") or "", timeout_ms=timeout_ms,
    )
    if captured:
        prepared["assets"] = captured
        _set_facts(prepared, "server", None)
    else:
        _set_facts(prepared, "missing", error)
    return prepared


def capture_item(owner: str, item_id: str) -> dict:
    """给一条已收藏的研究内容补图（幂等：已有 kline 直接返回）。"""
    item = projects_mod.get_item(owner, item_id)
    kind = item.get("source_kind") or ""
    if kind not in CAPTURE_KINDS:
        raise ValueError("该条目来源不包含图表，无需补图")

    existing = item.get("assets") or []
    if any((a.get("role") == "kline") for a in existing):
        return {
            "item_id": item_id,
            "already_captured": True,
            "asset_count": len(existing),
            "assets": [
                {"role": a.get("role"), "caption": a.get("caption")}
                for a in existing
            ],
            "asset_capture": (item.get("facts") or {}).get("asset_capture") or "client",
        }

    captured, error = capture_from_html(
        item.get("content_html"), kind,
        title=item.get("title") or item.get("original_title") or "",
        timeout_ms=15000,
    )

    conn = projects_mod.connect()
    try:
        with conn:
            with projects_mod.cursor(conn) as cur:
                saved: list[dict] = []
                if captured:
                    saved = assets_mod.save_assets(
                        cur, owner, str(item["project_id"]), str(item["id"]), captured
                    )
                facts_patch = json.dumps(
                    {
                        "asset_capture": "server" if captured else "missing",
                        **({"asset_capture_error": error} if error else {}),
                    },
                    ensure_ascii=False,
                )
                cur.execute(
                    """UPDATE hunter_research.item
                          SET facts = facts || %s::jsonb,
                              asset_capture_at = NOW(),
                              asset_capture_error = %s,
                              updated_at = NOW()
                        WHERE id = %s AND owner_user_id = %s""",
                    (facts_patch, None if captured else error,
                     projects_mod._uuid(item_id), owner),
                )
    finally:
        conn.close()

    total = len(item.get("assets") or []) + len(saved)
    return {
        "item_id": item_id,
        "already_captured": False,
        "captured": bool(saved),
        "asset_count": total,
        "new_asset_count": len(saved),
        "assets": [
            {"role": a.get("role"), "caption": a.get("caption")} for a in saved
        ],
        "asset_capture": "server" if saved else "missing",
        "error": error,
    }


def backfill_missing_for_project(
    owner: str,
    project_id: str,
    limit: int = 3,
    timeout_ms: int = 8000,
) -> int:
    """给项目中缺图的条目（kpred/debate/artifact）兜底补图，返回补图成功数。"""
    if not capture_enabled() or not browser_mod.playwright_available():
        return 0
    conn = projects_mod.connect()
    try:
        with conn:
            with projects_mod.cursor(conn) as cur:
                cur.execute(
                    """SELECT i.id, i.source_kind
                         FROM hunter_research.item i
                        WHERE i.project_id = %s
                          AND i.owner_user_id = %s
                          AND i.source_kind = ANY(%s)
                          AND i.deleted_at IS NULL
                          AND NOT EXISTS (
                              SELECT 1 FROM hunter_research.item_asset a
                               WHERE a.item_id = i.id
                          )
                        ORDER BY i.captured_at ASC
                        LIMIT %s""",
                    (projects_mod._uuid(project_id), owner, list(CAPTURE_KINDS), limit),
                )
                missing_items = cur.fetchall()
    finally:
        conn.close()

    success_count = 0
    for row in missing_items:
        try:
            res = capture_item(owner, str(row["id"]))
            if res.get("captured"):
                success_count += 1
        except Exception as e:
            logger.warning("[research.capture] 兜底补图失败 item_id={} err={}", row["id"], e)
    return success_count

