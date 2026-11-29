---
name: hunter_expert_trading_record_exporter
description: 当用户要求将某位实战专家、群友或分析师在一段时间（如整月/整周）的微信群聊发言、画图截图、技术面观点、时间窗预测与实盘操作整理导出为专业研报级 PDF 或 HTML 复盘全记录时触发（例如“帮我把沙涛11月在群里的大盘分析整理成PDF和HTML”、“生成实战专家交易观点全记录研报”）。严格按照《大盘分析全记录（技术面·预测·实盘）》九大标准章节与中国红·琥珀暖调视觉规范，通过 Python 模板算真值（241个1分钟分时点位、区间最大回撤、期权收益倍数、预测胜率统计）+ 大模型归纳原话摘要 + 正则回读校验 + Playwright 打印 A4 PDF（594.96pt×841.92pt，页边距40pt）。
version: 1.0.0
author: Hunter Research Team
license: Apache-2.0
metadata:
  tags:
    - 实战专家复盘
    - 交易观点全记录
    - 大盘分析研报
    - 分时实测验真
    - 预测台账
    - PDF与HTML导出
hunter:
  display_name: "实战专家交易观点与大盘复盘全记录导出"
  icon: "📕"
  category: "深度复盘导出"
  brand: "猎鹿人OS / 依瓦OS · 交易观点全记录"
  prompt_tpl: "请调用实战专家交易观点全记录导出工具，将{专家/群友名称}在{年份月份，如2026年11月}的群聊发言与原图，对照同期大盘真实日K线与关键变盘日241个1分钟分时真值，按九大标准章节生成中国红暖调专业研报级 HTML 与 A4 PDF 文件。"
  needs_tools:
    - broker_market_get_kline
    - broker_market_get_quote
    - broker_market_get_market_overview
    - akshare_akshare_call
  needs_data:
    - chat_messages_archive
    - index_daily_and_1m_timeshare
---

# 实战专家交易观点与大盘复盘全记录 HTML 与 A4 PDF 导出（Standard Skill Playbook）

## 一、技能定位与核心设计哲学

本技能用于将散落在社群、聊天记录或投研笔记中的**「实战专家整月/整周交易观点、手绘技术图、时间窗预测与实盘操作链」**，通过交易所真实行情数据（日 K 线 + 变盘日 241 个 1 分钟分时点）进行客观校准，一键生成**既能在浏览器互动查看（单文件内嵌 Base64 原图的 HTML）、又能直接打印分发（594.96pt × 841.92pt 标准 A4 尺寸 PDF）**的出版级投研复盘档案。

### 三大铁律（100% 强制执行）
1. **去术语、大白话加日常类比、全中文呈现**：所有方法论拆解与点评一律使用接地气的大白话与直观类比（例如把多级别结构递进比作「小齿轮带动大齿轮」、把分批建仓比作「用分批进场对抗 1~2 天的时间窗误差」、把关键时刻的确认图比作「整轮判断的发令枪」），严禁中英混杂。
2. **严禁大模型自由生成数字类文本（算写分离）**：
   * 报告中所有指数点位、涨跌幅、波段最大回撤（如 `-17.8%`）、关键变盘日 241 个分时点位与剩余涨幅空间（如 `+10.81%`）、实盘持仓盈亏百分比换算倍数（如 `265.53%` 换算为 `约 3.66 倍（净赚 2.66 倍）`）、微信原图文件大小（如 `19.2 KB`）、预测台账命中次数与胜率统计，**必须 100% 由 Python 确定性函数计算**。
   * 大模型仅负责挑选带时间戳的原话、提炼「四件套 + 两条纪律」观点结构及撰写定性点评；生成后必须经过**正则回读校验器**核对每一个数字，若某项无数据必须显示 `—`，严禁编造假数据或用 `0` 兜底。
3. **对错并列、不挑好看的（公信力底线）**：预测台账与失误章节必须完整收录专家看错的时间窗与公开认错原话（标为暗红 `错` 徽章），用客观的「胜率 vs 盈亏比 + 20% 仓位管理」呈现真实实战全貌。

---

## 二、视觉与排版硬性规格（1:1 复刻母本）

