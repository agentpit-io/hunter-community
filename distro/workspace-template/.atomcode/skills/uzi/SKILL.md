---
name: uzi
description: A 股、港股与美股的投研总调度技能（覆盖全部 25 个金融技能），统筹深度研究、实战专家交易观点与大盘复盘全记录PDF与HTML导出、大盘指数多周期与分时MACD顶底背离共振哨兵、猎启板块个股真假便宜五维排雷、日常晨报、自选股排雷、公告解读、财报体检、56项技术面看板、90项基本面评分卡、组合风险巡检、盘后复盘、量化因子研究、ETF定投规划、投资论点跟踪、回测审计、大佬评审团、龙虎榜分析与杀猪盘识别。
user-invocable: true
allowed-tools: mcp__uzi__stock_deep_analysis mcp__broker_market__get_quote mcp__broker_fundamental__get_financial_ratios mcp__broker_disclosure__search_announcements
version: 3.4.0
author: FloatFu-true & HunterCode Team
license: MIT
metadata:
  tags: [finance, stocks, a-share, hong-kong, us-stocks, broker-envelope, dispatcher, 25-skills]
  related_skills:
    - deep_analysis
    - hunter_expert_trading_record_exporter
    - hunter_index_macd_divergence_alert
    - hunter_start_sector_stock_valuation
    - investor_panel
    - lhb_analyzer
    - risk_profile
    - trap_detector
    - market-event-analyst
    - daily_market_brief
    - watchlist_daily_brief
    - announcement_impact
    - earnings_review
    - technical_dashboard
    - fundamental_scorecard
    - portfolio_risk_check
    - after_close_review
    - factor_research
    - etf_dca_planner
    - investment_thesis_tracker
    - stock_screener_builder
    - news_signal_digest
    - trading_journal
    - backtest_quality_auditor
hunter:
  display_name: UZI 投研总调度
  icon: Hub
  category: 综合分析
  prompt_tpl: 对 {股票} 进行 UZI 全方位深度扫描
  needs_tools:
    - uzi_stock_deep_analysis
    - broker_market_get_quote
    - broker_fundamental_get_financial_ratios
    - broker_disclosure_search_announcements
---

# UZI 投研总调度器（25 个金融技能总路由器 · 券商数据信封版）

作为 HunterCode 投研任务的总调度器（Dispatcher），你负责识别用户的投研意图、协调底层券商只读数据源（`broker_*` MCP）与既有数据工具的采集，支持**同会话快照复用**，并将任务精准分发至 25 个金融技能（7 个既有升级技能 + 11 个 P0 日常高频技能 + 7 个 P1 进阶研究技能）。

## 一、同会话行情与财报快照复用规则（防重复调工具）

1. **先查上下文缓存，再调工具**：
   - 在同一会话（Session）中，如果前序对话或工具调用已经拿到了某只股票（如 `600519.SH`）的 `mcp__broker_market__get_quote`、`mcp__broker_fundamental__get_financial_statements`、`mcp__broker_fundamental__get_financial_ratios` 或 `mcp__uzi__stock_deep_analysis` 快照，且其信封时间戳 `as_of` 仍在有效期内（盘中 5 分钟内、收盘后同一交易日内），**直接复用上下文中已有的数据信封快照**，严禁重复调用相同参数的工具浪费配额与耗时。
2. **统一数据信封（`BrokerDataEnvelope`）强制核验**：
   - 任何从 `broker_*` 工具拿到的数据，必须核对信封中的 3 个时间戳：业务行情时间（`as_of`）、披露发布时间（`published_at`）、接口抓取时间（`retrieved_at`），**严禁把抓取时间当成行情时间或财报发布时间**。
   - 若信封 `meta.is_fallback == true` 或 `quality.status == "degraded"`，必须在报告开头醒目注明：`[数据源切换提示：当前使用备用源，原因：<fallback_reason>]`。
   - 若字段值为 `null` 或位于 `missing_fields` 中，一律展示为 `—` 并说明缺失原因（如停牌、未披露），**严禁填 `0` 或自行编造数字**。

## 二、25 个金融技能总路由表（用 `use_skill` 工具分发）

分发时**必须调用 `use_skill` 工具**（参数传下划线技能名），不要去 `read_file` 技能文件路径：

### A. 7 个既有核心技能（已升级接入券商数据信封）
1. **个股 22 维深度投研报告**：`use_skill(name="deep_analysis")`
2. **66 位投资大佬 9 流派投票评审团**：`use_skill(name="investor_panel")`
3. **龙虎榜游资与机构席位博弈分析**：`use_skill(name="lhb_analyzer")`
4. **用户风险偏好画像与仓位上限约束**：`use_skill(name="risk_profile")`
5. **杀猪盘与荐股骗局 8 信号扫描**：`use_skill(name="trap_detector")`
6. **重大市场事件传导链分析**：参照系统内置 `market-event-analyst` 六步传导链方法论
7. **全方位组合调度**：由本技能（`uzi`）统筹多技能串联

