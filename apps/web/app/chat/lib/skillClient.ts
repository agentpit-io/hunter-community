// 能力面板 API 客户端 · 走 hermes-api /api/chat/skills
// 与 opencodeClient 分开:能力是我们自己的业务数据,不经 opencode

export interface SkillItem {
  key: string          // 内置为 quote/forecast…;自建为 custom:{id}
  builtin: boolean
  icon: string
  name: string
  short_name?: string  // 4~6 字黄金短名 · 侧栏双列胶囊优先使用，杜绝横向溢出截断
  full_name?: string   // 完整名称 · 悬浮 tooltip 展示
  prompt_tpl: string   // 含 {股票} 占位符
  hint: string
  brand?: string       // 品牌名（如 "Kronos" / "UZI" / "Hunter 内置"）· 仅内置有
  source_url?: string  // 品牌来源（GitHub / 文档 URL）· 可空
  category?: string    // 分类（综合分析/估值建模/…）· 用于分组展示
  enabled: boolean
  sort_order: number
  id: number | string | null
}

export interface SkillDetail {
  key: string
  icon: string
  name: string
  short_name?: string
  full_name?: string
  brand: string
  category: string
  source_url: string
  prompt_tpl: string
  hint: string
  long_desc: string
  tools: string[]
}

export interface SkillListResp {
  items: SkillItem[]
  custom_count: number
  max_custom: number
  category_order?: string[]  // 后端返回的分类展示顺序 · 前端 SkillManager 按此渲染分组
}

// ── 4~6 字黄金短名映射表（前端强兜底，确保任何来源的长名都不撑爆侧栏双列网格）──
export const SHORT_NAME_MAP: Record<string, string> = {
  hunter_index_macd_divergence_alert: '大盘背离哨兵',
  hunter_start_sector_stock_valuation: '真假便宜排雷',
  hunter_start_company_equity_essence: '赚钱机器体检',
  hunter_expert_trading_record_exporter: '专家复盘导出',
  debate: '多专家辩论',
  stock_deep_analysis: '个股深研',
  deep_analysis: '个股深研',
  magic_screener: '魔法选股',
  stock_screener_builder: '智能选股',
  forecast: '走势预测',
  quote: '行情速查',
  report: '财报要点',
  compare: '同业对比',
  thesis: '论点起草',
  stock_news: '关键新闻',
  news_signal_digest: '新闻信号',
  watchlist_daily: '自选日报',
  watchlist_daily_brief: '自选排雷',
  portfolio_advice: '组合建议',
  portfolio_stress: '情景模拟',
  portfolio_risk_check: '组合风控',
  risk_profile: '风险画像',
  fin_daily: '智能模拟盘',
  daily_market_brief: '市场晨报',
  announcement_impact: '公告解读',
  earnings_review: '财报体检',
  technical_dashboard: '技术面看板',
  fundamental_scorecard: '基本面评分',
  after_close_review: '盘后复盘',
  factor_research: '因子IC检验',
  etf_dca_planner: 'ETF定投',
  investment_thesis_tracker: '逻辑反证',
  backtest_quality_auditor: '回测审计',
  trading_journal: '交易日志',
  uzi_dcf: 'DCF估值',
  uzi_comps: '同行对标',
  uzi_lbo: 'LBO测试',
  uzi_segmental_model: '分部建模',
  uzi_model_update: '模型更新',
  uzi_initiate: '机构首覆',
  uzi_ic_memo: '投委备忘',
  uzi_thesis: '逻辑追踪',
  uzi_earnings: '财报解读',
  uzi_catalysts: '催化日历',
  uzi_screen: '量化筛选',
  uzi_dd: '尽调清单',
  uzi_scan_trap: '杀猪盘排查',
  trap_detector: '杀猪盘排查',
  uzi_quick_scan: '30秒速判',
  uzi_panel_only: '评委投票',
  investor_panel: '大师评审',
  lhb_analyzer: '龙虎榜分析',
  uzi_returns: '收益归因',
  uzi_rebalance: '持仓再平衡',
  uzi: '投研总调度',
}