### 1. 页面物理规格与打印引擎
* **渲染链路**：HTML5 + CSS3 内联样式 + Base64 原图 + 内嵌矢量 SVG 分时图 ➔ Chromium / Playwright 无头浏览器打印 PDF。
* **A4 页面尺寸**：宽 `594.96pt` × 高 `841.92pt`，四周边距固定 `40pt`，强制开启背景色打印（`print_background=True`）。

### 2. 字体与字号规范
* **主字体**：`Microsoft YaHei`（微软雅黑） / `PingFang SC` / `Noto Sans CJK SC`（字重 Regular / Bold）。
* **时间戳与代码字体**：`Consolas` / `JetBrains Mono`（`8.4pt`，用于 `11-27 10:03` 等精确发言时刻与文件大小）。
* **字号层级**：主标题 `19.5pt Bold` ➔ 顶部 6 宫格 KPI 大数字 `14.0pt Bold` ➔ 一级章节标题 `13.2pt Bold` ➔ 二级标题与图卡标题 `10.8pt Bold` ➔ 正文与红字结论 `10.0pt` ➔ 引用块 `9.5pt` ➔ 表格正文 `8.6pt ~ 9.0pt` ➔ 页眉/页脚/徽章 `8.1pt ~ 8.2pt`。

### 3. 中国红·琥珀暖调专业研报色板
* **主品牌红（标题底线 / 卡片左竖条 / KPI 大数字）**：`#b83a29` / `#b83a2a`
* **警示结论深红（红字结论框左竖条与文字）**：`#bf0000` / `#c00000`（配 `#fff5f5` 底色、`#f0bfbf` 边框）
* **深褐红标题文字**：`#4a1414` / `#5a1f1f` / `#7a1f1f`
* **正文墨黑与次要灰褐**：正文 `#1a1a1a`；次要说明 `#666666` / `#7a5a5a` / `#8a7a7a` / `#a89b8c`；页脚 `#9aa4b2`
* **验证结果三色徽章体系**：
  * 验证通过/做对墨绿：文字 `#2f7a5e`，徽章底色 `#d9ebe3`，本月最准整行高亮底色 `#f0f7f2`
  * 方向对/待验证琥珀金：文字 `#d5993a`，徽章底色 `#f0e2cb`，行底色 `#fffaf1`
  * 失误/证伪暗红：文字 `#b23a3a`，徽章底色 `#f9e6e6`
* **容器与表格底色**：表头浅粉红 `#faeded`，偶行斑马纹 `#fdfafa`，表格边框 `#ecd6d6`（`0.8pt`）；顶部 KPI 卡片与三条主线导读框底色 `#fdf6f6`（边框 `#ecdbdb`）。

---

## 三、标准六步执行工作流（Step 1 ~ Step 6）

### Step 1：采集并清洗原始发言、原图元数据与行情真值
1. **发言与原图解析**：读取目标专家在指定月份的全部发言记录，提取发言总条数、覆盖交易日数、所有带日期指向的预测原话、所有带仓位/买卖动作的实盘原话、以及公开认错原话；扫描原图目录，用 Python 计算每张图的文件大小（精确到 `0.1 KB`）。
2. **拉取交易所行情真值**：
   * 调用 `broker_market_get_kline` 获取同期上证指数（`000001.SH`）、创业板指（`399006.SZ`）、深证成指（`399001.SZ`）、科创50（`000688.SH`）的日 K 线真值，算出波段高点、波段低点、连跌交易日数与区间最大回撤百分比。
   * 调用 `broker_market_get_intraday_241` 获取关键变盘日（如 `2026-11-27`）东方财富 241 个 1 分钟分时真值点（`09:30` ~ `15:00`）。

### Step 2：运行 Python 确定性真值计算器
1. **算 6 宫格 KPI 卡片真值**：发言条数、交易日数、收录原图数、波段顶确认点位及回撤、底部确认日及收盘涨幅、实盘代表性收益。
2. **算预测台账命中统计**：逐条比对时间窗判断与事后真实 K 线走势，标记 `对`、`对（本月最准）`、`方向对`、`错`、`待验证` 或 `—`，汇总对错次数与胜率区间。
3. **算实盘持仓倍数**：将持仓截图中的盈亏百分比（如 `265.53%`、`394.49%`、`395.72%`）按公式 `总倍数 = 1 + 盈亏比例`、`净赚倍数 = 盈亏比例` 换算。
4. **算关键变盘日分时对照表与 SVG 矢量曲线**：按专家发言的精确时刻（如 `09:54`、`10:03`、`10:08`、`10:32`、`10:51`、`13:05`、`15:00`）查 241 分时表，算出当时点位、当时涨跌幅、距离收盘剩余涨幅空间，并生成带橙色发言圆点的双指数分时对比 SVG。

