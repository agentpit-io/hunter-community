'use client'

// 侧栏「能力」区 · 0ms 秒开 + 严禁横向溢出 + 紧凑分类直展版（2026-11）：
//   1. 首屏通过 getInitialSkills() 0ms 同步渲染（内存 → localStorage → BUILTIN_QUICK_SKILLS），绝无空白等待
//   2. 顶部「🔥 核心常用 / 最近用」2 列 × 4 行 = 8 张王牌高频胶囊卡（minmax(0, 1fr) minmax(0, 1fr) 绝不撑宽溢出）
//   3. 中部轻量快速搜索过滤框（🔍 搜索金融能力...），支持按短名/全名/提示词秒筛
//   4. 下方按精选分类（⚡ 盘面与速查 / 🧭 深度投研与估值 / 🛡️ 排雷与风控 / 🎯 选股与组合）在侧栏内直接展开双列网格
//   5. 底部固定保留「查看全部能力抽屉 / 能力库 (N) →」与「⚙ 管理」入口

import { useCallback, useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import {
  ChevronRight,
  X,
  Star,
  Settings2,
  Search,
} from 'lucide-react'
import { HUNTER } from '../../lib/hunter-theme'
import {
  getInitialSkills,
  getShortSkillName,
  listSkills,
  type SkillItem,
} from '../lib/skillClient'
import { getRecentSkills, trackSkillUsage } from '../lib/skillUsage'
import { listToolbox, type ToolItem } from '../lib/catalogClient'

// 顶部 8 张核心王牌技能默认顺序
const CORE_FAVORITE_KEYS = [
  'hunter_index_macd_divergence_alert',
  'hunter_start_sector_stock_valuation',
  'hunter_start_company_equity_essence',
  'debate',
  'hunter_expert_trading_record_exporter',
  'compare',
  'magic_screener',
  'stock_deep_analysis',
]

// 侧栏直展 4 大精选分类映射
type SidebarGroupKey = '⚡ 盘面与速查' | '🧭 深度投研与估值' | '🛡️ 排雷与风控' | '🎯 选股与组合'

const SIDEBAR_GROUPS: Array<{ key: SidebarGroupKey; subtitle: string }> = [
  { key: '⚡ 盘面与速查', subtitle: '行情 · 走势 · 技术面 · 盘后' },
  { key: '🧭 深度投研与估值', subtitle: '深研 · 辩论 · 复盘导出 · 财报 · DCF' },
  { key: '🛡️ 排雷与风控', subtitle: '真假便宜 · 赚钱机器 · 杀猪盘 · 尽调' },
  { key: '🎯 选股与组合', subtitle: '魔法选股 · 因子IC · 定投 · 组合调仓' },
]

const KEY_TO_SIDEBAR_GROUP: Record<string, SidebarGroupKey> = {
  // ⚡ 盘面与速查
  hunter_index_macd_divergence_alert: '⚡ 盘面与速查',
  quote: '⚡ 盘面与速查',
  forecast: '⚡ 盘面与速查',
  compare: '⚡ 盘面与速查',
  technical_dashboard: '⚡ 盘面与速查',
  daily_market_brief: '⚡ 盘面与速查',
  after_close_review: '⚡ 盘面与速查',
  stock_news: '⚡ 盘面与速查',
  news_signal_digest: '⚡ 盘面与速查',
  uzi_quick_scan: '⚡ 盘面与速查',
  uzi_panel_only: '⚡ 盘面与速查',
  uzi_catalysts: '⚡ 盘面与速查',
  lhb_analyzer: '⚡ 盘面与速查',
  // 🧭 深度投研与估值
  debate: '🧭 深度投研与估值',
  hunter_expert_trading_record_exporter: '🧭 深度投研与估值',
  stock_deep_analysis: '🧭 深度投研与估值',
  deep_analysis: '🧭 深度投研与估值',
  report: '🧭 深度投研与估值',
  earnings_review: '🧭 深度投研与估值',
  fundamental_scorecard: '🧭 深度投研与估值',
  thesis: '🧭 深度投研与估值',
  uzi_dcf: '🧭 深度投研与估值',
  uzi_comps: '🧭 深度投研与估值',
  uzi_lbo: '🧭 深度投研与估值',
  uzi_segmental_model: '🧭 深度投研与估值',
  uzi_model_update: '🧭 深度投研与估值',
  uzi_initiate: '🧭 深度投研与估值',
  uzi_ic_memo: '🧭 深度投研与估值',
  uzi_thesis: '🧭 深度投研与估值',
  uzi_earnings: '🧭 深度投研与估值',
  investor_panel: '🧭 深度投研与估值',
  uzi: '🧭 深度投研与估值',
  // 🛡️ 排雷与风控
  hunter_start_sector_stock_valuation: '🛡️ 排雷与风控',
  hunter_start_company_equity_essence: '🛡️ 排雷与风控',
  watchlist_daily_brief: '🛡️ 排雷与风控',
  announcement_impact: '🛡️ 排雷与风控',
  investment_thesis_tracker: '🛡️ 排雷与风控',
  uzi_dd: '🛡️ 排雷与风控',
  uzi_scan_trap: '🛡️ 排雷与风控',
  trap_detector: '🛡️ 排雷与风控',
  portfolio_risk_check: '🛡️ 排雷与风控',
  portfolio_stress: '🛡️ 排雷与风控',
  // 🎯 选股与组合
  magic_screener: '🎯 选股与组合',
  stock_screener_builder: '🎯 选股与组合',
  uzi_screen: '🎯 选股与组合',
  factor_research: '🎯 选股与组合',
  etf_dca_planner: '🎯 选股与组合',
  backtest_quality_auditor: '🎯 选股与组合',
  fin_daily: '🎯 选股与组合',
  watchlist_daily: '🎯 选股与组合',
  portfolio_advice: '🎯 选股与组合',
  risk_profile: '🎯 选股与组合',
  uzi_returns: '🎯 选股与组合',
  uzi_rebalance: '🎯 选股与组合',
  trading_journal: '🎯 选股与组合',
}

// 内置工具(有 prompt_tpl 的)按用途并进同一个能力抽屉 · 名字前加 🔧 区分。
// 工具的 `category` 是后端 `_22` 合并能力列表用的用途类目,这里映射到侧栏四类;
// 先按工具 key 精确匹配,再退回类目 —— 不另立第五个分组。
const TOOL_KEY_TO_SIDEBAR_GROUP: Record<string, SidebarGroupKey> = {
  watchlist_stock_quickview: '⚡ 盘面与速查',
  watchlist_stock_news: '⚡ 盘面与速查',
  watchlist_watchlist_digest: '⚡ 盘面与速查',
  watchlist_watchlist_add: '🎯 选股与组合',
  hunter_cap_kpred: '⚡ 盘面与速查',
  hunter_cap_truesource_brief: '⚡ 盘面与速查',
  hunter_cap_truesource_scout: '🛡️ 排雷与风控',
  portfolio_portfolio_stress: '🛡️ 排雷与风控',
  hunter_user_list_my_sources: '🛡️ 排雷与风控',
}

const TOOL_CATEGORY_TO_SIDEBAR_GROUP: Record<string, SidebarGroupKey> = {
  '行情与资讯': '⚡ 盘面与速查',
  '事件与筛选': '⚡ 盘面与速查',
  '组合级': '🎯 选股与组合',
  '投研报告': '🧭 深度投研与估值',
  '接入与自查': '🛡️ 排雷与风控',
}

/** 把一个内置工具转成能力抽屉条目 —— 复用 SKILL 的卡片渲染,只是带上 🔧 前缀。
 *  `key` 加 `tool:` 前缀:点选时不能当成 skillKey 发给模型(那会让模型去读
 *  一个不存在的 SKILL 方法论)。 */
function toolToSkillItem(t: ToolItem): SkillItem | null {
  if (!t.prompt_tpl) return null
  const group = TOOL_KEY_TO_SIDEBAR_GROUP[t.key]
    || TOOL_CATEGORY_TO_SIDEBAR_GROUP[t.category || '']
    || '🧭 深度投研与估值'
  return {
    key: `tool:${t.key}`,
    builtin: true,
    icon: '🔧',
    name: `🔧 ${t.name}`,
    short_name: `🔧 ${t.name}`,
    full_name: t.name,
    prompt_tpl: t.prompt_tpl,
    hint: t.summary || '',
    category: group,
    enabled: true,
    sort_order: 1000,
    id: null,
  }
}

function resolveSidebarGroup(s: SkillItem): SidebarGroupKey {
  if (KEY_TO_SIDEBAR_GROUP[s.key]) return KEY_TO_SIDEBAR_GROUP[s.key]
  const cat = s.category || ''
  // 工具条目直接带着四类之一的 category(见 toolToSkillItem)
  if (SIDEBAR_GROUPS.some((g) => g.key === cat)) return cat as SidebarGroupKey
  if (cat.includes('快速') || cat.includes('事件')) return '⚡ 盘面与速查'
  if (cat.includes('风控') || cat.includes('尽调')) return '🛡️ 排雷与风控'
  if (cat.includes('组合') || cat.includes('策略') || cat.includes('交易') || cat.includes('量化')) return '🎯 选股与组合'
  return '🧭 深度投研与估值'
}

// 图标美化映射（当后端返回 Material 英文图标名或空时回落至高辨识度 Emoji）
const FALLBACK_EMOJI_BY_KEY: Record<string, string> = {
  hunter_index_macd_divergence_alert: '📈',
  hunter_start_sector_stock_valuation: '🛡️',
  hunter_start_company_equity_essence: '🖨️',
  debate: '⚖️',
  hunter_expert_trading_record_exporter: '📋',
  compare: '🔍',
  magic_screener: '🧙‍♂️',
  stock_deep_analysis: '📊',
  deep_analysis: '📊',
  quote: '📊',
  forecast: '📈',
  report: '📋',
  thesis: '📝',
  stock_news: '📰',
  news_signal_digest: '📰',
  watchlist_daily: '🌅',
  watchlist_daily_brief: '🛡️',
  portfolio_advice: '🎯',
  portfolio_stress: '🌊',
  portfolio_risk_check: '🛡️',
  risk_profile: '🎚️',
  fin_daily: '🤖',
  daily_market_brief: '🌅',
  announcement_impact: '📑',
  earnings_review: '📊',
  technical_dashboard: '📐',
  fundamental_scorecard: '🏛️',
  after_close_review: '🌇',
  factor_research: '🧪',
  etf_dca_planner: '📅',
  investment_thesis_tracker: '🧭',
  backtest_quality_auditor: '🔍',
  stock_screener_builder: '🎯',
  trading_journal: '📓',
  investor_panel: '🗳️',
  lhb_analyzer: '🐉',
  trap_detector: '⚠️',
  uzi: '🧭',
}

function getDisplayIcon(s: SkillItem): string {
  if (FALLBACK_EMOJI_BY_KEY[s.key]) return FALLBACK_EMOJI_BY_KEY[s.key]
  const ic = (s.icon || '').trim()
  if (!ic || /^[A-Za-z0-9_]+$/.test(ic)) return '✨'
  return ic
}

function getTooltipTitle(s: SkillItem): string {
  const full = s.full_name || s.name || getShortSkillName(s)
  const hint = s.hint || s.prompt_tpl || ''
  return hint && !hint.startsWith(full) ? `${full} — ${hint}` : hint || full
}

interface Props {
  onPick: (tpl: string, key: string) => void
  onManage: () => void
  refreshKey?: number
}

export default function SkillPanel({ onPick, onManage, refreshKey = 0 }: Props) {
  // 0ms 首屏同步初始化：永不返回 null，永不空白闪烁
  const [skillItems, setSkillItems] = useState<SkillItem[]>(() => getInitialSkills())
  // 内置工具(带 prompt_tpl)并进同一个能力抽屉(`_22`:工具也是能力)
  const [toolItems, setToolItems] = useState<SkillItem[]>([])
  const items = useMemo(() => [...skillItems, ...toolItems], [skillItems, toolItems])
  const [searchQuery, setSearchQuery] = useState('')
  const [drawer, setDrawer] = useState(false)
  const [usageTick, setUsageTick] = useState(0)

  const load = useCallback(async () => {
    const [skillsRes, toolboxRes] = await Promise.allSettled([listSkills(), listToolbox()])
    if (skillsRes.status === 'fulfilled') {
      const enabledItems = (skillsRes.value.items || []).filter((x) => x.enabled !== false)
      if (enabledItems.length > 0) setSkillItems(enabledItems)
    } else {
      console.warn('[skill] revalidate failed, using cached skills:', skillsRes.reason)
    }
    if (toolboxRes.status === 'fulfilled') {
      const tools = (toolboxRes.value.groups || [])
        .flatMap((g) => g.tools)
        .filter((t) => t.pickable && t.prompt_tpl)
        .map(toolToSkillItem)
        .filter((x): x is SkillItem => x !== null)
      setToolItems(tools)
    } else {
      // 工具接口挂了不该影响 SKILL 抽屉 —— 降级成只有 SKILL,如实留在日志里
      console.warn('[skill] toolbox load failed, tools hidden:', toolboxRes.reason)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load, refreshKey])

  // usage 变了(自己 track 或另一个 tab 改了)重取一次
  useEffect(() => {
    const handler = () => setUsageTick((n) => n + 1)
    window.addEventListener('hunter-skill-usage', handler)
    window.addEventListener('storage', handler)
    return () => {
      window.removeEventListener('hunter-skill-usage', handler)
      window.removeEventListener('storage', handler)
    }
  }, [])

  // 顶部 8 张精选高频胶囊（2 列 × 4 行）：融合核心王牌技能 + 用户最近使用
  const topFavorites = useMemo(() => {
    // eslint-disable-next-line @typescript-eslint/no-unused-vars
    const _ = usageTick
    const byKey = new Map(items.map((s) => [s.key, s]))
    let recent: string[] = []
    try {
      recent = getRecentSkills(6)
    } catch {
      /* ignore */
    }
    const out: SkillItem[] = []
    const seen = new Set<string>()
    // 优先保证核心 5 大王牌（大盘背离哨兵、真假便宜排雷、赚钱机器体检、多专家辩论、专家复盘导出）常驻前列
    for (const k of CORE_FAVORITE_KEYS.slice(0, 5)) {
      const s = byKey.get(k)
      if (s && !seen.has(k)) {
        out.push(s)
        seen.add(k)
      }
    }
    // 融合用户最近点击
    for (const k of recent) {
      if (out.length >= 8) break
      const s = byKey.get(k)
      if (s && !seen.has(k)) {
        out.push(s)
        seen.add(k)
      }
    }
    // 补齐 8 张核心常用
    for (const k of CORE_FAVORITE_KEYS) {
      if (out.length >= 8) break
      if (seen.has(k)) continue
      const s = byKey.get(k)
      if (s) {
        out.push(s)
        seen.add(k)
      }
    }
    for (const s of items) {
      if (out.length >= 8) break
      if (!seen.has(s.key)) {
        out.push(s)
        seen.add(s.key)
      }
    }
    return out
  }, [items, usageTick])

  // 搜索过滤 + 侧栏分类直展
  const groupedSections = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    const filtered = q
      ? items.filter((s) => {
          const shortNm = getShortSkillName(s).toLowerCase()
          const fullNm = (s.full_name || s.name || '').toLowerCase()
          const hint = (s.hint || '').toLowerCase()
          const key = s.key.toLowerCase()
          return shortNm.includes(q) || fullNm.includes(q) || hint.includes(q) || key.includes(q)
        })
      : items

    const map: Record<SidebarGroupKey, SkillItem[]> = {
      '⚡ 盘面与速查': [],
      '🧭 深度投研与估值': [],
      '🛡️ 排雷与风控': [],
      '🎯 选股与组合': [],
    }
    for (const s of filtered) {
      map[resolveSidebarGroup(s)].push(s)
    }
    return map
  }, [items, searchQuery])

  const handlePick = useCallback(
    (tpl: string, key: string) => {
      try {
        trackSkillUsage(key)
      } catch {
        /* ignore */
      }
      setDrawer(false)
      // 工具条目只填模板,不带 skillKey —— 否则模型会被要求去读一个不存在的
      // SKILL 方法论,反而答「没找到这个能力」。
      onPick(tpl, key.startsWith('tool:') ? '' : key)
    },
    [onPick],
  )

  return (
    <>
      <div
        style={{
          width: '100%',
          maxWidth: '100%',
          overflowX: 'hidden',
          boxSizing: 'border-box',
          paddingBottom: 10,
        }}
      >
        {/* 顶部标题栏 */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            padding: '10px 10px 6px',
            boxSizing: 'border-box',
          }}
        >
          <div style={sectionLabel}>🔥 核心常用 / 最近用</div>
          <Link
            href="/library"
            style={{ ...miniLink, textDecoration: 'none', marginRight: 8 }}
            title="打开完整能力库"
          >
            ⇱ 完整库
          </Link>
          <button onClick={onManage} style={miniLink} title="管理你的能力">
            <Settings2 size={11} strokeWidth={1.5} style={{ marginRight: 2 }} />
            管理
          </button>
        </div>

        {/* 顶部 2列×4行 = 8 张核心高频胶囊卡（minmax(0, 1fr) 严禁横向撑爆） */}
        <div style={twoColGrid}>
          {topFavorites.map((s) => {
            const shortName = getShortSkillName(s)
            const iconText = getDisplayIcon(s)
            return (
              <button
                key={s.key}
                onClick={() => handlePick(s.prompt_tpl, s.key)}
                title={getTooltipTitle(s)}
                style={pillBtnCore}
                onMouseEnter={(e) => {
                  e.currentTarget.style.background = HUNTER.PANEL_2
                  e.currentTarget.style.borderColor = HUNTER.THEME
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.background = '#fbfaf5'
                  e.currentTarget.style.borderColor = HUNTER.LINE
                }}
              >
                <span style={pillIconWrap}>{iconText}</span>
                <span style={pillText}>{shortName}</span>
              </button>
            )
          })}
        </div>

        {/* 快速搜索过滤框 */}
        <div style={{ padding: '8px 10px 4px', boxSizing: 'border-box' }}>
          <div style={searchBoxWrap}>
            <Search size={12} style={{ color: HUNTER.INK_F, flexShrink: 0 }} />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="搜索金融能力 (如 MACD/排雷/DCF)..."
              style={searchInput}
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery('')}
                style={clearSearchBtn}
                title="清空搜索"
              >
                <X size={11} />
              </button>
            )}
          </div>
        </div>

        {/* 下半部分：按 4 大精选分类直接在侧栏内垂直展开双列能力网格 */}
        <div style={{ padding: '2px 0 4px', boxSizing: 'border-box' }}>
          {SIDEBAR_GROUPS.map((grp) => {
            const list = groupedSections[grp.key] || []
            if (list.length === 0) return null
            return (
              <div key={grp.key} style={{ marginTop: 8 }}>
                <div style={groupHeader}>
                  <span style={groupTitle}>{grp.key}</span>
                  <span style={groupCount}>{list.length}</span>
                </div>
                <div style={twoColGrid}>
                  {list.map((s) => {
                    const shortName = getShortSkillName(s)
                    const iconText = getDisplayIcon(s)
                    return (
                      <button
                        key={s.key}
                        onClick={() => handlePick(s.prompt_tpl, s.key)}
                        title={getTooltipTitle(s)}
                        style={pillBtn}
                        onMouseEnter={(e) => {
                          e.currentTarget.style.background = HUNTER.PANEL_2
                          e.currentTarget.style.borderColor = HUNTER.THEME
                        }}
                        onMouseLeave={(e) => {
                          e.currentTarget.style.background = '#ffffff'
                          e.currentTarget.style.borderColor = HUNTER.LINE
                        }}
                      >
                        <span style={pillIconWrap}>{iconText}</span>
                        <span style={pillText}>{shortName}</span>
                      </button>
                    )
                  })}
                </div>
              </div>
            )
          })}
        </div>

        {/* 底部：全部能力抽屉入口 */}
        <div style={{ padding: '8px 10px 0', boxSizing: 'border-box' }}>
          <button onClick={() => setDrawer(true)} style={viewAllBtn}>
            <span style={{ flex: 1, textAlign: 'left', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              查看全部能力抽屉 / 能力库 ({items.length})
            </span>
            <ChevronRight size={13} strokeWidth={1.8} style={{ flexShrink: 0 }} />
          </button>
        </div>
      </div>

      {/* 抽屉 · 全部工具（右滑） */}
      {drawer && (
        <SkillDrawer
          items={items}
          onClose={() => setDrawer(false)}
          onPick={handlePick}
          onManage={onManage}
        />
      )}
    </>
  )
}

