# -*- coding: utf-8 -*-
"""事实抽取（facts）· 收藏时由代码完成，不调用大模型。

方案 7.3 的要求：
  · 数字、日期、评级只从结构化数据或原文里“取”，不做二次计算、不估算；
  · 缺失字段显式写 None，报告里显示「—」，绝不用 0 顶替；
  · 记录数据业务时间（data_as_of）及其来源（payload / html / created_at），
    不允许把收藏时间冒充数据时间。

facts 是报告里唯一允许引用的数字白名单来源。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone
from typing import Any, Optional

# 常见英文缩写，不能当成美股代码（否则 “AI”“MACD” 会被识别成标的）。
_SYMBOL_STOPWORDS = {
    "AI", "US", "HK", "CN", "A", "K", "MA", "EMA", "SMA", "MACD", "RSI", "KDJ",
    "BOLL", "ATR", "OBV", "PE", "PB", "PS", "PEG", "ROE", "EPS", "DCF", "IPO", "CEO",
    "GDP", "CPI", "PPI", "PMI", "ETF", "LOF", "REIT", "API", "HTML", "JSON",
    "SSE", "SZSE", "NYSE", "NASDAQ", "AMEX", "HUNTER", "KRONOS", "BUY", "SELL",
    "HOLD", "OK", "ID", "UI", "URL", "PDF", "PNG", "JPG", "WEBP",
}

_CODE_IN_TEXT = re.compile(
    r"(?:(?:NASDAQ|NYSE|AMEX|SH|SZ|HKSE|HK)\s*[:：.\-]\s*|\b)([A-Z]{2,6}|\d{6}|\d{5})\b"
)

_AS_OF_PATTERNS = [
    re.compile(r"数据(?:截至|时间|截止)\s*[:：]?\s*"
               r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?"
               r"(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?)"),
    re.compile(r"截至\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?"
               r"(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?)"),
    re.compile(r"(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?)"),
]


def _json_safe(value: Any) -> Any:
    """把 datetime / Decimal 等转成 JSON 可序列化类型。"""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    try:
        return float(value)
    except (TypeError, ValueError):
        return str(value)


def parse_as_of_from_html(html: Optional[str]) -> Optional[str]:
    """从历史 HTML 报告里解析“数据截至 …”。取不到返回 None。"""
    if not html:
        return None
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"&nbsp;|&amp;", " ", text)
    text = re.sub(r"\s+", " ", text)
    for pat in _AS_OF_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        raw = m.group(1).replace("年", "-").replace("月", "-").replace("日", "")
        raw = raw.replace("/", "-").strip()
        if " " not in raw and "T" not in raw:
            raw += "T15:00:00"      # 只有日期时按 A 股收盘时间理解，仅用于排序
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.isoformat()
        except ValueError:
            continue
    return None


def detect_symbol(text: Optional[str]) -> Optional[str]:
    """从标题/正文里保守识别股票代码。

    只认“像代码”的片段：6 位数字（A 股）、带交易所前缀的美股/港股代码、
    或标题里独立出现的大写 2–6 位字母。宁可识别不出，也不乱认。
    """
    if not text:
        return None
    s = text.strip()

    # 优先：交易所前缀（NASDAQ:RONOS / SH:600000 / HK:00700）
    m = re.search(r"(?:NASDAQ|NYSE|AMEX|SH|SZ|HKSE|HK)\s*[:：.\-]\s*([A-Z0-9]{2,12})",
                  s, re.IGNORECASE)
    if m:
        code = m.group(1).upper()
        if not (code.isalpha() and code in _SYMBOL_STOPWORDS):
            return code

    # A 股 6 位数字（600000 / 000001 / 300750 / 688981）
    m = re.search(r"(?<!\d)(\d{6})(?!\d)", s)
    if m:
        return m.group(1)

    # 标题里独立出现的大写英文代码（RONOS）· 只取第一行，避免正文噪音
    first = s.splitlines()[0] if s.splitlines() else s
    for raw in re.findall(r"(?<![A-Za-z0-9])([A-Z]{2,6})(?![A-Za-z0-9])", first):
        if raw not in _SYMBOL_STOPWORDS:
            return raw
    return None


def market_for_symbol(symbol: Optional[str], explicit: Optional[str] = None) -> Optional[str]:
    from app.services.research.routing import normalize_market
    m = normalize_market(explicit)
    if m:
        return m
    if not symbol:
        return None
    if re.fullmatch(r"\d{6}", symbol):
        return "CN"
    if re.fullmatch(r"\d{5}", symbol):
        return "HK"
    if re.fullmatch(r"[A-Z]{1,6}", symbol):
        return "US"
    return None


def _clean_quotes(content_md: Optional[str], limit: int = 8) -> list[dict]:
    """从原文里截取可引用段落。

    这些段落会以“引用块”原样呈现在报告里，允许包含数字（数字审计对
    verbatim 引用单独放行）。不修改、不摘要、不补写。
    """
    if not content_md:
        return []
    out: list[dict] = []
    for para in re.split(r"\n\s*\n", content_md):
        text = para.strip()
        if not text or text.startswith("#") or text.startswith("|"):
            continue
        if re.fullmatch(r"[-*_\s]+", text):
            continue
        text = re.sub(r"^[>\-\*\s]+", "", text).strip()
        if len(text) < 12:
            continue
        out.append({"text": text[:400], "source": "chat_message"})
        if len(out) >= limit:
            break
    return out


def extract_facts(snapshot: Optional[dict], source_kind: str,
                  source: Optional[dict] = None) -> dict:
    """普通快照（对话消息 / 手动 / artifact）的事实抽取。"""
    snapshot = snapshot or {}
    source = source or {}
    base = dict(snapshot.get("facts") or {})
    content_md = snapshot.get("content_md") or ""
    title = snapshot.get("title") or ""

    symbol = (
        base.get("symbol") or snapshot.get("symbol")
        or detect_symbol(title) or detect_symbol(content_md[:2000])
    )
    symbol = str(symbol).strip().upper() if symbol else None
    symbol_name = (base.get("symbol_name") or snapshot.get("symbol_name") or "").strip() or None
    market = market_for_symbol(symbol, base.get("market") or snapshot.get("market"))

    data_as_of = base.get("data_as_of") or snapshot.get("data_as_of")
    data_as_of_source = base.get("data_as_of_source") or ("snapshot" if data_as_of else "missing")

    facts = {
        **base,
        "symbol": symbol,
        "symbol_name": symbol_name,
        "market": market,
        "data_as_of": data_as_of,
        "data_as_of_source": data_as_of_source,
        "source": f"research.{source_kind}",
        "extract_mode": base.get("extract_mode") or "verbatim",
        "source_session_id": source.get("session_id"),
        "source_message_id": source.get("message_id"),
        "source_task_id": source.get("task_id"),
        "verbatim_quotes": _clean_quotes(content_md),
    }
    # 快照里显式声明“截不到图”时保留原因，报告里如实展示。
    capture = snapshot.get("capture")
    if capture:
        facts["asset_capture"] = capture
    return _json_safe(facts)


def extract_kpred_facts(row: Any, snapshot: Optional[dict] = None) -> dict:
    """从 chat_kpred.reports 一行抽取事实（方案 7.3 的示例实现）。"""
    def g(k, default=None):
        if isinstance(row, dict):
            return row.get(k, default)
        return default

    snapshot = snapshot or {}
    payload = g("payload_json") or {}
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError):
            payload = {}
    if not isinstance(payload, dict):
        payload = {}

    html = g("content_html") or snapshot.get("content_html")
    as_of = (payload.get("as_of") or payload.get("data_as_of")
             or payload.get("trade_date") or payload.get("data_time"))
    as_of_source = "payload" if as_of else "missing"
    if not as_of:
        as_of = parse_as_of_from_html(html)
        as_of_source = "html" if as_of else "missing"
    if not as_of:
        created = g("created_at")
        if isinstance(created, (datetime, date)):
            as_of = created.isoformat()
        elif created:
            as_of = str(created)
        as_of_source = "created_at" if as_of else "missing"

    def factor_list() -> list[dict]:
        raw = payload.get("factors")
        out = []
        if isinstance(raw, list):
            for f in raw:
                if isinstance(f, dict):
                    score = f.get("score")
                    out.append({
                        "name": f.get("name") or f.get("label") or f.get("key"),
                        "key": f.get("key"),
                        "score": score,
                        "weight": f.get("weight"),
                        "contribution": f.get("contribution"),
                        # 方向只由评分符号决定，代码计算，不让模型或前端猜。
                        "direction": _factor_direction(score),
                    })
        if not out and html:
            # 历史报告 payload_json 可能为空，因子明细仍在 content_html 里。
            from app.services.research.report_renderer import _parse_factors_from_html
            out = _parse_factors_from_html(html)
        return out

    def prediction_list() -> list[dict]:
        raw = payload.get("predictions")
        if isinstance(raw, list) and raw:
            return raw
        if html:
            from app.services.research.report_renderer import _parse_predictions_from_html
            return _parse_predictions_from_html(html)
        return []

    facts = {
        "symbol": (g("stock_code") or snapshot.get("symbol") or "").strip().upper() or None,
        "symbol_name": (g("stock_name") or snapshot.get("symbol_name") or "").strip() or None,
        "market": market_for_symbol(g("stock_code"), snapshot.get("market")),
        "data_as_of": as_of,
        "data_as_of_source": as_of_source,
        "rating": g("rating"),
        "composite_score": g("composite_score"),
        "expected_return_pct": _to_float(g("adj_return_pct")),
        "prediction_days": g("days"),
        "source": "chat_kpred.reports",
        "extract_mode": "payload" if payload else "html_parse",
        "source_task_id": g("task_id"),
        "source_session_id": g("session_id") or snapshot.get("session_id"),
        "factors": factor_list(),
        "predictions": prediction_list(),
        "verbatim_quotes": [],
    }
    if g("summary_md"):
        facts["verbatim_quotes"] = _clean_quotes(str(g("summary_md")), limit=4)
    capture = snapshot.get("capture")
    if capture:
        facts["asset_capture"] = capture
    return _json_safe(facts)


def extract_debate_facts(row: Any, snapshot: Optional[dict] = None) -> dict:
    """从 chat_debate.reports 一行抽取事实。"""
    def g(k, default=None):
        if isinstance(row, dict):
            return row.get(k, default)
        return default

    snapshot = snapshot or {}
    report_json = g("report_json") or {}
    if isinstance(report_json, str):
        try:
            report_json = json.loads(report_json)
        except (TypeError, ValueError):
            report_json = {}

    as_of = (report_json.get("as_of") if isinstance(report_json, dict) else None)
    as_of_source = "payload" if as_of else "missing"
    if not as_of:
        created = g("created_at")
        as_of = created.isoformat() if isinstance(created, (datetime, date)) else (
            str(created) if created else None
        )
        as_of_source = "created_at" if as_of else "missing"

    facts = {
        "symbol": (g("stock_code") or snapshot.get("symbol") or "").strip().upper() or None,
        "symbol_name": (g("stock_name") or snapshot.get("symbol_name") or "").strip() or None,
        "market": market_for_symbol(g("stock_code"), snapshot.get("market")),
        "data_as_of": as_of,
        "data_as_of_source": as_of_source,
        "decision": g("decision"),
        "confidence": _to_float(g("confidence")),
        "source": "chat_debate.reports",
        "extract_mode": "report_json",
        "source_task_id": g("task_id"),
        "source_session_id": g("session_id") or snapshot.get("session_id"),
        "verbatim_quotes": _clean_quotes(g("content_md"), limit=4),
    }
    return _json_safe(facts)


def _factor_direction(score: Any) -> Optional[str]:
    """因子方向：评分 > 0 偏多，< 0 偏空，0 中性；缺失返回 None。"""
    value = _to_float(score)
    if value is None:
        return None
    if value > 0:
        return "多"
    if value < 0:
        return "空"
    return "中性"


def _to_float(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def content_hash(*parts: Optional[str]) -> str:
    """快照内容哈希（SHA-256），用于去重与审计。"""
    h = hashlib.sha256()
    for p in parts:
        h.update((p or "").encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def facts_json(facts: dict) -> str:
    return json.dumps(_json_safe(facts), ensure_ascii=False, sort_keys=True)