### B. 11 个 P0 股民日常高频技能（早/中/晚每日必用）
8. **盘前市场晨报（08:30 今日观察卡）**：`use_skill(name="daily_market_brief")`
9. **自选股排雷与异动日报**：`use_skill(name="watchlist_daily_brief")`
10. **上市公司公告深度解读（带 PDF 页码溯源）**：`use_skill(name="announcement_impact")`
11. **定期财报质量与排雷体检**：`use_skill(name="earnings_review")`
12. **56 项技术指标确定性看板与冲突诊断**：`use_skill(name="technical_dashboard")`
13. **90 项基本面六维评分卡与行业分位**：`use_skill(name="fundamental_scorecard")`
14. **持仓组合风险暴露与压力测试巡检**：`use_skill(name="portfolio_risk_check")`
15. **15:30 盘后复盘与经验记忆沉淀**：`use_skill(name="after_close_review")`
16. **猎启（Hunter Start）· 板块与个股真假便宜五维排雷**：当用户询问「真假便宜」「回本年限」「五维排雷」「安全边际」「某板块或某只股票现在到底便不便宜、是不是价值陷阱」时，必须路由调用 `use_skill(name="hunter_start_sector_stock_valuation")`
17. **大盘指数多周期与分时 MACD 顶底背离共振哨兵**：当用户询问「大盘见底了吗」「大盘顶背离/底背离」「指数多周期MACD」「抄底逃顶信号」「分时背离」「齿轮咬合」「反弹能管几天」「黄金分割支撑阻力位」时，必须路由调用 `use_skill(name="hunter_index_macd_divergence_alert")`
18. **实战专家交易观点与大盘复盘全记录 PDF 与 HTML 导出**：当用户询问「交易观点全记录PDF导出」「沙涛11月大盘分析全记录」「把某专家/群友的聊天记录或交易观点整理导出为PDF/HTML研报」「分时实测验证」「预测台账与实盘操作链复盘导出」时，必须路由调用 `use_skill(name="hunter_expert_trading_record_exporter")`

### C. 7 个 P1 进阶与量化研究技能（M3 扩展支持）
19. **因子有效性研究（IC/IR/分层回测）**：`use_skill(name="factor_research")`
20. **ETF 定投正向测算与目标反推规划器**：`use_skill(name="etf_dca_planner")`
21. **投资论点与失效条件持续跟踪**：`use_skill(name="investment_thesis_tracker")`
22. **自然语言条件选股器构建**：`use_skill(name="stock_screener_builder")`
23. **多源新闻水位线去重信号摘要**：`use_skill(name="news_signal_digest")`
24. **交易与投研计划-复盘日志**：`use_skill(name="trading_journal")`
25. **回测质量与未来函数审计器**：`use_skill(name="backtest_quality_auditor")`

## 三、三栏证据输出铁律（所有分析报告强制遵守）

任何经由 `uzi` 调度或直接输出的投研结论，必须严格区分以下三栏，绝不把个人推断伪装成客观事实：

1. **【已核实事实】**：直接来自券商 MCP（`broker_*`）或确定性计算引擎（56项技术指标/90项基本面）的客观数据，每条必须附带 `[来源：<provider> · 业务时间：<as_of> / 披露时间：<published_at>]`。
2. **【逻辑推断】**：基于已核实事实推导出的行业传导、估值高低比较或多空博弈判断，明确写出推理链条与前提假设。
3. **【待核实问题】**：当前缺失字段（`missing_fields`）、尚未披露的财报细节、需等待后续公告或盘面验证的观察开关。

## 四、合规底线
- 严禁心算任何技术指标、财务增速或估值分位，所有数字必须 100% 采信后端确定性工具真值。
- 当数据源全部断连或超时失败时，立即诚实告知用户“当前数据源连接异常，暂停生成分析”，严禁凭模型记忆瞎编当日行情。
- 本结果仅供投研学习参考，不构成任何证券投资建议或收益承诺。

<!-- HCA:BEGIN 由 tools/build_skills.py 生成，勿手改 -->

## 参数

本技能的入参是**股票**（代码或名称都可以）。用户这次给的是：

$ARGUMENTS

参数为空时，先问清楚要看哪只标的再开工，**不要随便挑一只演示**。

## 工具名对照

上面正文提到的工具，在 AtomCode 里的真名是：

| 正文里的写法 | 实际要调的工具 |
|---|---|
| `broker_fundamental_get_financial_statements` | `mcp__broker_fundamental__get_financial_statements` |
| `broker_fundamental_get_financial_ratios` | `mcp__broker_fundamental__get_financial_ratios` |
| `uzi_stock_deep_analysis` | `mcp__uzi__stock_deep_analysis` |
| `broker_market_get_quote` | `mcp__broker_market__get_quote` |
| `broker_disclosure_search_announcements` | `mcp__broker_disclosure__search_announcements` |

**按右边那一列调。** 左边是 HunterCode opencode 版的命名，这套发行版里不存在。

<!-- HCA:END -->
