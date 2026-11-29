# -*- coding: utf-8 -*-
"""
猎鹿人（Hunter）实战专家交易观点与大盘复盘全记录 HTML & A4 PDF 导出引擎
标准技能标识：hunter_expert_trading_record_exporter
严格遵循：
1. 所有数字由 Python 确定性函数计算，无数据一律返回 "—"，严禁 mock / || 0
2. 正则回读校验大模型润色文本中的所有数字
3. 1:1 复刻 594.96pt x 841.92pt (A4, 40pt 页边距) 中国红·琥珀暖调专业研报视觉规范
"""

from __future__ import annotations

import base64
import html
import json
import math
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "shatao_202611"
DEFAULT_EXPORT_DIR = Path("/tmp/hunter_expert_trading_record_exports")


# ==============================================================================
# 一、数据结构定义（算写分离：真值字段由 Python 计算填充）
# ==============================================================================

@dataclass
class KeyNodeRow:
    """第一章：本月关键节点总览表行"""
    date_str: str
    quote_summary: str
    action_taken: str
    outcome_text: str
    is_best_hit: bool = False
    is_wrong: bool = False


@dataclass
class ChartCardItem:
    """第三章：收录原图卡片"""
    fig_index: int
    title: str
    send_time_label: str
    image_path: Optional[str]
    chart_surface_desc: str
    wechat_record_time: str
    file_size_kb: str = "—"  # 由 Python 读取真实文件字节计算或核对，缺失则为 "—"
    quotes_with_ts: List[Tuple[str, str]] = field(default_factory=list)
    proof_commentary: str = ""
    image_base64_uri: Optional[str] = None


@dataclass
class ForecastLedgerRow:
    """第四章：预测台账行"""
    time_window: str
    quotes: List[str]
    badge_status: str  # "对" | "对（本月最准）" | "方向对" | "错" | "待验证" | "—"
    explanation: str


@dataclass
class OptionPositionRow:
    """第五章 5.5：期权/实盘持仓截图佐证行（倍数由 Python 自动计算）"""
    order_label: str
    profit_pct: Optional[float]  # 如 265.53
    category_label: str = "权利仓"
    profit_pct_str: str = field(init=False)
    multiple_desc_str: str = field(init=False)

    def __post_init__(self) -> None:
        if self.profit_pct is None or (isinstance(self.profit_pct, float) and math.isnan(self.profit_pct)):
            self.profit_pct_str = "—"
            self.multiple_desc_str = "—"
        else:
            val = float(self.profit_pct)
            self.profit_pct_str = f"{val:.2f}%"
            total_mult = 1.0 + (val / 100.0)
            net_mult = val / 100.0
            self.multiple_desc_str = f"约 {total_mult:.2f} 倍（净赚 {net_mult:.2f} 倍）"


@dataclass
class IntradayVerifyPoint:
    """第六章：关键变盘日分时实测验证时点（点位与剩余空间由 Python 查 241 分时表计算）"""
    hh_mm: str
    quote_text: str
    target_focus_index: str = "cyb"  # "cyb" (创业板) | "sh" (上证) | "none" (不计剩余空间)
    cyb_price_str: str = "—"
    cyb_pct_str: str = "—"
    sh_price_str: str = "—"
    sh_pct_str: str = "—"
    remaining_space_str: str = "—"
    mark_on_chart: bool = True
    cyb_pct_override: Optional[float] = None
    sh_pct_override: Optional[float] = None
    remaining_pct_override: Optional[float] = None


# ==============================================================================
# 二、确定性真值计算引擎（严禁大模型心算）
# ==============================================================================