export function getShortSkillName(s: Pick<SkillItem, 'key' | 'name' | 'short_name'>): string {
  if (SHORT_NAME_MAP[s.key]) return SHORT_NAME_MAP[s.key]
  // 工具条目的短名带 🔧 前缀(emoji 占 2 个 UTF-16 单元),别按 6 字截断 ——
  // 侧栏胶囊本身有 ellipsis 兜底
  if (s.key.startsWith('tool:') && s.short_name) return s.short_name
  if (s.short_name && s.short_name.length <= 6) return s.short_name
  let cleaned = (s.short_name || s.name || s.key).trim()
  for (const prefix of ['UZI · ', 'TradingAgents · ', '猎启 · ', 'Kronos · ', '智能交易 · ', '魔法筛选器 · ', 'UZI ']) {
    if (cleaned.startsWith(prefix)) {
      cleaned = cleaned.slice(prefix.length).trim()
    }
  }
  return cleaned.length > 6 ? cleaned.slice(0, 6) : cleaned
}

// ── 静态首屏预设（0ms 同步瞬开，彻底消灭点击「✨ 能力」页签时的空白等待）──
export const BUILTIN_QUICK_SKILLS: SkillItem[] = [
  {
    key: 'hunter_index_macd_divergence_alert',
    builtin: true,
    icon: '📈',
    name: '大盘背离哨兵',
    short_name: '大盘背离哨兵',
    full_name: '大盘多周期MACD背离哨兵',
    prompt_tpl: '帮我扫描当前上证指数、创业板指和科创50的 15分钟/30分钟/60分钟/日线 MACD 是否出现底背离或顶背离共振，并告诉我能管几天、黄金分割支撑阻力位在哪',
    hint: '大盘多周期MACD背离哨兵 · 5m→15m→30m→60m→日→周全周期MACD共振 · 顶底背离齿轮咬合 · 黄金分割空间目标',
    brand: '实战专家 × HunterCode',
    category: '快速判断',
    enabled: true,
    sort_order: 0,
    id: 'hunter_index_macd_divergence_alert',
  },
  {
    key: 'hunter_start_sector_stock_valuation',
    builtin: true,
    icon: '🛡️',
    name: '真假便宜排雷',
    short_name: '真假便宜排雷',
    full_name: '猎启 · 板块个股真假便宜排雷',
    prompt_tpl: '用猎启「一分钟看懂投资本质」五维排雷法，对比分析 {板块或股票} 到底谁是真便宜龙头、谁是高PE假便宜或夕阳低估值陷阱',
    hint: '猎启 · 板块个股真假便宜排雷 · 破除单股标价迷信 · PE静态回本年限 · 同板块对比 · 净利增速PEG',
    brand: '猎启 · Hunter Start',
    category: '综合分析',
    enabled: true,
    sort_order: 1,
    id: 'hunter_start_sector_stock_valuation',
  },
  {
    key: 'hunter_start_company_equity_essence',
    builtin: true,
    icon: '🖨️',
    name: '赚钱机器体检',
    short_name: '赚钱机器体检',
    full_name: '猎启 · 买股票买赚钱机器体检',
    prompt_tpl: '用猎启《股票是什么》「买股票就是买公司赚钱机器」四大雷达与三铁律，帮我全面体检 {股票或板块} 是实打实给股东赚钱分红的真印钞机，还是靠蹭热点讲PPT的亏损空壳',
    hint: '猎启 · 买股票买赚钱机器体检 · 1%股东资产穿透 · 赚钱机器四环账本 · ROE>15%三铁律 · 空壳排雷',
    brand: '猎启 · Hunter Start',
    category: '综合分析',
    enabled: true,
    sort_order: 2,
    id: 'hunter_start_company_equity_essence',
  },
  {
    key: 'debate',
    builtin: true,
    icon: '⚖️',
    name: '多专家辩论',
    short_name: '多专家辩论',
    full_name: 'TradingAgents · 多专家辩论',
    prompt_tpl: '对 {股票} 做多空辩论 · 给出买卖决策',
    hint: 'TradingAgents · 多专家辩论 · 6 位分析师 · 2 轮辩论 · 60-90s 出深度报告',
    brand: 'TradingAgents',
    category: '综合分析',
    enabled: true,
    sort_order: 3,
    id: 'debate',
  },
  {
    key: 'hunter_expert_trading_record_exporter',
    builtin: true,
    icon: '📋',
    name: '专家复盘导出',
    short_name: '专家复盘导出',
    full_name: '交易观点全记录PDF导出',
    prompt_tpl: '请调用实战专家交易观点全记录导出工具，对每日报告总结，对照同期大盘真实日K线与关键变盘日241个1分钟分时真值，按九大标准章节生成中国红暖调专业研报级 HTML 与 A4 PDF 文件。',
    hint: '交易观点全记录PDF导出 · 每日报告总结 · 241点分时实测验真 · 14页A4中国红PDF与HTML导出',
    brand: '实战专家交易观点全记录 · 每日报告总结',
    category: '投研报告',
    enabled: true,
    sort_order: 4,
    id: 'hunter_expert_trading_record_exporter',
  },
  {
    key: 'compare',
    builtin: true,
    icon: '🔍',
    name: '同业对比',
    short_name: '同业对比',
    full_name: '同业对比',
    prompt_tpl: '对比 {股票A} 和 {股票B} 的最新股价与 30 日振幅',
    hint: '多只股票横向比较：最新价、涨跌幅、成交量、30 日振幅、市值',
    brand: 'finance-data',
    category: '快速判断',
    enabled: true,
    sort_order: 5,
    id: 'compare',
  },
  {
    key: 'magic_screener',
    builtin: true,
    icon: '🧙‍♂️',
    name: '魔法选股',
    short_name: '魔法选股',
    full_name: '魔法筛选器 · 全市场选股',
    prompt_tpl: '帮我筛一批股票：美股里均线多头排列、逼近 52 周新高',
    hint: '大白话 / thinkScript 全市场扫描 · 覆盖 A股 · 港股 · 美股',
    brand: 'Hunter 策略中心',
    category: '策略中心',
    enabled: true,
    sort_order: 6,
    id: 'magic_screener',
  },
  {
    key: 'stock_deep_analysis',
    builtin: true,
    icon: '📊',
    name: '个股深研',
    short_name: '个股深研',
    full_name: 'UZI · 深度分析',
    prompt_tpl: '深度分析 {股票}',
    hint: 'UZI · 深度分析 · 22 维度融合 · 8 数据源 · 全景扫查',
    brand: 'UZI',
    category: '综合分析',
    enabled: true,
    sort_order: 7,
    id: 'stock_deep_analysis',
  },
  {
    key: 'quote',
    builtin: true,
    icon: '📊',
    name: '行情速查',
    short_name: '行情速查',
    full_name: '行情速查',
    prompt_tpl: '查 {股票} 最新股价',
    hint: '实时开高低收 · 成交量 · 五档盘口',
    brand: 'finance-data',
    category: '快速判断',
    enabled: true,
    sort_order: 8,
    id: 'quote',
  },
  {
    key: 'forecast',
    builtin: true,
    icon: '📈',
    name: '走势预测',
    short_name: '走势预测',
    full_name: 'Kronos · 走势预测',
    prompt_tpl: '用 Kronos 预测 {股票} 未来 5 天走势',
    hint: '清华 Kronos 金融时序大模型 · 未来 N 天走势与置信区间',
    brand: 'Kronos',
    category: '快速判断',
    enabled: true,
    sort_order: 9,
    id: 'forecast',
  },
  {
    key: 'technical_dashboard',
    builtin: true,
    icon: '📐',
    name: '技术面看板',
    short_name: '技术面看板',
    full_name: '56项技术面看板',
    prompt_tpl: '计算 {股票} 的 7 大类 56 项技术指标看板，并给出多指标冲突诊断',
    hint: '7大类56项确定性指标 · 均线/MACD/KDJ/RSI/布林/量价 · 冲突诊断',
    brand: 'Hunter 计算引擎',
    category: '快速判断',
    enabled: true,
    sort_order: 10,
    id: 'technical_dashboard',
  },
  {
    key: 'fundamental_scorecard',
    builtin: true,
    icon: '🏛️',
    name: '基本面评分',
    short_name: '基本面评分',
    full_name: '90项基本面评分卡',
    prompt_tpl: '生成 {股票} 的 6 大维度 90 项基本面体检评分卡与会计准则重述对照',
    hint: '6大维度90项基本面指标 · 行业分位 · 会计重述前后对比',
    brand: 'Hunter 计算引擎',
    category: '估值建模',
    enabled: true,
    sort_order: 11,
    id: 'fundamental_scorecard',
  },
  {
    key: 'report',
    builtin: true,
    icon: '📋',
    name: '财报要点',
    short_name: '财报要点',
    full_name: '财报要点',
    prompt_tpl: '{股票} 最新财报要点,3 条',
    hint: '利润表 · 资产负债表 · 现金流量表 3 条核心提炼',
    brand: 'finance-data',
    category: '投研报告',
    enabled: true,
    sort_order: 12,
    id: 'report',
  },
  {
    key: 'earnings_review',
    builtin: true,
    icon: '📊',
    name: '财报体检',
    short_name: '财报体检',
    full_name: '财报质量体检',
    prompt_tpl: '对 {股票} 最新财报做全面质量体检（营收/扣非同比环比、净现比与排雷项）',
    hint: 'Point-in-Time 防偷看 · 净现比 · 应收存货异动与存贷双高排雷',
    brand: 'Hunter 券商投研',
    category: '投研报告',
    enabled: true,
    sort_order: 13,
    id: 'earnings_review',
  },
  {
    key: 'watchlist_daily_brief',
    builtin: true,
    icon: '🛡️',
    name: '自选排雷',
    short_name: '自选排雷',
    full_name: '自选股排雷日报',
    prompt_tpl: '扫描我的自选股今日行情、最新公告、财报摘要与 ST/停牌风险状态',
    hint: '逐只扫描自选股 · 停牌/ST 排雷 · 最新公告摘要',
    brand: 'Hunter 券商投研',
    category: '尽调风控',
    enabled: true,
    sort_order: 14,
    id: 'watchlist_daily_brief',
  },
  {
    key: 'after_close_review',
    builtin: true,
    icon: '🌇',
    name: '盘后复盘',
    short_name: '盘后复盘',
    full_name: '15:30 盘后复盘',
    prompt_tpl: '执行今日 15:30 盘后复盘：对比早盘观察点与收盘实际表现，生成明日观察清单',
    hint: '15:30 盘后工作流 · 早盘预期对照 · 复盘经验沉淀',
    brand: 'Hunter 券商投研',
    category: '投研报告',
    enabled: true,
    sort_order: 15,
    id: 'after_close_review',
  },
  {
    key: 'portfolio_risk_check',
    builtin: true,
    icon: '🛡️',
    name: '组合风控',
    short_name: '组合风控',
    full_name: '组合风险巡检',
    prompt_tpl: '对我的持仓组合执行风险巡检（单票集中度、前三大行业敞口与历史回撤压力测试）',
    hint: '单票最高占比 · 前三大行业集中度 · 宽基/行业压力测试',
    brand: 'Hunter 券商投研',
    category: '组合级',
    enabled: true,
    sort_order: 16,
    id: 'portfolio_risk_check',
  },
  {
    key: 'uzi_scan_trap',
    builtin: true,
    icon: '⚠️',
    name: '杀猪盘排查',
    short_name: '杀猪盘排查',
    full_name: 'UZI · 杀猪盘排查',
    prompt_tpl: '/stock-deep-analyzer:scan-trap {股票}',
    hint: '拉高出货 / 财务造假信号 / 异常减持排查',
    brand: 'UZI',
    category: '尽调风控',
    enabled: true,
    sort_order: 17,
    id: 'uzi_scan_trap',
  },
  {
    key: 'factor_research',
    builtin: true,
    icon: '🧪',
    name: '因子IC检验',
    short_name: '因子IC检验',
    full_name: '因子IC有效性检验',
    prompt_tpl: '分析低市盈率高股息因子在沪深300股票池中的 IC、Rank IC、IR 与 5 层分层回测单调性',
    hint: 'IC / Rank IC / IR · 5层分层回测单调性 · 行业市值中性化',
    brand: 'Hunter 策略中心',
    category: '策略中心',
    enabled: true,
    sort_order: 18,
    id: 'factor_research',
  },
  {
    key: 'etf_dca_planner',
    builtin: true,
    icon: '📅',
    name: 'ETF定投',
    short_name: 'ETF定投',
    full_name: 'ETF定投计算器',
    prompt_tpl: '测算每月定投 2000 元沪深300ETF（510300.SH）3 年的历史累计份额、IRR、最大回撤，并与一次性买入对比',
    hint: '正向历史净值回测 · 目标金额反推 · 定投 vs 一次性买入对比',
    brand: 'Hunter 计算引擎',
    category: '策略中心',
    enabled: true,
    sort_order: 19,
    id: 'etf_dca_planner',
  },
]

