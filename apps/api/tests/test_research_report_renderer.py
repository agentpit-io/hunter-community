# -*- coding: utf-8 -*-
"""研报 HTML 渲染器纯用例（不连库、不需要浏览器）。

验收点（方案 8.1 / 8.2 / 9.2、12.2）：
  · 自包含：CSS 内联、图片 base64；
  · 品牌 token 到位；
  · 所有用户文本转义，原始 HTML 不会被注入；
  · 缺失数据显示「—」并注明原因，不用 0 顶替；
  · 封面 / 目录 / 摘要 / 范围与方法 / 分标的章节 / 图表 / 风险 / 附录 / 免责声明齐全。
"""
from __future__ import annotations

from app.services.research import outline as outline_mod
from app.services.research import report_renderer


def _item(**kw):
    base = {
        "id": "11111111-1111-1111-1111-111111111111",
        "title": "RONOS · Kronos 5 日预测",
        "display_title": "",
        "original_title": "RONOS · Kronos 5 日预测",
        "source_kind": "kpred",
        "captured_at": "2026-12-06T10:00:00+08:00",
        "source_model": "hunter-kronos-v1",
        "symbol": "RONOS",
        "symbol_name": "RONOS",
        "market": "US",
        "tags": ["个股研究"],
        "content_md": "## 结论\n\n综合评分 72，评级偏多。",
        "content_html": None,
        "user_note": "",
        "is_included": True,
        "facts": {
            "symbol": "RONOS", "symbol_name": "RONOS", "market": "US",
            "data_as_of": "2026-12-05T15:00:00+08:00",
            "data_as_of_source": "payload",
            "rating": "偏多", "composite_score": 72,
            "expected_return_pct": None, "prediction_days": 5,
            "factors": [{"name": "趋势", "score": 0.8}],
            "predictions": [{"date": "2026-12-08", "close": 10.5}],
        },
        "assets": [],
    }
    base.update(kw)
    return base


def _render(items, project=None):
    project = project or {
        "id": "p1", "title": "RONOS · 个股研究", "scope_label": "RONOS 个股",
        "scope_key": "symbol:RONOS", "default_template": "equity_research_v1",
    }
    ol = outline_mod.build_outline(project, items)
    return report_renderer.render_report_html({
        "project": project,
        "items": items,
        "outline": ol,
        "options": {"include_cover": True, "include_toc": True,
                    "disclaimer": True, "watermark": "内部研究"},
        "generated_at": "2026-12-06T11:00:00+08:00",
    })


def test_report_has_all_sections_and_brand_tokens():
    html, stats = _render([_item()])
    for text in ("研究摘要", "研究范围与方法", "RONOS 个股研究", "图表集",
                 "风险与反证", "附录：条目与数据来源", "免责声明", "目录"):
        assert text in html, text
    for token in ("#F7F3EC", "#FFFDF9", "#B06A32", "#7C4A22", "#211C18", "#D8CDBA"):
        assert token in html, token
    assert "AI 生成" in html
    assert stats["items"] == 1
    assert stats["html_bytes"] > 1000


def test_missing_values_use_dash_with_reason():
    it = _item(facts={
        "symbol": "RONOS", "symbol_name": "RONOS",
        "data_as_of": None, "data_as_of_source": "missing",
        "rating": None, "composite_score": None,
    })
    html, _ = _render([it])
    assert "—（原报告未提供" in html
    assert "—（原报告未提供数据时间）" in html
    # 不允许把缺失评分写成 0
    assert "<td>0</td>" not in html


def test_user_text_and_raw_html_are_escaped():
    it = _item(
        title="<img src=x onerror=alert(1)> 支撑位",
        content_md='<script>alert("x")</script>\n\n正常段落。',
        user_note="<b>批注</b>",
    )
    html, _ = _render([it])
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "&lt;script&gt;" in html
    assert "<img src=x onerror" not in html
    assert "<script>alert" not in html
    assert "&lt;b&gt;批注&lt;/b&gt;" in html


def test_image_is_embedded_base64_and_missing_image_is_explicit():
    it = _item(assets=[{
        "role": "kline", "mime": "image/webp", "caption": "日 K 线",
        "data_url": "data:image/webp;base64,AAAA",
    }])
    html, stats = _render([it])
    assert 'src="data:image/webp;base64,AAAA"' in html
    assert "日 K 线" in html
    assert stats["assets"] == 1

    html2, stats2 = _render([_item(assets=[])])
    assert "原图缺失" in html2
    assert stats2["missing_assets"] == 1


def test_conflict_is_presented_not_hidden():
    a = _item(id="a", captured_at="2026-12-01T10:00:00+08:00",
              facts={"symbol": "RONOS", "symbol_name": "RONOS", "rating": "偏多",
                     "data_as_of": "2026-12-01", "data_as_of_source": "payload"})
    b = _item(id="b", captured_at="2026-12-05T10:00:00+08:00",
              facts={"symbol": "RONOS", "symbol_name": "RONOS", "rating": "偏空",
                     "data_as_of": "2026-12-05", "data_as_of_source": "payload"})
    html, _ = _render([a, b])
    assert "观点变化" in html
    assert "偏多" in html and "偏空" in html
    assert "[#1]" in html and "[#2]" in html


def test_markdown_renderer_only_whitelists_safe_tags():
    out = report_renderer.md_to_safe_html(
        "# 标题\n\n**加粗** 与 `代码`\n\n- 一\n- 二\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"
    )
    assert "<h2>标题</h2>" in out
    assert "<strong>加粗</strong>" in out
    assert "<code>代码</code>" in out
    assert "<ul><li>一</li><li>二</li></ul>" in out
    assert "<table>" in out and "<td>1</td>" in out
    assert "<script" not in out