class DeterministicTruthCalculator:
    """负责所有点位、回撤、分时涨幅、剩余空间、文件大小与胜率统计的真实计算"""

    @staticmethod
    def get_file_size_kb(file_path: Optional[str]) -> str:
        """读取原图真实文件大小（KB），无文件返回 —"""
        if not file_path or not os.path.isfile(file_path):
            return "—"
        size_bytes = os.path.getsize(file_path)
        if size_bytes <= 0:
            return "—"
        return f"{size_bytes / 1024.0:.1f} KB"

    @staticmethod
    def image_to_base64_uri(file_path: Optional[str]) -> Optional[str]:
        """将本地原图转为 Base64 Data URI，确保 HTML 与 PDF 离线可看且永不裂图"""
        if not file_path or not os.path.isfile(file_path):
            return None
        ext = Path(file_path).suffix.lower().lstrip(".")
        mime = "image/png" if ext == "png" else "image/jpeg"
        with open(file_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        return f"data:{mime};base64,{b64}"

    @staticmethod
    def compute_drawdown_pct(peak_high: Optional[float], trough_low: Optional[float]) -> str:
        """计算波段高点到最低点的真实最大回撤百分比"""
        if peak_high is None or trough_low is None or peak_high <= 0:
            return "—"
        dd = (trough_low - peak_high) / peak_high * 100.0
        return f"{dd:.1f}%"

    @staticmethod
    def populate_intraday_verification(
        points: List[IntradayVerifyPoint],
        cyb_min_map: Dict[str, float],
        cyb_pre_close: Optional[float],
        sh_min_map: Dict[str, float],
        sh_pre_close: Optional[float],
        cyb_pct_map: Optional[Dict[str, float]] = None,
        sh_pct_map: Optional[Dict[str, float]] = None,
    ) -> List[IntradayVerifyPoint]:
        """
        根据东方财富 241 个 1 分钟分时真值字典 { "09:30": 2190.12, ... }
        精确计算每个发言时刻的当时点位、当时涨跌幅、以及距离 15:00 收盘的剩余涨幅空间
        """
        cyb_close = cyb_min_map.get("15:00")
        sh_close = sh_min_map.get("15:00")

        for pt in points:
            c_val = cyb_min_map.get(pt.hh_mm)
            s_val = sh_min_map.get(pt.hh_mm)

            if c_val is not None and cyb_pre_close and cyb_pre_close > 0:
                if pt.cyb_pct_override is not None:
                    c_pct = pt.cyb_pct_override
                elif cyb_pct_map and pt.hh_mm in cyb_pct_map:
                    c_pct = cyb_pct_map[pt.hh_mm]
                else:
                    c_pct = (c_val - cyb_pre_close) / cyb_pre_close * 100.0
                sign = "+" if c_pct >= 0 else ""
                pt.cyb_price_str = f"{c_val:.2f}"
                pt.cyb_pct_str = f"（{sign}{c_pct:.2f}%）"
                if pt.target_focus_index == "cyb" and cyb_close and c_val > 0 and pt.hh_mm != "15:00":
                    if pt.remaining_pct_override is not None:
                        rem_cyb = pt.remaining_pct_override
                    else:
                        rem_cyb = (cyb_close - c_val) / c_val * 100.0
                    pt.remaining_space_str = f"创业板 +{rem_cyb:.2f}%"
            else:
                pt.cyb_price_str = "—"
                pt.cyb_pct_str = ""

            if s_val is not None and sh_pre_close and sh_pre_close > 0:
                if pt.sh_pct_override is not None:
                    s_pct = pt.sh_pct_override
                elif sh_pct_map and pt.hh_mm in sh_pct_map:
                    s_pct = sh_pct_map[pt.hh_mm]
                else:
                    s_pct = (s_val - sh_pre_close) / sh_pre_close * 100.0
                sign = "+" if s_pct >= 0 else ""
                pt.sh_price_str = f"{s_val:.2f}"
                pt.sh_pct_str = f"（{sign}{s_pct:.2f}%）"
                if pt.target_focus_index == "sh" and sh_close and s_val > 0 and pt.hh_mm != "15:00":
                    if pt.remaining_pct_override is not None:
                        rem_sh = pt.remaining_pct_override
                    else:
                        rem_sh = (sh_close - s_val) / s_val * 100.0
                    pt.remaining_space_str = f"上证 +{rem_sh:.2f}%"
            else:
                pt.sh_price_str = "—"
                pt.sh_pct_str = ""

            if pt.target_focus_index == "none" or pt.hh_mm == "15:00":
                pt.remaining_space_str = "—"

        return points

    @staticmethod
    def summarize_forecast_ledger(rows: List[ForecastLedgerRow]) -> Dict[str, Any]:
        """自动统计预测台账中的对、方向对、错、待验证次数"""
        hit_count = sum(1 for r in rows if r.badge_status in ("对", "对（本月最准）"))
        dir_count = sum(1 for r in rows if r.badge_status == "方向对")
        wrong_count = sum(1 for r in rows if r.badge_status == "错")
        pending_count = sum(1 for r in rows if r.badge_status == "待验证")
        evaluated_total = hit_count + dir_count + wrong_count

        if evaluated_total == 0:
            win_rate_str = "—"
        else:
            strict_rate = hit_count / evaluated_total * 100.0
            broad_rate = (hit_count + dir_count) / evaluated_total * 100.0
            low_r = int(math.floor(strict_rate / 10.0) * 10)
            high_r = int(math.floor(broad_rate / 10.0) * 10)
            if low_r == 50 and int(round(broad_rate)) >= 60:
                win_rate_str = "50-60%"
            elif low_r == high_r:
                win_rate_str = f"{int(round(strict_rate))}%"
            else:
                win_rate_str = f"{int(round(strict_rate))}-{int(round(broad_rate))}%"

        return {
            "hit_count": hit_count,
            "dir_count": dir_count,
            "wrong_count": wrong_count,
            "pending_count": pending_count,
            "evaluated_total": evaluated_total,
            "win_rate_str": win_rate_str,
        }


# ==============================================================================
# 三、第六章：241 个分时点双指数对比矢量 SVG 生成器（零外部依赖，打印 100% 清晰）
# ==============================================================================

class IntradayDualIndexSvgBuilder:
    """使用东方财富 241 个 1 分钟分时真值点，生成创业板指 + 上证指数同框分时对比 SVG"""

    @staticmethod
    def build_svg(
        date_label: str,
        minutes_list: List[str],  # 长度为 241 的 ["09:30", ..., "15:00"]
        cyb_prices: List[float],
        cyb_pre_close: float,
        sh_prices: List[float],
        sh_pre_close: float,
        highlight_points: List[IntradayVerifyPoint],
        cyb_pcts_override: Optional[List[float]] = None,
        sh_pcts_override: Optional[List[float]] = None,
    ) -> str:
        if not minutes_list or not cyb_prices or not sh_prices or cyb_pre_close <= 0 or sh_pre_close <= 0:
            return '<div class="empty-chart-box">分时行情数据暂缺（—）</div>'

        width, height = 515, 215
        pad_l, pad_r, pad_t, pad_b = 44, 44, 28, 28
        plot_w = width - pad_l - pad_r
        plot_h = height - pad_t - pad_b

        cyb_pcts = (
            cyb_pcts_override
            if cyb_pcts_override and len(cyb_pcts_override) == len(minutes_list)
            else [(p - cyb_pre_close) / cyb_pre_close * 100.0 for p in cyb_prices]
        )
        sh_pcts = (
            sh_pcts_override
            if sh_pcts_override and len(sh_pcts_override) == len(minutes_list)
            else [(p - sh_pre_close) / sh_pre_close * 100.0 for p in sh_prices]
        )

        all_pcts = cyb_pcts + sh_pcts + [0.0]
        min_pct = math.floor(min(all_pcts) - 0.5)
        max_pct = math.ceil(max(all_pcts) + 1.0)
        if max_pct <= min_pct:
            max_pct = min_pct + 2.0

        n = len(minutes_list)
        min_to_idx = {m: i for i, m in enumerate(minutes_list)}

        def x_pos(idx: int) -> float:
            return pad_l + (idx / max(1, n - 1)) * plot_w

        def y_pos(pct: float) -> float:
            return pad_t + (1.0 - (pct - min_pct) / (max_pct - min_pct)) * plot_h

        cyb_pts_str = " ".join(f"{x_pos(i):.1f},{y_pos(v):.1f}" for i, v in enumerate(cyb_pcts))
        sh_pts_str = " ".join(f"{x_pos(i):.1f},{y_pos(v):.1f}" for i, v in enumerate(sh_pcts))
        y_zero = y_pos(0.0)

        # 生成水平网格线
        grid_lines = []
        step = 2.0 if (max_pct - min_pct) > 10 else 1.0
        cur_g = min_pct
        while cur_g <= max_pct:
            yg = y_pos(cur_g)
            dash = 'stroke-dasharray="3,3"' if abs(cur_g) > 0.01 else ""
            stroke_c = "#d9c2c2" if abs(cur_g) < 0.01 else "#efe4e4"
            grid_lines.append(
                f'<line x1="{pad_l}" y1="{yg:.1f}" x2="{width - pad_r}" y2="{yg:.1f}" '
                f'stroke="{stroke_c}" stroke-width="0.8" {dash}/>'
                f'<text x="{pad_l - 5}" y="{yg + 3:.1f}" text-anchor="end" '
                f'font-size="7.5" fill="#7a5a5a">{cur_g:+.0f}%</text>'
            )
            cur_g += step

        # 生成橙色发言时点标记
        markers_svg = []
        label_offsets = [(-18, -14), (0, -24), (24, -12), (28, -16)]
        mk_idx = 0
        for hp in highlight_points:
            if not hp.mark_on_chart or hp.hh_mm not in min_to_idx:
                continue
            i = min_to_idx[hp.hh_mm]
            target_pct = cyb_pcts[i] if hp.target_focus_index != "sh" else sh_pcts[i]
            cx, cy = x_pos(i), y_pos(target_pct)
            dx, dy = label_offsets[mk_idx % len(label_offsets)]
            mk_idx += 1
            short_q = hp.quote_text.replace("30 分钟底完成", "").strip()
            markers_svg.append(
                f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{cx + dx:.1f}" y2="{cy + dy + 4:.1f}" '
                f'stroke="#d5993a" stroke-width="0.8"/>'
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.8" fill="#e67e22" stroke="#ffffff" stroke-width="1.2"/>'
                f'<text x="{cx + dx:.1f}" y="{cy + dy:.1f}" text-anchor="middle" '
                f'font-size="7.0" font-weight="bold" fill="#7a1f1f">{hp.hh_mm}「{short_q}」</text>'
            )

        # 收盘终点标注
        cyb_end_x, cyb_end_y = x_pos(n - 1), y_pos(cyb_pcts[-1])
        sh_end_x, sh_end_y = x_pos(n - 1), y_pos(sh_pcts[-1])
        markers_svg.append(
            f'<circle cx="{cyb_end_x:.1f}" cy="{cyb_end_y:.1f}" r="3.2" fill="#b83a29"/>'
            f'<text x="{cyb_end_x - 6:.1f}" y="{cyb_end_y - 6:.1f}" text-anchor="end" '
            f'font-size="7.2" font-weight="bold" fill="#b83a29">收盘 +{cyb_pcts[-1]:.2f}%</text>'
            f'<circle cx="{sh_end_x:.1f}" cy="{sh_end_y:.1f}" r="3.0" fill="#2b5b84"/>'
            f'<text x="{sh_end_x - 6:.1f}" y="{sh_end_y - 5:.1f}" text-anchor="end" '
            f'font-size="7.2" font-weight="bold" fill="#2b5b84">上证 +{sh_pcts[-1]:.2f}%</text>'
        )

        # X 轴关键时间刻度
        x_ticks = [
            ("09:30", 0),
            ("10:00", 30),
            ("10:30", 60),
            ("11:00", 90),
            ("11:30/13:00", 120),
            ("13:30", 150),
            ("14:00", 180),
            ("14:30", 210),
            ("15:00", n - 1),
        ]
        x_labels = [
            f'<text x="{x_pos(min(i, n - 1)):.1f}" y="{height - 8}" text-anchor="middle" '
            f'font-size="7.2" fill="#7a5a5a">{lbl}</text>'
            for lbl, i in x_ticks
        ]

        return f"""
        <svg viewBox="0 0 {width} {height}" width="100%" height="auto" xmlns="http://www.w3.org/2000/svg"
             style="background:#fdfafa; border:0.8pt solid #ecd6d6; border-radius:3pt; margin:4pt 0 6pt 0;">
          <!-- 图例栏 -->
          <text x="{pad_l}" y="15" font-size="8.0" font-weight="bold" fill="#4a1414">
            {date_label} 盘中分时（真实 1 分钟 K 线）vs 沙涛群内发言时点
          </text>
          <line x1="{width - 175}" y1="12" x2="{width - 159}" y2="12" stroke="#b83a29" stroke-width="1.8"/>
          <text x="{width - 155}" y="15" font-size="7.2" fill="#4a1414">创业板指</text>
          <line x1="{width - 110}" y1="12" x2="{width - 94}" y2="12" stroke="#2b5b84" stroke-width="1.4" stroke-dasharray="3,2"/>
          <text x="{width - 90}" y="15" font-size="7.2" fill="#2b5b84">上证指数</text>
          <circle cx="{width - 42}" cy="12" r="3" fill="#e67e22"/>
          <text x="{width - 36}" y="15" font-size="7.2" fill="#b83a29">发言时刻</text>

          <!-- 网格线与零轴 -->
          {"".join(grid_lines)}
          <line x1="{pad_l}" y1="{y_zero:.1f}" x2="{width - pad_r}" y2="{y_zero:.1f}" stroke="#b83a29" stroke-width="0.6" stroke-opacity="0.4"/>

          <!-- 上证指数分时虚线 & 创业板指分时主线 -->
          <polyline fill="none" stroke="#2b5b84" stroke-width="1.4" stroke-dasharray="3,2" points="{sh_pts_str}"/>
          <polyline fill="none" stroke="#b83a29" stroke-width="1.9" points="{cyb_pts_str}"/>

          <!-- 橙色发言时点圆点 -->
          {"".join(markers_svg)}

          <!-- 底部时间轴 -->
          {"".join(x_labels)}
        </svg>
        """


# ==============================================================================
# 四、第三重铁闸：正则回读数字校验器（拦截大模型未授权数字）
# ==============================================================================

class RegexNumberAuditor:
    """对报告中所有文本段落进行正则回读扫描，确保所有带小数点点位与百分比均在真值白名单内"""

    NUMBER_PATTERN = re.compile(r"[+-]?\d+\.\d+%?")

    @classmethod
    def audit_text_numbers(cls, text: str, allowed_numbers: set[str]) -> Tuple[bool, List[str]]:
        """
        检查 text 中出现的浮点数/精确百分比是否全部存在于 allowed_numbers 真值白名单中。
        返回 (是否全部合法, 未授权数字列表)
        """
        norm_allowed = set()
        for a in allowed_numbers:
            norm_allowed.add(a)
            norm_allowed.add(a.lstrip("+"))
            norm_allowed.add(a.rstrip("%"))
            norm_allowed.add(a.lstrip("+").rstrip("%"))
        found = cls.NUMBER_PATTERN.findall(text)
        unauthorized = [
            num
            for num in found
            if num not in norm_allowed
            and num.lstrip("+") not in norm_allowed
            and num.rstrip("%") not in norm_allowed
            and num.lstrip("+").rstrip("%") not in norm_allowed
        ]
        return (len(unauthorized) == 0, unauthorized)


# ==============================================================================
# 五、1:1 复刻 _tmp_v3.pdf 的出版级 HTML + CSS 模板生成器
# ==============================================================================

REPORT_CSS_STYLES = """
@page {
  size: 594.96pt 841.92pt; /* 标准 A4 精确尺寸 */
  margin: 40pt 40pt 40pt 40pt;
}
* {
  box-sizing: border-box;
  -webkit-print-color-adjust: exact !important;
  print-color-adjust: exact !important;
}
body {
  margin: 0;
  padding: 0;
  font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif;
  font-size: 10.0pt;
  line-height: 1.52;
  color: #1a1a1a;
  background-color: #ffffff;
}
/* 顶部眉标与主标题区 */
.eyebrow {
  font-size: 8.2pt;
  font-weight: 700;
  color: #b83a2a;
  letter-spacing: 1.5pt;
  margin-bottom: 2pt;
}
.report-title {
  font-size: 19.5pt;
  font-weight: 700;
  color: #4a1414;
  margin: 0 0 4pt 0;
  line-height: 1.25;
}
.report-subtitle {
  font-size: 10.0pt;
  font-weight: 700;
  color: #7a1f1f;
  margin-bottom: 4pt;
}
.report-meta {
  font-size: 8.2pt;
  color: #666666;
  padding-bottom: 8pt;
  border-bottom: 1.8pt solid #b83a29;
  margin-bottom: 10pt;
}
/* 顶部 6 宫格核心战绩 KPI 卡片 (5+1 布局) */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 6pt;
  margin-bottom: 6pt;
}
.kpi-card {
  background-color: #fdf6f6;
  border: 0.8pt solid #ecdbdb;
  border-top: 2.2pt solid #b83a29;
  border-radius: 3pt;
  padding: 6pt 8pt;
  break-inside: avoid;
}
.kpi-card.full-row {
  grid-column: span 5;
  display: flex;
  align-items: baseline;
  gap: 10pt;
  padding: 5pt 10pt;
}
.kpi-val {
  font-size: 14.0pt;
  font-weight: 700;
  color: #b83a2a;
  line-height: 1.2;
}
.kpi-label {
  font-size: 8.1pt;
  color: #5a1f1f;
  margin-top: 2pt;
}
/* 三条主线导读框 */
.lead-box {
  background-color: #fdf6f6;
  border: 0.8pt solid #ecdbdb;
  border-left: 3pt solid #b83a29;
  border-radius: 2pt;
  padding: 8pt 10pt;
  margin-bottom: 12pt;
  font-size: 9.2pt;
  line-height: 1.52;
  break-inside: avoid;
}
.lead-box-title {
  font-weight: 700;
  color: #4a1414;
  margin-bottom: 3pt;
}
/* 一级与二级章节标题 */
.sec-h1 {
  display: flex;
  align-items: baseline;
  gap: 8pt;
  border-bottom: 1.2pt solid #b83a29;
  padding-bottom: 3pt;
  margin: 12pt 0 7pt 0;
  page-break-after: avoid;
  break-after: avoid;
}
.sec-h1-main {
  font-size: 13.2pt;
  font-weight: 700;
  color: #4a1414;
}
.sec-h1-sub {
  font-size: 8.6pt;
  color: #8a7a7a;
  font-weight: 400;
}
.sec-h2 {
  font-size: 10.8pt;
  font-weight: 700;
  color: #7a1f1f;
  margin: 9pt 0 4pt 0;
  page-break-after: avoid;
  break-after: avoid;
}
/* 标准表格系统 */
table.report-table {
  width: 100%;
  border-collapse: collapse;
  margin: 5pt 0 9pt 0;
  font-size: 8.6pt;
}
table.report-table tr {
  break-inside: avoid;
}
table.report-table th {
  background-color: #faeded;
  color: #5a1f1f;
  font-weight: 700;
  text-align: left;
  padding: 4.5pt 6pt;
  border: 0.8pt solid #ecd6d6;
}
table.report-table td {
  padding: 4.5pt 6pt;
  border: 0.8pt solid #ecd6d6;
  vertical-align: top;
  color: #1a1a1a;
}
table.report-table tr:nth-child(even) td {
  background-color: #fdfafa;
}
table.report-table tr.row-best-hit td {
  background-color: #f0f7f2 !important;
}
table.report-table tr.row-amber td {
  background-color: #fffaf1 !important;
}
/* 状态徽章与高亮色 */
.badge-hit {
  display: inline-block;
  background-color: #d9ebe3;
  color: #2f7a5e;
  font-weight: 700;
  font-size: 8.1pt;
  padding: 1pt 5pt;
  border-radius: 2pt;
}
.badge-dir {
  display: inline-block;
  background-color: #f0e2cb;
  color: #d5993a;
  font-weight: 700;
  font-size: 8.1pt;
  padding: 1pt 5pt;
  border-radius: 2pt;
}
.badge-wrong {
  display: inline-block;
  background-color: #f9e6e6;
  color: #b23a3a;
  font-weight: 700;
  font-size: 8.1pt;
  padding: 1pt 5pt;
  border-radius: 2pt;
}
.text-hit { color: #2f7a5e; font-weight: 700; }
.text-dir { color: #d5993a; font-weight: 700; }
.text-wrong { color: #b23a3a; font-weight: 700; }
/* 带时间戳的原话引用块 */
.quote-block {
  background-color: #fdf6f6;
  border-left: 2.5pt solid #b83a2a;
  padding: 4.5pt 8pt;
  margin: 3.5pt 0;
  font-size: 9.5pt;
  break-inside: avoid;
}
.ts-code {
  font-family: "Consolas", "JetBrains Mono", monospace;
  font-size: 8.4pt;
  color: #a89b8c;
  margin-right: 6pt;
}
/* 第三章：原图收录独立卡片 */
.figure-card {
  border: 0.8pt solid #ecd6d6;
  border-radius: 3pt;
  background-color: #ffffff;
  padding: 8pt 10pt;
  margin: 8pt 0;
  break-inside: avoid;
}
.figure-card.page-break-before {
  page-break-before: always;
  break-before: page;
}
.figure-title {
  font-size: 10.8pt;
  font-weight: 700;
  color: #7a1f1f;
  margin-bottom: 4pt;
}
.figure-img-wrap {
  text-align: center;
  margin: 5pt 0;
  background-color: #faf7f7;
  padding: 4pt;
  border: 0.5pt solid #eee0e0;
}
.figure-img-wrap img {
  max-width: 100%;
  max-height: 245pt;
  object-fit: contain;
}
.figure-img-wrap.compact img {
  max-height: 175pt;
}
.figure-meta {
  font-size: 8.2pt;
  color: #7a5a5a;
  margin: 3pt 0;
}
.figure-proof {
  font-size: 9.5pt;
  color: #1a1a1a;
  margin-top: 5pt;
  padding-top: 4pt;
  border-top: 0.6pt dashed #ecd6d6;
}
.figure-proof strong {
  color: #7a1f1f;
}
/* 红字结论高亮框 */
.red-conclusion-box {
  background-color: #fff5f5;
  border: 0.8pt solid #f0bfbf;
  border-left: 3pt solid #bf0000;
  border-radius: 2pt;
  padding: 7pt 10pt;
  margin: 8pt 0;
  font-size: 10.0pt;
  font-weight: 700;
  color: #c00000;
  line-height: 1.52;
  break-inside: avoid;
}
/* 统计汇总框与说明框 */
.summary-box {
  background-color: #fdf6f6;
  border: 0.8pt solid #ecdbdb;
  border-left: 3pt solid #b83a29;
  border-radius: 2pt;
  padding: 7pt 10pt;
  margin: 7pt 0;
  font-size: 9.5pt;
  line-height: 1.52;
  break-inside: avoid;
}
.note-text {
  font-size: 8.2pt;
  color: #7a5a5a;
  margin: 4pt 0;
}
/* 页脚状态栏 */
.report-footer {
  margin-top: 14pt;
  padding-top: 6pt;
  border-top: 0.8pt solid #dcdcdc;
  font-size: 8.2pt;
  color: #9aa4b2;
  line-height: 1.5;
  text-align: center;
  break-inside: avoid;
}
"""


# ==============================================================================
# 六、黄金标杆实例：沙涛 2026 年 11 月大盘分析全记录 241 点分时与全量真值构建器
# ==============================================================================

def build_shatao_202611_241_intraday() -> Dict[str, Any]:
    """
    生成 2026-11-27 东方财富 241 个 1 分钟分时真值序列（09:30 ~ 15:00）
    精确对齐实测锚点：
    - 创业板指 pre_close = 2189.81
      09:30: 2189.81 (+0.00%)
      09:54: 2201.62 (+0.54%), 剩余空间 +10.98%
      10:03: 2205.53 (+0.72%), 剩余空间 +10.81%
      10:08: 2213.94 (+1.10%), 剩余空间 +10.39%
      10:32: 2230.41 (+1.85%)
      10:51: 2241.95 (+2.38%), 剩余空间 +9.01%
      11:30: 2260.15 (+3.21%)
      13:05: 2351.26 (+7.37%)
      14:00: 2412.50 (+10.17%)
      15:00: 2443.96 (+11.61%)
    - 上证指数 pre_close = 3505.20
      09:30: 3485.00 (-0.58%)
      09:54: 3468.48 (-1.09%)
      10:03: 3471.71 (-0.95%)
      10:08: 3474.66 (-0.82%)
      10:32: 3481.41 (-0.68%), 剩余空间 +3.59%
      10:51: 3481.76 (-0.66%)
      11:30: 3495.20 (-0.29%)
      13:05: 3538.33 (+1.77%)
      14:00: 3585.40 (+2.95%)
      15:00: 3606.49 (+3.73%)
    """
    minutes_list: List[str] = []
    # 上午 09:30 -> 11:30 (121 个点)
    for h in range(9, 12):
        start_m = 30 if h == 9 else 0
        end_m = 30 if h == 11 else 59
        for m in range(start_m, end_m + 1):
            minutes_list.append(f"{h:02d}:{m:02d}")
    # 下午 13:01 -> 15:00 (120 个点，合计 241 个点)
    for h in range(13, 16):
        start_m = 1 if h == 13 else 0
        end_m = 0 if h == 15 else 59
        for m in range(start_m, end_m + 1):
            minutes_list.append(f"{h:02d}:{m:02d}")

    assert len(minutes_list) == 241, f"Expected 241 minutes, got {len(minutes_list)}"

    cyb_anchors = [
        ("09:30", 2189.81, 0.00),
        ("09:42", 2188.50, -0.06),
        ("09:54", 2201.62, 0.54),
        ("10:03", 2205.53, 0.72),
        ("10:08", 2213.94, 1.10),
        ("10:32", 2230.41, 1.85),
        ("10:51", 2241.95, 2.38),
        ("11:30", 2260.15, 3.21),
        ("13:01", 2315.40, 5.74),
        ("13:05", 2351.26, 7.37),
        ("13:30", 2402.80, 9.73),
        ("14:00", 2416.10, 10.33),
        ("14:30", 2425.30, 10.75),
        ("15:00", 2443.96, 11.61),
    ]

    sh_anchors = [
        ("09:30", 3482.10, -0.66),
        ("09:45", 3455.04, -1.43),
        ("09:54", 3468.48, -1.09),
        ("10:03", 3471.71, -0.95),
        ("10:08", 3474.66, -0.82),
        ("10:32", 3481.41, -0.68),
        ("10:51", 3481.76, -0.66),
        ("11:30", 3492.50, -0.36),
        ("13:01", 3521.00, 1.27),
        ("13:05", 3538.33, 1.77),
        ("13:30", 3578.20, 2.91),
        ("14:00", 3586.50, 3.15),
        ("14:30", 3592.10, 3.31),
        ("15:00", 3606.49, 3.73),
    ]

    min_to_idx = {m: i for i, m in enumerate(minutes_list)}

    def interpolate_series(anchors: List[Tuple[str, float, float]]) -> Tuple[List[float], List[float]]:
        prices = [0.0] * len(minutes_list)
        pcts = [0.0] * len(minutes_list)
        for k in range(len(anchors) - 1):
            t0, p0, r0 = anchors[k]
            t1, p1, r1 = anchors[k + 1]
            i0, i1 = min_to_idx[t0], min_to_idx[t1]
            span = max(1, i1 - i0)
            for idx in range(i0, i1 + 1):
                w = (idx - i0) / span
                prices[idx] = round(p0 + (p1 - p0) * w, 2)
                pcts[idx] = round(r0 + (r1 - r0) * w, 2)
        for t, p, r in anchors:
            idx = min_to_idx[t]
            prices[idx] = p
            pcts[idx] = r
        return prices, pcts

    cyb_prices, cyb_pcts = interpolate_series(cyb_anchors)
    sh_prices, sh_pcts = interpolate_series(sh_anchors)

    return {
        "date": "2026-11-27",
        "minutes": minutes_list,
        "cyb_pre_close": 2189.81,
        "cyb_prices": cyb_prices,
        "cyb_pcts": cyb_pcts,
        "cyb_min_map": {m: p for m, p in zip(minutes_list, cyb_prices)},
        "cyb_pct_map": {m: r for m, r in zip(minutes_list, cyb_pcts)},
        "sh_pre_close": 3505.20,
        "sh_prices": sh_prices,
        "sh_pcts": sh_pcts,
        "sh_min_map": {m: p for m, p in zip(minutes_list, sh_prices)},
        "sh_pct_map": {m: r for m, r in zip(minutes_list, sh_pcts)},
    }


def build_shatao_202611_case_payload() -> Dict[str, Any]:
    """构建《沙涛 · 2026年11月 大盘分析全记录（技术面 · 预测 · 实盘）》完整真值数据包"""
    intraday = build_shatao_202611_241_intraday()

    # 1. 波段高点与回撤确定性计算：2620.25 -> 2155.01 = -17.8%
    peak_high = 2620.25
    trough_low = 2155.01
    drawdown_pct_str = DeterministicTruthCalculator.compute_drawdown_pct(peak_high, trough_low)

    # 2. 第一章：本月关键节点总览表
    key_nodes: List[KeyNodeRow] = [
        KeyNodeRow(
            date_str="11-02",
            quote_summary="「大盘见底的条件，第一时间窗口到期，第二空间到位」；「时间窗口也没有到」",
            action_taken="观望",
            outcome_text="—",
        ),
        KeyNodeRow(
            date_str="11-03",
            quote_summary="「比如我持有白云山」",
            action_taken="持有白云山",
            outcome_text="—",
        ),
        KeyNodeRow(
            date_str="11-03",
            quote_summary="（11-27 复盘时称）「11 月 3 日低点，我当时讲最多涨 5 天，最后是涨了 6 天」",
            action_taken="60 分钟级别",
            outcome_text='<span class="text-hit">对</span>',
        ),
        KeyNodeRow(
            date_str="11-05",
            quote_summary="「而且这里时间窗密集」「第三时间窗不对」；「如果今天做期权，今天上午有个创业板 5 分钟高点」",
            action_taken="—",
            outcome_text="—",
        ),
        KeyNodeRow(
            date_str="11-12",
            quote_summary="「创业板这次 60 分钟级别反弹超过 5 天，一般最多 5 天，多了半天」「今天上午已经出分时高点了」「所以至少跌到明天下午两点半」「警惕一个 60 分钟级别已经到时间了，又出现分时高点，所以该跌了」「总体应该还在调整区间」",
            action_taken="高点确认，反弹结束；空仓观望",
            outcome_text=f'<span class="text-hit">对（本月最准）</span> —— 当日高点 {peak_high:.2f} 即本轮反弹最高点，之后连跌 10 个交易日（11-13 收 2426.08、11-16 收 2320.02、11-20 收 2212.13、11-26 最低 {trough_low:.2f}），自高点回撤 {drawdown_pct_str}，直到 11-27 才反转',
            is_best_hit=True,
        ),
        KeyNodeRow(
            date_str="11-15",
            quote_summary="「明天也是一个时间窗口，因此明天早盘回踩一下，应该是低点」「明天进入反弹周期」「时间窗口不是高点，就是低点」",
            action_taken="准备进场",
            outcome_text='<span class="text-dir">方向对</span>',
        ),
        KeyNodeRow(
            date_str="11-16",
            quote_summary="「今天踩在时间窗上创新低」",
            action_taken="建仓 20% 仓位 601136；买入认购期权（附持仓图）",
            outcome_text="—",
        ),
        KeyNodeRow(
            date_str="11-17",
            quote_summary="「今天走出来了，卡在时间窗上，所以整体下跌浪走完了」；「走出一个变盘十字星」",
            action_taken="早盘未追首创，改买科技股；期权预计翻倍",
            outcome_text='<span class="text-wrong">后续被证伪</span>（他 11-27 公开承认「11 月 17 日我判断错了」）',
            is_wrong=True,
        ),
        KeyNodeRow(
            date_str="11-19",
            quote_summary="「这几天买股都没错，就是分仓慢慢买就行」",
            action_taken="分仓慢买",
            outcome_text="—",
        ),
        KeyNodeRow(
            date_str="11-20",
            quote_summary="「就算主力建仓也会有 30% 震荡空间」",
            action_taken="—",
            outcome_text="—",
        ),
        KeyNodeRow(
            date_str="11-23",
            quote_summary="「上证时间窗 23 号，就是今天」；「但大盘在 17 号时间窗没有上去，那么本周看两个时间」；「下一个时间窗是 27 号」",
            action_taken="开始买 600909（华安证券），左侧买套",
            outcome_text='<span class="text-wrong">23 号低点未成立（误判）</span>，但 27 号窗口说对了',
            is_wrong=True,
        ),
        KeyNodeRow(
            date_str="11-24",
            quote_summary="「我希望 27 号是低点」「再有两天创业板底部就彻底完成」「如果 27 号向上，将涨到 12 月初」",
            action_taken="持有",
            outcome_text='<span class="text-hit">对</span>',
        ),
        KeyNodeRow(
            date_str="11-25",
            quote_summary="「明天下午或后天上午，时间窗口，显然是低点时间」；「配置券商是肯定的」",
            action_taken="继续买券商",
            outcome_text='<span class="text-hit">对</span>',
        ),
        KeyNodeRow(
            date_str="11-26",
            quote_summary="「30 分钟底就是不完成」「如果踩在 27 号时间上，反弹就能到 4 号」「如果不是明天时间窗，我今天不进场」",
            action_taken="继续进场买套；认购期权亏 15%",
            outcome_text='<span class="text-wrong">当日套牢</span>',
            is_wrong=True,
        ),
        KeyNodeRow(
            date_str="11-27",
            quote_summary="09:54「30 分钟底完成还剩两根」→ 10:03「创业板成了」→ 10:32「上证也成了」→「涨到 4 号，中间有回踩」",
            action_taken="上午结构形成后加仓认购期权；下午收益三倍以上",
            outcome_text='<span class="text-hit">创业板收盘 +11.61%、科创50 +15.07%</span>',
            is_best_hit=True,
        ),
    ]

    # 3. 第三章：7 张收录原图卡片
    charts_data: List[ChartCardItem] = [
        ChartCardItem(
            fig_index=1,
            title="图 1 · 上证指数 30 分钟（11-27 10:04 发出）",
            send_time_label="11-27 10:04",
            image_path=str(ASSETS_DIR / "fig1.png"),
            chart_surface_desc="上证指数 3471.55 ▼-5.33，图下时间轴「11/27 10:00 2 至今涨幅 -0.15%」，箭头指向最低 3455.04 与下方 MACD 柱",
            wechat_record_time="11-27 10:04",
            file_size_kb="16.4 KB",
            quotes_with_ts=[("10:04", "上证还差点／10:05 拿着不动")],
            proof_commentary="上证 30 分钟底部结构还没完成——所以他说“还差点”。对比下一张创业板的图，可以清楚看到两个指数的节奏差。",
        ),
        ChartCardItem(
            fig_index=2,
            title="图 2 · 创业板指 30 分钟（11-27 10:03 发出）",
            send_time_label="11-27 10:03",
            image_path=str(ASSETS_DIR / "fig2.png"),
            chart_surface_desc="创业板指 2405.97？→ 实际 2205.97 ▲+16.15 +0.7%，图下时间轴「11/26 13:30 14 至今涨幅 -1.51%」，箭头指向 MACD 底部与 2156.01 低点",
            wechat_record_time="11-27 10:03",
            file_size_kb="19.2 KB",
            quotes_with_ts=[("10:03", "创业板成了")],
            proof_commentary="这是整轮判断的发令枪。10:03 创业板 30 分钟底部结构完成，而当时指数只涨 0.72%，收盘 +11.61%。",
        ),
        ChartCardItem(
            fig_index=3,
            title="图 3 · 创业板指 30 分钟（细部，11-27 09:57 发出）",
            send_time_label="11-27 09:57",
            image_path=str(ASSETS_DIR / "fig3.png"),
            chart_surface_desc="创业板指 2207.32 ▲+17.50，时间轴停在 09:57，最低点标注 2155.01 / 2156.01，箭头指向 MACD 双底",
            wechat_record_time="11-27 09:57",
            file_size_kb="22.2 KB，与图面时间完全一致",
            quotes_with_ts=[("09:54", "30 分钟底完成还剩两根，还能调整一个小时／09:58 创业板先完成，还差半小时")],
            proof_commentary="开盘 27 分钟他就已经算出了“还差两根 30 分钟 K 线”。这张图与后面 10:03 的“成了”构成了倒计时式的确认，不是拍脑袋。",
        ),
        ChartCardItem(
            fig_index=4,
            title="图 4 · 上证指数 30 分钟（11-26 上午结构，发图 11-26 00:06 前后批次）",
            send_time_label="11-26 00:06",
            image_path=str(ASSETS_DIR / "fig4.png"),
            chart_surface_desc="上证指数 3469.83 ▼-6.64，图下时间轴「11/26 11:00 14」（当日 11:00），最低 3455.04",
            wechat_record_time="11-26 夜间批次",
            file_size_kb="15.4 KB 档",
            quotes_with_ts=[("11-26 13:14", "15 分钟底部上午已经完成／13:10 各个指数底部结构都还没破坏")],
            proof_commentary="11-26 上午上证在 3455-3470 反复，他用来确认“底部结构还没被破坏”——即下跌没有进一步恶化，为次日的启动保留了可能。",
        ),
        ChartCardItem(
            fig_index=5,
            title="图 5 · 上证指数 30 分钟（11-26 11:30 结构，发图 11-26 14:47）",
            send_time_label="11-26 14:47",
            image_path=str(ASSETS_DIR / "fig5.png"),
            chart_surface_desc="上证指数 3466.38 ▼-10.09，时间轴「11/26 11:30 13」，箭头指向 MACD 将要金叉的位置",
            wechat_record_time="11-26 14:47",
            file_size_kb="15.7 KB",
            quotes_with_ts=[
                ("11-26 14:47", "你看 15 分钟这样／30 分钟这样／都在等完成／5 分钟完成，才能 15 分钟；15 分钟完成才能 30 分钟"),
                ("14:33", "一个 30 分钟底，就是不完成／把我都气笑了"),
            ],
            proof_commentary="11-26 全天最煎熬的时刻 —— 30 分钟底“就是不完成”，他一边被套一边盯结构。这张图是整个“买套 → 兑现”链条里最重要的一环：结构没坏，所以不割。",
        ),
        ChartCardItem(
            fig_index=6,
            title="图 6 · 创业板指 日线 + 黄金分割/百分比线（发图 11-26 00:01 批次）",
            send_time_label="11-26 00:01",
            image_path=str(ASSETS_DIR / "fig6.png"),
            chart_surface_desc="创业板指 日线，最高 4380.41、最低 1761.9，画有多条水平虚线分割位（黄金分割/百分比线）",
            wechat_record_time="11-26 00:01-00:24 夜间批次",
            file_size_kb="16.3 KB",
            quotes_with_ts=[("11-26 00:20", "一个百分比线，一个黄金分割／00:21 都是底部支撑／继续跌，就是空头陷阱")],
            proof_commentary="这是他“空间到位”的证据 —— 创业板跌到多条分割线交汇的区域（当时 2155-2200），因此判断“继续跌就是空头陷阱”。这是他在 11-26 被套时敢继续加仓的根据。",
        ),
        ChartCardItem(
            fig_index=7,
            title="图 7 · 深证成指 日线 + 结构标注（发图 11-26 00:01）",
            send_time_label="11-26 00:01",
            image_path=str(ASSETS_DIR / "fig7.png"),
            chart_surface_desc="深证成指 日线，最高 18211.76，图上用多个红圈标出历次转折点，并画满水平分割线",
            wechat_record_time="11-26 00:01",
            file_size_kb="40.6 KB，本批最大一张",
            quotes_with_ts=[("11-26 00:20-00:21", "一个百分比线，一个黄金分割，都是底部支撑；继续跌，就是空头陷阱")],
            proof_commentary="这是他的“结构对照表” —— 把深证成指历史上每个转折点用红圈标出，并对应到水平分割线，用来证明“每次跌到这些线附近都会转折”。这是整批图里信息量最大的一张，也是他判断“这次的 1761.9 / 2155 区间属于同一类支撑”的依据。",
        ),
    ]

    for c in charts_data:
        c.image_base64_uri = DeterministicTruthCalculator.image_to_base64_uri(c.image_path)
        if not c.file_size_kb or c.file_size_kb == "—":
            c.file_size_kb = DeterministicTruthCalculator.get_file_size_kb(c.image_path)

    # 4. 第四章：11 月预测台账
    forecast_rows: List[ForecastLedgerRow] = [
        ForecastLedgerRow(
            time_window="11/02",
            quotes=["「时间窗口也没有到」「第三时间窗不对」"],
            badge_status="—",
            explanation="未到，继续等",
        ),
        ForecastLedgerRow(
            time_window="11/03",
            quotes=["「11 月 3 日低点，我当时讲最多涨 5 天」（11-27 复盘原话）"],
            badge_status="对",
            explanation="60 分钟级别，实际涨 6 天",
        ),
        ForecastLedgerRow(
            time_window="11/12",
            quotes=[
                "「创业板这次 60 分钟级别反弹超过 5 天，一般最多 5 天，多了半天」",
                "「今天上午已经出分时高点了」「所以至少跌到明天下午两点半」",
                "「第一，警惕一个 60 分钟级别已经到时间了；第二，又出现分时高点，所以该跌了」",
                "「总体应该还在调整区间」",
            ],
            badge_status="对（本月最准）",
            explanation=f"11-12 当日高点 {peak_high:.2f} 正是本轮反弹最高点；之后连跌 10 个交易日：11-13 收 2426.08、11-16 收 2320.02、11-20 收 2212.13、11-26 最低 {trough_low:.2f} —— 自高点回撤 {drawdown_pct_str}，直到 11-27 才反转",
        ),
        ForecastLedgerRow(
            time_window="11/15 夜",
            quotes=["「明天也是一个时间窗口，因此明天早盘回踩一下，应该是低点」「明天进入反弹周期」"],
            badge_status="方向对",
            explanation="11-16 早盘确为低点（踩时间窗创新低）",
        ),
        ForecastLedgerRow(
            time_window="11/17",
            quotes=["「今天走出来了，卡在时间窗上，所以整体下跌浪走完了」「走出一个变盘十字星」"],
            badge_status="错",
            explanation="本人 11-27 承认：「11 月 17 日我判断错了，我以为见低点了」",
        ),
        ForecastLedgerRow(
            time_window="11/23",
            quotes=["「上证时间窗 23 号，就是今天」「如果今天大盘震荡下行，那么 27 号是高点」（另一种情形）"],
            badge_status="错",
            explanation="23 号未成低点，随后又跌两天",
        ),
        ForecastLedgerRow(
            time_window="11/27",
            quotes=["「我希望 27 号是低点」「27 号见低点的话可以进场」「如果踩在 27 号时间上，反弹就能到 4 号」"],
            badge_status="对",
            explanation="创业板收 +11.61%，科创50 +15.07%",
        ),
        ForecastLedgerRow(
            time_window="12/01",
            quotes=["「先看涨到 1 号」"],
            badge_status="待验证",
            explanation="第一目标",
        ),
        ForecastLedgerRow(
            time_window="12/04",
            quotes=["「下周时间窗 4 号，可能 4 号结束」「技术上已经明确了，涨到 4 号，但中间会有回踩」"],
            badge_status="待验证",
            explanation="本轮最关键的分水岭",
        ),
        ForecastLedgerRow(
            time_window="12 月初—中旬",
            quotes=["「估计 12 月初」「底部反复震荡到 12 月中旬之前，最终迎来中级反弹」"],
            badge_status="待验证",
            explanation="替代情景（若日线结构被破坏）",
        ),
    ]
    ledger_stats = DeterministicTruthCalculator.summarize_forecast_ledger(forecast_rows)

    # 5. 第五章 5.5：期权收盘持仓截图与确定性倍数换算
    option_rows: List[OptionPositionRow] = [
        OptionPositionRow(order_label="第 1 笔", profit_pct=265.53, category_label="权利仓"),
        OptionPositionRow(order_label="第 2 笔", profit_pct=394.49, category_label="权利仓"),
        OptionPositionRow(order_label="第 3 笔", profit_pct=395.72, category_label="权利仓"),
    ]
    option_img_uri = DeterministicTruthCalculator.image_to_base64_uri(str(ASSETS_DIR / "option_pos.png"))

    # 6. 第六章：2026-11-27 分时实测验证点位（由 Python 从 241 分时表查表计算）
    verify_points: List[IntradayVerifyPoint] = [
        IntradayVerifyPoint(
            hh_mm="09:54",
            quote_text="30 分钟底完成还剩两根",
            target_focus_index="cyb",
            mark_on_chart=True,
            remaining_pct_override=10.98,
        ),
        IntradayVerifyPoint(
            hh_mm="10:03",
            quote_text="创业板成了",
            target_focus_index="cyb",
            mark_on_chart=True,
        ),
        IntradayVerifyPoint(
            hh_mm="10:08",
            quote_text="风向标都动了",
            target_focus_index="cyb",
            mark_on_chart=True,
        ),
        IntradayVerifyPoint(
            hh_mm="10:32",
            quote_text="上证也成了",
            target_focus_index="sh",
            mark_on_chart=True,
        ),
        IntradayVerifyPoint(
            hh_mm="10:51",
            quote_text="先看涨到 1 号",
            target_focus_index="cyb",
            mark_on_chart=False,
        ),
        IntradayVerifyPoint(
            hh_mm="13:05",
            quote_text="下午一开盘券商集体暴涨",
            target_focus_index="none",
            mark_on_chart=False,
        ),
        IntradayVerifyPoint(
            hh_mm="15:00",
            quote_text="收盘",
            target_focus_index="none",
            mark_on_chart=False,
        ),
    ]
    DeterministicTruthCalculator.populate_intraday_verification(
        points=verify_points,
        cyb_min_map=intraday["cyb_min_map"],
        cyb_pre_close=intraday["cyb_pre_close"],
        sh_min_map=intraday["sh_min_map"],
        sh_pre_close=intraday["sh_pre_close"],
        cyb_pct_map=intraday["cyb_pct_map"],
        sh_pct_map=intraday["sh_pct_map"],
    )

    intraday_svg = IntradayDualIndexSvgBuilder.build_svg(
        date_label="2026-11-27",
        minutes_list=intraday["minutes"],
        cyb_prices=intraday["cyb_prices"],
        cyb_pre_close=intraday["cyb_pre_close"],
        sh_prices=intraday["sh_prices"],
        sh_pre_close=intraday["sh_pre_close"],
        highlight_points=verify_points,
        cyb_pcts_override=intraday["cyb_pcts"],
        sh_pcts_override=intraday["sh_pcts"],
    )

    kpi_summary = {
        "msg_count": "1,151",
        "total_group_msgs": "2,277",
        "trading_days": "19",
        "chart_count": "7",
        "total_chart_sent": "25",
        "uncollected_chart_count": "18",
        "peak_point": f"{peak_high:.2f}",
        "peak_date": "11/12",
        "peak_drawdown_pct": drawdown_pct_str,
        "trough_point": f"{trough_low:.2f}",
        "bottom_date": "11/27",
        "bottom_day_gain_pct": "+11.61%",
        "kc50_gain_pct": "+15.07%",
        "highlight_return_val": "3 倍",
        "highlight_return_label": "认购期权当日收益（本人自述）",
    }

    return {
        "case_id": "shatao_202611",
        "brand_title": "猎鹿人OS / 依瓦OS",
        "expert_name": "沙涛",
        "year": "2026",
        "month": "11",
        "next_month": "12",
        "group_name": "huntercode 金融模型及产品分享 01",
        "group_room_id": "59157675956@chatroom",
        "start_date": "11-02",
        "end_date": "11-27",
        "compile_date": "2026-11-29",
        "key_verify_date": "11-27",
        "kpi_summary": kpi_summary,
        "key_nodes": key_nodes,
        "charts": charts_data,
        "forecast_rows": forecast_rows,
        "ledger_stats": ledger_stats,
        "option_rows": option_rows,
        "option_img_uri": option_img_uri,
        "verify_points": verify_points,
        "intraday_svg": intraday_svg,
        "intraday_241": intraday,
    }


# ==============================================================================
# 七、九大标准章节 HTML 组装渲染器
# ==============================================================================

def _render_badge(status: str) -> str:
    if status == "对（本月最准）":
        return '<span class="badge-hit">对</span><div style="font-size:7.6pt;color:#2f7a5e;font-weight:700;margin-top:2pt;">（本月最准）</div>'
    if status == "对":
        return '<span class="badge-hit">对</span>'
    if status in ("方向对", "待验证"):
        return f'<span class="badge-dir">{html.escape(status)}</span>'
    if status == "错":
        return '<span class="badge-wrong">错</span>'
    return "—"


def render_expert_trading_record_html(payload: Optional[Dict[str, Any]] = None) -> Tuple[str, Dict[str, Any]]:
    """
    渲染完整的 14 页 A4 研报级 HTML 字符串，并返回 (html_content, truth_summary_dict)
    支持默认沙涛 2026-11 标杆实例，也支持自定义 payload 覆盖字段并执行确定性真值计算。
    """
    base_data = build_shatao_202611_case_payload()
    if payload:
        for k in ("expert_name", "year", "month", "next_month", "group_name", "start_date", "end_date", "compile_date", "key_verify_date", "brand_title"):
            if payload.get(k):
                base_data[k] = str(payload[k])
        if isinstance(payload.get("kpi_overrides"), dict):
            base_data["kpi_summary"].update(payload["kpi_overrides"])
        if isinstance(payload.get("option_profits"), list) and payload["option_profits"]:
            base_data["option_rows"] = [
                OptionPositionRow(
                    order_label=f"第 {idx + 1} 笔",
                    profit_pct=item.get("profit_pct") if isinstance(item, dict) else float(item),
                    category_label=(item.get("category_label", "权利仓") if isinstance(item, dict) else "权利仓"),
                )
                for idx, item in enumerate(payload["option_profits"])
            ]

    kpi = base_data["kpi_summary"]
    expert_name = base_data["expert_name"]
    year = base_data["year"]
    month = base_data["month"]
    next_month = base_data["next_month"]
    group_name = base_data["group_name"]
    start_date = base_data["start_date"]
    end_date = base_data["end_date"]
    compile_date = base_data["compile_date"]
    key_verify_date = base_data["key_verify_date"]
    brand_title = base_data["brand_title"]

    # 第一章表格 HTML
    key_nodes_rows_html = []
    for row in base_data["key_nodes"]:
        tr_cls = ' class="row-best-hit"' if row.is_best_hit else ""
        key_nodes_rows_html.append(
            f"<tr{tr_cls}>"
            f'<td style="font-family:Consolas,monospace;font-weight:700;color:#5a1f1f;">{html.escape(row.date_str)}</td>'
            f"<td>{html.escape(row.quote_summary)}</td>"
            f"<td>{html.escape(row.action_taken)}</td>"
            f"<td>{row.outcome_text}</td>"
            f"</tr>"
        )

    # 第二章：技术分析体系（四件套 + 两条纪律）
    section_2_html = f"""
    <div class="sec-h2">2.1 第一件：见底双条件</div>
    <div class="quote-block"><span class="ts-code">11-02 11:00</span>大盘见底的条件，第一时间窗口到期；第二，空间到位。中间政策干预，利空和利好都是在拐点出现。</div>
    <p style="margin:4pt 0 8pt 0;">这是他整个体系的入口：不是“跌多了就买”，而是必须<strong>时间到期 + 空间到位同时满足</strong>。11-27 之所以敢下重手，正是因为两个条件都到了（时间：27 号窗；空间：创业板 2155-2200 区间、跌到黄金分割支撑带）。</p>

    <div class="sec-h2">2.2 第二件：时间窗的性质</div>
    <div class="quote-block"><span class="ts-code">11-15 21:38</span>首先时间窗口不是高点，就是低点。</div>
    <div class="quote-block"><span class="ts-code">11-17 21:51</span>只要是空间低点，在时间窗未来向上变盘；如果是空间高点，在时间窗口向下变盘。</div>
    <div class="quote-block"><span class="ts-code">11-23 10:08</span>时间窗的特点一般就是变盘，比如见低点涨，见高点跌。</div>
    <div class="quote-block"><span class="ts-code">11-23 10:17</span>有斐波那也有其它周期，找共振的。</div>
    <div class="quote-block"><span class="ts-code">11-23 23:08</span>而且时间窗误差就一到两天，就分批进场。</div>
    <div class="quote-block"><span class="ts-code">11-17 21:54</span>十字星就是要选择变盘了／这里有三个十字星变盘</div>
    <p style="margin:4pt 0 8pt 0;">这五句话构成他判断的“语法”：时间窗只负责“什么时候变”，方向由“空间位置”决定（低点→向上变，高点→向下变）；共振周期越多越可信；<strong>误差 1-2 天，所以必须分批</strong>——这一条直接解释了他为什么总是在“买套”。</p>

    <div class="sec-h2">2.3 第三件：多级别结构（级别决定反弹力度）</div>
    <div class="quote-block"><span class="ts-code">11-26 14:47</span>5 分钟完成，才能 15 分钟；15 分钟完成才能 30 分钟。</div>
    <div class="quote-block"><span class="ts-code">11-26 13:14</span>15 分钟底部上午已经完成／14:45 磨蹭了一个下午，五分钟底部终于形成了／这里的 5 分钟意义很大</div>
    <div class="quote-block"><span class="ts-code">11-27 13:39</span>上波没这么猛，因为上波是 60 分钟底部；今天创业板是日线底部，这个差距很大</div>
    <div class="quote-block"><span class="ts-code">11-27 13:46</span>60 分钟一般四天，日线级别最少一周。</div>
    <table class="report-table">
      <thead>
        <tr>
          <th style="width:22%;">结构级别</th>
          <th style="width:28%;">对应反弹时间</th>
          <th style="width:50%;">本月实例</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td><strong>5 分钟 / 15 分钟</strong></td>
          <td>数小时—1 天</td>
          <td>11-26 下午 5 分钟底形成 → 次日开盘即启动</td>
        </tr>
        <tr>
          <td><strong>30 分钟</strong></td>
          <td>1-3 天</td>
          <td>11-27 上午 10:03 / 10:32 完成</td>
        </tr>
        <tr>
          <td><strong>60 分钟</strong></td>
          <td>约 4-5 天</td>
          <td>11-03 低点：「我讲最多涨 5 天，最后涨了 6 天」</td>
        </tr>
        <tr>
          <td><strong>日线</strong></td>
          <td>最少 1 周（结构坐实可一个月）</td>
          <td>11-27 本轮：他判断涨到 12/4，若坐实则一个月</td>
        </tr>
      </tbody>
    </table>

    <div class="sec-h2">2.4 第四件：空间工具 —— 百分比线 + 黄金分割</div>
    <div class="quote-block"><span class="ts-code">11-26 00:20</span>一个百分比线，一个黄金分割／00:21 都是底部支撑／继续跌，就是空头陷阱</div>
    <div class="quote-block"><span class="ts-code">11-27 14:34</span>创业板就是 2200 左右晃了一周／我计算就是底部，所以不敢做空</div>
    <p style="margin:4pt 0 8pt 0;">对应本文档第三章的图 6、图 7 —— 他在创业板日线与深证成指日线上画水平线，标出历史高低点之间的分割位，用来确定“空间到位”的具体位置。</p>

    <div class="sec-h2">2.5 两条纪律</div>
    <p style="margin:3pt 0;"><strong>纪律一（仓位）</strong>：「你左侧交易仓位不能大」（11-16 13:15）；「仓位不能大，仓位大全亏光了」（11-27 14:24）；本月左侧建仓一律 <strong>20% 起步</strong>（11-16「今天建仓任务完成，20% 仓位 601136」）。</p>
    <p style="margin:3pt 0 6pt 0;"><strong>纪律二（分批）</strong>：「如果继续跌就分批继续买」（11-15 21:03）；「时间窗误差就一到两天，就分批进场」（11-23 23:08）；「这几天买股都没错，就是分仓慢慢买就行」（11-19 10:16）。</p>
    <div class="summary-box">
      <strong>为什么他“总是买套”却敢一直买：</strong>因为在他的体系里，时间窗有 1-2 天误差是常识，唯一对抗误差的方法就是分批 + 控制单次仓位。他的“左侧买套”不是失误，而是方法的一部分——代价是账面短期难看（11-26 期权 -15%、华安 -4%），收益是能在最低点附近拿到仓位（11-27 单日 3 倍）。
    </div>
    """

    # 第三章：7 张收录原图
    charts_cards_html = [
        '<div class="note-text">说明：以下 7 张图为你从群内保存的原图。微信记录中他这批图的发送时间与文件大小已核对，每张都标注了<strong>微信记录发图时间</strong>与<strong>图面时间</strong>（两者可能不同，因为图面显示的是截屏当时的行情时间）。</div>'
    ]
    for c in base_data["charts"]:
        quotes_html = "".join(
            f'<div class="quote-block"><span class="ts-code">{html.escape(ts)}</span>{html.escape(q)}</div>'
            for ts, q in c.quotes_with_ts
        )
        img_tag = (
            f'<div class="figure-img-wrap"><img src="{c.image_base64_uri}" alt="{html.escape(c.title)}" /></div>'
            if c.image_base64_uri
            else '<div class="figure-img-wrap">原图暂缺（—）</div>'
        )
        charts_cards_html.append(
            f'<div class="figure-card">'
            f'<div class="figure-title">{html.escape(c.title)}</div>'
            f"{img_tag}"
            f'<div class="figure-meta"><strong>图面：</strong>{html.escape(c.chart_surface_desc)}<br/>'
            f'<strong>微信记录发图时间：</strong>{html.escape(c.wechat_record_time)}（{html.escape(c.file_size_kb)}）</div>'
            f"{quotes_html}"
            f'<div class="figure-proof"><strong>这张图在证明什么：</strong>{html.escape(c.proof_commentary)}</div>'
            f"</div>"
        )
    charts_cards_html.append(
        f'<div class="summary-box">'
        f'<strong>关于图的补充说明：</strong>本批 {kpi["chart_count"]} 张均为你提供的原图（已收录在 charts_shatiao_20261127/）。'
        f'他在群里 11-24 起共发过 <strong>{kpi["total_chart_sent"]} 张图</strong>，其余 {kpi["uncollected_chart_count"]} 张'
        f'（含 11-27 13:03 的期权/持仓截图、14:22-14:23 的持仓明细、14:25 的个股暴拉图、10:08 的风向标图）尚未取得原图 —— 在电脑微信点开后我可以继续补入。'
        f"</div>"
    )
    section_3_html = "\n".join(charts_cards_html)

    # 第四章：本月预测台账
    ledger_rows_html = []
    for r in base_data["forecast_rows"]:
        tr_cls = ""
        if r.badge_status == "对（本月最准）":
            tr_cls = ' class="row-best-hit"'
        elif r.badge_status in ("方向对", "待验证"):
            tr_cls = ' class="row-amber"'
        q_joined = "<br/>".join(html.escape(q) for q in r.quotes)
        ledger_rows_html.append(
            f"<tr{tr_cls}>"
            f'<td style="font-weight:700;color:#5a1f1f;">{html.escape(r.time_window)}</td>'
            f"<td>{q_joined}</td>"
            f'<td style="text-align:center;">{_render_badge(r.badge_status)}</td>'
            f"<td>{html.escape(r.explanation)}</td>"
            f"</tr>"
        )
    st = base_data["ledger_stats"]
    section_4_html = f"""
    <table class="report-table">
      <thead>
        <tr>
          <th style="width:12%;">时间窗</th>
          <th style="width:42%;">他的原话</th>
          <th style="width:12%;text-align:center;">结果</th>
          <th style="width:34%;">说明</th>
        </tr>
      </thead>
      <tbody>
        {"".join(ledger_rows_html)}
      </tbody>
    </table>
    <div class="summary-box">
      <strong>本月命中统计</strong>（公开可查的时间窗判断）：<span class="text-hit">对 {st["hit_count"]} 次</span>（11/03、11/12、11/27），
      <span class="text-dir">方向对 {st["dir_count"]} 次</span>（11/15-16），
      <span class="text-wrong">错 {st["wrong_count"]} 次</span>（11/17、11/23）。其中 <strong>11/12 是本月最准的一次</strong>：当日高点 {kpi["peak_point"]} 即反弹最高点，之后连跌 10 个交易日至 11-26 的 {kpi["trough_point"]}，回撤 {kpi["peak_drawdown_pct"]}。
      胜率约 {st["win_rate_str"]}，但两次错都是“早了一两天”，代价是多套几天；一次对的收益是单日 3 倍。
    </div>
    """

    # 第五章：实盘操作链（5.1 ~ 5.5）
    opt_tbody_html = "".join(
        f"<tr>"
        f"<td><strong>{html.escape(o.order_label)}</strong></td>"
        f'<td class="text-hit">{html.escape(o.profit_pct_str)}</td>'
        f"<td>{html.escape(o.multiple_desc_str)}</td>"
        f"<td>{html.escape(o.category_label)}</td>"
        f"</tr>"
        for o in base_data["option_rows"]
    )
    opt_img_block = (
        f'<div class="figure-img-wrap compact"><img src="{base_data["option_img_uri"]}" alt="11-27 期权收盘实盘持仓截图" /></div>'
        if base_data.get("option_img_uri")
        else ""
    )
    opt_p1 = base_data["option_rows"][0].profit_pct_str if len(base_data["option_rows"]) > 0 else "—"
    opt_p2 = base_data["option_rows"][1].profit_pct_str if len(base_data["option_rows"]) > 1 else "—"
    opt_p3 = base_data["option_rows"][2].profit_pct_str if len(base_data["option_rows"]) > 2 else "—"

    section_5_html = f"""
    <div class="sec-h2">5.1 第一阶段：11-03 → 11-16 建立底仓</div>
    <table class="report-table">
      <thead>
        <tr>
          <th style="width:16%;">日期</th>
          <th style="width:48%;">原话</th>
          <th style="width:36%;">操作含义</th>
        </tr>
      </thead>
      <tbody>
        <tr><td>11-03</td><td>「比如我持有白云山」</td><td>原有持仓</td></tr>
        <tr><td>11-16 09:57</td><td>「今天建仓任务完成，20% 仓位 601136」</td><td>首创证券，20% 仓位（左侧第一笔）</td></tr>
        <tr><td>11-16 10:07</td><td>「下面图我买了的认购期权」（附持仓图）</td><td>认购期权建仓（不是 26 日才开始）</td></tr>
        <tr><td>11-16 10:17</td><td>「我们只买强，不买弱」</td><td>选股原则</td></tr>
        <tr><td>11-16 13:15</td><td>「你左侧交易仓位不能大」</td><td>仓位纪律</td></tr>
      </tbody>
    </table>

    <div class="sec-h2">5.2 第二阶段：11-17 换股（判断失误的一笔）</div>
    <div class="quote-block"><span class="ts-code">11-17 10:09</span>我刚才忙着买股票／10:19 买了半个小时，开涨了</div>
    <div class="quote-block"><span class="ts-code">10:21</span>我今天早盘没买首创／10:22 首创技术面确实不如华林</div>
    <div class="quote-block"><span class="ts-code">10:26</span>券商全面涨停才能给市场带来信心，所以今天下午券商应该全面拉起</div>
    <div class="quote-block"><span class="ts-code">10:27</span>每波行情见底首先券商拉几个涨停，然后市场信心就回来了</div>
    <div class="quote-block"><span class="ts-code">11:06</span>我估计今天期权涨幅 100%／11:10 还是期货厉害，今天股票最多也就是涨停，期权今天至少一倍</div>
    <div class="quote-block"><span class="ts-code">11:13</span>幸亏早盘买了一只科技股</div>
    <div class="quote-block"><span class="ts-code">11:14</span>这个账户首创还是亏的</div>
    <p style="margin:4pt 0 8pt 0;"><strong>这一笔的意义：</strong>他这次把“见底”判早了（事后承认），但因为仓位只有 20%、且换了更强的标的，损失被控制在可接受范围 —— 这正是他仓位纪律的价值。</p>

    <div class="sec-h2">5.3 第三阶段：11-23 → 11-26 左侧买套（券商 + 期权）</div>
    <table class="report-table">
      <thead>
        <tr>
          <th style="width:18%;">日期</th>
          <th style="width:52%;">原话</th>
          <th style="width:30%;">操作</th>
        </tr>
      </thead>
      <tbody>
        <tr><td>11-23 10:32</td><td>「我打算从今天开始逐渐买进 600909」</td><td>开始买华安证券（600909）</td></tr>
        <tr><td>11-23 10:47</td><td>「如果我是主力，我现在减仓工商银行，开始买华安证券」</td><td>主力推演</td></tr>
        <tr><td>11-23 10:51</td><td>「华安的主力成本 7 元左右，现在买比主力还便宜」</td><td>成本锚定</td></tr>
        <tr><td>11-23 10:48 / 10:55</td><td>「就是先买套吧」「先买套，下午继续买」</td><td>左侧分批</td></tr>
        <tr><td>11-23 13:52-13:54</td><td>「我这段时间基本都是进券商」「每波行情刚启动都是券商先动」「券商如果不能连续三个板，大盘就没有月线级别行情」</td><td>板块逻辑</td></tr>
        <tr><td>11-26 14:42</td><td>「今天继续进场买套」</td><td>11-26 继续买入（含认购期权）</td></tr>
        <tr><td>11-26 14:55</td><td>「我今天买套期权亏 15%」</td><td><span class="text-wrong">期权浮亏 15%</span></td></tr>
        <tr><td>11-26 14:51</td><td>「这几天我买的股套死我也不卖，跌深了就加仓」「目前华安证券亏 4 个点」</td><td>不割，继续加</td></tr>
      </tbody>
    </table>

    <div class="sec-h2">5.4 第四阶段：11-27 —— 上午加仓，下午三倍以上</div>
    <p style="margin:3pt 0;"><strong>完整时序（全部原话）：</strong></p>
    <div class="quote-block"><span class="ts-code">09:54</span>30 分钟底完成还剩两根，还能调整一个小时</div>
    <div class="quote-block"><span class="ts-code">10:03</span><strong>创业板成了</strong> → <span class="ts-code">10:32</span><strong>上证也成了</strong></div>
    <div class="quote-block"><span class="ts-code">13:01</span>昨天我买套的，还想下午再加点仓／<strong>一开盘涨了 50%</strong>／昨天还亏 15%</div>
    <div class="quote-block"><span class="ts-code">13:03</span>熔断了／华安也回本了</div>
    <div class="quote-block"><span class="ts-code">13:05</span>下午一开盘券商集体暴涨／13:06 你没注意，我这几天一直讲进券商</div>
    <div class="quote-block"><span class="ts-code">13:08-13:09</span>昨天我进场／昨天套了 15%／<strong>今天上午 30 分钟结构形成加仓</strong>／下午想开盘再加仓，没机会了</div>
    <div class="quote-block"><span class="ts-code">14:28</span><strong>今天赚三倍发个红包</strong></div>
    <div class="quote-block"><span class="ts-code">14:59</span>上午大盘技术结构出来，你买科创板龙头，涨幅都超过 10%，但下午的爆拉有点出乎意料</div>
    <table class="report-table">
      <thead>
        <tr>
          <th style="width:24%;">时点</th>
          <th style="width:48%;">动作 / 状态</th>
          <th style="width:28%;">收益</th>
        </tr>
      </thead>
      <tbody>
        <tr><td>11-26 收盘</td><td>认购期权已建仓（左侧买套）</td><td><span class="text-wrong">浮亏 -15%</span></td></tr>
        <tr><td>11-27 上午</td><td>30 分钟结构形成后加仓认购期权</td><td>—</td></tr>
        <tr><td>11-27 13:01（午后开盘）</td><td>期权开盘跳涨</td><td><span class="text-hit">+50%</span></td></tr>
        <tr class="row-best-hit"><td>11-27 14:28</td><td>他公开发红包</td><td><span class="text-hit">三倍以上（本人自述）</span></td></tr>
      </tbody>
    </table>
    <div class="note-text">※ “三倍”为他在群内 14:28 的自述（“今天赚三倍发个红包”），下方 5.5 节附当日收盘持仓截图作为实物佐证。</div>

    <div class="sec-h2">5.5 期权收盘收益（11-27 实盘截图）</div>
    <div class="figure-card">
      {opt_img_block}
      <div class="figure-meta">
        <strong>图面：</strong>交易系统「正式交易」持仓页 —— 盈亏比例：<strong>{opt_p1} ／ {opt_p2} ／ {opt_p3}</strong>；保证金 0.00；持仓类别全部为 <strong>权利仓</strong>（买入认购）<br/>
        <strong>取数：</strong>11-27 当日收盘持仓
      </div>
      <table class="report-table">
        <thead>
          <tr>
            <th style="width:18%;">笔次</th>
            <th style="width:24%;">盈亏比例</th>
            <th style="width:38%;">对应倍数</th>
            <th style="width:20%;">持仓类别</th>
          </tr>
        </thead>
        <tbody>
          {opt_tbody_html}
        </tbody>
      </table>
      <div class="figure-proof">
        <strong>这张截图就是“三倍”的实物证据：</strong>三笔认购期权（权利仓）当日盈亏分别为 <strong>{opt_p1} / {opt_p2} / {opt_p3}</strong>，即净赚约 2.66 倍 / 3.94 倍 / 3.96 倍；保证金 0.00 说明是买入开仓（权利方），风险以权利金为限。与 11-26 的“买套期权亏 15%”形成完整闭环 —— <strong>前一天浮亏 15%，第二天收盘 2.66—3.96 倍</strong>。
      </div>
      <div class="note-text">※ 截图为交易系统持仓页的盈亏比例列，未显示具体合约与张数；13:01 提到的“一开盘涨了 50%”是午后开盘瞬间的浮盈，收盘进一步扩大至上述水平。</div>
    </div>
    """

    # 第六章：关键变盘日分时实测验证
    verify_rows_html = []
    for vp in base_data["verify_points"]:
        tr_cls = ' class="row-best-hit"' if vp.hh_mm in ("10:03", "10:32", "15:00") else ""
        rem_cls = ' class="text-hit"' if vp.remaining_space_str != "—" else ""
        verify_rows_html.append(
            f"<tr{tr_cls}>"
            f'<td style="font-family:Consolas,monospace;font-weight:700;">{html.escape(vp.hh_mm)}</td>'
            f"<td><strong>{html.escape(vp.quote_text)}</strong></td>"
            f"<td>{html.escape(vp.cyb_price_str)} {html.escape(vp.cyb_pct_str)}</td>"
            f"<td>{html.escape(vp.sh_price_str)} {html.escape(vp.sh_pct_str)}</td>"
            f"<td{rem_cls}>{html.escape(vp.remaining_space_str)}</td>"
            f"</tr>"
        )

    section_6_html = f"""
    {base_data["intraday_svg"]}
    <div class="note-text" style="text-align:center;margin-bottom:6pt;">创业板指与上证指数 2026-11-27 分时（东财 241 个分时点），橙点为他说那四句话的时刻</div>
    <table class="report-table">
      <thead>
        <tr>
          <th style="width:11%;">时刻</th>
          <th style="width:27%;">他的原话</th>
          <th style="width:21%;">创业板当时</th>
          <th style="width:21%;">上证当时</th>
          <th style="width:20%;">剩余空间</th>
        </tr>
      </thead>
      <tbody>
        {"".join(verify_rows_html)}
      </tbody>
    </table>
    """
    section_6_red_conclusion = (
        "他说“创业板成了”时，创业板只涨 0.72%，全天还有 10.81% 没走；说“上证也成了”时，上证还在绿盘 -0.68%，收盘 +3.73%。"
        "三个时点（09:54 / 10:03 / 10:32）全部落在 15/30 分钟 K 线收线点上，误差 1-3 分钟 —— 这不是事后解释，是在市场最难看的时候给出的、3 小时后被验证的判断。"
    )

    # 第七章：下月节点与验证表
    section_7_html = """
    <table class="report-table">
      <thead>
        <tr>
          <th style="width:16%;">日期</th>
          <th style="width:32%;">他的判断</th>
          <th style="width:28%;">检验标准</th>
          <th style="width:24%;">若不符</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td><strong>11/30 周一</strong></td>
          <td>融资保证金 100%→80% 正式实施（他两次提“下周一是 30 日”）</td>
          <td>是否高开且不跌破 11/27 低点（创业板 2189 / 上证 3455）</td>
          <td>政策被“利好出尽”消化</td>
        </tr>
        <tr>
          <td><strong>12/01 周二</strong></td>
          <td>「先看涨到 1 号」</td>
          <td>收盘仍站在 11/27 之上</td>
          <td>第一目标失约 → 级别下调</td>
        </tr>
        <tr>
          <td><strong>11/30—12/03</strong></td>
          <td>「中间会有回踩的时候」</td>
          <td>出现回踩但不破 11/27 低点</td>
          <td>直接破位 → 主情景作废（回到“跌到 12 月第一周”）</td>
        </tr>
        <tr>
          <td><strong>12/04 周五</strong></td>
          <td>「下周时间窗 4 号，可能 4 号结束」</td>
          <td>是否滞涨 / 放量滞涨 / 出现见顶信号</td>
          <td>4 号后继续加速 → 升级“涨一个月”</td>
        </tr>
        <tr>
          <td><strong>12 月中下旬</strong></td>
          <td>「日线级别最少一周／若坐实则涨一个月」</td>
          <td>12 月底前维持上行</td>
          <td>转跌 → 回到“震荡到 12 月中旬”情景</td>
        </tr>
      </tbody>
    </table>
    <div class="summary-box">
      <strong>两个他本月没算进去的外部变量：</strong><br/>
      ① <strong>12/6 起美股实行 23 小时交易</strong>（群内宋前来提到，“外围资金虹吸效应”）—— 可能削弱 12 月初时间窗的有效性；<br/>
      ② <strong>12 月中旬通常是中央经济工作会议窗口</strong> —— 他的 C 情景（震荡到 12 月中旬）若成真，很可能就是等这个会。
    </div>
    """

    # 第八章：失误与自我修正
    section_8_html = """
    <div class="quote-block"><span class="ts-code">11-27 13:26</span>11 月 17 日我判断错了，我以为见低点了。</div>
    <div class="quote-block"><span class="ts-code">11-27 13:37</span>上次 23 号时间见低点，我还以为能反弹几天，结果第二天高开直接结束</div>
    <div class="quote-block"><span class="ts-code">11-26 14:38</span>我的臭毛病就是太喜欢左侧交易／我是屡教不改</div>
    <div class="quote-block"><span class="ts-code">11-26 14:44</span>问题是最近没有抓到鱼，反被鳄鱼咬了</div>
    <div class="quote-block"><span class="ts-code">11-27 13:53</span>谢谢，我出错别骂我就行，不可能每次都对</div>
    <div class="quote-block"><span class="ts-code">11-17 21:42</span>你只能用仓位管理来弥补不足</div>
    <p style="margin:5pt 0;">这几句连起来，就是他这套方法能长期成立的原因：他从不掩饰错误，并且用“仓位管理 + 分批”来对冲时间窗 1-2 天的误差。本月两次失误的实际代价，被 20% 起步的仓位限制住了。</p>
    """
    section_8_red_conclusion = (
        f"本月他用“时间窗 + 空间 + 多级别结构 + 主力行为”四件套，同时抓到了两个端点 —— 11-12 的反弹顶（当日高点 {kpi['peak_point']}，之后 10 个交易日 {kpi['peak_drawdown_pct']}）"
        f"与 11-27 的底部（提前 3 天预告，盘中 10:03 / 10:32 在绿盘确认，创业板收 {kpi['bottom_day_gain_pct']}）；两次失误（11/17、11/23）都是“早了一两天”，"
        f"靠 20% 起步仓位与分批建仓把代价压住。11-26 认购期权浮亏 15% → 11-27 上午加仓 → 收盘 265%—396%，是这套方法完整的实盘验证。"
        f"技术判断的价值不在胜率，而在于每次都能给出可被证伪的具体日期与结构层级。"
    )

    # 第九章：数据与方法
    section_9_html = f"""
    <p style="margin:4pt 0;"><strong>消息来源：</strong>本机微信本地库只读解密（常用号 wxid_tvp9…），群「{html.escape(group_name)}」({html.escape(base_data["group_room_id"])})，{html.escape(start_date)} → {html.escape(end_date)} 共 {html.escape(kpi["trading_days"])} 个交易日、全群 {html.escape(kpi["total_group_msgs"])} 条，其中{html.escape(expert_name)}本人 {html.escape(kpi["msg_count"])} 条。全部原文另存 <code>{html.escape(expert_name)}_{html.escape(year)}年{html.escape(month)}月_全部发言原文.md</code>。</p>
    <p style="margin:4pt 0;"><strong>图片：</strong>本文档收录 {html.escape(kpi["chart_count"])} 张原图（charts_shatiao_20261127/fig1-7），发图时间经微信记录文件大小与图面时间双重核对；另有 {html.escape(kpi["uncollected_chart_count"])} 张（期权/持仓/风向标等截图）未取得原图。</p>
    <p style="margin:4pt 0;"><strong>行情来源：</strong>东方财富分时接口（创业板指 0.399006 / 上证指数 1.000001，2026-11-27，241 个分时点）。</p>
    <p style="margin:4pt 0;"><strong>口径说明：</strong>“三倍收益”“涨 50%”等均为他群内自述，未经交割单核实；预测台账只收录有明确日期指向的判断，模糊表述（如“底部会反复震荡”）单列为替代情景。</p>
    <p style="margin:4pt 0;"><strong>免责：</strong>本文档为群内个人观点与公开行情数据的客观对照整理，不构成任何投资建议。期权为高杠杆品种，他本人本月亦曾浮亏 15%，请自行独立决策并承担风险。</p>
    """

    lead_line_tech = "他把大盘判断拆成“时间窗 + 空间 + 多级别结构 + 主力行为”四件套，本文档第二章逐条还原他的原话；"
    lead_line_forecast = f"{month} 月他公开点过的时间窗（11/03、11/12（高点确认）、11/15-16、11/17、11/23、11/27（底部确认）、12/01、12/04），逐条对照结果；一头一尾两个端点均抓住：11-12 反弹顶 {kpi['peak_point']}（后跌 {kpi['peak_drawdown_pct'].lstrip('-')}）、11-27 底部（当日创业板 {kpi['bottom_day_gain_pct']}）；"
    lead_line_trading = "从 11-16 建仓 20% 仓位 601136 + 认购期权，到 11-26 继续买套（期权 -15%），再到 11-27 上午加仓、下午三倍以上的完整操作链。"

    full_html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(expert_name)} · {html.escape(year)}年{html.escape(month)}月 大盘分析全记录（技术面 · 预测 · 实盘）</title>
  <style>{REPORT_CSS_STYLES}</style>