const SKILLS_STORAGE_KEY = 'hunter_skills_cache_v3'
let memSkillsCache: SkillItem[] | null = null
let inflightPreload: Promise<SkillListResp> | null = null

function normalizeSkillItem(s: SkillItem): SkillItem {
  const short_name = getShortSkillName(s)
  return {
    ...s,
    short_name,
    full_name: s.full_name || s.name || short_name,
    name: short_name,
  }
}

/**
 * 0ms 同步获取初始技能列表：
 * 1. 优先读进程内存变量 memSkillsCache
 * 2. 其次读 localStorage('hunter_skills_cache_v3')
 * 3. 兜底立刻返回 BUILTIN_QUICK_SKILLS
 * 确保任何时候点击「✨ 能力」页签第一帧都 100% 渲染完整面板，绝无空白等待！
 */
export function getInitialSkills(): SkillItem[] {
  if (memSkillsCache && memSkillsCache.length > 0) {
    return memSkillsCache
  }
  if (typeof window !== 'undefined') {
    try {
      const raw = localStorage.getItem(SKILLS_STORAGE_KEY)
      if (raw) {
        const parsed = JSON.parse(raw)
        if (Array.isArray(parsed) && parsed.length > 0) {
          const normalized = parsed
            .filter((x: SkillItem) => x && x.enabled !== false)
            .map(normalizeSkillItem)
          if (normalized.length > 0) {
            memSkillsCache = normalized
            return normalized
          }
        }
      }
    } catch {
      /* ignore corrupt storage */
    }
  }
  return BUILTIN_QUICK_SKILLS
}