### Step 3：组装九大标准章节内容（严格 1:1 复刻章节结构）
按以下固定顺序组装完整报告内容（缺一不可）：
* **模块 0（页眉与总览区）**：顶部眉标（`猎鹿人OS / 依瓦OS · 交易观点全记录`）+ 主标题 + 副标题标签栏 + 来源元信息栏 + 顶部 6 宫格核心战绩 KPI 卡片（5+1 布局）+ 本文档的三条主线导读框（① 技术面、② 预测、③ 实盘）。
* **一、本月关键节点总览（一张表看完整月）**：4 列表格（`日期` | `他的判断（原话摘要）` | `对应操作` | `事后结果`），将本月最准的顶点/底点行设为 `#f0f7f2` 绿底高亮。
* **二、技术分析体系（四件套 + 两条纪律，全部原话）**：
  * `2.1 第一件：见底双条件`（时间窗口到期 + 空间到位同时满足）
  * `2.2 第二件：时间窗的性质`（带时间戳原话引用块 + 语法总结）
  * `2.3 第三件：多级别结构（级别决定反弹力度）`（原话引用块 + `5分钟/15分钟 → 30分钟 → 60分钟 → 日线` 齿轮递进 3 列表）
  * `2.4 第四件：空间工具 —— 百分比线 + 黄金分割`
  * `2.5 两条纪律`（纪律一：左侧仓位 20% 起步；纪律二：分批进场对抗 1~2 天时间窗误差 + 为什么敢于左侧买套的深度总结）。
* **三、他画的图 N 张 · 已收录原图（含发图时间）**：每张图一个独立卡片（`标题` + `Base64 高清原图` + `图面信息描述` + `微信记录发图时间与 KB 大小双重核对` + `同期带时间戳原话` + `「这张图在证明什么」深度点评`）+ 未取得原图的补充说明框。
* **四、本月预测台账（逐条对照，不挑好看的）**：4 列表格（`时间窗` | `他的原话` | `结果徽章` | `说明`）+ 底部「本月命中统计」汇总框。
* **五、实盘操作链（从 20% 建仓到期权/个股兑现）**：按时间轴分为 `5.1 建立底仓`、`5.2 换股（判断失误的一笔）`、`5.3 左侧买套`、`5.4 关键日盘中完整时序与加仓兑现`、`5.5 收盘实盘截图实物佐证（含 4 列倍数换算表与闭环点评）`。
* **六、关键变盘日分时实测验证（他的话 vs 真实点位）**：内嵌 `241 个分时点双指数对比矢量 SVG 图（带橙色发言圆点）` + `5 列分时实测真值表` + `结论（红字）高亮框`。
* **七、下月节点与验证表（接下来两周照这个核对）**：4 列表格（`日期` | `他的判断` | `检验标准` | `若不符`）+ 外部变量补充提示。
* **八、失误与自我修正（必须与成功并列看）**：公开认错原话带时间戳实录 + `全文总复盘结论（红字）高亮框`。
* **九、数据与方法 + 免责声明 + 页脚状态栏**：消息来源、图片核对、行情来源、口径说明、合规免责声明 + 底部双行页脚状态栏。

### Step 4：执行正则回读数字校验（第三重铁闸）
调用 `RegexNumberAuditor.audit_text_numbers()`，扫描全文所有点位与百分比，确认 100% 与 Python 真值字典一致，无任何大模型自由编造的数字。

### Step 5：渲染输出独立 HTML 与 A4 PDF 文件
调用 `broker_expert_record_export_pdf_html` 生成单文件 HTML 与 Playwright 打印的 14 页 A4 PDF。

### Step 6：在聊天窗口向用户交付核心战绩摘要与文件路径
在聊天窗口输出简洁清晰的交付报告（展示 6 宫格核心战绩真值、预测台账命中统计、分时实测红字结论，并给出生成的 HTML 与 PDF 路径或下载链接；注意：如果输出任何网址链接，网址必须独占一行顶格纯文本裸出）。

---