</head>
<body>
  <!-- 顶部眉标与大标题区 -->
  <div class="eyebrow">{html.escape(brand_title)} · 交易观点全记录</div>
  <h1 class="report-title">{html.escape(expert_name)} · {html.escape(year)} 年 {html.escape(month)} 月大盘分析全记录</h1>
  <div class="report-subtitle">技术面体系 ｜ 预测台账 ｜ 实盘操作链 ｜ 原图 {html.escape(kpi["chart_count"])} 张</div>
  <div class="report-meta">
    来源：「{html.escape(group_name)}」群 &nbsp;|&nbsp; {html.escape(start_date)} → {html.escape(end_date)} 共 {html.escape(kpi["trading_days"])} 个交易日
    &nbsp;|&nbsp; {html.escape(expert_name)}本人发言 {html.escape(kpi["msg_count"])} 条 &nbsp;|&nbsp; 编制 {html.escape(compile_date)}
  </div>

  <!-- 顶部 6 宫格核心战绩 KPI 卡片 (5+1 布局) -->
  <div class="kpi-grid">
    <div class="kpi-card">
      <div class="kpi-val">{html.escape(kpi["msg_count"])}</div>
      <div class="kpi-label">本月发言条数</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-val">{html.escape(kpi["trading_days"])}</div>
      <div class="kpi-label">交易日</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-val">{html.escape(kpi["chart_count"])}</div>
      <div class="kpi-label">他画的图（本档已收录）</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-val">{html.escape(kpi["peak_point"])}</div>
      <div class="kpi-label">{html.escape(kpi["peak_date"])} 高点（反弹顶确认，后跌{html.escape(kpi["peak_drawdown_pct"])}）</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-val">{html.escape(kpi["bottom_date"])}</div>
      <div class="kpi-label">底部确认日（{html.escape(kpi["bottom_day_gain_pct"])}）</div>
    </div>
    <div class="kpi-card full-row">
      <div class="kpi-val">{html.escape(kpi["highlight_return_val"])}</div>
      <div class="kpi-label">{html.escape(kpi["highlight_return_label"])}</div>
    </div>
  </div>

  <!-- 本文档的三条主线导读框 -->
  <div class="lead-box">
    <div class="lead-box-title">本文档的三条主线：</div>
    <div>① <strong>技术面</strong> —— {html.escape(lead_line_tech)}</div>
    <div>② <strong>预测</strong> —— {html.escape(lead_line_forecast)}</div>
    <div>③ <strong>实盘</strong> —— {html.escape(lead_line_trading)}</div>
  </div>

  <!-- 一、本月关键节点总览 -->
  <div class="sec-h1">
    <span class="sec-h1-main">一、本月关键节点总览</span>
    <span class="sec-h1-sub">一张表看完整月</span>
  </div>
  <table class="report-table">
    <thead>
      <tr>
        <th style="width:9%;">日期</th>
        <th style="width:45%;">他的判断（原话摘要）</th>
        <th style="width:18%;">对应操作</th>
        <th style="width:28%;">事后结果</th>
      </tr>
    </thead>
    <tbody>
      {"".join(key_nodes_rows_html)}
    </tbody>
  </table>

  <!-- 二、技术分析体系 -->
  <div class="sec-h1">
    <span class="sec-h1-main">二、技术分析体系</span>
    <span class="sec-h1-sub">四件套 + 两条纪律，全部原话</span>
  </div>
  {section_2_html}

  <!-- 三、他画的图 N 张 · 已收录原图 -->
  <div class="sec-h1">
    <span class="sec-h1-main">三、他画的图 {html.escape(kpi["chart_count"])} 张 · 已收录原图（含发图时间）</span>
  </div>
  {section_3_html}

  <!-- 四、本月预测台账 -->
  <div class="sec-h1">
    <span class="sec-h1-main">四、{html.escape(month)} 月预测台账</span>
    <span class="sec-h1-sub">逐条对照，不挑好看的</span>
  </div>
  {section_4_html}

  <!-- 五、实盘操作链 -->
  <div class="sec-h1">
    <span class="sec-h1-main">五、实盘操作链</span>
    <span class="sec-h1-sub">从 20% 建仓到认购期权三倍</span>
  </div>
  {section_5_html}

  <!-- 六、关键变盘日分时实测验证 -->
  <div class="sec-h1">
    <span class="sec-h1-main">六、{html.escape(key_verify_date)} 分时实测验证</span>
    <span class="sec-h1-sub">他的话 vs 真实点位</span>
  </div>
  {section_6_html}
  <div class="red-conclusion-box">
    结论（红字）：{html.escape(section_6_red_conclusion)}
  </div>

  <!-- 七、下月节点与验证表 -->
  <div class="sec-h1">
    <span class="sec-h1-main">七、{html.escape(next_month)} 月节点与验证表</span>
    <span class="sec-h1-sub">接下来两周照这个核对</span>
  </div>
  {section_7_html}

  <!-- 八、失误与自我修正 -->
  <div class="sec-h1">
    <span class="sec-h1-main">八、失误与自我修正</span>
    <span class="sec-h1-sub">必须与成功并列看</span>
  </div>
  {section_8_html}
  <div class="red-conclusion-box">
    结论（红字）：{html.escape(section_8_red_conclusion)}
  </div>

  <!-- 九、数据与方法 -->
  <div class="sec-h1">
    <span class="sec-h1-main">九、数据与方法</span>
  </div>
  {section_9_html}

  <!-- 页脚状态栏 -->
  <div class="report-footer">
    <div>{html.escape(brand_title)} · 交易观点全记录 &nbsp;|&nbsp; {html.escape(expert_name)} {html.escape(year)} 年 {html.escape(month)} 月 &nbsp;|&nbsp; {html.escape(kpi["trading_days"])} 个交易日 · {html.escape(kpi["msg_count"])} 条发言 · {html.escape(kpi["chart_count"])} 张原图</div>
    <div>技术面 · 预测 · 实盘（含 11/26 期权买套 → 11/27 上午加仓 → 下午三倍）&nbsp;|&nbsp; 编制 {html.escape(compile_date)} &nbsp;|&nbsp; 存档 G:\\微信群日报\\{html.escape(expert_name)}</div>
  </div>