/** 全部工具抽屉 · 分类展示 · 覆盖 sidebar 之上 */
function SkillDrawer({
  items,
  onClose,
  onPick,
  onManage,
}: {
  items: SkillItem[]
  onClose: () => void
  onPick: (tpl: string, key: string) => void
  onManage: () => void
}) {
  const grouped = useMemo(() => {
    const map: Record<SidebarGroupKey, SkillItem[]> = {
      '⚡ 盘面与速查': [],
      '🧭 深度投研与估值': [],
      '🛡️ 排雷与风控': [],
      '🎯 选股与组合': [],
    }
    for (const s of items) {
      map[resolveSidebarGroup(s)].push(s)
    }
    return map
  }, [items])

  return (
    <div style={mask} onClick={onClose} role="presentation">
      <div style={drawerBox} onClick={(e) => e.stopPropagation()} role="dialog">
        {/* 抽屉头 */}
        <div style={drawerHead}>
          <div>
            <div style={{ fontSize: 15, fontWeight: 650, color: HUNTER.INK }}>全部分析工具</div>
            <div style={{ fontSize: 11.5, color: HUNTER.INK_F, marginTop: 2 }}>
              {items.length} 个能力 · 点击填入输入框
            </div>
          </div>
          <button onClick={onClose} style={closeBtn} aria-label="关闭">
            <X size={16} strokeWidth={1.5} />
          </button>
        </div>

        {/* 分类列表 · 可滚动 */}
        <div style={drawerBody}>
          {SIDEBAR_GROUPS.map((grp) => {
            const list = grouped[grp.key] || []
            if (list.length === 0) return null
            return (
              <section key={grp.key} style={{ marginBottom: 18 }}>
                <div style={catHead}>
                  <span style={catName}>{grp.key}</span>
                  <span style={catHint}>{grp.subtitle}</span>
                </div>
                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)',
                    gap: 8,
                  }}
                >
                  {list.map((s) => {
                    const shortName = getShortSkillName(s)
                    const iconText = getDisplayIcon(s)
                    return (
                      <button
                        key={s.key}
                        onClick={() => onPick(s.prompt_tpl, s.key)}
                        title={getTooltipTitle(s)}
                        style={drawerCard}
                        onMouseEnter={(e) => {
                          e.currentTarget.style.background = HUNTER.BRAND_PALE
                          e.currentTarget.style.borderColor = HUNTER.THEME
                        }}
                        onMouseLeave={(e) => {
                          e.currentTarget.style.background = '#fff'
                          e.currentTarget.style.borderColor = HUNTER.LINE
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4, minWidth: 0 }}>
                          <span style={drawerIconWrap}>{iconText}</span>
                          <span style={drawerCardName}>{shortName}</span>
                          {CORE_FAVORITE_KEYS.includes(s.key) && (
                            <Star size={10} strokeWidth={1.5} style={{ color: HUNTER.THEME, marginLeft: 'auto', flexShrink: 0 }} />
                          )}
                        </div>
                        {s.hint && <div style={drawerCardHint}>{s.hint}</div>}
                      </button>
                    )
                  })}
                </div>
              </section>
            )
          })}
        </div>

        {/* 抽屉底 */}
        <div style={drawerFoot}>
          <Link href="/library" style={footLink} onClick={onClose}>
            浏览完整能力库（{items.length}+ 场景） →
          </Link>
          <button
            onClick={() => {
              onClose()
              onManage()
            }}
            style={footLink}
          >
            管理我的能力
          </button>
        </div>
      </div>
    </div>
  )
}

