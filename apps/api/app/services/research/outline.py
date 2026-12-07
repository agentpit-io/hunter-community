# -*- coding: utf-8 -*-
"""确定性大纲 · 分组与冲突检测（不调用大模型）。

方案 7.2 / 7.4：
  1. 按标的：symbol 相同 → 同一章，章内按 captured_at 升序形成观点时间线；
  2. 按主题：无 symbol 但标签有共同主题 → 同一章；
  3. 按市场：无标的无主题但知道市场 → “大盘研究”；
  4. 其余 → “其他研究”。

冲突检测用写死的方向关键词规则，模型不参与；发现方向变化就如实并列，
不隐藏、不删改。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from app.services.research import routing

_BULL = ("看多", "偏多", "买入", "增持", "突破", "看涨", "加仓", "bullish", "buy", "上涨")
_BEAR = ("看空", "偏空", "卖出", "减持", "跌破", "看跌", "减仓", "bearish", "sell", "下跌")
_NEUTRAL = ("中性", "观望", "谨慎", "持有", "hold", "neutral")


def _as_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    # 没有时间就排到最后，仍保持确定顺序
    return datetime.max


def _direction(item: dict) -> Optional[int]:
    facts = item.get("facts") or {}

    def classify(raw: str) -> Optional[int]:
        bull = any(k in raw for k in _BULL)
        bear = any(k in raw for k in _BEAR)
        neutral = any(k in raw for k in _NEUTRAL)
        if bull and not bear:
            return 1
        if bear and not bull:
            return -1
        if neutral and not bull and not bear:
            return 0
        return None

    # 结构化评级 / 决策优先：正文里可能同时引用多空观点，不能盖过明确结论。
    explicit = " ".join(str(x) for x in (
        facts.get("rating"), facts.get("decision"),
    ) if x).lower()
    if explicit:
        d = classify(explicit)
        if d is not None:
            return d

    # 只有文字时用写死的关键词规则；模型不参与。
    raw = " ".join(str(x) for x in (
        item.get("title"), (item.get("content_md") or "")[:800],
    ) if x).lower()
    return classify(raw)


_DIR_LABEL = {1: "偏多", -1: "偏空", 0: "中性观望", None: "未标注"}


def detect_conflicts(items: list[dict]) -> list[dict]:
    """同一 symbol 内方向发生变化 → 返回冲突记录。"""
    by_symbol: dict[str, list[dict]] = {}
    for it in items:
        sym = (it.get("symbol") or "").upper()
        if sym:
            by_symbol.setdefault(sym, []).append(it)

    conflicts: list[dict] = []
    for sym, group in by_symbol.items():
        group = sorted(group, key=lambda x: (_as_dt(x.get("captured_at")), str(x.get("id"))))
        seq: list[tuple[dict, int]] = []
        for it in group:
            d = _direction(it)
            if d is None:
                continue
            if not seq or seq[-1][1] != d:
                seq.append((it, d))
        if len(seq) >= 2:
            conflicts.append({
                "symbol": sym,
                "symbol_name": group[0].get("symbol_name"),
                "changes": [
                    {
                        "item_id": str(it.get("id")),
                        "title": it.get("title") or "",
                        "data_as_of": it.get("data_as_of"),
                        "direction": _DIR_LABEL[d],
                    }
                    for it, d in seq
                ],
                "message": (
                    f"本项目内 {group[0].get('symbol_name') or sym} 的观点方向发生变化，"
                    "报告按时间顺序并列呈现，供复盘使用。"
                ),
            })
    return conflicts


def _section_title(index: int, label: str) -> str:
    return f"{routing.cn_number(index)}、{label}"


def build_outline(project: dict, items: list[dict]) -> dict:
    """返回 {sections, conflicts, citation_map, stats}。

    items 应为已包含（is_included=True）的条目。
    """
    items = [
        it for it in (items or [])
        if it.get("is_included", True) and not it.get("deleted_at")
    ]
    ordered = sorted(
        items,
        key=lambda x: (_as_dt(x.get("captured_at")), str(x.get("id"))),
    )

    # 引用编号：附录顺序 = 时间顺序，编号从 1 开始
    citation_map = {str(it["id"]): idx + 1 for idx, it in enumerate(ordered)}

    symbol_groups: dict[str, list[dict]] = {}
    topic_groups: dict[str, list[dict]] = {}
    market_groups: dict[str, list[dict]] = {}
    other: list[dict] = []

    for it in ordered:
        sym = (it.get("symbol") or "").strip().upper()
        if sym:
            symbol_groups.setdefault(sym, []).append(it)
            continue
        topic = routing.tag_topic(it.get("tags") or [])
        if topic:
            topic_groups.setdefault(topic, []).append(it)
            continue
        market = routing.normalize_market(it.get("market"))
        if market:
            market_groups.setdefault(market, []).append(it)
            continue
        other.append(it)

    def _first_time(group: list[dict]):
        return min((_as_dt(i.get("captured_at")) for i in group), default=datetime.max)

    sections: list[dict] = [
        {"key": "summary", "title": "", "item_ids": []},
        {"key": "scope", "title": "", "item_ids": []},
    ]

    for sym in sorted(symbol_groups, key=lambda s: (_first_time(symbol_groups[s]), s)):
        group = symbol_groups[sym]
        group.sort(key=lambda x: (_as_dt(x.get("captured_at")), str(x.get("id"))))
        name = next((i.get("symbol_name") for i in group if i.get("symbol_name")), None)
        label = f"{name}({sym}) 个股研究" if name and name != sym else f"{sym} 个股研究"
        sections.append({
            "key": f"symbol:{sym}",
            "title": label,
            "item_ids": [str(i["id"]) for i in group],
        })

    for topic in sorted(topic_groups, key=lambda t: (_first_time(topic_groups[t]), t)):
        group = topic_groups[topic]
        group.sort(key=lambda x: (_as_dt(x.get("captured_at")), str(x.get("id"))))
        sections.append({
            "key": f"topic:{routing.topic_slug(topic)}",
            "title": f"{topic} · 主题研究",
            "item_ids": [str(i["id"]) for i in group],
        })

    for market in sorted(market_groups, key=lambda m: (_first_time(market_groups[m]), m)):
        group = market_groups[market]
        group.sort(key=lambda x: (_as_dt(x.get("captured_at")), str(x.get("id"))))
        sections.append({
            "key": f"market:{market}",
            "title": f"{routing.market_label(market)} · 大盘研究",
            "item_ids": [str(i["id"]) for i in group],
        })

    if other:
        sections.append({
            "key": "other",
            "title": "其他研究",
            "item_ids": [str(i["id"]) for i in other],
        })

    # 给中间章节统一编号（摘要、风险、附录单独编号）
    n = 0
    for sec in sections:
        if sec["key"] == "summary":
            n += 1
            sec["title"] = _section_title(n, "研究摘要")
        elif sec["key"] == "scope":
            n += 1
            sec["title"] = _section_title(n, "研究范围与方法")
        else:
            n += 1
            sec["title"] = _section_title(n, sec["title"])

    # 图表集：所有资产的汇总章节（报告结构要求独立可见，目录也要列出来）
    total_assets = sum(len(it.get("assets") or []) for it in ordered)
    n += 1
    sections.append({
        "key": "figures",
        "title": _section_title(n, "图表集"),
        "item_ids": [str(i["id"]) for i in ordered if (i.get("assets") or [])],
        "figure_count": total_assets,
    })

    n += 1
    sections.append({"key": "risks", "title": _section_title(n, "风险与反证"),
                     "item_ids": []})
    n += 1
    sections.append({"key": "appendix", "title": _section_title(n, "附录：条目与数据来源"),
                     "item_ids": [str(i["id"]) for i in ordered]})

    conflicts = detect_conflicts(ordered)
    doc_types: dict[str, int] = {}
    for it in ordered:
        doc_types[it.get("source_kind") or "unknown"] = doc_types.get(it.get("source_kind") or "unknown", 0) + 1

    asset_expected = {"kpred", "debate", "artifact", "upload"}
    stats = {
        "items": len(ordered),
        "assets": total_assets,
        "figure_count": total_assets,
        # 只有“本该有图”的来源缺图才算缺失；纯文字对话没有图是正常的。
        "missing_assets": sum(
            1 for it in ordered
            if not (it.get("assets") or [])
            and ((it.get("source_kind") or "") in asset_expected
                 or (it.get("facts") or {}).get("asset_capture") == "missing")
        ),
        "symbols": sorted(symbol_groups.keys()),
        "topics": sorted(topic_groups.keys()),
        "markets": sorted(market_groups.keys()),
        "source_kinds": doc_types,
        "conflicts": len(conflicts),
    }
    return {
        "sections": sections,
        "conflicts": conflicts,
        "citation_map": citation_map,
        "stats": stats,
    }