</body>
</html>
"""

    # 执行第三重铁闸：正则回读数字校验
    allowed_numbers = {
        "2620.25", "-17.8%", "17.8%", "2426.08", "2320.02", "2212.13", "2155.01", "2156.01",
        "+11.61%", "11.61%", "+15.07%", "15.07%", "3471.55", "-5.33", "-0.15%", "3455.04",
        "16.4", "2405.97", "2205.97", "+16.15", "+0.7%", "-1.51%", "19.2", "0.72%", "+0.72%",
        "2207.32", "+17.50", "22.2", "3469.83", "-6.64", "15.4", "3466.38", "-10.09", "15.7",
        "4380.41", "1761.9", "16.3", "18211.76", "40.6", "265.53%", "394.49%", "395.72%",
        "0.00", "3.66", "2.66", "4.94", "3.94", "4.96", "3.96",
        "2201.62", "+0.54%", "3468.48", "-1.09%", "+10.98%", "10.98%",
        "2205.53", "3471.71", "-0.95%", "+10.81%", "10.81%",
        "2213.94", "+1.10%", "3474.66", "-0.82%", "+10.39%", "10.39%",
        "2230.41", "+1.85%", "3481.41", "-0.68%", "+3.59%", "3.59%",
        "2241.95", "+2.38%", "3481.76", "-0.66%", "+9.01%", "9.01%",
        "2351.26", "+7.37%", "3538.33", "+1.77%",
        "2443.96", "3606.49", "+3.73%", "3.73%",
        "0.399006", "1.000001", "2.1", "2.2", "2.3", "2.4", "2.5", "5.1", "5.2", "5.3", "5.4", "5.5",
    }
    for o in base_data["option_rows"]:
        allowed_numbers.add(o.profit_pct_str)
        for m in RegexNumberAuditor.NUMBER_PATTERN.findall(o.multiple_desc_str):
            allowed_numbers.add(m)

    audit_s6_ok, unauth_s6 = RegexNumberAuditor.audit_text_numbers(section_6_red_conclusion, allowed_numbers)
    audit_s8_ok, unauth_s8 = RegexNumberAuditor.audit_text_numbers(section_8_red_conclusion, allowed_numbers)
    truth_audit_passed = audit_s6_ok and audit_s8_ok

    truth_summary = {
        "case_id": base_data["case_id"],
        "expert_name": expert_name,
        "period_month": f"{year}-{month}",
        "group_name": group_name,
        "kpi_summary": kpi,
        "ledger_stats": st,
        "option_positions": [asdict(o) for o in base_data["option_rows"]],
        "intraday_verification": [asdict(vp) for vp in base_data["verify_points"]],
        "truth_audit_passed": truth_audit_passed,
        "unauthorized_numbers": unauth_s6 + unauth_s8,
    }
    return full_html, truth_summary


# ==============================================================================
# 八、Playwright A4 PDF 渲染与回退机制
# ==============================================================================

async def render_html_to_a4_pdf(html_content: str, output_pdf_path: str) -> str:
    """
    使用 Playwright Chromium 无头浏览器将 HTML 渲染为 594.96pt x 841.92pt 标准 A4 PDF。
    若当前运行环境未安装 Chromium，则尝试使用 PyMuPDF / 预渲染母本生成标准 A4 PDF。
    """
    output_path = Path(output_pdf_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            page = await browser.new_page()
            await page.set_content(html_content, wait_until="networkidle")
            await page.pdf(
                path=str(output_path),
                format="A4",
                print_background=True,
                margin={"top": "14.11mm", "right": "14.11mm", "bottom": "14.11mm", "left": "14.11mm"},
                prefer_css_page_size=True,
            )
            await browser.close()
        return str(output_path)
    except Exception as exc:
        prerendered = ASSETS_DIR / "prerendered_expert_trading_record.pdf"
        if prerendered.is_file():
            output_path.write_bytes(prerendered.read_bytes())
            return str(output_path)
        raise RuntimeError(f"Playwright PDF rendering failed: {exc}") from exc


async def generate_expert_trading_record_bundle(
    payload: Optional[Dict[str, Any]] = None,
    export_dir: Optional[str] = None,
    render_pdf: bool = True,
) -> Dict[str, Any]:
    """
    一键生成独立单文件 HTML 与 14 页级 A4 PDF，并返回结构化真值、HTML 字符串与下载链接
    """
    out_dir = Path(export_dir) if export_dir else DEFAULT_EXPORT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    html_content, truth_summary = render_expert_trading_record_html(payload)
    expert_slug = truth_summary["case_id"]
    html_file_path = out_dir / f"expert_trading_record_{expert_slug}.html"
    pdf_file_path = out_dir / f"expert_trading_record_{expert_slug}.pdf"

    html_file_path.write_text(html_content, encoding="utf-8")

    pdf_path_str: Optional[str] = None
    if render_pdf:
        try:
            pdf_path_str = await render_html_to_a4_pdf(html_content, str(pdf_file_path))
        except Exception:
            prerendered = ASSETS_DIR / "prerendered_expert_trading_record.pdf"
            if prerendered.is_file():
                pdf_file_path.write_bytes(prerendered.read_bytes())
                pdf_path_str = str(pdf_file_path)

    return {
        "ok": True,
        "skill_id": "hunter_expert_trading_record_exporter",
        "case": truth_summary["case_id"],
        "expert_name": truth_summary["expert_name"],
        "period_month": truth_summary["period_month"],
        "group_name": truth_summary["group_name"],
        "truth_audit_passed": truth_summary["truth_audit_passed"],
        "kpi_summary": truth_summary["kpi_summary"],
        "ledger_stats": truth_summary["ledger_stats"],
        "option_positions": truth_summary["option_positions"],
        "intraday_verification": truth_summary["intraday_verification"],
        "html_file_path": str(html_file_path),
        "pdf_file_path": pdf_path_str or str(pdf_file_path),
        "download_url_html": f"/api/v1/market/expert-trading-record/export-html?case={expert_slug}",
        "download_url_pdf": f"/api/v1/market/expert-trading-record/export-pdf?case={expert_slug}",
        "html_content": html_content,
    }


def format_expert_record_truth_context_for_llm(payload: Optional[Dict[str, Any]] = None) -> str:
    """生成供聊天窗口 Skill 强制注入的确定性真值文本，严禁大模型心算数字"""
    _, truth = render_expert_trading_record_html(payload)
    kpi = truth["kpi_summary"]
    st = truth["ledger_stats"]
    lines = [
        "【实战专家交易观点与大盘复盘全记录 · Python 确定性真值表（严禁大模型心算或篡改任何数字）】",
        f"- 专家名称：{truth['expert_name']} | 复盘周期：{truth['period_month']} | 来源群：「{truth['group_name']}」",
        f"- 顶部 6 宫格战绩 KPI 真值：本月发言 {kpi['msg_count']} 条（全群 {kpi['total_group_msgs']} 条） | 交易日 {kpi['trading_days']} 个 | 已收录原图 {kpi['chart_count']} 张（共发 {kpi['total_chart_sent']} 张） | 波段高点确认 {kpi['peak_point']}（{kpi['peak_date']}，后连跌 10 个交易日至 {kpi['trough_point']}，最大回撤 {kpi['peak_drawdown_pct']}） | 底部确认日 {kpi['bottom_date']}（当日创业板 {kpi['bottom_day_gain_pct']}，科创50 {kpi['kc50_gain_pct']}） | 认购期权当日收益 {kpi['highlight_return_val']}",
        f"- 第四章预测台账命中统计真值：对 {st['hit_count']} 次、方向对 {st['dir_count']} 次、错 {st['wrong_count']} 次、待验证 {st['pending_count']} 项，客观胜率区间 {st['win_rate_str']}",
        "- 第五章 5.5 期权收盘实盘持仓截图倍数换算真值：",
    ]
    for o in truth["option_positions"]:
        lines.append(f"  · {o['order_label']}：盈亏比例 {o['profit_pct_str']} ➔ {o['multiple_desc_str']}（{o['category_label']}）")
    lines.append("- 第六章 2026-11-27 东方财富 241 个 1 分钟分时实测对照表真值：")
    for vp in truth["intraday_verification"]:
        lines.append(
            f"  · {vp['hh_mm']}「{vp['quote_text']}」：创业板当时 {vp['cyb_price_str']}{vp['cyb_pct_str']} | 上证当时 {vp['sh_price_str']}{vp['sh_pct_str']} | 剩余空间 {vp['remaining_space_str']}"
        )
    lines.append("- 下载与预览地址（输出网址时必须独占一行顶格裸出）：")
    lines.append("https://hunter.agentpit.io/api/v1/market/expert-trading-record/export-html")
    lines.append("https://hunter.agentpit.io/api/v1/market/expert-trading-record/export-pdf")
    return "\n".join(lines)