// ─────────── styles ───────────
const sectionLabel: React.CSSProperties = {
  flex: 1,
  minWidth: 0,
  fontSize: 11,
  fontWeight: 650,
  color: HUNTER.INK_S,
  letterSpacing: '.02em',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  whiteSpace: 'nowrap',
}
const miniLink: React.CSSProperties = {
  background: 'none',
  border: 'none',
  padding: 0,
  cursor: 'pointer',
  color: HUNTER.THEME,
  fontSize: 11,
  display: 'inline-flex',
  alignItems: 'center',
  flexShrink: 0,
}

// 双列网格：严禁写裸 '1fr 1fr'，强制 minmax(0, 1fr) 防止长文字把第一列撑爆
const twoColGrid: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)',
  gap: 5,
  padding: '0 10px',
  width: '100%',
  boxSizing: 'border-box',
}

const pillBtnBase: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 5,
  minWidth: 0,
  width: '100%',
  overflow: 'hidden',
  boxSizing: 'border-box',
  padding: '6px 7px',
  borderRadius: 7,
  cursor: 'pointer',
  fontFamily: 'inherit',
  fontSize: 12,
  color: HUNTER.INK,
  fontWeight: 500,
  textAlign: 'left',
  transition: 'background .12s, border-color .12s',
  minHeight: 30,
}

