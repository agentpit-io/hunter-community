"""启动器运行面板要的四条只读事实（issue #33）。

`GET /api/setup/{metrics/daily,brief/status,last-tool-call}` 与
`GET /api/setup/status` 里的 `user_sources_count` 都从这里取数。

## 口径

* **只读**：不写库、不写文件、不发外部请求；只读自己的库与本地审计日志。
* **读不到就 `None`，绝不返回 0** —— 启动器把「拿不到」和「就是 0」分开显示，
  用一个 0 冒充未知会直接骗到用户。
* **不含用户内容**：只要计数、开关状态、工具名与股票代码；不要对话正文、
  持仓明细、工具参数原文。

## 数据来源

| 字段 | 来源 | 读不到时 |
|---|---|---|
| `conversations` | `llm_usage_event`（web BFF 把每轮 `done.stats` 落库，一行一轮） | `None` |
| `deep_analyses` | opencode 容器的工具审计日志里今天的 `*deep_analysis*` 条数 | `None` |
| `user_sources_count` | `user_data_sources` 行数 | `None` |
| `enabled/schedule/channel/last_sent_at` | 开源版没有晨报调度与发送方，见 `brief_status()` | `None` |
| `tool/symbol/ok/elapsed_ms/at` | 同上审计日志的最后一条 | `None` |

审计日志由 `distro/hooks/hookd/audit.py` 追加写在 opencode 容器的
`<workspace>/.atomcode/audit.jsonl`。api 容器通过只读挂载
（compose: `hunter_workspace:/opt/hunter-workspace:ro`）看同一个卷。
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, time as dtime, timezone
from pathlib import Path
from typing import Any, Optional

from loguru import logger

from app.services import market_time
from app.services.database import get_conn

TZ = market_time.market_tz("CN_A")

# 审计日志位置：显式路径优先，其次「工作区目录 + .atomcode/audit.jsonl」。
AUDIT_LOG_ENV = "HCA_AUDIT_LOG"
WORKSPACE_ENV = "HUNTER_WORKSPACE_DIR"
DEFAULT_WORKSPACE = "/opt/hunter-workspace"

# 反向扫描的字节上限。正常一天几千次工具调用也就几百 KB；超过这个还没扫到
# 昨天，就说明「今天的记录可能不全」—— 这时返回 None 而不是一个小了的数字。
AUDIT_SCAN_BYTES = 4 * 1024 * 1024
# 只取最后一条时没必要读多：审计记录一条几百字节。
AUDIT_LAST_BYTES = 64 * 1024

_SYMBOL_KEYS = ("code", "symbol", "ticker", "stock_code", "stock")
# `args_head` 是被截断过的前 200 字符，多半不是完整 JSON —— 正则兜底。
_SYMBOL_RE = re.compile(
    r'"(?:code|symbol|ticker|stock_code)"\s*:\s*"([^"\\]{1,24})"')


# ── 基础工具 ────────────────────────────────────────────────────────
def _today() -> date:
    return datetime.now(TZ).date()


def _count(sql: str, params: tuple = ()) -> Optional[int]:
    """跑一条 `count(*)`。表不存在 / 连不上库都返回 None，不抛。"""
    try:
        conn = get_conn()
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            row = cur.fetchone()
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        logger.warning("[setup.facts] 计数失败（返回 null 而不是 0）：{}", e)
        return None
    if not row or row[0] is None:
        return None
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return None


def audit_log_path() -> Path:
    explicit = (os.getenv(AUDIT_LOG_ENV) or "").strip()
    if explicit:
        return Path(explicit)
    workspace = (os.getenv(WORKSPACE_ENV) or "").strip() or DEFAULT_WORKSPACE
    return Path(workspace) / ".atomcode" / "audit.jsonl"


def _tail_lines(path: Path, max_bytes: int) -> tuple[list[str], bool]:
    """从文件尾部反向读，返回 `(按写入顺序的行, 是否读到了文件开头)`。

    审计日志只追加，最近一次调用就在最后一行；不需要把整个文件读进内存。
    """
    try:
        size = path.stat().st_size
    except OSError:
        return [], False
    if size <= 0:
        return [], True
    want = min(size, max_bytes)
    try:
        with path.open("rb") as f:
            f.seek(size - want)
            blob = f.read(want)
    except OSError:
        return [], False
    complete = want >= size
    lines = blob.decode("utf-8", "replace").splitlines()
    if not complete and lines:
        lines = lines[1:]   # 第一个多半是被字节上限截断的半行
    return lines, complete


def _audit_records(max_bytes: int, limit: Optional[int] = None) -> tuple[list[dict], bool]:
    """审计记录，**新的在前**。坏行（半行 / 非 JSON）跳过，不猜。"""
    lines, complete = _tail_lines(audit_log_path(), max_bytes)
    recs: list[dict] = []
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(rec, dict):
            recs.append(rec)
        if limit is not None and len(recs) >= limit:
            break
    return recs, complete


def _rec_time(rec: dict) -> Optional[datetime]:
    """审计记录的 `ts`（UTC ISO）→ 上海时间。解析不了就 None。"""
    raw = rec.get("ts")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.astimezone(TZ)


def _symbol_from(rec: dict) -> Optional[str]:
    """从工具参数头部挑股票代码。只挑一个短字符串，不外传参数原文。"""
    raw = rec.get("args_head")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        args = json.loads(raw)
    except Exception:  # noqa: BLE001
        args = None
    if isinstance(args, dict):
        for key in _SYMBOL_KEYS:
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    m = _SYMBOL_RE.search(raw)
    return m.group(1).strip() if m else None


# ── 1. 今日对话 / 深度分析 ──────────────────────────────────────────
def _is_deep_analysis(rec: dict) -> bool:
    """一次调用是不是深度分析。

    深度分析有两条入口：UZI 的 MCP 工具（`mcp__uzi__uzi_stock_deep_analysis`）
    和 `use_skill(name="deep_analysis")`。后者的 `tool` 只记 `use_skill`，
    名字在参数里，所以两处都要看。
    """
    if "deep_analysis" in str(rec.get("tool") or "").lower():
        return True
    args = rec.get("args_head")
    return isinstance(args, str) and "deep_analysis" in args.lower()


def _deep_analyses_today(today: date) -> Optional[int]:
    """今天的深度分析次数。

    审计日志只追加，从后往前扫到今天之前为止；**没扫到昨天之前（被字节上限
    截断）就返回 None** —— 一个少算的数字比「—」更糟。
    """
    recs, complete = _audit_records(AUDIT_SCAN_BYTES)
    n = 0
    for rec in recs:
        at = _rec_time(rec)
        if at is None:
            continue
        if at.date() < today:
            return n          # 已跨到昨天 → 今天的记录数完整
        if _is_deep_analysis(rec):
            n += 1
    # 扫到底了（文件从头读到尾）→ 今天的数也完整；否则说明被截断。
    return n if complete else None


def daily_metrics() -> dict:
    """`GET /api/setup/metrics/daily` 的响应体。"""
    today = _today()
    start = datetime.combine(today, dtime.min, tzinfo=TZ)
    return {
        "date": today.isoformat(),
        "conversations": _count(
            "SELECT count(*) FROM llm_usage_event WHERE ts >= %s", (start,)),
        "deep_analyses": _deep_analyses_today(today),
    }


# ── 2. 晨报状态 ────────────────────────────────────────────────────
def brief_status() -> dict:
    """`GET /api/setup/brief/status` 的响应体。

    开源版**没有**晨报的调度器与发送方：`push_tasks` 表里的推送行没有任何
    代码去执行（发送端随 SaaS 推送通道一起下线了）。读了它只能把一个永远
    不会发的配置当成「已开启」展示给用户，所以这里如实给空值 ——
    启动器据此显示「—」，与「就是关着」区分开。
    """
    return {
        "enabled": None,
        "schedule": None,
        "channel": None,
        "last_sent_at": None,
    }


# ── 3. 自有数据源接入数 ────────────────────────────────────────────
def user_sources_count() -> Optional[int]:
    """这台实例配了几条自有数据源（单用户自部署，按实例全量数）。"""
    return _count("SELECT count(*) FROM user_data_sources")


# ── 4. 最近一次工具调用 ────────────────────────────────────────────
def last_tool_call() -> dict:
    """`GET /api/setup/last-tool-call` 的响应体。

    只回摘要：工具名、股票代码、成败、耗时、时间。**不回**参数原文与响应内容。
    """
    out: dict[str, Any] = {
        "tool": None, "symbol": None, "ok": None, "elapsed_ms": None, "at": None,
    }
    recs, _ = _audit_records(AUDIT_LAST_BYTES, limit=1)
    if not recs:
        return out
    rec = recs[0]
    tool = rec.get("tool")
    out["tool"] = tool if isinstance(tool, str) and tool else None
    ok = rec.get("ok")
    out["ok"] = ok if isinstance(ok, bool) else None
    ms = rec.get("duration_ms")
    if isinstance(ms, (int, float)) and not isinstance(ms, bool):
        out["elapsed_ms"] = int(ms)
    at = _rec_time(rec)
    out["at"] = at.isoformat() if at else None
    out["symbol"] = _symbol_from(rec)
    return out
