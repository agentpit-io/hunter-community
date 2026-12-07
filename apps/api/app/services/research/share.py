# -*- coding: utf-8 -*-
"""研究项目研报 · 分享链接服务。

方案第五章要求：
  1. short_id 用 secrets.token_urlsafe(9)（约 12 位），唯一索引兜底，冲突重试 5 次；
  2. 撤销后再分享生成新的 short_id，旧链接永久 404；
  3. 原子更新 share_view_count 与 share_last_viewed_at；
  4. 匿名公开接口不暴露 owner_user_id / project_id / item_id；
  5. 匿名接口基于 Redis IP 限流（60 次/分钟）。
"""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException
from loguru import logger

from app.services.research import projects as projects_mod
from app.services.research import report_renderer

_REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
_redis_client = None


def _get_redis():
    global _redis_client
    if _redis_client is None:
        try:
            import redis
            _redis_client = redis.from_url(_REDIS_URL, decode_responses=True)
        except Exception as e:
            logger.warning("[research.share] Redis 连接初始化失败: {}", e)
            return None
    return _redis_client


def check_rate_limit(ip: str, limit: int = 60, window: int = 60) -> None:
    """匿名接口频率限制（单 IP 60 次/分钟）。"""
    r = _get_redis()
    if r is None:
        return
    try:
        key = f"rate:public_research:{ip}"
        current = r.incr(key)
        if current == 1:
            r.expire(key, window)
        if current > limit:
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试")
    except HTTPException:
        raise
    except Exception as e:
        logger.debug("[research.share] Redis 限流检查跳过: {}", e)


def _base_share_url(short_id: str) -> str:
    base = os.getenv("HUNTER_SHARE_BASE_URL", "https://hunter.agentpit.io").rstrip("/")
    return f"{base}/public/research/{short_id}"


def create_share(
    owner: str,
    report_id: str,
    expires_in_days: Optional[int] = 30,
    rotate: bool = False,
    allow_download: bool = True,
) -> dict:
    """创建或获取分享链接（幂等）。"""
    rid = projects_mod._uuid(report_id)
    report = projects_mod.report_for_user(owner, report_id)

    now = datetime.now(timezone.utc)
    # 若已有活跃短链且不要求 rotate，直接返回
    if not rotate and report.get("share_short_id") and not report.get("share_revoked_at"):
        exp = report.get("share_expires_at")
        if exp is None or exp > now:
            sid = report["share_short_id"]
            return {
                "short_id": sid,
                "url": _base_share_url(sid),
                "published_at": report.get("share_published_at").isoformat() if report.get("share_published_at") else None,
                "expires_at": exp.isoformat() if exp else None,
                "view_count": report.get("share_view_count") or 0,
                "allow_download": report.get("share_allow_download", True),
            }

    expires_at = None
    if expires_in_days and expires_in_days > 0:
        expires_at = now + timedelta(days=expires_in_days)

    conn = projects_mod.connect()
    try:
        for attempt in range(5):
            short_id = secrets.token_urlsafe(9)
            try:
                with conn:
                    with projects_mod.cursor(conn) as cur:
                        cur.execute(
                            """UPDATE hunter_research.report
                                  SET share_short_id = %s,
                                      share_published_at = NOW(),
                                      share_revoked_at = NULL,
                                      share_expires_at = %s,
                                      share_view_count = 0,
                                      share_allow_download = %s,
                                      updated_at = NOW()
                                WHERE id = %s AND owner_user_id = %s
                            RETURNING share_published_at""",
                            (short_id, expires_at, allow_download, rid, owner),
                        )
                        res = cur.fetchone()
                        pub_at = res["share_published_at"] if res else now
                return {
                    "short_id": short_id,
                    "url": _base_share_url(short_id),
                    "published_at": pub_at.isoformat() if pub_at else None,
                    "expires_at": expires_at.isoformat() if expires_at else None,
                    "view_count": 0,
                    "allow_download": allow_download,
                }
            except Exception as e:
                # 唯一索引冲突重试
                if "ux_research_report_share_short" in str(e) and attempt < 4:
                    continue
                raise
    finally:
        conn.close()
    raise RuntimeError("生成分享链接失败，请重试")


