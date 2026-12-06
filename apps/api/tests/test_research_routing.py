# -*- coding: utf-8 -*-
"""自动分拣纯规则用例（不连库）。

盯住方案 4.1.1 / 7.2.1 的几条硬规则：
  · 有代码 → symbol:<代码>；有主题 → topic:<主题词>；否则 market / period；
  · 自动命名模板固定，美股无中文名时只用代码；
  · 标题归一化忽略空格 / 标点 / 大小写，避免同一范围反复建同名项目；
  · 通用标签（个股研究 / Kronos / 辩论）不能当成研究主题。

跑法：cd apps/api && PYTHONPATH=. python -m pytest tests/test_research_routing.py -q
"""
from __future__ import annotations

from app.services.research import routing


def test_scope_symbol_prefers_stock_code():
    scope = routing.build_scope(
        {"title": "RONOS · Kronos 5 日预测", "symbol": "ronos",
         "symbol_name": "", "market": "US"},
    )
    assert scope["scope_key"] == "symbol:RONOS"
    assert scope["symbol"] == "RONOS"
    assert scope["scope_label"] == "RONOS 个股"


def test_scope_symbol_strips_exchange_prefix():
    scope = routing.build_scope({"symbol": "NASDAQ:aapl", "symbol_name": "苹果"})
    assert scope["scope_key"] == "symbol:AAPL"
    assert routing.suggested_project_name(scope) == "苹果(AAPL) · 个股研究"


def test_scope_topic_from_tag_and_generic_tag_ignored():
    scope = routing.build_scope(
        {"title": "算力产业链梳理", "tags": ["个股研究", "Kronos", "AI算力"]},
        tags=["个股研究", "Kronos", "AI算力"],
    )
    assert scope["scope_key"] == "topic:ai算力"
    assert routing.suggested_project_name(scope) == "AI算力 · 主题研究"


def test_scope_market_when_no_symbol_or_topic():
    scope = routing.build_scope({"title": "今日大盘复盘", "market": "CN", "tags": []})
    assert scope["scope_key"] == "market:CN"
    assert routing.suggested_project_name(scope) == "A 股 · 大盘研究"


def test_scope_period_fallback():
    scope = routing.build_scope(
        {"title": "随手记录", "data_as_of": "2026-12-05T15:00:00+08:00", "tags": []},
    )
    assert scope["scope_key"] == "period:2026-12"
    assert routing.suggested_project_name(scope) == "2026 年 12 月 · 研究记录"


def test_symbol_name_same_as_code_uses_code_only():
    scope = routing.build_scope({"symbol": "RONOS", "symbol_name": "RONOS"})
    assert routing.suggested_project_name(scope) == "RONOS · 个股研究"


def test_normalize_title_ignores_punctuation_space_case():
    a = routing.normalize_title("RONOS · 个股研究")
    b = routing.normalize_title("ronos-个股研究")
    c = routing.normalize_title(" RONOS（个股研究） ")
    assert a == b == c


def test_invalid_topic_falls_back_to_market():
    # 7 个字、纯数字、带符号的主题词都不合格
    for bad in ["这是一个很长的主题词", "12345", "AI+算力"]:
        scope = routing.build_scope({"title": "x", "market": "HK", "tags": [bad]})
        assert scope["scope_key"] == "market:HK", bad


def test_cn_number():
    assert routing.cn_number(1) == "一"
    assert routing.cn_number(10) == "十"
    assert routing.cn_number(12) == "十二"
    assert routing.cn_number(20) == "二十"
