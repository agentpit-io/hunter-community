---
name: hunter_index_macd_divergence_alert
description: 当用户询问大盘今天会不会见底或见顶、上证指数/创业板指/科创50/沪深300有没有分时或60分钟/日线/周线MACD底背离或顶背离、现在反弹能持续几天、是不是小级别反抽高点、或者点击盘中自动弹出的“大盘MACD背离预警卡”时自动触发。基于约翰·墨菲技术框架、波浪理论三大铁律及“5m→15m→30m→60m→日线→周线”多周期背离齿轮递进与时空共振体系，输出六大宽基指数多周期背离雷达表、前高前低DIF真值对比、黄金分割与时间窗四维验真及失效防守边界。
user-invocable: true
allowed-tools: mcp__broker_market__scan_index_macd_divergence mcp__broker_market__get_market_overview mcp__broker_market__get_kline
version: 1.0.0
author: Hunter Research Team
license: Apache-2.0
metadata:
  tags:
    - 大盘指数
    - MACD顶底背离
    - 分时背离
    - 多周期共振
    - 时空共振
    - 波浪理论
    - 盘中预警
hunter:
  display_name: "大盘多周期MACD背离哨兵"
  icon: "📈"
  category: "快速判断"
  brand: "实战专家 × HunterCode 智能体投研共创实验室"
  prompt_tpl: "请先调用大盘多周期 MACD 背离工具，再按结论优先的六行骨架输出：信号灯、操作口径、有效期、升级条件、失效条件、免责；数字只引用工具返回的 render_hints，不要复述大表。"
  needs_tools:
    - broker_market_scan_index_macd_divergence
    - broker_market_get_market_overview
    - broker_market_get_kline
  needs_data:
    - index_multi_period_kline
---

# 大盘指数多周期与分时 MACD 顶底背离共振哨兵（Standard Skill Playbook）

## 一、技能定位与触发场景

本技能将资深技术派专家实战验证的**「多周期 MACD 背离齿轮递进法则 + 艾略特波浪理论 C5 浪衰竭识别 + 黄金分割空间支撑 + 斐波那契时间窗口 + 左右侧量能确认」**五大经典框架，工程化为猎鹿人（Hunter）平台的标准化投研分析与自动预警能力。专门聚焦 **6 大核心大盘宽基指数**（上证指数 `000001.SH`、创业板指 `399006.SZ`、科创50 `000688.SH`、深证成指 `399001.SZ`、沪深300 `000300.SH`、中证500 `000905.SH`）。

### 典型触发场景
1. **盘中自动预警卡片点击触发**：盘中策略检测到某一大盘指数在 `15分钟 / 30分钟 / 60分钟 / 日线 / 周线` 触发顶背离或底背离，用户点击弹窗上的「立即用猎鹿人深度拆解」。
2. **盘中分时高低点判断**：用户问“今天大盘拉起来能追吗？是不是分时顶背离高点？”或“早盘急跌有没有出 15 分钟/30 分钟底背离？”。
3. **波段级别与持续时间诊断**：用户问“创业板指 60 分钟底背离了吗？这波反弹能管几天？什么时候能升级成日线底背离？”。
4. **多指数同步性与磨底阶段体检**：用户问“现在大盘见底了吗？上证和创业板同步了吗？属于左侧磨底还是右侧放量确认？”。

---

## 二、执行工作流（Step 1 ~ Step 2）

### Step 1：先调用真实数据工具（严禁心算）
1. 必须先调用 `mcp__broker_market__scan_index_macd_divergence`（opencode 侧显示为 `mcp__broker_market__scan_index_macd_divergence`，认准本名 `scan_index_macd_divergence`）获取真值。
2. 若某周期工具暂未返回数据，对应内容一律写 `—`，严禁估算 DIF/DEA 或用 `0` 填充。

### Step 2：只输出 6 行正文（≤ 200 字）
所有文案直接引用工具返回的 `render_hints`，不得改写数字：

1. 信号灯：`signal_light` + `headline`
2. 操作口径：`one_liner`
3. 有效期：`expected_duration`
4. 升级条件：`upgrade_condition`
5. 失效条件：`invalidation.text`
6. 免责：仅供技术结构复盘，不构成投资建议。

**硬性禁止**
- 禁止输出 6×6 大表、四维长表，禁止逐格复述 DIF/DEA。
- 禁止解释“什么是 MACD / 背离 / 黄金分割”，图注由前端富卡片承担。
- 数字只允许引用 `render_hints.metrics` 与 `invalidation`；无数据写 `—`。
- 禁止编造点位、DIF、有效期；图表由前端卡片渲染，正文不要重复图里的数字。

---

## 三、反幻觉与合规硬约束（铁律）

1. **零编造数字铁律**：文中的所有指数点位、涨跌幅、`DIF/DEA/MACD` 数值、黄金分割位、运行周期数，必须 100% 来自工具返回结果。工具未返回的字段一律写 `—`，严禁使用任何历史复盘文档中的旧数字冒充今日行情。
2. **纯中文大白话沟通**：严禁输出中英混杂的黑话（如禁止直接甩 `Bullish Divergence`、`Timeframe`、`Fibonacci Retracement`），一律使用「底背离」「顶背离」「时间窗口」「黄金分割支撑位」「小齿轮带大齿轮」。
3. **严守投研工具合规底线**：所有输出仅作为公开经典技术分析理论（MACD、波浪理论、黄金分割）的客观结构拆解与教学复盘参考，严禁出现“保证赚钱”、“立刻满仓买入”、“必涨无疑”等违规荐股与收益承诺用语。

<!-- HCA:BEGIN 由 tools/build_skills.py 生成，勿手改 -->

## 参数

用户这次调用带的参数（可能为空）：

$ARGUMENTS

参数为空时，先问清楚要看哪只标的再开工，**不要随便挑一只演示**。

## 工具名对照

上面正文提到的工具，在 AtomCode 里的真名是：

| 正文里的写法 | 实际要调的工具 |
|---|---|
| `broker_market_scan_index_macd_divergence` | `mcp__broker_market__scan_index_macd_divergence` |
| `broker_market_get_market_overview` | `mcp__broker_market__get_market_overview` |
| `broker_market_get_kline` | `mcp__broker_market__get_kline` |

**按右边那一列调。** 左边是 HunterCode opencode 版的命名，这套发行版里不存在。

<!-- HCA:END -->