export function setSkillsCache(items: SkillItem[]): SkillItem[] {
  const normalized = (items || []).filter((x) => x.enabled !== false).map(normalizeSkillItem)
  if (normalized.length > 0) {
    memSkillsCache = normalized
    if (typeof window !== 'undefined') {
      try {
        localStorage.setItem(SKILLS_STORAGE_KEY, JSON.stringify(normalized))
      } catch {
        /* ignore quota errors */
      }
    }
  }
  return normalized
}

function authHeaders(): Record<string, string> {
  const h: Record<string, string> = { 'Content-Type': 'application/json' }
  if (typeof window !== 'undefined') {
    const t = localStorage.getItem('hunter_token') || ''
    if (t) h['Authorization'] = `Bearer ${t}`
  }
  return h
}

async function req<T = any>(method: string, path: string, body?: any): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: authHeaders(),
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store',
  })
  if (!res.ok) {
    const t = await res.text().catch(() => '')
    let msg = t.slice(0, 160)
    try {
      msg = JSON.parse(t)?.detail || msg
    } catch {
      /* 非 JSON 错误体,用原文 */
    }
    throw new Error(msg || `HTTP ${res.status}`)
  }
  return res.json()
}

export const listSkills = async (): Promise<SkillListResp> => {
  const d = await req<SkillListResp>('GET', '/chat/skills')
  if (d && Array.isArray(d.items)) {
    setSkillsCache(d.items)
    d.items = d.items.map(normalizeSkillItem)
  }
  return d
}

