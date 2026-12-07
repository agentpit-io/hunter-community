# -*- coding: utf-8 -*-
"""研报 Markdown 渲染器 · 与 HTML 研报共用报告数据模型。

方案第四章要求：
  1. 结构化渲染：与 HTML 渲染器使用同一份 payload（project, items, outline, options, generated_at）；
  2. 图片用 data URI 内嵌：单文件 .md 便于独立分发与本地预览；
  3. 表格转义：单元格里的 `|` 换成 `\\|`，换行换成 `<br>`，缺失值统一写 `—`；
  4. 原文摘录降级标题：content_md 里的 `#` 统一降两级（`#` -> `###`），避免打乱研报结构；
  5. 图号与 HTML 统一：共用一套编号规则（图 1 ... 图 N）。
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional

from app.services.research.report_renderer import (
    _display_title,
    _factor_items,
    _fmt_created,
    _parse_predictions_from_html,
)

DISCLAIMER = (
    "本报告由猎鹿人（Hunter）根据用户收藏的对话研究内容自动整理生成，"
    "仅供研究记录与个人复盘使用，不构成任何投资建议或收益承诺。"
    "报告中的数据以各条目标注的数据时间为准，可能存在延迟或缺失；据此操作，风险自担。"
)

_ASSET_EXPECTED_KINDS = {"kpred", "debate", "artifact", "upload"}


def _is_missing(value: Any) -> bool:
    return value is None or value == "" or (isinstance(value, (list, tuple, dict)) and not value)


def _fmt_cell(value: Any, default: str = "—") -> str:
    if _is_missing(value):
        return default
    s = str(value).replace("|", "\\|").replace("\n", "<br>")
    return s.strip()


def _signed_num(value: Any, digits: int) -> str:
    if _is_missing(value):
        return "—"
    try:
        return f"{float(value):+.{digits}f}"
    except (TypeError, ValueError):
        return _fmt_cell(value)


def _weight_pct(value: Any) -> str:
    if _is_missing(value):
        return "—"
    try:
        return f"{round(float(value) * 100, 1):g}%"
    except (TypeError, ValueError):
        return _fmt_cell(value)


def _demote_markdown_headers(md: str, levels: int = 2) -> str:
    """降级 markdown 里的标题（如 `#` -> `###`），剥离有害 HTML。"""
    if not md:
        return ""
    lines = md.splitlines()
    out = []
    prefix = "#" * levels
    for line in lines:
        m = re.match(r"^(#{1,5})\s+(.*)$", line)
        if m:
            hashes, title = m.groups()
            new_hashes = prefix + hashes
            if len(new_hashes) > 6:
                new_hashes = "######"
            out.append(f"{new_hashes} {title}")
        else:
            out.append(line)
    return "\n".join(out)


def _strip_tags(raw: str) -> str:
    if not raw:
        return ""
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</(p|div|li|tr|h[1-6])>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def _expects_assets(item: dict) -> bool:
    facts = item.get("facts") or {}
    if facts.get("asset_capture") == "missing":
        return True
    return (item.get("source_kind") or "") in _ASSET_EXPECTED_KINDS


def render_report_markdown(payload: dict) -> tuple[str, dict]:
    """渲染自包含研报 Markdown。

    返回 (md_text, stats)。
    """
    project = payload.get("project") or {}
    items = payload.get("items") or []
    outline = payload.get("outline") or {}
    options = payload.get("options") or {}
    generated_at = payload.get("generated_at") or datetime.now(timezone.utc).isoformat()
    cmap = outline.get("citation_map") or {}
    sections = outline.get("sections") or []

    # 1. 建立统一图号索引
    # list of (fig_num, asset, item, cite_no)
    fig_records: list[dict] = []
    fig_num = 0
    item_fig_map: dict[str, list[dict]] = {}
    for it in sorted(items, key=lambda x: cmap.get(str(x.get("id")), 9999)):
        iid = str(it.get("id"))
        cite_no = cmap.get(iid)
        item_fig_map[iid] = []
        for a in it.get("assets") or []:
            fig_num += 1
            caption = a.get("caption") or f"图 {fig_num}"
            rec = {
                "fig_num": fig_num,
                "caption": caption,
                "role": a.get("role") or "other",
                "data_url": a.get("data_url") or "",
                "cite_no": cite_no,
                "item_title": it.get("display_title") or it.get("title") or it.get("original_title") or "",
                "item_id": iid,
            }
            fig_records.append(rec)
            item_fig_map[iid].append(rec)

    total_assets = len(fig_records)
    stats = dict(outline.get("stats") or {})
    stats["items"] = len(items)
    stats["assets"] = total_assets
    stats["figure_count"] = total_assets
    stats["missing_assets"] = sum(
        1 for i in items if not (i.get("assets") or []) and _expects_assets(i)
    )

    times = sorted(str(i.get("data_as_of")) for i in items if i.get("data_as_of"))
    data_span = f"{times[0]} 至 {times[-1]}" if times else "—（原报告未提供数据时间）"

    title = _display_title(project, items)
    created_at = project.get("created_at") or generated_at
    lines: list[str] = [
        f"# {title}",
        "",
        f"> 报告创建：{_fmt_created(created_at)}",
        f"> 导出时间：{generated_at}",
        f"> 数据时间：{data_span}",
        f"> 收录 {len(items)} 条研究 · {total_assets} 张图表",
        "> 本报告为 AI 辅助整理的研究档案，不构成投资建议。",
        "",
    ]

    # 目录
    if options.get("include_toc", True):
        lines.append("## 目录")
        lines.append("")
        for sec in sections:
            sec_title = sec.get("title") or ""
            sec_key = sec.get("key") or ""
            if sec_key == "figures":
                count_str = f"（{total_assets} 张图）"
            elif sec.get("item_ids"):
                count_str = f"（{len(sec['item_ids'])} 条）"
            else:
                count_str = ""
            lines.append(f"- {sec_title} {count_str}".rstrip())
        lines.append("")

    by_id = {str(i.get("id")): i for i in items}

    # 各章节渲染
    for sec in sections:
        key = sec.get("key") or ""
        sec_title = sec.get("title") or ""
        lines.append(f"## {sec_title}")
        lines.append("")

        if key == "summary":
            lines.append(f"本项目共收录 {len(items)} 条研究记录，覆盖 {len(stats.get('symbols') or [])} 个标的、{len(stats.get('topics') or [])} 个主题。")
            lines.append(f"数据时间范围：{data_span}。")
            lines.append("")
            lines.append("要点汇总：")
            by_symbol: dict[str, list[dict]] = {}
            for it in items:
                sym = (it.get("symbol") or "").upper()
                if sym:
                    by_symbol.setdefault(sym, []).append(it)
            for sym in sorted(by_symbol):
                group = sorted(by_symbol[sym], key=lambda x: str(x.get("captured_at") or ""))
                latest = group[-1]
                facts = latest.get("facts") or {}
                cno = cmap.get(str(latest.get("id")))
                sname = facts.get("symbol_name") or latest.get("symbol_name") or sym
                sc = facts.get("composite_score")
                rat = facts.get("rating") or facts.get("decision")
                desc = f"- **{sname}（{sym}）**：收录 {len(group)} 条"
                if not _is_missing(sc):
                    desc += f"，最新评分 {sc}"
                if not _is_missing(rat):
                    desc += f"，评级 {rat}"
                if cno:
                    desc += f"（[#{cno}]）"
                lines.append(desc + "。")
            lines.append("")
            lines.append("*本摘要由代码按条目事实生成，不含模型推断；缺失字段显示「—」，未做任何估算。*")
            lines.append("")

        elif key == "scope":
            lines.append("| 项目 | 内容 |")
            lines.append("|---|---|")
            lines.append(f"| 收录条目 | {len(items)} 条 |")
            lines.append(f"| 数据时间 | {_fmt_cell(data_span)} |")
            sources = sorted({str(i.get('facts', {}).get('source') or i.get('source_kind')) for i in items})
            lines.append(f"| 数据来源 | {_fmt_cell('、'.join(sources) or '—')} |")
            models = sorted({str(i.get('source_model')) for i in items if i.get('source_model')})
            lines.append(f"| 生成模型 | {_fmt_cell('、'.join(models) or '—')} |")
            lines.append("| 生成方式 | 条目快照 + 代码统计 + 确定性模板 |")
            lines.append("")

        elif key == "figures":
            if fig_records:
                lines.append("| 图号 | 图注 | 角色 | 来源条目 | 引用号 |")
                lines.append("|---|---|---|---|:---:|")
                for r in fig_records:
                    lines.append(
                        f"| 图 {r['fig_num']} | {_fmt_cell(r['caption'])} | {_fmt_cell(r['role'])} | "
                        f"{_fmt_cell(r['item_title'])} | [#{r['cite_no']}] |"
                    )
            else:
                lines.append("*本项目暂无图表资产；收藏时未提供截图，报告不生成占位图。*")
            lines.append("")

        elif key == "risks":
            conflicts = outline.get("conflicts") or []
            if conflicts:
                lines.append("### 观点变化")
                lines.append("")
                for c in conflicts:
                    lines.append(f"**{c.get('message')}**")
                    for ch in c.get("changes") or []:
                        lines.append(f"- {ch.get('data_as_of') or '—'} · {ch.get('direction')} · {ch.get('title')} [#{cmap.get(str(ch.get('item_id')), '—')}]")
                    lines.append("")
            else:
                lines.append("本项目内未检测到同一标的的方向变化。")
                lines.append("")

            lines.append("### 数据缺失与限制")
            lines.append("")
            missing = []
            for it in items:
                f = it.get("facts") or {}
                it_title = it.get("title") or it.get("id")
                if _is_missing(f.get("data_as_of")):
                    missing.append(f"{it_title}：数据时间缺失")
                if not (it.get("assets") or []) and _expects_assets(it):
                    missing.append(f"{it_title}：原图缺失")
            if missing:
                for m in missing:
                    lines.append(f"- {m}")
            else:
                lines.append("未发现数据时间或图表缺失。")
            lines.append("")

        elif key == "appendix":
            lines.append("| 编号 | 标题 | 来源 | 收藏时间 | 数据时间 |")
            lines.append("|:---:|---|---|---|---|")
            for it in sorted(items, key=lambda x: cmap.get(str(x.get("id")), 9999)):
                cno = cmap.get(str(it.get("id")), "—")
                t = it.get("display_title") or it.get("title") or it.get("original_title") or "—"
                k = it.get("source_kind") or "—"
                cap = it.get("captured_at") or "—"
                as_of = (it.get("facts") or {}).get("data_as_of") or "—"
                lines.append(f"| [#{cno}] | {_fmt_cell(t)} | {_fmt_cell(k)} | {_fmt_cell(cap)} | {_fmt_cell(as_of)} |")
            lines.append("")

        else:
            # 标的 / 主题 / 其它条目章节
            ids = [str(x) for x in (sec.get("item_ids") or [])]
            for iid in ids:
                it = by_id.get(iid)
                if not it:
                    continue
                cno = cmap.get(iid, 0)
                it_title = it.get("display_title") or it.get("title") or it.get("original_title") or "未命名条目"
                lines.append(f"### {it_title} [#{cno}]")
                lines.append("")

                facts = it.get("facts") or {}
                meta_bits = [
                    f"来源：{it.get('source_kind') or '—'}",
                    f"采集时间：{it.get('captured_at') or '—'}",
                    f"数据时间：{facts.get('data_as_of') or '—'}",
                ]
                if it.get("source_model"):
                    meta_bits.append(f"模型：{it['source_model']}")
                lines.append("- " + " · ".join(meta_bits))

                symbol = facts.get("symbol") or it.get("symbol")
                symbol_name = facts.get("symbol_name") or it.get("symbol_name")
                if not _is_missing(symbol):
                    shown_symbol = (f"{symbol_name}（{symbol}）"
                                    if not _is_missing(symbol_name)
                                    and str(symbol_name) != str(symbol)
                                    else str(symbol))
                    lines.append(f"- 标的：{_fmt_cell(shown_symbol)}")
                if not _is_missing(facts.get("rating")):
                    lines.append(f"- 评级：{facts.get('rating')}")
                if not _is_missing(facts.get("composite_score")):
                    lines.append(f"- 综合评分：{facts.get('composite_score')}")
                lines.append("")

                # 因子明细：因子 / 方向 / 评分 / 权重 / 贡献
                factors = _factor_items(it)
                if factors:
                    lines.append("**因子明细**")
                    lines.append("")
                    lines.append("| 因子 | 方向（← 空　多 →） | 评分 | 权重 | 贡献 |")
                    lines.append("|---|:---:|---:|---:|---:|")
                    for f in factors:
                        direction = f.get("direction") or "—"
                        lines.append(
                            f"| {_fmt_cell(f.get('name'))} | {_fmt_cell(direction)} | "
                            f"{_signed_num(f.get('score'), 2)} | "
                            f"{_weight_pct(f.get('weight'))} | "
                            f"{_signed_num(f.get('contribution'), 3)} |"
                        )
                    lines.append("")

                # 预测表（历史快照没 payload 时从 content_html 解析）
                preds = facts.get("predictions")
                if not (isinstance(preds, list) and preds):
                    preds = _parse_predictions_from_html(it.get("content_html"))
                if isinstance(preds, list) and preds:
                    lines.append("| 日期 | 开盘 | 最高 | 最低 | 收盘 |")
                    lines.append("|---|---:|---:|---:|---:|")
                    for p in preds:
                        if isinstance(p, dict):
                            lines.append(f"| {_fmt_cell(p.get('date'))} | {_fmt_cell(p.get('open'))} | {_fmt_cell(p.get('high'))} | {_fmt_cell(p.get('low'))} | {_fmt_cell(p.get('close'))} |")
                    lines.append("")

                # 批注
                user_note = (it.get("user_note") or "").strip()
                if user_note:
                    lines.append(f"> **用户批注**：{user_note}")
                    lines.append("")

                # 正文摘录（降级标题）
                content = it.get("content_md")
                if not content and it.get("content_html"):
                    content = _strip_tags(it["content_html"])
                if content:
                    lines.append(_demote_markdown_headers(content.strip(), levels=2))
                    lines.append("")

                # 条目图表 (inline)
                item_figs = item_fig_map.get(iid) or []
                if item_figs:
                    for f in item_figs:
                        if f["data_url"]:
                            lines.append(f"![图 {f['fig_num']} · {f['caption']}]({f['data_url']})")
                            lines.append(f"*图 {f['fig_num']} · {f['caption']} · [#{f['cite_no']}]*")
                            lines.append("")
                elif _expects_assets(it):
                    lines.append("*原图缺失：本条收藏未包含图表截图。*")
                    lines.append("")

    if options.get("disclaimer", True):
        lines.append("## 免责声明")
        lines.append("")
        lines.append(DISCLAIMER)
        lines.append("")

    md_text = "\n".join(lines)
    stats["md_bytes"] = len(md_text.encode("utf-8"))
    return md_text, stats