const pillBtnCore: React.CSSProperties = {
  ...pillBtnBase,
  background: '#fbfaf5',
  border: `1px solid ${HUNTER.LINE}`,
  fontWeight: 550,
}

const pillBtn: React.CSSProperties = {
  ...pillBtnBase,
  background: '#ffffff',
  border: `1px solid ${HUNTER.LINE}`,
}

const pillIconWrap: React.CSSProperties = {
  flexShrink: 0,
  width: 15,
  height: 15,
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  fontSize: 12.5,
  lineHeight: 1,
}

const pillText: React.CSSProperties = {
  minWidth: 0,
  flex: 1,
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  whiteSpace: 'nowrap',
  lineHeight: 1.25,
}

const searchBoxWrap: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 6,
  padding: '5px 8px',
  background: '#ffffff',
  border: `1px solid ${HUNTER.LINE}`,
  borderRadius: 7,
  width: '100%',
  boxSizing: 'border-box',
}

const searchInput: React.CSSProperties = {
  flex: 1,
  minWidth: 0,
  border: 'none',
  outline: 'none',
  background: 'transparent',
  fontSize: 11.5,
  color: HUNTER.INK,
  fontFamily: 'inherit',
}

const clearSearchBtn: React.CSSProperties = {
  background: 'none',
  border: 'none',
  padding: 2,
  cursor: 'pointer',
  color: HUNTER.INK_F,
  display: 'inline-flex',
  alignItems: 'center',
  flexShrink: 0,
}