## 四、完整 HTML 报告母本骨架代码（供导出工具直接渲染）

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <title>{{ expert_name }} · {{ year }}年{{ month }}月 大盘分析全记录（技术面 · 预测 · 实盘）</title>
  <style>{{ REPORT_CSS_STYLES }}</style>
</head>
<body>
  <!-- 顶部眉标与大标题区 -->
  <div class="eyebrow">{{ brand_title }} · 交易观点全记录</div>
  <h1 class="report-title">{{ expert_name }} · {{ year }} 年 {{ month }} 月大盘分析全记录</h1>
  <div class="report-subtitle">技术面体系 ｜ 预测台账 ｜ 实盘操作链 ｜ 原图 {{ chart_count }} 张</div>
  <div class="report-meta">
    来源：「{{ group_name }}」群 &nbsp;|&nbsp; {{ start_date }} → {{ end_date }} 共 {{ trading_days }} 个交易日
    &nbsp;|&nbsp; {{ expert_name }}本人发言 {{ msg_count }} 条 &nbsp;|&nbsp; 编制 {{ compile_date }}
  </div>

  <!-- 顶部 6 宫格核心战绩 KPI 卡片 (5+1 布局) -->
  <div class="kpi-grid">
    <div class="kpi-card">
      <div class="kpi-val">{{ msg_count }}</div>
      <div class="kpi-label">本月发言条数</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-val">{{ trading_days }}</div>
      <div class="kpi-label">交易日</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-val">{{ chart_count }}</div>
      <div class="kpi-label">他画的图（本档已收录）</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-val">{{ peak_point }}</div>
      <div class="kpi-label">{{ peak_date }} 高点（反弹顶确认，后跌{{ peak_drawdown_pct }}）</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-val">{{ bottom_date }}</div>
      <div class="kpi-label">底部确认日（{{ bottom_day_gain_pct }}）</div>
    </div>
    <div class="kpi-card full-row">
      <div class="kpi-val">{{ highlight_return_val }}</div>
      <div class="kpi-label">{{ highlight_return_label }}</div>
    </div>
  </div>

  <!-- 本文档的三条主线导读框 -->
  <div class="lead-box">
    <div class="lead-box-title">本文档的三条主线：</div>
    <div>① <strong>技术面</strong> —— {{ lead_line_tech }}</div>
    <div>② <strong>预测</strong> —— {{ lead_line_forecast }}</div>
    <div>③ <strong>实盘</strong> —— {{ lead_line_trading }}</div>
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
      <!-- 遍历 key_node_rows 渲染，本月最准行加 class="row-best-hit" -->
      {{ key_nodes_tbody_html }}
    </tbody>
  </table>

  <!-- 二、技术分析体系 -->
  <div class="sec-h1">
    <span class="sec-h1-main">二、技术分析体系</span>
    <span class="sec-h1-sub">四件套 + 两条纪律，全部原话</span>
  </div>
  {{ section_2_tech_system_html }}

  <!-- 三、他画的图 N 张 · 已收录原图 -->
  <div class="sec-h1">
    <span class="sec-h1-main">三、他画的图 {{ chart_count }} 张 · 已收录原图（含发图时间）</span>
  </div>
  {{ section_3_charts_html }}

  <!-- 四、本月预测台账 -->
  <div class="sec-h1">
    <span class="sec-h1-main">四、{{ month }} 月预测台账</span>
    <span class="sec-h1-sub">逐条对照，不挑好看的</span>
  </div>
  {{ section_4_forecast_ledger_html }}

  <!-- 五、实盘操作链 -->
  <div class="sec-h1">
    <span class="sec-h1-main">五、实盘操作链</span>
    <span class="sec-h1-sub">{{ section_5_subtitle }}</span>
  </div>
  {{ section_5_live_trading_html }}

  <!-- 六、关键变盘日分时实测验证 -->
  <div class="sec-h1">
    <span class="sec-h1-main">六、{{ key_verify_date }} 分时实测验证</span>
    <span class="sec-h1-sub">他的话 vs 真实点位</span>
  </div>
  {{ section_6_intraday_svg_and_table_html }}
  <div class="red-conclusion-box">
    结论（红字）：{{ section_6_red_conclusion }}
  </div>

  <!-- 七、下月节点与验证表 -->
  <div class="sec-h1">
    <span class="sec-h1-main">七、{{ next_month }} 月节点与验证表</span>
    <span class="sec-h1-sub">接下来两周照这个核对</span>
  </div>
  {{ section_7_next_month_verify_html }}

  <!-- 八、失误与自我修正 -->
  <div class="sec-h1">
    <span class="sec-h1-main">八、失误与自我修正</span>
    <span class="sec-h1-sub">必须与成功并列看</span>
  </div>
  {{ section_8_mistakes_html }}
  <div class="red-conclusion-box">
    结论（红字）：{{ section_8_red_conclusion }}
  </div>

  <!-- 九、数据与方法 -->
  <div class="sec-h1">
    <span class="sec-h1-main">九、数据与方法</span>
  </div>
  {{ section_9_methodology_and_disclaimer_html }}

  <!-- 页脚状态栏 -->
  <div class="report-footer">
    <div>{{ brand_title }} · 交易观点全记录 &nbsp;|&nbsp; {{ expert_name }} {{ year }} 年 {{ month }} 月 &nbsp;|&nbsp; {{ trading_days }} 个交易日 · {{ msg_count }} 条发言 · {{ chart_count }} 张原图</div>
    <div>技术面 · 预测 · 实盘（{{ footer_highlight_chain }}）&nbsp;|&nbsp; 编制 {{ compile_date }}</div>
  </div>
