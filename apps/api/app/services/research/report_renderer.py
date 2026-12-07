# -*- coding: utf-8 -*-
"""研报 HTML 渲染器 · 服务端确定性输出，不调用大模型。

硬约束（方案 8.1、8.2、8.3、9.2）：
  · 自包含单文件：CSS 内联、图片 Base64 内嵌，双击可离线打开；
  · 所有用户 / 模型文本先 HTML 转义；只输出白名单标签，绝不拼接原始 HTML；
  · 缺失数据显示「—」并注明原因，不用 0 或估算值顶替；
  · 所有数字只能来自 item.facts / content_json，渲染器不计算新事实。

视觉 token 与 apps/web/app/lib/hunter-theme.ts 对齐：
  #F7F3EC 底 · #FFFDF9 纸 · #B06A32 主色 · #7C4A22 标题
  #211C18 正文 · #7A6F63 次要 · #D8CDBA 分割线
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

DISCLAIMER = (
    "本报告由猎鹿人（Hunter）根据用户收藏的对话研究内容自动整理生成，"
    "仅供研究记录与个人复盘使用，不构成任何投资建议或收益承诺。"
    "报告中的数据以各条目标注的数据时间为准，可能存在延迟或缺失；据此操作，风险自担。"
)

_RENDERER_VERSION = "research-html-1.1.0"

# 这些来源原本就带图表；收藏时没有图 = 真缺失。
# 普通文字对话没有图是正常的，不能把它算成“原图缺失”。
_ASSET_EXPECTED_KINDS = {"kpred", "debate", "artifact", "upload"}


def _expects_assets(item: dict) -> bool:
    facts = item.get("facts") or {}
    if facts.get("asset_capture") == "missing":
        return True
    return (item.get("source_kind") or "") in _ASSET_EXPECTED_KINDS

_CSS = """
:root{
  --bg:#F7F3EC; --paper:#FFFDF9; --brand:#B06A32; --brand-deep:#7C4A22;
  --ink:#211C18; --ink-2:#4B423A; --muted:#7A6F63; --line:#D8CDBA;
  --up:#A4332B; --down:#3F6B40;
}
*{box-sizing:border-box;}
html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);}
body{
  font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",
              "Noto Sans CJK SC",sans-serif;
  font-size:10.5pt;line-height:1.75;
  -webkit-font-smoothing:antialiased;
}
.page{width:210mm;min-height:297mm;margin:0 auto 12mm;padding:14mm;
  background:var(--paper);box-shadow:0 6px 30px rgba(38,31,25,.08);position:relative;}
h1,h2,h3,h4{font-family:"Songti SC","Source Han Serif SC",Georgia,serif;
  color:var(--brand-deep);line-height:1.35;margin:0 0 .5em;}
h1{font-size:18pt;border-bottom:2px solid var(--brand);padding-bottom:6pt;}
h2{font-size:13pt;margin-top:18pt;}
h3{font-size:11.5pt;margin-top:14pt;}
p{margin:0 0 .7em;}
a{color:var(--brand);text-decoration:none;}
ul,ol{margin:0 0 .8em 1.4em;padding:0;}
li{margin:.2em 0;}
blockquote{margin:.8em 0;padding:.6em .9em;background:#F3EDE3;
  border-left:3px solid var(--brand);color:var(--ink-2);}
