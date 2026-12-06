"""大盘指数多周期与分时 MACD 顶底背离共振预警 & 实战专家交易观点与大盘复盘全记录 PDF/HTML 导出 REST API 路由（`apps/api/app/routers/market.py`）。

暴露端点（均支持 `/api/market/...` 与 `/api/v1/market/...` 免登录公开可读）：
- `GET /api/market/index-macd-divergence`
- `GET /api/v1/market/index-macd-divergence`
- `GET /api/market/index-macd-divergence/alerts`
- `GET /api/v1/market/index-macd-divergence/alerts`
- `GET /api/market/index-macd-divergence/context`（供聊天 Skill 上下文注入确定性真值表）
- `GET /api/market/index-macd-divergence/chart-bundle`（六周期 K 线 + MACD + 跨周期大白话信号）
- `POST /api/v1/market/expert-trading-record/generate`（生成实战专家交易观点与大盘复盘全记录 HTML & PDF）
- `GET /api/v1/market/expert-trading-record/export-html`（预览或下载独立自包含 HTML）
- `GET /api/v1/market/expert-trading-record/export-pdf`（下载 14 页 A4 出版级 PDF）
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Query
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.services.expert_trading_record_exporter import (
    ASSETS_DIR,
    format_expert_record_truth_context_for_llm,
    generate_expert_trading_record_bundle,
    render_expert_trading_record_html,
    render_html_to_a4_pdf,
)
from app.services.index_macd_divergence import (
    build_index_macd_alerts,
    build_index_macd_chart,
    build_index_macd_chart_bundle,
    format_truth_context_for_llm,
    scan_index_macd_divergence,
)

router = APIRouter(tags=["market_index_macd"])


class ExpertTradingRecordGenerateIn(BaseModel):
    case: Optional[str] = "shatao_202611"
    expert_name: Optional[str] = None
    year: Optional[str] = None
    month: Optional[str] = None
    period_month: Optional[str] = None
    group_name: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    compile_date: Optional[str] = None
    key_verify_date: Optional[str] = None
    kpi_overrides: Optional[Dict[str, Any]] = None
    option_profits: Optional[List[Any]] = None
    messages_payload: Optional[Any] = None
    render_pdf: bool = True


@router.get("/market/index-macd-divergence")
@router.get("/v1/market/index-macd-divergence")
async def get_index_macd_divergence(
    indices: str | None = Query(
        default=None,
        description="指数代码或名称（逗号分隔），默认返回 000001.SH,399006.SZ,000688.SH，传 all 返回全部 6 大指数",
    ),
    periods: str | None = Query(
        default=None,
        description="周期列表（逗号分隔），默认返回 5m,15m,30m,60m,1d,1w",
    ),
):
    """获取大盘宽基指数多周期（5m/15m/30m/60m/1d/1w）MACD 顶底背离、齿轮咬合链及三维时空共振真值。"""
    return await run_in_threadpool(scan_index_macd_divergence, indices, periods)


@router.get("/market/index-macd-divergence/alerts")
@router.get("/v1/market/index-macd-divergence/alerts")
async def get_index_macd_divergence_alerts(
    include_watch: bool = Query(
        default=True,
        description="是否包含当前未触发背离的三大核心大盘指数多周期实时哨兵快照卡",
    ),
):
    """自动扫描 6 大核心大盘指数，返回顶底背离预警卡片列表 alerts、三大核心指数状态胶囊 core_capsules 及全市场情绪总览 market_banner。"""
    return await run_in_threadpool(build_index_macd_alerts, include_watch)


@router.get("/market/index-macd-divergence/context")
@router.get("/v1/market/index-macd-divergence/context")
async def get_index_macd_divergence_llm_context(
    indices: str | None = Query(default="all", description="默认扫描全部 6 大指数生成真值上下文"),
):
    """生成供 hunter_index_macd_divergence_alert Skill 强制注入的确定性真值文本。"""
    truth_text = await run_in_threadpool(format_truth_context_for_llm, indices)
    return {
        "ok": True,
        "skill_id": "hunter_index_macd_divergence_alert",
        "truth_context": truth_text,
    }


@router.get("/market/index-macd-divergence/chart")
@router.get("/v1/market/index-macd-divergence/chart")
async def get_index_macd_divergence_chart(
    code: str = Query(default="000001.SH", description="指数代码，如 000001.SH / 399006.SZ"),
    period: str = Query(
        default="60m",
        description="周期：核心 5m/15m/30m/60m/1d/1w；图表额外 1m/10m/1M/45d/1q/1y；自定义 custom:<1~120>m",
    ),
    limit: int = Query(default=120, description="K 线根数，服务端夹在 20..240"),
):
    """返回单指数单周期 K 线 + MACD 图表数据，供聊天富卡片渲染（不含模型上下文）。"""
    return await run_in_threadpool(build_index_macd_chart, code, period, limit)


@router.get("/market/index-macd-divergence/chart-bundle")
@router.get("/v1/market/index-macd-divergence/chart-bundle")
async def get_index_macd_divergence_chart_bundle(
    code: str = Query(default="000001.SH", description="指数代码，如 000001.SH / 399006.SZ"),
    limit: int = Query(default=120, description="主图 K 线根数，服务端夹在 20..240"),
    mini_limit: int = Query(default=60, description="多周期小图 K 线根数，服务端夹在 30..120"),
    period: str | None = Query(
        default=None,
        description="可选：当前主图选中的额外周期（1m/10m/1M/45d/1q/1y/custom:<n>m），只多返回这一个",
    ),
):
    """返回单指数核心六周期 + 当前选中额外周期的 K 线、MACD 与大白话信号（含 available_periods）。"""
    return await run_in_threadpool(build_index_macd_chart_bundle, code, limit, mini_limit, period)


# ─────────────────────────────────────────────────────────────────────
# 实战专家交易观点与大盘复盘全记录 PDF & HTML 导出端点
# ─────────────────────────────────────────────────────────────────────

def _normalize_expert_payload(body: Optional[ExpertTradingRecordGenerateIn]) -> Dict[str, Any]:
    if not body:
        return {}
    payload: Dict[str, Any] = body.model_dump(exclude_none=True)
    if body.period_month and "-" in body.period_month:
        parts = body.period_month.split("-", 1)
        payload.setdefault("year", parts[0])
        payload.setdefault("month", parts[1])
    return payload


@router.post("/market/expert-trading-record/generate")
@router.post("/v1/market/expert-trading-record/generate")
async def post_generate_expert_trading_record(
    body: Optional[ExpertTradingRecordGenerateIn] = Body(default=None),
):
    """接收专家发言/时间窗/实盘记录 JSON（默认使用 shatao_202611 沙涛 2026 年 11 月真实群聊与东财 241 点分时真值数据），返回结构化真值、完整 HTML 字符串及下载链接。"""
    payload = _normalize_expert_payload(body)
    render_pdf = body.render_pdf if body is not None else True
    return await generate_expert_trading_record_bundle(payload=payload, render_pdf=render_pdf)


@router.get("/market/expert-trading-record/export-html")
@router.get("/v1/market/expert-trading-record/export-html")
async def get_export_expert_trading_record_html(
    case: str = Query(default="shatao_202611", description="复盘案例标识，默认 shatao_202611"),
    expert_name: Optional[str] = Query(default=None, description="专家名称（可选覆盖）"),
    download: bool = Query(default=False, description="是否作为附件下载"),
):
    """直接返回 text/html; charset=utf-8 供浏览器新窗口预览或下载 .html。"""
    payload: Dict[str, Any] = {"case": case}
    if expert_name:
        payload["expert_name"] = expert_name
    html_content, _ = await run_in_threadpool(render_expert_trading_record_html, payload)
    headers: Dict[str, str] = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="expert_trading_record_{case}.html"'
    return HTMLResponse(content=html_content, status_code=200, headers=headers)


@router.get("/market/expert-trading-record/export-pdf")
@router.get("/v1/market/expert-trading-record/export-pdf")
async def get_export_expert_trading_record_pdf(
    case: str = Query(default="shatao_202611", description="复盘案例标识，默认 shatao_202611"),
    expert_name: Optional[str] = Query(default=None, description="专家名称（可选覆盖）"),
):
    """返回 application/pdf 14 页 A4 出版级研报附件下载。"""
    payload: Dict[str, Any] = {"case": case}
    if expert_name:
        payload["expert_name"] = expert_name

    prerendered = ASSETS_DIR / "prerendered_expert_trading_record.pdf"
    if not expert_name and prerendered.is_file():
        pdf_bytes = prerendered.read_bytes()
    else:
        html_content, _ = await run_in_threadpool(render_expert_trading_record_html, payload)
        tmp_pdf = Path(f"/tmp/expert_trading_record_{case}.pdf")
        await render_html_to_a4_pdf(html_content, str(tmp_pdf))
        pdf_bytes = tmp_pdf.read_bytes()

    headers = {
        "Content-Disposition": f'attachment; filename="expert_trading_record_{case}.pdf"',
    }
    return Response(content=pdf_bytes, media_type="application/pdf", headers=headers)


@router.get("/market/expert-trading-record/context")
@router.get("/v1/market/expert-trading-record/context")
async def get_expert_trading_record_llm_context(
    case: str = Query(default="shatao_202611", description="复盘案例标识，默认 shatao_202611"),
):
    """生成供 hunter_expert_trading_record_exporter Skill 强制注入的确定性真值文本。"""
    truth_text = await run_in_threadpool(format_expert_record_truth_context_for_llm, {"case": case})
    return {
        "ok": True,
        "skill_id": "hunter_expert_trading_record_exporter",
        "truth_context": truth_text,
    }

