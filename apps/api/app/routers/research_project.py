# -*- coding: utf-8 -*-
"""研究项目 API · /api/v1/research/*

鉴权沿用 `AuthMiddleware`：
  · 不在公开前缀里，未登录直接 401；
  · handler 从 `request.state.user_id` 取当前用户；
  · 所有查询在服务层带 owner_user_id，跨用户统一 404。

P0 范围：项目 / 条目 / 自动分拣 / 确定性大纲 / 同步 HTML 研报。
服务端 PDF、公开链接、LLM 摘要属于 P1，不在本文件里假装实现。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.services.research import assets as assets_mod
from app.services.research import capture as capture_mod
from app.services.research import outline as outline_mod
from app.services.research import pdf as pdf_mod
from app.services.research import projects as projects_mod
from app.services.research import report_renderer
from app.services.research import share as share_mod
from app.services.research import snapshot as snapshot_mod

router = APIRouter(tags=["research"])


def _uid(request: Request) -> str:
    uid = getattr(request.state, "user_id", None)
    if not uid:
        raise HTTPException(status_code=401, detail="请先登录")
    return str(uid)


def _not_found() -> HTTPException:
    # 跨用户与不存在都返回同一个 404，不泄露存在性。
    return HTTPException(status_code=404, detail="项目不存在或无权访问")


def _map_error(e: Exception) -> HTTPException:
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, projects_mod.NotFound):
        return _not_found()
    if isinstance(e, snapshot_mod.SourceNotFound):
        return _not_found()
    if isinstance(e, snapshot_mod.CandidateConflict):
        return HTTPException(status_code=409, detail={
            "error": "multiple_candidates",
            "message": "同一研究范围有多个项目，请选择一个",
            "scope_key": e.scope.get("scope_key"),
            "scope_label": e.scope.get("scope_label"),
            "suggested_project_name": e.suggested_name,
            "candidates": e.candidates,
        })
    if isinstance(e, projects_mod.ProjectConflict):
        return HTTPException(status_code=409, detail={
            "error": "duplicate_title",
            "message": "同名项目已存在",
            "existing": e.existing,
        })
    if isinstance(e, (snapshot_mod.CollectError, assets_mod.AssetError, ValueError)):
        return HTTPException(status_code=422, detail=str(e))
    return HTTPException(status_code=500, detail="服务内部错误")


class ProjectCreateIn(BaseModel):
    title: str
    description: str = ""
    scope_key: str = ""
    scope_label: str = ""
    default_template: str = "equity_research_v1"


class ProjectPatchIn(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    default_template: Optional[str] = None
    scope_key: Optional[str] = None
    scope_label: Optional[str] = None


class AssetIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    role: str = "other"
    data_url: str = ""
    caption: str = ""
    meta: dict[str, Any] = Field(default_factory=dict)
    sort_index: Optional[int] = None


class CollectIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    source_kind: str
    source: dict[str, Any] = Field(default_factory=dict)
    snapshot: dict[str, Any] = Field(default_factory=dict)
    assets: list[AssetIn] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    user_note: str = ""
    display_title: str = ""
    section_key: Optional[str] = None
    sort_index: Optional[int] = None
    project_id: Optional[str] = None
    auto_create: bool = True


class BatchIn(BaseModel):
    items: list[CollectIn] = Field(default_factory=list)
    auto_route: bool = True
    auto_create: bool = True
    preview: bool = False


class ItemPatchIn(BaseModel):
    display_title: Optional[str] = None
    user_note: Optional[str] = None
    section_key: Optional[str] = None
    sort_index: Optional[int] = None
    is_included: Optional[bool] = None
    tags: Optional[list[str]] = None


class OutlineIn(BaseModel):
    template: str = "equity_research_v1"
    force: bool = False


class ReportIn(BaseModel):
    template: str = "equity_research_v1"
    options: dict[str, Any] = Field(default_factory=dict)


class ShareCreateIn(BaseModel):
    expires_in_days: Optional[int] = 30
    rotate: bool = False
    allow_download: bool = True


def _collect_body(body: CollectIn) -> dict:
    data = body.model_dump()
    data["assets"] = [a.model_dump() for a in body.assets]
    return data


# ── 项目 ────────────────────────────────────────────────────────────────

@router.post("/v1/research/projects")
def create_project(body: ProjectCreateIn, request: Request):
    try:
        return projects_mod.create(
            _uid(request), body.title, body.description,
            scope_key=body.scope_key, scope_label=body.scope_label,
            default_template=body.default_template,
        )
    except Exception as e:      # noqa: BLE001 — 统一翻成 HTTP 错误
        raise _map_error(e)


@router.get("/v1/research/projects")
def list_projects(request: Request, offset: int = 0, limit: int = 20,
                  status: Optional[str] = None, q: Optional[str] = None):
    try:
        return projects_mod.list_for_user(_uid(request), offset, limit, status, q)
    except Exception as e:
        raise _map_error(e)


@router.get("/v1/research/projects/{project_id}")
def get_project(project_id: str, request: Request):
    try:
        return projects_mod.get(_uid(request), project_id, include_items=True)
    except Exception as e:
        raise _map_error(e)


@router.patch("/v1/research/projects/{project_id}")
def patch_project(project_id: str, body: ProjectPatchIn, request: Request):
    try:
        return projects_mod.update(
            _uid(request), project_id,
            body.model_dump(exclude_unset=True),
        )
    except Exception as e:
        raise _map_error(e)


@router.delete("/v1/research/projects/{project_id}")
def delete_project(project_id: str, request: Request):
    try:
        projects_mod.soft_delete(_uid(request), project_id)
        return {"deleted": True, "project_id": project_id}
    except Exception as e:
        raise _map_error(e)


# ── 推荐 / 收藏 ─────────────────────────────────────────────────────────

@router.post("/v1/research/projects/suggest")
def suggest_project(body: CollectIn, request: Request):
    try:
        return snapshot_mod.suggest(_uid(request), _collect_body(body))
    except Exception as e:
        raise _map_error(e)


@router.post("/v1/research/collect")
def collect(body: CollectIn, request: Request):
    try:
        return snapshot_mod.collect(_uid(request), _collect_body(body))
    except Exception as e:
        raise _map_error(e)


@router.post("/v1/research/projects/{project_id}/items")
def collect_to_project(project_id: str, body: CollectIn, request: Request):
    try:
        return snapshot_mod.collect(
            _uid(request), _collect_body(body), project_id=project_id
        )
    except Exception as e:
        raise _map_error(e)


@router.post("/v1/research/projects/{project_id}/items:batch")
def collect_batch(project_id: str, body: BatchIn, request: Request):
    try:
        payload = body.model_dump()
        payload["items"] = [
            {**i.model_dump(), "assets": [a.model_dump() for a in i.assets]}
            for i in body.items
        ]
        return snapshot_mod.collect_batch(_uid(request), payload, project_id=project_id)
    except Exception as e:
        raise _map_error(e)


@router.get("/v1/research/projects/{project_id}/items")
def list_items(project_id: str, request: Request, include_excluded: bool = True,
               limit: int = 200, offset: int = 0):
    try:
        return projects_mod.get_items(
            _uid(request), project_id, include_excluded, limit, offset
        )
    except Exception as e:
        raise _map_error(e)


@router.patch("/v1/research/items/{item_id}")
def patch_item(item_id: str, body: ItemPatchIn, request: Request):
    try:
        return projects_mod.update_item(
            _uid(request), item_id, body.model_dump(exclude_unset=True)
        )
    except Exception as e:
        raise _map_error(e)


@router.post("/v1/research/items/{item_id}/capture")
def capture_item_assets(item_id: str, request: Request):
    try:
        return capture_mod.capture_item(_uid(request), item_id)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        raise _map_error(e)


@router.delete("/v1/research/items/{item_id}")
def delete_item(item_id: str, request: Request):
    try:
        projects_mod.delete_item(_uid(request), item_id)
        return {"deleted": True, "item_id": item_id}
    except Exception as e:
        raise _map_error(e)


@router.get("/v1/research/collected")
def collected(request: Request, session_id: Optional[str] = None,
              message_ids: Optional[str] = None):
    ids = [x.strip() for x in (message_ids or "").split(",") if x.strip()]
    try:
        return projects_mod.collected(_uid(request), session_id, ids)
    except Exception as e:
        raise _map_error(e)


@router.get("/v1/research/assets/{asset_id}")
def get_asset(asset_id: str, request: Request):
    try:
        row = projects_mod.asset_for_user(_uid(request), asset_id)
    except Exception as e:
        raise _map_error(e)
    data = assets_mod.load_asset_bytes(row.get("storage_key") or "")
    if data is None:
        raise HTTPException(status_code=404, detail="资产文件不存在")
    return Response(
        content=data,
        media_type=row.get("mime") or "application/octet-stream",
        headers={"Cache-Control": "private, max-age=300"},
    )


# ── 大纲 / 报告 ─────────────────────────────────────────────────────────

@router.post("/v1/research/projects/{project_id}/outline")
def build_outline(project_id: str, body: OutlineIn, request: Request):
    try:
        owner = _uid(request)
        project = projects_mod.get(owner, project_id, include_items=True)
        items = [i for i in (project.get("items") or []) if i.get("is_included")]
        if not items:
            raise snapshot_mod.CollectError("项目里没有可生成大纲的条目")
        ol = outline_mod.build_outline(project, items)
        return {
            "outline": ol["sections"],
            "sections": ol["sections"],
            "conflicts": ol["conflicts"],
            "citation_map": ol["citation_map"],
            "stats": ol["stats"],
            "template": body.template,
            "cached": False,
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
    except Exception as e:
        raise _map_error(e)


@router.post("/v1/research/projects/{project_id}/reports")
def create_report(project_id: str, body: ReportIn, request: Request):
    try:
        return snapshot_mod.create_report(
            _uid(request), project_id, body.template, body.options
        )
    except Exception as e:
        raise _map_error(e)


@router.get("/v1/research/reports/{report_id}")
def get_report(report_id: str, request: Request):
    try:
        row = projects_mod.report_for_user(_uid(request), report_id)
        return snapshot_mod.report_response(row)
    except Exception as e:
        raise _map_error(e)


@router.get("/v1/research/reports/{report_id}/download")
def download_report(report_id: str, request: Request, format: str = "html"):
    fmt = (format or "html").lower().strip()
    try:
        row = projects_mod.report_for_user(_uid(request), report_id)
    except Exception as e:
        raise _map_error(e)

    title = row.get("title") or "research-report"
    ascii_title = "research-report"

    if fmt == "html":
        data = report_renderer.read_report_file(row.get("html_storage_key") or "")
        if data is None:
            raise HTTPException(status_code=404, detail="报告文件不存在")
        name = f"{title}.html"
        return Response(
            content=data,
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": (
                    f"attachment; filename=\"{ascii_title}.html\"; "
                    f"filename*=UTF-8''{quote(name, safe='')}"
                ),
                "Cache-Control": "private, no-store",
            },
        )

    if fmt == "md":
        data = report_renderer.read_report_file(row.get("md_storage_key") or "")
        if data is None:
            raise HTTPException(status_code=404, detail="Markdown 导出文件不存在")
        name = f"{title}.md"
        return Response(
            content=data,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": (
                    f"attachment; filename=\"{ascii_title}.md\"; "
                    f"filename*=UTF-8''{quote(name, safe='')}"
                ),
                "Cache-Control": "private, no-store",
            },
        )

    if fmt == "pdf":
        try:
            pdf_bytes, filename = pdf_mod.ensure_report_pdf(_uid(request), row)
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={
                    "Content-Disposition": (
                        f"attachment; filename=\"{ascii_title}.pdf\"; "
                        f"filename*=UTF-8''{quote(filename, safe='')}"
                    ),
                    "Cache-Control": "private, no-store",
                },
            )
        except pdf_mod.browser_mod.BrowserUnavailable as e:
            raise HTTPException(status_code=503, detail={
                "error": "PDF_RENDERER_UNAVAILABLE",
                "message": "服务端 PDF 渲染引擎不可用，请使用浏览器打印",
            })
        except pdf_mod.browser_mod.CaptureFailed as e:
            raise HTTPException(status_code=503, detail={
                "error": e.code,
                "message": str(e),
            })
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"PDF 渲染失败: {e}")

    raise HTTPException(status_code=400, detail="不支持的下载格式，仅支持 html / pdf / md")


# ── 分享相关私有接口 ─────────────────────────────────────────────────────

@router.post("/v1/research/reports/{report_id}/share")
def create_report_share(report_id: str, body: ShareCreateIn, request: Request):
    try:
        return share_mod.create_share(
            _uid(request),
            report_id,
            expires_in_days=body.expires_in_days,
            rotate=body.rotate,
            allow_download=body.allow_download,
        )
    except Exception as e:
        raise _map_error(e)


@router.get("/v1/research/reports/{report_id}/share")
def get_report_share(report_id: str, request: Request):
    try:
        return share_mod.get_share(_uid(request), report_id)
    except Exception as e:
        raise _map_error(e)


@router.delete("/v1/research/reports/{report_id}/share")
def revoke_report_share(report_id: str, request: Request):
    try:
        return share_mod.revoke_share(_uid(request), report_id)
    except Exception as e:
        raise _map_error(e)


# ── 公开分享接口（匿名免登录）──────────────────────────────────────────

def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.get("/public/research/reports/{short_id}")
def get_public_report(short_id: str, request: Request):
    share_mod.check_rate_limit(_client_ip(request))
    return share_mod.get_public_report_content(short_id)


@router.get("/public/research/reports/{short_id}/pdf")
def get_public_report_pdf(short_id: str, request: Request):
    share_mod.check_rate_limit(_client_ip(request))
    data, media_type, filename = share_mod.get_public_report_file(short_id, fmt="pdf")
    ascii_name = "research-report.pdf"
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; "
                f"filename*=UTF-8''{quote(filename, safe='')}"
            ),
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/public/research/reports/{short_id}/md")
def get_public_report_md(short_id: str, request: Request):
    share_mod.check_rate_limit(_client_ip(request))
    data, media_type, filename = share_mod.get_public_report_file(short_id, fmt="md")
    ascii_name = "research-report.md"
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; "
                f"filename*=UTF-8''{quote(filename, safe='')}"
            ),
            "Cache-Control": "private, no-store",
        },
    )