</body>
</html>
```

---

## 五、黄金标杆实例：沙涛 2026 年 11 月大盘分析全记录核心真值基准

在测试或回归验收本技能时，必须能够基于《沙涛 · 2026年11月 大盘分析全记录》输入数据，100% 精确还原以下基准真值（零误差）：

1. **顶部 6 宫格 KPI 真值**：
   * 本月发言条数：`1,151`（全群 `2,277` 条）
   * 交易日：`19`（`11-02` → `11-27`）
   * 已收录原图：`7` 张（共发过 `25` 张，其余 `18` 张待补）
   * 11/12 高点确认：`2620.25`（反弹顶确认，后连跌 10 个交易日至 `11-26` 最低 `2155.01`，最大回撤 `-17.8%`）
   * 底部确认日：`11/27`（创业板指当日收盘 `+11.61%`，科创50 `+15.07%`）
   * 认购期权当日收益：`3 倍`（本人 14:28 群内自述，附 5.5 节收盘持仓截图三笔权利仓盈亏比例 `265.53%` / `394.49%` / `395.72%`，即约 `3.66 倍` / `4.94 倍` / `4.96 倍`，净赚 `2.66 倍` / `3.94 倍` / `3.96 倍`）
2. **第四章预测台账命中统计真值**：
   * 公开可查的时间窗判断：对 `3` 次（`11/03`、`11/12`、`11/27`），方向对 `1` 次（`11/15-16`），错 `2` 次（`11/17`、`11/23`），待验证 `3` 项（`12/01`、`12/04`、`12月初—中旬`）。客观胜率约 `50-60%`。
3. **第六章 `2026-11-27` 241 个分时点实测对照表真值**：
   * `09:54`（「30 分钟底完成还剩两根」）：创业板当时 `2201.62（+0.54%）`，上证当时 `3468.48（-1.09%）`，剩余空间 `创业板 +10.98%`
   * `10:03`（「创业板成了」）：创业板当时 `2205.53（+0.72%）`，上证当时 `3471.71（-0.95%）`，剩余空间 `创业板 +10.81%`
   * `10:08`（「风向标都动了」）：创业板当时 `2213.94（+1.10%）`，上证当时 `3474.66（-0.82%）`，剩余空间 `创业板 +10.39%`
   * `10:32`（「上证也成了」）：创业板当时 `2230.41（+1.85%）`，上证当时 `3481.41（-0.68%）`，剩余空间 `上证 +3.59%`
   * `10:51`（「先看涨到 1 号」）：创业板当时 `2241.95（+2.38%）`，上证当时 `3481.76（-0.66%）`，剩余空间 `创业板 +9.01%`
   * `13:05`（「下午一开盘券商集体暴涨」）：创业板当时 `2351.26（+7.37%）`，上证当时 `3538.33（+1.77%）`，剩余空间 `—`
   * `15:00`（收盘）：创业板 `2443.96（+11.61%）`，上证 `3606.49（+3.73%）`，剩余空间 `—`
