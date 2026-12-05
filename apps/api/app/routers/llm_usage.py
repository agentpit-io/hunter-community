"""用量与费用接口 · `/api/usage/*`（方案第六节）。

鉴权：`/api/usage/` 不在 middleware 的公开前缀里，走 JWT。
所有查询默认只看当前用户；管理员加 `?all=1` 才看全量。

内部写入：`POST /api/internal/llm-usage/event` —— web BFF 把对话
`done.stats` 旁路解析后送到这里。走 `HUNTER_INTERNAL_KEY` 共享口令，
和 `/api/internal/*` 其余端点同一套（middleware 已放行该前缀）。
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from loguru import logger
from pydantic import BaseModel

from app.services import llm_usage

router = APIRouter(prefix="/usage", tags=["llm-usage"])
internal_router = APIRouter(tags=["llm-usage-internal"])

_INTERNAL_KEY = os.getenv("HUNTER_INTERNAL_KEY", "")


def _uid(request: Request) -> str:
    uid = getattr(request.state, "user_id", None)
    if not uid:
        raise HTTPException(401, "需要登录")
    return str(uid)


def _is_admin(request: Request) -> bool:
    """与 middleware / TopNav 同一口径：JWT role == admin。"""
    return str(getattr(request.state, "user_role", "") or "").lower() == "admin"


def _scope_all(request: Request, all_flag: int) -> bool:
    if all_flag:
        if not _is_admin(request):
            raise HTTPException(403, "只有管理员可以查看全量数据")
        return True
    return False


def _range(range_key: str) -> str:
    key = (range_key or "today").strip().lower()
    if key not in llm_usage.RANGE_DAYS:
        raise HTTPException(400, "range 只能是 today / 7d / 30d")
    return key


# ── 看板 ──────────────────────────────────────────────────────────

@router.get("/summary")
async def get_summary(request: Request, range: str = "today", all: int = 0):
    uid = _uid(request)
    return llm_usage.summary(uid, _range(range), _scope_all(request, all))


@router.get("/daily")
async def get_daily(request: Request, days: int = 7, all: int = 0):
    uid = _uid(request)
    if days not in (7, 30):
        raise HTTPException(400, "days 只能是 7 或 30")
    return llm_usage.daily(uid, days, _scope_all(request, all))


@router.get("/models")
async def get_models(request: Request, range: str = "today", all: int = 0):
    uid = _uid(request)
    return llm_usage.models(uid, _range(range), _scope_all(request, all))


@router.get("/tasks")
async def get_tasks(request: Request, range: str = "today", all: int = 0):
    uid = _uid(request)
    return llm_usage.tasks(uid, _range(range), _scope_all(request, all))


@router.get("/sessions")
async def get_sessions(request: Request, range: str = "today",
                       task_id: Optional[str] = None, all: int = 0):
    uid = _uid(request)
    return llm_usage.sessions(uid, _range(range), _scope_all(request, all), task_id)


@router.get("/session/{session_id}")
async def get_session_events(request: Request, session_id: str, all: int = 0):
    uid = _uid(request)
    return llm_usage.session_events(uid, session_id, _scope_all(request, all))


# ── 单价与汇率 ────────────────────────────────────────────────────

@router.get("/prices")
async def get_prices(request: Request):
    return llm_usage.prices(_uid(request))


class PriceItem(BaseModel):
    input_per_1m: Optional[float] = None
    output_per_1m: Optional[float] = None
    currency: str = "USD"


class PricesIn(BaseModel):
    models: dict[str, PriceItem] = {}
    # 汇率是全局配置，只有管理员能改；普通用户传了也会被忽略并回 403。
    fx_rate: Optional[float] = None
    fx_as_of: str = ""


@router.put("/prices")
async def put_prices(body: PricesIn, request: Request):
    uid = _uid(request)
    try:
        out = llm_usage.save_user_prices(
            uid, {k: v.model_dump() for k, v in (body.models or {}).items()})
    except ValueError as e:
        raise HTTPException(400, str(e))
    if body.fx_rate is not None or body.fx_as_of:
        if not _is_admin(request):
            raise HTTPException(403, "只有管理员可以修改汇率")
        try:
            out["fx"] = llm_usage.save_fx(body.fx_rate, body.fx_as_of)["fx"]
        except ValueError as e:
            raise HTTPException(400, str(e))
    return out


# ── 内部写入：对话 done.stats ─────────────────────────────────────

class IngestIn(BaseModel):
    session_id: str
    stats: dict = {}
    provider: str = ""
    model: str = ""
    stop_reason: str = ""
    ts: Optional[str] = None


@internal_router.post("/internal/llm-usage/event")
async def ingest_usage(body: IngestIn, request: Request):
    key = request.headers.get("X-Hunter-Internal-Key", "")
    if not _INTERNAL_KEY or key != _INTERNAL_KEY:
        raise HTTPException(401, "internal auth failed")
    ts = None
    if body.ts:
        try:
            ts = datetime.fromisoformat(body.ts)
        except ValueError:
            ts = None
    res = llm_usage.ingest_daemon_done(
        body.session_id, body.stats,
        provider=body.provider, model=body.model,
        stop_reason=body.stop_reason, ts=ts,
    )
    if not res.get("ok") and res.get("reason") == "db_error":
        # 写入失败不影响聊天；返回 200 + recorded=false，BFF 只记日志。
        logger.warning("[usage] 内部写入失败 session={}", body.session_id)
    return res
