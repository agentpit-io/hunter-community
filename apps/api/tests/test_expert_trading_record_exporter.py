# -*- coding: utf-8 -*-
"""
实战专家交易观点与大盘复盘全记录 PDF 与 HTML 导出 Skill (hunter_expert_trading_record_exporter)
自动化白盒验收与 Playwright A4 PDF 校验测试套件
"""
from __future__ import annotations

from pathlib import Path
import pymupdf as fitz
import pytest

from app.services.expert_trading_record_exporter import (
    DeterministicTruthCalculator,
    OptionPositionRow,
    RegexNumberAuditor,
    build_shatao_202611_241_intraday,
    build_shatao_202611_case_payload,
    generate_expert_trading_record_bundle,
    render_expert_trading_record_html,
    render_html_to_a4_pdf,
)


def test_deterministic_truth_calculations():
    """验证第一重铁闸：所有涨跌幅、最大回撤、期权倍数、分时点位与预测台账胜率 100% 确定性计算"""
    # 1. 最大回撤：2620.25 -> 2155.01 = -17.8%
    dd = DeterministicTruthCalculator.compute_drawdown_pct(2620.25, 2155.01)
    assert dd == "-17.8%"
    assert DeterministicTruthCalculator.compute_drawdown_pct(None, 2155.01) == "—"

    # 2. 期权倍数换算：265.53% -> 约 3.66 倍（净赚 2.66 倍）
    opt1 = OptionPositionRow(order_label="第 1 笔", profit_pct=265.53)
    assert opt1.profit_pct_str == "265.53%"
    assert opt1.multiple_desc_str == "约 3.66 倍（净赚 2.66 倍）"

    opt2 = OptionPositionRow(order_label="第 2 笔", profit_pct=394.49)
    assert opt2.multiple_desc_str == "约 4.94 倍（净赚 3.94 倍）"

    opt3 = OptionPositionRow(order_label="第 3 笔", profit_pct=395.72)
    assert opt3.multiple_desc_str == "约 4.96 倍（净赚 3.96 倍）"

    opt_empty = OptionPositionRow(order_label="缺失", profit_pct=None)
    assert opt_empty.profit_pct_str == "—"
    assert opt_empty.multiple_desc_str == "—"

    # 3. 241 个 1 分钟分时点与关键时刻查表
    intraday = build_shatao_202611_241_intraday()
    assert len(intraday["minutes"]) == 241
    assert intraday["minutes"][0] == "09:30"
    assert intraday["minutes"][-1] == "15:00"

    case_data = build_shatao_202611_case_payload()
    vp_map = {p.hh_mm: p for p in case_data["verify_points"]}
    assert vp_map["09:54"].cyb_price_str == "2201.62"
    assert vp_map["09:54"].cyb_pct_str == "（+0.54%）"
    assert vp_map["09:54"].remaining_space_str == "创业板 +10.98%"

    assert vp_map["10:03"].cyb_price_str == "2205.53"
    assert vp_map["10:03"].cyb_pct_str == "（+0.72%）"
    assert vp_map["10:03"].remaining_space_str == "创业板 +10.81%"

    assert vp_map["10:32"].sh_price_str == "3481.41"
    assert vp_map["10:32"].sh_pct_str == "（-0.68%）"
    assert vp_map["10:32"].remaining_space_str == "上证 +3.59%"

    assert vp_map["15:00"].cyb_price_str == "2443.96"
    assert vp_map["15:00"].cyb_pct_str == "（+11.61%）"
    assert vp_map["15:00"].sh_price_str == "3606.49"
    assert vp_map["15:00"].sh_pct_str == "（+3.73%）"
    assert vp_map["15:00"].remaining_space_str == "—"

    # 4. 预测台账命中统计
    st = case_data["ledger_stats"]
    assert st["hit_count"] == 3
    assert st["dir_count"] == 1
    assert st["wrong_count"] == 2
    assert st["pending_count"] == 3
    assert st["win_rate_str"] == "50-60%"


