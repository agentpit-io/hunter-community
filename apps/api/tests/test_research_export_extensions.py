# -*- coding: utf-8 -*-
"""研究项目研报扩展功能纯用例（Markdown / PDF 接口契约 / 分享校验 / 图表排重）。"""
from __future__ import annotations

import pytest

from app.services.research import markdown_renderer
from app.services.research import outline as outline_mod
from app.services.research import report_renderer


def _make_payload(has_asset: bool = True):
    asset = {
        "id": "a1",
        "role": "kline",
        "caption": "RONOS 5 日走势预测图",
        "mime": "image/png",
        "width": 800,
        "height": 450,
        "data_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
    }
    item = {
        "id": "11111111-1111-1111-1111-111111111111",
        "title": "RONOS · Kronos 5 日预测",
        "display_title": "",
        "original_title": "RONOS · Kronos 5 日预测",
        "source_kind": "kpred",
        "captured_at": "2026-12-06T10:00:00+08:00",
        "source_model": "hunter-kronos-v1",
        "symbol": "RONOS",
        "symbol_name": "RONOS Inc",
        "market": "US",
        "tags": ["个股研究"],
        "content_md": "## 结论\n\n综合评分 72，评级偏多。\n\n| 指标 | 数值 |\n|---|---|\n| 评分 | 72 |",
        "user_note": "关注回调机会",
        "is_included": True,
        "facts": {
            "symbol": "RONOS",
            "symbol_name": "RONOS Inc",
            "market": "US",
            "data_as_of": "2026-12-05T15:00:00+08:00",
            "data_as_of_source": "payload",
            "rating": "偏多",
            "composite_score": 72,
            "expected_return_pct": 3.5,
            "prediction_days": 5,
            "factors": [{"name": "动量", "score": 0.85}],
            "predictions": [{"date": "2026-12-08", "close": 12.5}],
        },
        "assets": [asset] if has_asset else [],
    }
    project = {
        "id": "p1",
        "title": "RONOS 标的研报",
        "scope_label": "RONOS 个股",
        "scope_key": "symbol:RONOS",
        "default_template": "equity_research_v1",
    }
    outline = outline_mod.build_outline(project, [item])
    return {
        "project": project,
        "items": [item],
        "outline": outline,
        "options": {"include_cover": True, "include_toc": True, "disclaimer": True},
        "generated_at": "2026-12-07T12:00:00+08:00",
    }


def test_markdown_render_self_contained():
    payload = _make_payload(has_asset=True)
    md, meta = markdown_renderer.render_report_markdown(payload)

    assert meta["assets"] == 1
    assert "# RONOS 标的研报" in md
    assert "data:image/png;base64," in md
    assert "关注回调机会" in md
    assert "免责声明" in md


def test_outline_figure_count_accuracy():
    payload_with_asset = _make_payload(has_asset=True)
    stats_with = payload_with_asset["outline"]["stats"]
    assert stats_with["assets"] == 1
    assert stats_with["missing_assets"] == 0

    payload_no_asset = _make_payload(has_asset=False)
    stats_no = payload_no_asset["outline"]["stats"]
    assert stats_no["assets"] == 0
    assert stats_no["missing_assets"] == 1


def test_html_render_dedup_figures():
    payload = _make_payload(has_asset=True)
    html, meta = report_renderer.render_report_html(payload)

    assert meta["assets"] == 1
    # 验证 inline 模式下正文包含内联图，图表集呈现为索引表而非重复的大图
    assert "<figure><img src=" in html
    assert "图号" in html and "图注" in html
    assert "@media print" in html
