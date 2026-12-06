# -*- coding: utf-8 -*-
"""自动分拣 · 范围键 / 自动命名 / 候选匹配。

设计原则（方案 4.1.1、7.2.1）：
  · 范围键只由代码规则生成，**模型不参与**。同一只股票不会因为措辞不同
    落到两个键，从而避免“同一个 RONOS 建出三个项目”。
  · 优先级：symbol:<代码> > topic:<主题词> > market:<市场> > period:<YYYY-MM>。
  · 自动命名是纯模板，不调用大模型。
  · 标题归一化（去空格 / 标点 / 大小写）后相同 → 视为同一个项目，复用。

本模块不连数据库的部分全部是纯函数，便于单测；候选查询只接收 cursor，
由调用方负责连接与事务。
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timezone
from typing import Any, Iterable, Optional

# 这些标签描述的是“这是一条什么内容”，不是研究主题，不能拿来当 topic。
# 例如收藏弹窗默认带的 ["个股研究", "Kronos"] —— 若拿 "Kronos" 当主题，
# 所有预测报告会被塞进同一个 “Kronos · 主题研究” 项目，正是要避免的混装。
GENERIC_TAGS = {
    "个股研究", "主题研究", "大盘研究", "研究记录", "其他研究",
    "kronos", "预测", "kronos预测", "辩论", "多专家辩论", "多空辩论",
    "技术面", "基本面", "对话", "chat", "收藏", "研报", "研究",
}

MARKET_LABELS = {
    "CN": "A 股", "CN_A": "A 股", "A": "A 股", "A股": "A 股", "沪深": "A 股",
    "HK": "港股", "港股": "港股",
    "US": "美股", "美股": "美股",
}

_CN_NUM = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]


def cn_number(n: int) -> str:
    """1 → 一，12 → 十二（只用于报告章节编号，最大 99）。"""
    if n <= 10:
        return _CN_NUM[n]
    if n < 20:
        return "十" + (_CN_NUM[n - 10] if n > 10 else "")
    tens, ones = divmod(n, 10)
    return _CN_NUM[tens] + "十" + (_CN_NUM[ones] if ones else "")


def normalize_title(value: str) -> str:
    """标题归一化：全角转半角、去空格、去标点、统一小写。

    “RONOS 跟踪” / “RONOS-跟踪” / “ronos跟踪” 会得到同一个键，
    用来阻止同一范围反复建同名项目（方案 7.2.1）。
    """
    s = unicodedata.normalize("NFKC", value or "").strip().lower()
    # 保留字母（含中文）、数字；其余（空格、括号、点、破折号…）全部丢掉
    return re.sub(r"[^0-9a-z一-鿿]+", "", s)


def normalize_symbol(raw: Optional[str]) -> Optional[str]:
    """股票代码归一：去交易所前缀、去空格、转大写。"""
    if not raw:
        return None
    s = unicodedata.normalize("NFKC", str(raw)).strip().upper()
    if not s:
        return None
    # NASDAQ:RONOS / SH.600000 / 600000.SH → 取主代码
    if ":" in s:
        s = s.split(":", 1)[-1]
    if "." in s and re.fullmatch(r"[A-Z0-9]+\.[A-Z]{2}", s):
        s = s.split(".", 1)[0]
    s = s.strip()
    if not s or s in {"N/A", "NA", "NONE", "NULL", "-"}:
        return None
    # 只接受 1~12 位字母数字（美股 RONOS、A 股 600000、港股 00700）
    if not re.fullmatch(r"[A-Z0-9]{1,12}", s):
        return None
    return s


def normalize_market(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = unicodedata.normalize("NFKC", str(raw)).strip().upper()
    if s in {"CN", "CN_A", "A", "SH", "SZ", "SSE", "SZSE", "A股", "沪深"} or raw in {"A股", "沪深"}:
        return "CN"
    if s in {"HK", "HKEX", "港股"} or raw == "港股":
        return "HK"
    if s in {"US", "NASDAQ", "NYSE", "AMEX", "美股"} or raw == "美股":
        return "US"
    return None


def market_label(market: Optional[str]) -> str:
    return MARKET_LABELS.get((market or "").upper(), market or "未知市场")


def _valid_topic(word: Optional[str]) -> Optional[str]:
    """主题词白名单：2–6 个字、不能全是数字、不能是通用标签。"""
    if not word:
        return None
    w = unicodedata.normalize("NFKC", str(word)).strip()
    w = re.sub(r"\s+", "", w)
    if not (2 <= len(w) <= 6):
        return None
    if w.lower() in GENERIC_TAGS:
        return None
    if re.fullmatch(r"[0-9.,%+\-]+", w):
        return None
    if not re.fullmatch(r"[0-9A-Za-z一-鿿]+", w):
        return None
    return w


def topic_slug(word: str) -> str:
    """主题词的稳定键：中文保留，英文小写，空格转连字符。"""
    s = unicodedata.normalize("NFKC", word).strip().lower()
    s = re.sub(r"\s+", "-", s)
    return re.sub(r"[^0-9a-z一-鿿\-]+", "", s) or "topic"


def tag_topic(tags: Iterable[str]) -> Optional[str]:
    """从标签列表里取一个合法主题词（大纲分组也用同一条规则）。"""
    return _pick_topic({}, {}, tags)


def _pick_topic(snapshot: dict, facts: dict, tags: Iterable[str]) -> Optional[str]:
    # 1) 调用方显式给了 topic
    for v in (snapshot.get("topic"), facts.get("topic")):
        w = _valid_topic(v)
        if w:
            return w
    # 2) 标签里第一个“不是通用标签”的词
    for t in tags:
        w = _valid_topic(t)
        if w:
            return w
    return None


def _as_date(value: Any) -> Optional[date]:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None


def build_scope(snapshot: Optional[dict], facts: Optional[dict] = None,
                tags: Optional[Iterable[str]] = None,
                now: Optional[datetime] = None) -> dict:
    """生成研究范围键与给人看的范围名。

    返回：
      {scope_key, scope_label, symbol, symbol_name, market, topic}
    """
    snapshot = snapshot or {}
    facts = facts or {}
    tags = list(tags or snapshot.get("tags") or facts.get("tags") or [])

    symbol = normalize_symbol(
        facts.get("symbol") or snapshot.get("symbol") or snapshot.get("stock_code")
    )
    symbol_name = (
        facts.get("symbol_name") or snapshot.get("symbol_name")
        or snapshot.get("stock_name") or ""
    ).strip()

    market = normalize_market(
        facts.get("market") or snapshot.get("market")
    )
    topic = _pick_topic(snapshot, facts, tags)

    if symbol:
        label = f"{symbol_name or symbol} 个股"
        return {
            "scope_key": f"symbol:{symbol}",
            "scope_label": label,
            "symbol": symbol,
            "symbol_name": symbol_name or None,
            "market": market,
            "topic": None,
        }

    if topic:
        return {
            "scope_key": f"topic:{topic_slug(topic)}",
            "scope_label": topic,
            "symbol": None,
            "symbol_name": None,
            "market": market,
            "topic": topic,
        }

    if market:
        return {
            "scope_key": f"market:{market}",
            "scope_label": f"{market_label(market)} 大盘",
            "symbol": None,
            "symbol_name": None,
            "market": market,
            "topic": None,
        }

    # 最后兜底：按数据业务时间（没有就用当前时间）落到月份。
    base = _as_date(facts.get("data_as_of") or snapshot.get("data_as_of")) \
        or (now or datetime.now(timezone.utc)).date()
    ym = f"{base.year:04d}-{base.month:02d}"
    return {
        "scope_key": f"period:{ym}",
        "scope_label": f"{base.year} 年 {base.month} 月",
        "symbol": None,
        "symbol_name": None,
        "market": None,
        "topic": None,
    }


def suggested_project_name(scope: dict) -> str:
    """按方案 7.2.1 的模板生成项目名（纯代码，不调模型）。"""
    key = scope.get("scope_key") or ""
    if key.startswith("symbol:"):
        code = key.split(":", 1)[1]
        name = (scope.get("symbol_name") or "").strip()
        # 美股无中文名时只用代码，避免出现 “RONOS(RONOS)”
        if name and normalize_title(name) != normalize_title(code):
            return f"{name}({code}) · 个股研究"
        return f"{code} · 个股研究"
    if key.startswith("topic:"):
        return f"{scope.get('scope_label') or '主题'} · 主题研究"
    if key.startswith("market:"):
        return f"{market_label(scope.get('market'))} · 大盘研究"
    if key.startswith("period:"):
        ym = key.split(":", 1)[1]
        try:
            y, m = ym.split("-")
            return f"{int(y)} 年 {int(m)} 月 · 研究记录"
        except (ValueError, TypeError):
            pass
    return "研究记录"


def _row_value(row: Any, key: str, index: int = 0):
    """兼容 dict cursor 与 tuple cursor 的取值。"""
    if isinstance(row, dict):
        return row.get(key)
    try:
        return row[index]
    except (IndexError, TypeError):
        return None


def find_candidates(cur, owner_user_id: str, scope_key: str) -> list[dict]:
    """同一 (owner, scope_key) 下未删除的项目，最近更新在前。"""
    if not scope_key:
        return []
    cur.execute(
        """
        SELECT id, title, item_count, scope_key, scope_label, auto_created, updated_at
          FROM hunter_research.project
         WHERE owner_user_id = %s
           AND scope_key = %s
           AND deleted_at IS NULL
         ORDER BY updated_at DESC
        """,
        (owner_user_id, scope_key),
    )
    rows = cur.fetchall() or []
    out = []
    for r in rows:
        out.append({
            "project_id": str(_row_value(r, "id", 0)),
            "title": _row_value(r, "title", 1) or "",
            "item_count": int(_row_value(r, "item_count", 2) or 0),
            "scope_key": _row_value(r, "scope_key", 3) or "",
            "scope_label": _row_value(r, "scope_label", 4) or "",
            "auto_created": bool(_row_value(r, "auto_created", 5)),
            "updated_at": _iso(_row_value(r, "updated_at", 6)),
        })
    return out


def find_same_title(cur, owner_user_id: str, title: str,
                    scope_key: Optional[str] = None) -> Optional[dict]:
    """按归一化标题在 owner 的项目里找同名项目（方案 7.2.1 第 2 条）。

    限定在同一 scope_key 下比较；scope_key 为空时只用于“手动新建项目”的
    全局防重名（同名但不同范围仍可能是有意的，真实调用会传 scope_key）。
    """
    target = normalize_title(title)
    if not target:
        return None
    if scope_key:
        cur.execute(
            """
            SELECT id, title, scope_key FROM hunter_research.project
             WHERE owner_user_id = %s AND scope_key = %s AND deleted_at IS NULL
             ORDER BY updated_at DESC
            """,
            (owner_user_id, scope_key),
        )
    else:
        cur.execute(
            """
            SELECT id, title, scope_key FROM hunter_research.project
             WHERE owner_user_id = %s AND deleted_at IS NULL
             ORDER BY updated_at DESC
            """,
            (owner_user_id,),
        )
    for r in cur.fetchall() or []:
        if normalize_title(_row_value(r, "title", 1) or "") == target:
            return {
                "project_id": str(_row_value(r, "id", 0)),
                "title": _row_value(r, "title", 1) or "",
                "scope_key": _row_value(r, "scope_key", 2) or "",
            }
    return None


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)