const groupHeader: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  padding: '4px 10px 4px',
  boxSizing: 'border-box',
}

const groupTitle: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 650,
  color: HUNTER.INK_F,
  letterSpacing: '.02em',
}

const groupCount: React.CSSProperties = {
  fontSize: 10,
  color: '#a0a098',
  fontVariantNumeric: 'tabular-nums',
}

const viewAllBtn: React.CSSProperties = {
  width: '100%',
  boxSizing: 'border-box',
  display: 'flex',
  alignItems: 'center',
  gap: 6,
  padding: '7px 10px',
  background: 'none',
  border: `1px dashed ${HUNTER.LINE}`,
  borderRadius: 8,
  cursor: 'pointer',
  fontFamily: 'inherit',
  fontSize: 11.5,
  color: HUNTER.INK_S,
  fontWeight: 500,
  transition: 'border-color .12s, color .12s',
}

// 抽屉
const mask: React.CSSProperties = {
  position: 'fixed',
  inset: 0,
  background: 'rgba(30, 20, 10, 0.28)',
  zIndex: 90,
  display: 'flex',
  animation: 'fadeIn .18s ease-out',
}
const drawerBox: React.CSSProperties = {
  position: 'absolute',
  top: 0,
  left: 260,
  bottom: 0,
  width: 420,
  background: '#fff',
  boxShadow: '0 20px 60px rgba(20,15,8,.28)',
  display: 'flex',
  flexDirection: 'column',
  overflow: 'hidden',
  animation: 'slideInLeft .22s ease-out',
}
const drawerHead: React.CSSProperties = {
  display: 'flex',
  alignItems: 'flex-start',
  padding: '18px 20px 14px',
  borderBottom: `1px solid ${HUNTER.LINE}`,
}
const closeBtn: React.CSSProperties = {
  marginLeft: 'auto',
  background: 'none',
  border: 'none',
  padding: 6,
  cursor: 'pointer',
  color: HUNTER.INK_F,
  borderRadius: 6,
}
const drawerBody: React.CSSProperties = {
  flex: 1,
  overflowY: 'auto',
  padding: '16px 20px 12px',
}
const catHead: React.CSSProperties = {
  display: 'flex',
  alignItems: 'baseline',
  marginBottom: 8,
  paddingBottom: 4,
  borderBottom: `1px dashed ${HUNTER.LINE}`,
}
const catName: React.CSSProperties = {
  fontSize: 12.5,
  fontWeight: 700,
  color: HUNTER.THEME,
  marginRight: 8,
}
const catHint: React.CSSProperties = {
  fontSize: 11,
  color: HUNTER.INK_F,
}
const drawerCard: React.CSSProperties = {
  display: 'block',
  minWidth: 0,
  width: '100%',
  boxSizing: 'border-box',
  overflow: 'hidden',
  padding: '10px 12px',
  background: '#fff',
  border: `1px solid ${HUNTER.LINE}`,
  borderRadius: 10,
  cursor: 'pointer',
  fontFamily: 'inherit',
  textAlign: 'left',
  transition: 'background .12s, border-color .12s',
}
const drawerIconWrap: React.CSSProperties = {
  flexShrink: 0,
  width: 18,
  height: 18,
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  fontSize: 14,
}
const drawerCardName: React.CSSProperties = {
  fontSize: 13,
  fontWeight: 600,
  color: HUNTER.INK,
  minWidth: 0,
  flex: 1,
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  whiteSpace: 'nowrap',
}
const drawerCardHint: React.CSSProperties = {
  fontSize: 11,
  color: HUNTER.INK_F,
  lineHeight: 1.5,
  overflow: 'hidden',
  display: '-webkit-box',
  WebkitLineClamp: 2,
  WebkitBoxOrient: 'vertical',
}
const drawerFoot: React.CSSProperties = {
  display: 'flex',
  gap: 12,
  padding: '12px 20px',
  borderTop: `1px solid ${HUNTER.LINE}`,
  background: '#faf8f2',
}
const footLink: React.CSSProperties = {
  fontSize: 12,
  color: HUNTER.THEME,
  textDecoration: 'none',
  background: 'none',
  border: 'none',
  padding: 0,
  cursor: 'pointer',
  fontFamily: 'inherit',
}
