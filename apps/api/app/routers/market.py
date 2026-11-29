"""大盘指数多周期与分时 MACD 顶底背离共振预警 REST API 路由（`apps/api/app/routers/market.py`）。

暴露端点（均支持 `/api/market/...` 与 `/api/v1/market/...` 免登录公开可读）：
- `GET /api/market/index-macd-divergence`
- `GET /api/v1/market/index-macd-divergence`
- `GET /api/market/index-macd-divergence/alerts`
- `GET /api/v1/market/index-macd-divergence/alerts`
- `GET /api/market/index-macd-divergence/context`（供聊天 Skill 上下文注入确定性真值表）
"""
from __future__ import annotations

from fastapi import APIRouter, Query
from starlette.concurrency import run_in_threadpool

from app.services.index_macd_divergence import (
    build_index_macd_alerts,
    format_truth_context_for_llm,
    scan_index_macd_divergence,
)

router = APIRouter(tags=["market_index_macd"])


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