/**
 * 页面加载（尚未点击「✨ 能力」页签）时静默预热技能缓存
 */
export function preloadSkills(): Promise<SkillListResp | null> {
  if (typeof window === 'undefined') return Promise.resolve(null)
  if (!inflightPreload) {
    inflightPreload = listSkills().finally(() => {
      inflightPreload = null
    })
  }
  return inflightPreload.catch(() => null)
}

/** 新建自建能力的表单（兼容香港仓对象入参与 hermes 位置参数） */
export interface SkillDraft {
  name: string                 // 显示名(中文即可)
  prompt_tpl: string
  icon?: string
  slug?: string                // 目录名(英文)· 不填由后端从显示名生成
  description?: string         // **给模型看的**:它据此判断这次要不要用
  category?: string
  needs_tools?: string[]
  needs_data?: string[]
  body?: string                // Markdown 方法论正文
}

/** 写入结果 · `synced=false` 时 opencode 还没认到,必须把 message 显示给用户 */
export interface SkillWriteResp {
  ok: boolean
  id?: number
  key?: string
  synced?: boolean
  skill_count?: number
  needs_restart?: boolean
  message?: string
  reason?: string
}

export const createSkill = (
  draftOrName: SkillDraft | string,
  prompt_tpl?: string,
  icon = '⭐',
) => {
  if (typeof draftOrName === 'string') {
    return req<SkillWriteResp>('POST', '/chat/skills', {
      name: draftOrName,
      prompt_tpl: prompt_tpl || '',
      icon,
    })
  }
  return req<SkillWriteResp>('POST', '/chat/skills', {
    icon: '⭐',
    needs_tools: [],
    needs_data: [],
    ...draftOrName,
  })
}