code,pre{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:9pt;}
pre{background:#F3EDE3;padding:8pt;border-radius:4px;overflow:auto;white-space:pre-wrap;}
table{border-collapse:collapse;width:100%;margin:.6em 0 1em;font-size:9.5pt;
  break-inside:avoid;}
th,td{border:1px solid var(--line);padding:4pt 6pt;text-align:left;vertical-align:top;}
th{background:#F1E9DD;color:var(--brand-deep);font-weight:600;}
.cover{display:flex;flex-direction:column;justify-content:space-between;}
.cover .eyebrow{color:var(--brand);font-size:9pt;letter-spacing:.24em;
  text-transform:uppercase;font-weight:600;}
.cover h1{font-size:30pt;border:none;margin:14mm 0 4mm;line-height:1.25;}
.cover .subtitle{color:var(--muted);font-size:12pt;}
.cover .meta{margin-top:10mm;color:var(--ink-2);font-size:10pt;}
.cover .meta div{margin:.25em 0;}
.badge{display:inline-block;border:1px solid var(--line);border-radius:999px;
  padding:1pt 8pt;font-size:8.5pt;color:var(--brand-deep);background:#F6EEE7;}
.toc ol{list-style:none;margin:0;padding:0;}
.toc li{padding:4pt 0;border-bottom:1px dashed var(--line);}
.toc .num{display:inline-block;width:5em;color:var(--brand);}
.section{margin-top:10mm;}
.kv{width:100%;}
.stat{display:flex;gap:8pt;flex-wrap:wrap;margin:6pt 0 10pt;}
.stat div{flex:1 1 28%;background:#F6EEE7;border:1px solid var(--line);
  border-radius:6px;padding:6pt 8pt;}
.stat b{display:block;font-size:16pt;color:var(--brand-deep);}
.stat span{font-size:8.5pt;color:var(--muted);}
.item{border:1px solid var(--line);border-radius:6px;padding:10pt 12pt;
  margin:8pt 0;break-inside:avoid;background:#FFFCF6;}
.item .head{display:flex;justify-content:space-between;gap:8pt;flex-wrap:wrap;}
.item .title{font-weight:700;color:var(--ink);}
.item .cite{color:var(--brand);font-weight:700;}
.item .meta{color:var(--muted);font-size:8.5pt;margin-top:2pt;}
.item .excerpt{margin-top:6pt;color:var(--ink-2);}
figure{margin:8pt 0;break-inside:avoid;}
figure img{max-width:100%;height:auto;display:block;border:1px solid var(--line);
  border-radius:4px;}
figcaption{font-size:8.5pt;color:var(--muted);margin-top:3pt;}
.note{font-size:8.5pt;color:var(--muted);}
.missing{color:var(--muted);font-style:italic;}
.factor-table td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;}
.factor-table th.dir,.factor-table td.dir{min-width:86pt;}
.dirbar{display:flex;align-items:center;gap:4pt;}
.dirbar .cap{font-size:7.5pt;color:var(--muted);line-height:1;}
.dirbar .track{position:relative;flex:1;min-width:44pt;height:6pt;
  background:#EFE7DA;border-radius:3pt;}
.dirbar .track i{position:absolute;top:0;height:6pt;border-radius:3pt;}
.dirbar .track b{position:absolute;left:50%;top:-1.5pt;width:1px;height:9pt;
  background:#B9AC97;}
.conflict{background:#FBF1E4;border:1px solid #E4C9A8;border-radius:6px;
  padding:8pt 10pt;margin:8pt 0;}
.conflict h4{margin:0 0 4pt;color:#9B571F;font-family:inherit;font-size:10.5pt;}
.footer{position:absolute;left:14mm;right:14mm;bottom:8mm;border-top:1px solid var(--line);
  padding-top:4pt;font-size:8pt;color:var(--muted);display:flex;
  justify-content:space-between;gap:10pt;}
.watermark{position:fixed;inset:0;display:flex;align-items:center;justify-content:center;
  pointer-events:none;z-index:0;opacity:.06;font-size:56pt;color:var(--brand-deep);
  transform:rotate(-28deg);white-space:nowrap;}
@page{size:A4;margin:0;
  @bottom-center{content:"第 " counter(page) " 页 / 共 " counter(pages) " 页";
    font-size:8pt;color:#7A6F63;}}
@media print{
  html,body{background:#fff;}
  .page{width:auto;min-height:0;margin:0;padding:14mm;box-shadow:none;}
  .page + .page{break-before:page;}
  .watermark{position:fixed;}
  h1,h2,h3,h4{break-after:avoid;}
  table,figure,.item,.conflict{break-inside:avoid;}
  a{color:inherit;text-decoration:none;}
}
@media screen and (max-width:820px){
  .page{width:auto;min-height:0;padding:18px;margin:0 0 12px;}
  .cover h1{font-size:24pt;}
  .stat div{flex:1 1 46%;}
}
"""


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _is_missing(value: Any) -> bool:
    return value is None or value == "" or (isinstance(value, (list, tuple, dict)) and not value)


def _show(value: Any, reason: str = "原报告未提供") -> str:
    """缺失统一显示 —，并附原因。"""
    if _is_missing(value):
        return f'<span class="missing">—（{_esc(reason)}）</span>'
    return _esc(value)


def _as_of_html(facts: dict, fallback: Optional[str] = None) -> str:
    value = facts.get("data_as_of") or fallback
    src = facts.get("data_as_of_source")
    if _is_missing(value):
        return _show(None, "原报告未提供数据时间")
    text = _esc(value)
    if src == "created_at":
        return f'{text}<span class="note">（原报告未提供数据时间，此处为报告生成时间）</span>'
    if src == "html":
        return f'{text}<span class="note">（历史数据为页面解析）</span>'
    return text


def _strip_tags(raw: str) -> str:
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw or "")
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</(p|div|li|tr|h[1-6])>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t ]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def _inline(text: str) -> str:
    """text 必须已经 HTML 转义。只恢复白名单内联标签。"""
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", text)

    def _link(m):
        label, url = m.group(1), m.group(2)
        if re.match(r"^https?://", url, re.IGNORECASE):
            return f'<a href="{url}" rel="noopener noreferrer">{label}</a>'
        return label

    return re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", _link, text)


def md_to_safe_html(text: Optional[str], max_chars: int = 8000) -> str:
    """把 Markdown / 纯文本渲染成安全 HTML。

    先整体转义，再按行做白名单语法；原始 HTML 标签只会显示成文字，
    不会被浏览器执行。用于条目摘录，不用于拼装原始报告页面。
    """
    if not text:
        return '<p class="missing">—（原报告未提供正文）</p>'
    truncated = False
    if len(text) > max_chars:
        text = text[:max_chars]
        truncated = True
    escaped = html.escape(text, quote=False)
    lines = escaped.split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # fenced code
        if stripped.startswith("```"):
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>" + "\n".join(buf) + "</code></pre>")
            continue

        # heading
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            level = min(len(m.group(1)) + 1, 4)
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            i += 1
            continue

        # hr
        if re.fullmatch(r"([-*_])\1{2,}", stripped):
            out.append("<hr/>")
            i += 1
            continue

        # table
        if "|" in stripped and i + 1 < n and re.match(
                r"^\|?[\s:|-]*-{3,}[\s:|-]*\|?$", lines[i + 1].strip()):
            header = _split_row(stripped)
            i += 2
            rows = []
            while i < n and "|" in lines[i]:
                rows.append(_split_row(lines[i].strip()))
                i += 1
            html_tbl = ["<table><thead><tr>"]
            html_tbl += [f"<th>{_inline(c)}</th>" for c in header]
            html_tbl.append("</tr></thead><tbody>")
            for r in rows:
                html_tbl.append("<tr>" + "".join(
                    f"<td>{_inline(c)}</td>" for c in r) + "</tr>")
            html_tbl.append("</tbody></table>")
            out.append("".join(html_tbl))
            continue

        # blockquote
        if stripped.startswith("&gt;"):
            buf = []
            while i < n and lines[i].strip().startswith("&gt;"):
                buf.append(re.sub(r"^&gt;\s?", "", lines[i].strip()))
                i += 1
            out.append("<blockquote>" + "<br/>".join(_inline(x) for x in buf) + "</blockquote>")
            continue

        # unordered list
        if re.match(r"^[-*+]\s+", stripped):
            buf = []
            while i < n and re.match(r"^[-*+]\s+", lines[i].strip()):
                buf.append(re.sub(r"^[-*+]\s+", "", lines[i].strip()))
                i += 1
            out.append("<ul>" + "".join(f"<li>{_inline(x)}</li>" for x in buf) + "</ul>")
            continue

        # ordered list
        if re.match(r"^\d+\.\s+", stripped):
            buf = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                buf.append(re.sub(r"^\d+\.\s+", "", lines[i].strip()))
                i += 1
            out.append("<ol>" + "".join(f"<li>{_inline(x)}</li>" for x in buf) + "</ol>")
            continue

        # paragraph：连续非空、非特殊行合并
        buf = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if not nxt or re.match(r"^(#{1,4}\s|```|[-*+]\s|\d+\.\s|&gt;)", nxt) \
                    or ("|" in nxt and i + 1 < n and re.match(
                        r"^\|?[\s:|-]*-{3,}[\s:|-]*\|?$", lines[i + 1].strip())):
                break
            buf.append(nxt)
            i += 1
        out.append("<p>" + "<br/>".join(_inline(x) for x in buf) + "</p>")

    if truncated:
        out.append('<p class="note">（原报告过长，此处仅摘录前 '
                   f'{max_chars} 字；完整内容见条目快照。）</p>')
    return "\n".join(out)


def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _fmt_num(value: Any, suffix: str = "") -> str:
    if _is_missing(value):
        return _show(None)
    try:
        f = float(value)
        if f == int(f):
            return _esc(f"{int(f)}{suffix}")
        return _esc(f"{f:.2f}{suffix}")
    except (TypeError, ValueError):
        return _esc(value)


def _facts_table(facts: dict) -> str:
    rows = [
        ("标的", facts.get("symbol")),
        ("名称", facts.get("symbol_name")),
        ("市场", facts.get("market")),
        ("评级 / 决策", facts.get("rating") or facts.get("decision")),
        ("综合评分", facts.get("composite_score")),
        ("预期收益", facts.get("expected_return_pct")),
        ("置信度", facts.get("confidence")),
        ("预测天数", facts.get("prediction_days")),
    ]
    cells = []
    for label, value in rows:
        if _is_missing(value):
            shown = _show(None)
        elif label == "标的":
            # 有股票名时，凡出现编码的地方都带上名称，避免只看到 688111。
            name = facts.get("symbol_name")
            shown = (f"{_esc(value)}（{_esc(name)}）"
                     if not _is_missing(name) and str(name) != str(value)
                     else _esc(value))
        elif label == "预期收益":
            shown = _fmt_num(value, "%")
        elif label == "置信度":
            shown = _fmt_num(value)
        elif label == "预测天数":
            shown = _esc(f"{value} 天")
        else:
            shown = _esc(value)
        cells.append(f"<tr><th style='width:28%'>{_esc(label)}</th><td>{shown}</td></tr>")
    cells.append(f"<tr><th>数据时间</th><td>{_as_of_html(facts)}</td></tr>")
    return "<table class='kv'>" + "".join(cells) + "</table>"


def _factor_items(item: dict) -> list[dict]:
    """取因子明细：facts 为主，content_json 补齐权重 / 贡献。

    早期收藏只把 name/score 写进 facts，权重与贡献仍完整保存在
    content_json.factors 里，报告导出时必须把它们补回来。
    """
    facts = item.get("facts") or {}
    cj = item.get("content_json") or {}
    raw_facts = facts.get("factors") if isinstance(facts.get("factors"), list) else []
    raw_cj = cj.get("factors") if isinstance(cj, dict) and isinstance(
        cj.get("factors"), list) else []

    def _name(f: dict) -> Optional[str]:
        name = f.get("name") or f.get("label") or f.get("key")
        return None if _is_missing(name) else str(name)

    def _index(rows: list) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for f in rows:
            if not isinstance(f, dict):
                continue
            name = _name(f)
            if name:
                out[name] = f
        return out

    if not raw_facts and not raw_cj:
        # 历史快照：payload_json 为空、content_json 也没有因子，
        # 但 content_html 里保留了完整因子行，直接按模板结构解析回来。
        return _parse_factors_from_html(item.get("content_html"))

    cj_by_name = _index(raw_cj)
    out = []
    seen: set[str] = set()
    for f in raw_facts:
        if not isinstance(f, dict):
            continue
        name = _name(f)
        if not name:
            continue
        extra = cj_by_name.get(name, {})
        score = f.get("score")
        if _is_missing(score):
            score = extra.get("score")
        weight = f.get("weight")
        if _is_missing(weight):
            weight = extra.get("weight")
        contribution = f.get("contribution")
        if _is_missing(contribution):
            contribution = extra.get("contribution")
        out.append({
            "name": name,
            "score": score,
            "weight": weight,
            "contribution": contribution,
            "direction": f.get("direction") or _direction_of(score),
        })
        seen.add(name)
    for f in raw_cj:
        if not isinstance(f, dict):
            continue
        name = _name(f)
        if not name or name in seen:
            continue
        out.append({
            "name": name,
            "score": f.get("score"),
            "weight": f.get("weight"),
            "contribution": f.get("contribution"),
            "direction": f.get("direction") or _direction_of(f.get("score")),
        })
    return out


_FACTOR_ROW_RE = re.compile(
    r'<div class="factor-row">.*?'
    r'<span class="factor-name">(.*?)</span>.*?'
    r'<span class="factor-score"[^>]*>(.*?)</span>.*?'
    r'<span class="factor-weight">(.*?)</span>.*?'
    r'<span class="factor-contrib"[^>]*>(.*?)</span>',
    re.S,
)


def _parse_factors_from_html(raw_html: Optional[str]) -> list[dict]:
    """从报告 HTML 的因子行里解析 名称/评分/权重/贡献（只读兜底）。

    只解析本系统模板生成的结构化 class，不执行任何 HTML；解析不到就
    返回空，报告里如实显示「—」，不编造数字。
    """
    if not raw_html:
        return []
    out = []
    for name, score, weight, contrib in _FACTOR_ROW_RE.findall(raw_html):
        def _clean(x: str) -> str:
            return html.unescape(re.sub(r"<[^>]+>", "", x or "")).strip()

        name_v = _clean(name)
        if not name_v:
            continue
        score_v = _clean(score)
        weight_v = _clean(weight)
        contrib_v = _clean(contrib)

        def _num(text: str, scale: float = 1.0) -> Optional[float]:
            m = re.search(r"[-+]?\d+(?:\.\d+)?", text or "")
            if not m:
                return None
            try:
                return float(m.group(0)) / scale if scale != 1.0 else float(m.group(0))
            except ValueError:
                return None

        weight_num = _num(weight_v, scale=100.0) if "%" in weight_v else _num(weight_v)
        out.append({
            "name": name_v,
            "score": _num(score_v),
            "weight": weight_num,
            "contribution": _num(contrib_v),
            "direction": _direction_of(_num(score_v)),
        })
    return out


def _direction_of(score: Any) -> Optional[str]:
    try:
        value = float(score)
    except (TypeError, ValueError):
        return None
    if value > 0:
        return "多"
    if value < 0:
        return "空"
    return "中性"


def _signed(value: Any, digits: int = 2, suffix: str = "") -> str:
    """带符号数字；缺失按统一「—（原因）」显示，不补 0。"""
    if _is_missing(value):
        return _show(None)
    try:
        f = float(value)
    except (TypeError, ValueError):
        return _esc(value)
    sign = "+" if f >= 0 else ""
    return _esc(f"{sign}{f:.{digits}f}{suffix}")


def _direction_cell(score: Any, direction: Optional[str]) -> str:
    """方向列：← 空 · 多 → 的横条，方向与颜色只由评分符号决定。"""
    if _is_missing(score):
        return _show(None)
    try:
        value = float(score)
    except (TypeError, ValueError):
        return _esc(direction or score)
    width = min(abs(value) * 50.0, 50.0)
    left = 50.0 if value >= 0 else 50.0 - width
    color = "var(--up)" if value > 0 else "var(--down)" if value < 0 else "var(--muted)"
    label = direction or _direction_of(value) or "中性"
    return (
        '<div class="dirbar">'
        '<span class="cap">空</span>'
        '<span class="track">'
        f'<i style="left:{left:.1f}%;width:{width:.1f}%;background:{color};"></i>'
        '<b></b></span>'
        f'<span class="cap">多</span>'
        f'<span class="cap" style="color:{color};font-weight:600;">{_esc(label)}</span>'
        '</div>'
    )


def _factors_table(item: dict) -> str:
    factors = _factor_items(item)
    if not factors:
        return ""
    rows = []
    for f in factors:
        weight = f.get("weight")
        weight_text = (_fmt_num(round(float(weight) * 100, 1), "%")
                       if not _is_missing(weight) else _show(None))
        rows.append(
            "<tr>"
            f"<td>{_esc(f.get('name'))}</td>"
            f"<td class='dir'>{_direction_cell(f.get('score'), f.get('direction'))}</td>"
            f"<td class='num'>{_signed(f.get('score'), 2)}</td>"
            f"<td class='num'>{weight_text}</td>"
            f"<td class='num'>{_signed(f.get('contribution'), 3)}</td>"
            "</tr>"
        )
    return (
        "<h4>因子明细</h4>"
        "<table class='factor-table'><thead><tr>"
        "<th>因子</th><th class='dir'>方向（← 空　多 →）</th>"
        "<th class='num'>评分</th><th class='num'>权重</th><th class='num'>贡献</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


_DAILY_TABLE_RE = re.compile(r'<table class="daily">.*?<tbody>(.*?)</tbody>', re.S)
_TR_RE = re.compile(r"<tr>(.*?)</tr>", re.S)
_TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)


def _parse_predictions_from_html(raw_html: Optional[str]) -> list[dict]:
    """历史快照没有 payload 时，从报告 HTML 的每日预测表解析回来。"""
    if not raw_html:
        return []
    m = _DAILY_TABLE_RE.search(raw_html)
    if not m:
        return []
    out = []
    for tr in _TR_RE.findall(m.group(1)):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                 for c in _TD_RE.findall(tr)]
        if len(cells) < 5 or not re.match(r"\d{4}-\d{2}-\d{2}", cells[0]):
            continue
        out.append({
            "date": cells[0], "open": cells[1], "high": cells[2],
            "low": cells[3], "close": cells[4],
        })
    return out


def _predictions_table(item: dict) -> str:
    facts = item.get("facts") or {}
    preds = facts.get("predictions")
    if not (isinstance(preds, list) and preds):
        preds = _parse_predictions_from_html(item.get("content_html"))
    if not isinstance(preds, list) or not preds:
        return ""
    cols = ["date", "day", "open", "high", "low", "close"]
    labels = {"date": "日期", "day": "交易日", "open": "开", "high": "高",
              "low": "低", "close": "收"}
    present = [c for c in cols if any(isinstance(p, dict) and c in p for p in preds)]
    if not present:
        return ""
    head = "".join(f"<th>{labels[c]}</th>" for c in present)
    body = []
    for p in preds:
        if not isinstance(p, dict):
            continue
        body.append("<tr>" + "".join(
            f"<td>{_esc(p.get(c)) if not _is_missing(p.get(c)) else _show(None)}</td>"
            for c in present) + "</tr>")
    return ("<h4>预测表</h4><table><thead><tr>" + head + "</tr></thead><tbody>"
            + "".join(body) + "</tbody></table>")


def _asset_figure(asset: dict, cite: Optional[int], idx: int) -> str:
    data_url = asset.get("data_url")
    caption = asset.get("caption") or f"图 {idx}"
    role = asset.get("role") or "other"
    if not data_url:
        return (f'<figure><div class="missing" style="border:1px dashed var(--line);'
                f'padding:18pt;text-align:center;">原图缺失：截图失败或未提供'
                f'（{_esc(role)}）</div>'
                f'<figcaption>{_esc(caption)} · 来源：条目快照'
                f'{f" · [#{cite}]" if cite else ""}</figcaption></figure>')
    return (
        f'<figure><img src="{data_url}" alt="{_esc(caption)}"/>'
        f'<figcaption>{_esc(caption)} · 角色：{_esc(role)}'
        f'{f" · [#{cite}]" if cite else ""}</figcaption></figure>'
    )


def _item_block(item: dict, cite: int, fig_records: list[dict], figures_mode: str = "inline") -> str:
    facts = item.get("facts") or {}
    title = item.get("display_title") or item.get("title") or item.get("original_title") or "未命名条目"
    note = (item.get("user_note") or "").strip()
    content = item.get("content_md")
    if not content and item.get("content_html"):
        content = _strip_tags(item["content_html"])
    parts = [
        '<div class="item">',
        '<div class="head">',
        f'<div class="title">{_esc(title)}</div>',
        f'<div class="cite">[#{cite}]</div>',
        '</div>',
        '<div class="meta">'
        f'来源：{_esc(item.get("source_kind"))}'
        f' · 采集：{_esc(item.get("captured_at") or "—")}'
        f' · 数据时间：{_as_of_html(facts)}'
        f' · 模型：{_esc(item.get("source_model") or "—")}'
        '</div>',
        _facts_table(facts),
        _factors_table(item),
        _predictions_table(item),
    ]
    if note:
        parts.append(f'<div class="note">用户批注：{_esc(note)}</div>')
    parts.append('<div class="excerpt">' + md_to_safe_html(content) + '</div>')
    if not fig_records and _expects_assets(item):
        parts.append('<p class="note">原图缺失：本条收藏未包含图表截图。</p>')
    if figures_mode == "inline":
        for rec in fig_records:
            parts.append(_asset_figure(rec["asset"], cite, rec["fig_num"]))
    else:
        for rec in fig_records:
            parts.append(f'<p class="note">图表：{_esc(rec["caption"])}（见图 {rec["fig_num"]}）</p>')
    parts.append('</div>')
    return "".join(parts)


def _summary_html(items: list[dict], outline: dict, citation_map: dict) -> str:
    stats = outline.get("stats") or {}
    times = sorted(
        str(i.get("data_as_of") or i.get("captured_at") or "")
        for i in items if (i.get("data_as_of") or i.get("captured_at"))
    )
    span = f"{times[0]} 至 {times[-1]}" if times else "—（暂无可用时间）"
    body = [
        "<p>"
        f"本项目共收录 {len(items)} 条研究记录，覆盖 "
        f"{len(stats.get('symbols') or [])} 个标的、{len(stats.get('topics') or [])} 个主题；"
        f"数据时间范围：{_esc(span)}。"
        "</p>",
        "<p>以下为按条目事实自动汇总的要点（数字均可在附录条目中核对）：</p>",
        "<ul>",
    ]
    by_symbol: dict[str, list[dict]] = {}
    no_symbol: list[dict] = []
    for it in items:
        sym = (it.get("symbol") or "").upper()
        if sym:
            by_symbol.setdefault(sym, []).append(it)
        else:
            no_symbol.append(it)
    for sym in sorted(by_symbol):
        group = sorted(by_symbol[sym], key=lambda x: str(x.get("captured_at") or ""))
        latest = group[-1]
        facts = latest.get("facts") or {}
        cite = citation_map.get(str(latest.get("id")))
        name = facts.get("symbol_name") or latest.get("symbol_name") or sym
        score = facts.get("composite_score")
        rating = facts.get("rating") or facts.get("decision")
        pieces = [f"<strong>{_esc(name)}（{_esc(sym)}）</strong>：收录 {len(group)} 条"]
        if not _is_missing(score):
            pieces.append(f"，最新综合评分 {_fmt_num(score)}")
        if not _is_missing(rating):
            pieces.append(f"，评级 {_esc(rating)}")
        pieces.append(f"（[#{cite}]）" if cite else "")
        pieces.append("。")
        body.append("<li>" + "".join(pieces) + "</li>")
    if no_symbol:
        body.append(f"<li>其他研究记录 {len(no_symbol)} 条，详见后续章节。</li>")
    if not by_symbol and not no_symbol:
        body.append("<li>—（本项目暂无可汇总的条目）</li>")
    body.append("</ul>")
    body.append('<p class="note">本摘要由代码按条目事实生成，不含模型推断；'
                "缺失字段显示「—」，未做任何估算。</p>")
    return "".join(body)


def _scope_html(project: dict, items: list[dict], outline: dict) -> str:
    stats = outline.get("stats") or {}
    kinds = stats.get("source_kinds") or {}
    kind_label = {
        "chat_message": "对话", "kpred": "Kronos 预测", "debate": "多专家辩论",
        "artifact": "Artifact", "upload": "上传文件", "manual": "手动",
    }
    kind_text = "、".join(f"{kind_label.get(k, k)} {v} 条" for k, v in sorted(kinds.items()))
    sources = sorted({str(i.get("facts", {}).get("source") or i.get("source_kind"))
                      for i in items})
    models = sorted({str(i.get("source_model")) for i in items if i.get("source_model")})
    times = sorted(str(i.get("data_as_of")) for i in items if i.get("data_as_of"))
    return (
        "<table class='kv'>"
        f"<tr><th style='width:28%'>收录条目</th><td>{len(items)} 条"
        f"{'（' + _esc(kind_text) + '）' if kind_text else ''}</td></tr>"
        f"<tr><th>数据时间</th><td>{_esc(times[0] if times else '—')} 至 "
        f"{_esc(times[-1] if times else '—')}</td></tr>"
        f"<tr><th>数据来源</th><td>{_esc('、'.join(sources) or '—')}</td></tr>"
        f"<tr><th>生成模型</th><td>{_esc('、'.join(models) or '—')}</td></tr>"
        "<tr><th>生成方式</th><td>条目快照 + 代码统计 + 确定性模板；"
        "所有数字可在附录条目中核对。</td></tr>"
        "<tr><th>快照说明</th><td>条目在收藏时冻结，原对话删除后仍可查看与导出。</td></tr>"
        "</table>"
    )


def _risks_html(outline: dict, items: list[dict]) -> str:
    conflicts = outline.get("conflicts") or []
    missing = []
    for it in items:
        facts = it.get("facts") or {}
        if _is_missing(facts.get("data_as_of")):
            missing.append(f"{it.get('title') or it.get('id')}：数据时间缺失")
        if facts.get("data_as_of_source") == "created_at":
            missing.append(f"{it.get('title') or it.get('id')}：数据时间为报告生成时间，原始数据时间缺失")
        if not (it.get("assets") or []) and _expects_assets(it):
            missing.append(f"{it.get('title') or it.get('id')}：原图缺失")
    parts = []
    if conflicts:
        parts.append("<h3>观点变化</h3>")
        for c in conflicts:
            parts.append(f'<div class="conflict"><h4>{_esc(c.get("message"))}</h4><ul>')
            for ch in c.get("changes") or []:
                parts.append(
                    f'<li>{_esc(ch.get("data_as_of") or "—")} · '
                    f'{_esc(ch.get("direction"))} · {_esc(ch.get("title"))}'
                    f' [#{esc_cite(outline, ch.get("item_id"))}]</li>')
            parts.append("</ul></div>")
    else:
        parts.append("<p>本项目内未检测到同一标的的方向变化。</p>")
    parts.append("<h3>数据缺失与限制</h3>")
    if missing:
        parts.append("<ul>" + "".join(f"<li>{_esc(m)}</li>" for m in missing) + "</ul>")
    else:
        parts.append("<p>未发现数据时间或图表缺失。</p>")
    parts.append(
        "<h3>反证与复盘</h3>"
        "<p>报告按时间顺序保留每次判断及其依据，不删除、不改写历史观点；"
        "用户批注原样列在对应条目下，供后续复盘。</p>"
    )
    return "".join(parts)


def esc_cite(outline: dict, item_id: Any) -> str:
    n = (outline.get("citation_map") or {}).get(str(item_id))
    return str(n) if n else "—"


def _appendix_html(project: dict, items: list[dict], outline: dict,
                   stats: dict, generated_at: str,
                   created_at: Optional[str] = None) -> str:
    cmap = outline.get("citation_map") or {}
    rows = []
    for it in sorted(items, key=lambda x: cmap.get(str(x.get("id")), 9999)):
        cite = cmap.get(str(it.get("id")), "—")
        rows.append(
            "<tr>"
            f"<td>[#{_esc(cite)}]</td>"
            f"<td>{_esc(it.get('display_title') or it.get('title') or it.get('original_title'))}</td>"
            f"<td>{_esc(it.get('source_kind'))}</td>"
            f"<td>{_esc(it.get('captured_at') or '—')}</td>"
            f"<td>{_as_of_html(it.get('facts') or {})}</td>"
            "</tr>"
        )
    return (
        "<table><thead><tr><th style='width:12%'>编号</th><th>标题</th>"
        "<th style='width:15%'>来源</th><th style='width:20%'>收藏时间</th>"
        "<th style='width:20%'>数据时间</th></tr></thead><tbody>"
        + "".join(rows) + "</tbody></table>"
        "<h3>生成参数</h3>"
        "<table class='kv'>"
        f"<tr><th style='width:28%'>模板</th><td>{_esc(project.get('default_template'))}</td></tr>"
        f"<tr><th>渲染器版本</th><td>{_esc(_RENDERER_VERSION)}</td></tr>"
        f"<tr><th>报告创建</th><td>{_esc(_fmt_created(created_at))}</td></tr>"
        f"<tr><th>导出时间</th><td>{_esc(generated_at)}</td></tr>"
        f"<tr><th>条目 / 图表</th><td>{len(items)} 条 / {stats.get('assets', 0)} 张</td></tr>"
        f"<tr><th>缺失图表</th><td>{stats.get('missing_assets', 0)} 条</td></tr>"
        "<tr><th>数字校验</th><td>本报告未调用模型生成数字，所有数字取自条目 facts / content_json。"
        "</td></tr>"
        "</table>"
    )


_CST = timezone(timedelta(hours=8))


def _fmt_created(value: Any) -> str:
    """把创建时间按北京时间显示；解析失败原样返回，不编造日期。"""
    if _is_missing(value):
        return "—"
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value).replace("T", " ")[:16]
    if dt.tzinfo is not None:
        dt = dt.astimezone(_CST)
    return dt.strftime("%Y-%m-%d %H:%M") + " CST"


def _scope_code(project: dict, items: list[dict]) -> Optional[str]:
    key = str(project.get("scope_key") or "")
    if key.startswith("symbol:"):
        return key.split(":", 1)[1].strip().upper() or None
    facts_sym = next(
        (str(i.get("symbol") or (i.get("facts") or {}).get("symbol") or "").upper()
         for i in items if i.get("symbol") or (i.get("facts") or {}).get("symbol")),
        "",
    )
    return facts_sym or None


def _scope_symbol_name(project: dict, items: list[dict]) -> Optional[str]:
    code = _scope_code(project, items)
    if not code:
        return None
    for it in items:
        facts = it.get("facts") or {}
        sym = str(it.get("symbol") or facts.get("symbol") or "").upper()
        if sym and sym != code:
            continue
        name = str(facts.get("symbol_name") or it.get("symbol_name") or "").strip()
        if name and name.upper() != code:
            return name
    return None


def _display_title(project: dict, items: list[dict]) -> str:
    """项目名里的股票编码一律补上股票名称。

    历史项目可能只存了 “688111 · 个股研究”，导出时按条目事实补成
    “金山办公(688111) · 个股研究”，不改数据库里的用户可编辑标题。
    """
    title = str(project.get("title") or "").strip() or "研究记录"
    code = _scope_code(project, items)
    name = _scope_symbol_name(project, items)
    if not code or not name or name in title:
        return title
    if code in title:
        return title.replace(code, f"{name}({code})", 1)
    return f"{name}({code}) · {title}"


def _display_scope(project: dict, items: list[dict]) -> str:
    label = str(project.get("scope_label") or project.get("scope_key") or "—")
    code = _scope_code(project, items)
    name = _scope_symbol_name(project, items)
    if not code or not name or name in label:
        return label
    if code in label:
        return label.replace(code, f"{name}({code})", 1)
    return f"{name}({code}) · {label}"


def _footer(project: dict, created_at: Any, items: Optional[list[dict]] = None) -> str:
    return (
        '<div class="footer">'
        f'<span>{_esc(_display_title(project, items or []))} · AI 生成 · 仅供研究记录</span>'
        f'<span>报告创建 {_esc(_fmt_created(created_at))}</span>'
        '</div>'
    )


def render_report_html(payload: dict) -> tuple[str, dict]:
    """渲染自包含研报 HTML。

    payload:
      project, items（含 assets[].data_url）, outline, options, generated_at
    返回 (html, stats)。
    """
    project = payload.get("project") or {}
    items = payload.get("items") or []
    outline = payload.get("outline") or {}
    options = payload.get("options") or {}
    generated_at = payload.get("generated_at") or datetime.now(timezone.utc).isoformat()
    # 报告上展示的是项目创建日期（研究档案从哪天开始），不是本次导出时间；
    # 导出时间只留在附录「生成参数」里供追溯。
    created_at = project.get("created_at") or generated_at
    stats = dict(outline.get("stats") or {})
    stats["items"] = len(items)
    stats["assets"] = sum(len(i.get("assets") or []) for i in items)
    stats["missing_assets"] = sum(
        1 for i in items if not (i.get("assets") or []) and _expects_assets(i)
    )
    stats["renderer_version"] = _RENDERER_VERSION

    by_id = {str(i.get("id")): i for i in items}
    cmap = outline.get("citation_map") or {}
    sections = outline.get("sections") or []
    watermark = (options.get("watermark") or "").strip()

    # ── 封面 ────────────────────────────────────────────────
    times = sorted(str(i.get("data_as_of")) for i in items if i.get("data_as_of"))
    data_span = f"{times[0]} 至 {times[-1]}" if times else "—（原报告未提供数据时间）"
    cover = ""
    if options.get("include_cover", True):
        cover = (
            '<section class="page cover">'
            '<div>'
            '<div class="eyebrow">HUNTER RESEARCH ARCHIVE</div>'
            f'<h1>{_esc(_display_title(project, items))}</h1>'
            '<div class="subtitle">研究记录与图表汇编</div>'
            '<div style="margin-top:8mm"><span class="badge">AI 生成 · 仅供研究记录</span></div>'
            '</div>'
            '<div class="meta">'
            f'<div>收录 {len(items)} 条研究 · {stats.get("assets", 0)} 张图表</div>'
            f'<div>数据截至：{_esc(data_span)}</div>'
            f'<div>报告创建：{_esc(_fmt_created(created_at))} · 由猎鹿人（Hunter）整理</div>'
            f'<div>项目范围：{_esc(_display_scope(project, items))}</div>'
            '</div>'
            f'{_footer(project, created_at, items)}'
            '</section>'
        )

    # ── 目录 ────────────────────────────────────────────────
    toc = ""
    if options.get("include_toc", True):
        lis = []
        for idx, sec in enumerate(sections, 1):
            if sec.get("key") == "figures":
                cnt = sec.get("figure_count", stats.get("assets", 0))
                cnt_str = f" · {cnt} 张图"
            else:
                cnt_str = f" · {len(sec.get('item_ids') or [])} 条"
            lis.append(
                f'<li><span class="num">{_esc(sec.get("title", "").split("、")[0])}</span>'
                f'<a href="#sec-{idx}">{_esc(sec.get("title"))}</a>'
                f'<span class="note">{cnt_str}</span></li>'
            )
        toc = ('<section class="page"><h1>目录</h1><div class="toc"><ol>'
               + "".join(lis) + '</ol></div>'
               f'{_footer(project, created_at, items)}</section>')

    # ── 资产统一编号与映射 ────────────────────────────────────
    figures_mode = options.get("figures_mode", "inline")
    fig_records: list[dict] = []
    fig_no = 0
    item_fig_map: dict[str, list[dict]] = {}
    for it in sorted(items, key=lambda x: cmap.get(str(x.get("id")), 9999)):
        iid = str(it.get("id"))
        cite = cmap.get(iid)
        item_fig_map[iid] = []
        for a in it.get("assets") or []:
            fig_no += 1
            rec = {
                "fig_num": fig_no,
                "asset": a,
                "caption": a.get("caption") or f"图 {fig_no}",
                "role": a.get("role") or "other",
                "cite_no": cite,
                "item_title": it.get("display_title") or it.get("title") or it.get("original_title") or "",
                "item_id": iid,
            }
            fig_records.append(rec)
            item_fig_map[iid].append(rec)

    # ── 图表集章节内容 ────────────────────────────────────────
    if figures_mode == "collection":
        fig_elements = [
            _asset_figure(r["asset"], r["cite_no"], r["fig_num"]) for r in fig_records
        ]
        figures_inner = "".join(fig_elements) if fig_elements else (
            '<p class="missing">—（本项目暂无图表资产；收藏时未提供截图，报告不生成占位图。）</p>'
        )
    else:
        if fig_records:
            rows = []
            for r in fig_records:
                rows.append(
                    "<tr>"
                    f"<td>图 {r['fig_num']}</td>"
                    f"<td>{_esc(r['caption'])}</td>"
                    f"<td>{_esc(r['role'])}</td>"
                    f"<td>{_esc(r['item_title'])}</td>"
                    f"<td>[#{r['cite_no']}]</td>"
                    "</tr>"
                )
            figures_inner = (
                "<table><thead><tr><th style='width:12%'>图号</th><th>图注</th>"
                "<th style='width:16%'>角色</th><th>来源条目</th><th style='width:12%'>引用号</th></tr></thead>"
                f"<tbody>{''.join(rows)}</tbody></table>"
            )
        else:
            figures_inner = '<p class="missing">—（本项目暂无图表资产；收藏时未提供截图，报告不生成占位图。）</p>'

    figures_section = (
        '<section class="page"><h1>图表集</h1>'
        + figures_inner + _footer(project, created_at, items) + '</section>'
    )

    # ── 正文章节（图表集在 outline 里独立成章，目录也会列出）──
    body_sections: list[str] = []
    figures_inserted = False
    for idx, sec in enumerate(sections, 1):
        key = sec.get("key") or ""
        title = sec.get("title") or ""
        ids = [str(x) for x in (sec.get("item_ids") or [])]
        inner = ""
        if key == "summary":
            inner = _summary_html(items, outline, cmap)
        elif key == "scope":
            inner = _scope_html(project, items, outline)
        elif key == "figures":
            figures_inserted = True
            inner = figures_inner
        elif key == "risks":
            inner = _risks_html(outline, items)
        elif key == "appendix":
            inner = _appendix_html(project, items, outline, stats, generated_at,
                                   created_at)
        else:
            blocks = []
            for iid in ids:
                it = by_id.get(iid)
                if not it:
                    continue
                cite = cmap.get(iid, 0)
                blocks.append(_item_block(
                    it, cite, item_fig_map.get(iid, []), figures_mode=figures_mode
                ))
            inner = "".join(blocks) or '<p class="missing">—（本章暂无可用条目）</p>'
        body_sections.append(
            f'<section class="page" id="sec-{idx}"><h1>{_esc(title)}</h1>'
            f'{inner}{_footer(project, created_at, items)}</section>'
        )
    if not figures_inserted:
        body_sections.append(figures_section)

    # ── 免责声明 ────────────────────────────────────────────
    disclaimer = ""
    if options.get("disclaimer", True):
        disclaimer = (
            '<section class="page"><h1>免责声明</h1>'
            f'<p>{_esc(DISCLAIMER)}</p>'
            '<p class="note">本报告为 AI 辅助整理的研究档案，不构成投资建议。'
            '报告中的每条数字均来自条目快照，可在附录条目中核对；'
            '缺失字段统一以「—」标注，未做估算。</p>'
            f'{_footer(project, created_at, items)}</section>'
        )

    watermark_html = f'<div class="watermark">{_esc(watermark)}</div>' if watermark else ""

    doc = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'/>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'/>"
        "<meta name='robots' content='noindex,nofollow'/>"
        f"<title>{_esc(_display_title(project, items))} · 研究记录</title>"
        f"<style>{_CSS}</style></head><body>"
        f"{watermark_html}{cover}{toc}{''.join(body_sections)}{disclaimer}"
        "</body></html>"
    )
    stats["html_bytes"] = len(doc.encode("utf-8"))
    stats["sections"] = len(sections)
    return doc, stats


def write_report_bytes(storage_key: str, data: bytes) -> int:
    """把任意字节写到私有目录，返回字节数。"""
    import os
    from app.services.research.assets import research_root
    root = os.path.abspath(research_root())
    path = os.path.abspath(os.path.join(root, storage_key))
    if not path.startswith(root + os.sep):
        raise ValueError("非法报告路径")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return len(data)


def write_report_file(storage_key: str, html_text: str) -> int:
    """把 HTML 写到私有目录，返回字节数。"""
    return write_report_bytes(storage_key, html_text.encode("utf-8"))


def read_report_file(storage_key: str) -> Optional[bytes]:
    import os
    from app.services.research.assets import research_root
    key = (storage_key or "").replace("\\", "/").lstrip("/")
    if not key or ".." in key.split("/"):
        return None
    root = os.path.abspath(research_root())
    path = os.path.abspath(os.path.join(root, key))
    if not path.startswith(root + os.sep):
        return None
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None