def get_share(owner: str, report_id: str) -> dict:
    """获取报告当前的分享状态。"""
    report = projects_mod.report_for_user(owner, report_id)
    sid = report.get("share_short_id")
    revoked = report.get("share_revoked_at")
    exp = report.get("share_expires_at")
    now = datetime.now(timezone.utc)
    is_active = bool(sid and not revoked and (exp is None or exp > now))

    return {
        "is_shared": is_active,
        "short_id": sid if is_active else None,
        "url": _base_share_url(sid) if (sid and is_active) else None,
        "published_at": report.get("share_published_at").isoformat() if report.get("share_published_at") else None,
        "expires_at": exp.isoformat() if exp else None,
        "revoked_at": revoked.isoformat() if revoked else None,
        "view_count": report.get("share_view_count") or 0,
        "last_viewed_at": report.get("share_last_viewed_at").isoformat() if report.get("share_last_viewed_at") else None,
        "allow_download": report.get("share_allow_download", True),
    }


def revoke_share(owner: str, report_id: str) -> dict:
    """撤销分享链接。"""
    rid = projects_mod._uuid(report_id)
    conn = projects_mod.connect()
    try:
        with conn:
            with projects_mod.cursor(conn) as cur:
                cur.execute(
                    """UPDATE hunter_research.report
                          SET share_revoked_at = NOW(),
                              updated_at = NOW()
                        WHERE id = %s AND owner_user_id = %s""",
                    (rid, owner),
                )
        return {"revoked": True, "report_id": report_id}
    finally:
        conn.close()


def get_public_report_content(short_id: str) -> dict:
    """匿名通过 short_id 读取报告内容，原子累加阅读次数。查不到统一 404。"""
    conn = projects_mod.connect()
    try:
        with conn:
            with projects_mod.cursor(conn) as cur:
                cur.execute(
                    """UPDATE hunter_research.report
                          SET share_view_count = share_view_count + 1,
                              share_last_viewed_at = NOW()
                        WHERE share_short_id = %s
                          AND share_revoked_at IS NULL
                          AND (share_expires_at IS NULL OR share_expires_at > NOW())
                    RETURNING id, title, html_storage_key, md_storage_key,
                              pdf_storage_key, generated_at, share_view_count,
                              share_allow_download""",
                    (short_id,),
                )
                row = cur.fetchone()
    finally:
        conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="报告不存在或分享已失效")

    html_bytes = report_renderer.read_report_file(row.get("html_storage_key") or "")
    if not html_bytes:
        raise HTTPException(status_code=404, detail="报告内容文件缺失")

    gen_at = row.get("generated_at")
    return {
        "short_id": short_id,
        "title": row.get("title") or "研究项目研报",
        "generated_at": gen_at.isoformat() if gen_at else None,
        "view_count": row.get("share_view_count") or 0,
        "allow_download": row.get("share_allow_download", True),
        "html_content": html_bytes.decode("utf-8"),
    }


def get_public_report_file(short_id: str, fmt: str = "pdf") -> tuple[bytes, str, str]:
    """匿名下载分享的 PDF 或 Markdown，返回 (bytes, media_type, filename)。"""
    conn = projects_mod.connect()
    try:
        with conn:
            with projects_mod.cursor(conn) as cur:
                cur.execute(
                    """SELECT r.*, p.title as proj_title
                         FROM hunter_research.report r
                         JOIN hunter_research.project p ON p.id = r.project_id
                        WHERE r.share_short_id = %s
                          AND r.share_revoked_at IS NULL
                          AND (r.share_expires_at IS NULL OR r.share_expires_at > NOW())""",
                    (short_id,),
                )
                row = cur.fetchone()
    finally:
        conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="报告不存在或分享已失效")

    if not row.get("share_allow_download", True):
        raise HTTPException(status_code=403, detail="该分享报告已禁止下载文件")

    title = row.get("title") or "研报"
    fmt = fmt.lower().strip()

    if fmt == "md":
        md_key = row.get("md_storage_key")
        data = report_renderer.read_report_file(md_key or "")
        if not data:
            raise HTTPException(status_code=404, detail="Markdown 导出文件未就绪")
        return data, "text/markdown; charset=utf-8", f"{title}.md"

    if fmt == "pdf":
        from app.services.research import pdf as pdf_mod
        try:
            data, filename = pdf_mod.ensure_report_pdf(row["owner_user_id"], dict(row))
            return data, "application/pdf", filename
        except Exception as e:
            logger.warning("[research.share] 匿名 PDF 渲染失败: {}", e)
            raise HTTPException(status_code=503, detail="PDF 渲染服务暂不可用")

    raise HTTPException(status_code=400, detail="不支持的下载格式")