export const patchSkill = (
  key: string,
  patch: Partial<Pick<SkillItem, 'name' | 'icon' | 'prompt_tpl' | 'enabled' | 'sort_order'>>,
) => req('PATCH', `/chat/skills/${encodeURIComponent(key)}`, patch)

export const deleteSkill = (key: string) =>
  req<SkillWriteResp>('DELETE', `/chat/skills/${encodeURIComponent(key)}`)

export const resetSkills = () => req('POST', '/chat/skills/reset', {})

// 内置能力详情（公开无需登录 · 供 /skills/[key] 页读）· 自定义能力无此端点
export const getSkillDetail = (key: string) =>
  req<SkillDetail>('GET', `/chat/skills/detail/${encodeURIComponent(key)}`)

/**
 * 模板里第一个 {xxx} 占位符的位置 —— 填入输入框后光标停在这,用户直接打股票名。
 * 返回 null 表示没有占位符(整条直接可发)。
 */
export function placeholderRange(tpl: string): { start: number; end: number } | null {
  const m = /\{[^}]*\}/.exec(tpl)
  return m ? { start: m.index, end: m.index + m[0].length } : null
}

// ── 从 GitHub 装 SKILL(_18)──────────────────────────────────

export interface RepoRisk {
  why: string
  excerpt: string
}

export interface RepoCandidate {
  path: string
  name: string
  description: string
  body_preview: string      // 正文前 40 行 —— **这才是真正的安全边界**
  lines: number
  risks: RepoRisk[]
  /** 仓库根上的目录页,自己不干活只指向子 skill —— 装了也走不通 */
  is_index?: boolean
}

export interface RepoInspect {
  owner: string
  repo: string
  ref: string
  full_name: string
  stars: number
  updated_at: string
  description: string
  file_count: number
  /** L1 单 skill · L2 多 skill · L3 带代码 · L4 完整 plugin(我们只支持 skill 那部分) */
  level: 'L1' | 'L2' | 'L3' | 'L4'
  has_code: boolean
  stripped: string[]        // 会被丢掉的部分 —— 必须显示,否则用户以为装全了
  candidates: RepoCandidate[]
}

export const inspectRepo = (repo: string) =>
  req<RepoInspect>('POST', '/chat/skills/inspect', { repo })

export const installFromRepo = (repo: string, paths: string[]) =>
  req<SkillWriteResp & { installed: string[] }>('POST', '/chat/skills/install', { repo, paths })