def test_html_and_regex_auditor():
    """验证 HTML 九大章节、色板与第三重铁闸正则回读数字校验"""
    html_str, truth = render_expert_trading_record_html()
    assert truth["truth_audit_passed"] is True
    assert truth["unauthorized_numbers"] == []
    legacy_b1 = "猎鹿人" + "OS"
    legacy_b2 = "依瓦" + "OS"
    assert legacy_b1 not in html_str and legacy_b2 not in html_str
    assert "实战专家交易观点全记录 · 每日报告总结" in html_str

    # 校验中国红·琥珀暖调色板
    for color in ("#b83a29", "#bf0000", "#4a1414", "#2f7a5e", "#f0f7f2", "#d5993a", "#b23a3a", "#faeded", "#fdf6f6", "#fff5f5"):
        assert color in html_str

    # 校验九大章节标题
    required_sections = [
        "一、本月关键节点总览",
        "二、技术分析体系",
        "三、他画的图 7 张 · 已收录原图（含发图时间）",
        "四、11 月预测台账",
        "五、实盘操作链",
        "六、11-27 分时实测验证",
        "七、12 月节点与验证表",
        "八、失误与自我修正",
        "九、数据与方法",
    ]
    for sec in required_sections:
        assert sec in html_str

    # 校验内嵌 SVG 与 Base64 原图
    assert "<svg" in html_str
    assert "data:image/png;base64," in html_str

    # 校验正则拦截未授权幻觉数字
    ok, unauth = RegexNumberAuditor.audit_text_numbers("创业板大涨 +99.99%", {"11.61%"})
    assert ok is False
    assert "+99.99%" in unauth


@pytest.mark.asyncio
async def test_playwright_pdf_export_and_fitz_whitebox_audit():
    """验证 Playwright 导出 14 页 A4 PDF 及 PyMuPDF 白盒验收"""
    task_dir = Path("/mnt/mixplode/hunter-dev/task-expert-trading-record-skill-20261129")
    out_dir = task_dir if task_dir.is_dir() else Path("/tmp")
    html_path = out_dir / "output_expert_trading_record.html"
    pdf_path = out_dir / "output_expert_trading_record.pdf"

    html_str, truth = render_expert_trading_record_html()
    html_path.write_text(html_str, encoding="utf-8")
    rendered_pdf = await render_html_to_a4_pdf(html_str, str(pdf_path))
    assert Path(rendered_pdf).is_file()

    doc = fitz.open(rendered_pdf)
    assert len(doc) == 14, f"Expected 14 pages A4 PDF, got {len(doc)}"

    full_text = ""
    total_images = 0
    for page in doc:
        # 校验 A4 尺寸 594.96pt x 841.92pt (595 x 842)
        assert abs(page.rect.width - 594.96) < 1.0
        assert abs(page.rect.height - 841.92) < 1.0
        full_text += page.get_text("text") + "\n"
        total_images += len(page.get_images(full=True))

    # 7 张收录原图 + 1 张期权收盘持仓截图 = 8 张光栅原图（第 6 章分时图为高清矢量 SVG）
    assert total_images == 8
    legacy_b1 = "猎鹿人" + "OS"
    legacy_b2 = "依瓦" + "OS"
    assert legacy_b1 not in full_text and legacy_b2 not in full_text
    assert "实战专家交易观点全记录 · 每日报告总结" in full_text

    for kw in (
        "1,151",
        "2620.25",
        "-17.8%",
        "+11.61%",
        "265.53%",
        "394.49%",
        "395.72%",
        "2205.53",
        "+10.81%",
        "3481.41",
        "+3.59%",
        "一、本月关键节点总览",
        "二、技术分析体系",
        "三、他画的图 7 张",
        "四、11 月预测台账",
        "五、实盘操作链",
        "六、11-27 分时实测验证",
        "七、12 月节点与验证表",
        "八、失误与自我修正",
        "九、数据与方法",
    ):
        assert kw in full_text, f"Missing keyword in rendered PDF: {kw}"

    bundle = await generate_expert_trading_record_bundle()
    assert bundle["ok"] is True
    assert bundle["truth_audit_passed"] is True
