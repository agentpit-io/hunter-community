'use client'

// 侧栏「能力」区 · 常驻对话列表下方 + 核心常用 2×4 双列胶囊直达 + 数据源/能力进度条

import { useCallback, useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { Settings2, Plus } from 'lucide-react'
import { HUNTER } from '../../lib/hunter-theme'
import {
  listSources, listToolbox, listCatalogSkills, listCapabilities,
  type SourceGroup, type ToolGroup, type SkillGroup, type Summary,
  type CapabilityGroup,
} from '../lib/catalogClient'
import {
  getInitialSkills,
  getShortSkillName,
  preloadSkills,
  type SkillItem,
} from '../lib/skillClient'
import { getRecentSkills, trackSkillUsage } from '../lib/skillUsage'
import { getUnlockStatus, onUnlockChange, peekUnlockStatus } from '../lib/unlockClient'
import UnlockModal from './UnlockModal'
import SkillAddPanel from './SkillAddPanel'

interface Props {
  onPick: (tpl: string, key: string) => void
  onManage: () => void
  refreshKey?: number
}

const CORE_QUICK_KEYS = [
  'hunter_index_macd_divergence_alert',
  'hunter_start_sector_stock_valuation',
  'hunter_start_company_equity_essence',
  'debate',
  'hunter_expert_trading_record_exporter',
  'compare',
  'magic_screener',
  'stock_deep_analysis',
]

const ICON_MAP: Record<string, string> = {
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
  technical_dashboard: '📐',
  fundamental_scorecard: '🏛️',
  watchlist_daily_brief: '🛡️',
  after_close_review: '🌇',
  portfolio_risk_check: '🛡️',
}

export default function CapabilityPanel({ onPick, onManage, refreshKey }: Props) {
  const [quickSkills, setQuickSkills] = useState<SkillItem[]>(() => getInitialSkills())
  const [sources, setSources] = useState<{ groups: SourceGroup[]; summary: Summary } | null>(null)
  const [toolbox, setToolbox] = useState<{ groups: ToolGroup[]; summary: Summary } | null>(null)
  const [skills, setSkills]   = useState<{ groups: SkillGroup[]; summary: Summary } | null>(null)
  const [caps, setCaps]       = useState<{ groups: CapabilityGroup[]; summary: Summary } | null>(null)
  const [unlocked, setUnlocked] = useState<boolean | null>(peekUnlockStatus()?.unlocked ?? null)
  const [gate, setGate] = useState<string | null>(null)
  const [installOpen, setInstallOpen] = useState(false)
  const [installed, setInstalled] = useState('')
  const [usageTick, setUsageTick] = useState(0)

  useEffect(() => {
    void preloadSkills().then((d) => {
      if (d?.items?.length) setQuickSkills(d.items)
    })
    listSources().then(setSources).catch(() => {})
    listToolbox().then(setToolbox).catch(() => {})
    listCatalogSkills().then(setSkills).catch(() => {})
    listCapabilities().then(setCaps).catch(() => {})
  }, [refreshKey])

  useEffect(() => {
    void getUnlockStatus().then((st) => setUnlocked(st.unlocked)).catch(() => {})
    return onUnlockChange((st) => setUnlocked(st.unlocked))
  }, [])

  useEffect(() => {
    const handler = () => setUsageTick((n) => n + 1)
    window.addEventListener('hunter-skill-usage', handler)
    window.addEventListener('storage', handler)
    return () => {
      window.removeEventListener('hunter-skill-usage', handler)
      window.removeEventListener('storage', handler)
    }
  }, [])

  const topPills = useMemo(() => {
    // eslint-disable-next-line @typescript-eslint/no-unused-vars
    const _ = usageTick
    const byKey = new Map(quickSkills.map((s) => [s.key, s]))
    let recent: string[] = []
    try {
      recent = getRecentSkills(6)
    } catch {
      /* ignore */
    }
    const out: SkillItem[] = []
    const seen = new Set<string>()
    for (const k of CORE_QUICK_KEYS.slice(0, 5)) {
      const s = byKey.get(k)
      if (s && !seen.has(k)) { out.push(s); seen.add(k) }
    }
    for (const k of recent) {
      if (out.length >= 8) break
      const s = byKey.get(k)
      if (s && !seen.has(k)) { out.push(s); seen.add(k) }
    }
    for (const k of CORE_QUICK_KEYS) {
      if (out.length >= 8) break
      const s = byKey.get(k)
      if (s && !seen.has(k)) { out.push(s); seen.add(k) }
    }
    for (const s of quickSkills) {
      if (out.length >= 8) break
      if (!seen.has(s.key)) { out.push(s); seen.add(s.key) }
    }
    return out
  }, [quickSkills, usageTick])

  const handlePick = useCallback((tpl: string, key: string) => {
    try { trackSkillUsage(key) } catch { /* ignore */ }
    onPick(tpl, key)
  }, [onPick])

  return (
    <div style={rootStyle}>
      {/* Header */}
      <div style={headerStyle}>
        <span style={sectionLabel}>🔥 核心能力</span>
        <Link href="/library" style={miniLink} title="打开完整能力库">
          ⇱ 完整库
        </Link>
        <button onClick={onManage} style={miniBtn} title="管理你的能力">
          <Settings2 size={11} strokeWidth={1.5} style={{ marginRight: 3 }} />
          管理
        </button>
      </div>

      {/* 2列 × 4行 核心高频技能胶囊（minmax(0, 1fr) 绝不横向截断） */}
      <div style={twoColGrid}>
        {topPills.map((s) => {
          const shortNm = getShortSkillName(s)
          const ic = ICON_MAP[s.key] || (/^[A-Za-z0-9_]+$/.test(s.icon || '') ? '✨' : s.icon) || '✨'
          return (
            <button
              key={s.key}
              type="button"
              onClick={() => handlePick(s.prompt_tpl, s.key)}
              title={`${s.full_name || shortNm} — ${s.hint || s.prompt_tpl}`}
              style={pillBtn}
              onMouseEnter={(e) => {
                e.currentTarget.style.background = HUNTER.PANEL_2
                e.currentTarget.style.borderColor = HUNTER.THEME
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.background = '#fbfaf5'
                e.currentTarget.style.borderColor = HUNTER.LINE
              }}
            >
              <span style={pillIcon}>{ic}</span>
              <span style={pillText}>{shortNm}</span>
            </button>
          )
        })}
      </div>

      {/* ① 数据源 · 一行进度条 */}
      <ProgressLine
        icon="📊"
        title="数据源"
        summary={sources?.summary}
        href="/library?tab=sources"
        subtitle={sources ? subOfSources(sources.summary) : ''}
      />

      {/* ② 能力 · 工具与 SKILL 合成一条 */}
      <ProgressLine
        icon="✨"
        title="能力"
        summary={caps?.summary}
        href="/library?tab=capabilities"
        subtitle={caps?.summary
          ? `📋 ${(caps.summary as any).skills ?? 0} 带方法论 · 🔧 ${(caps.summary as any).tools ?? 0} 直接执行`
            + (caps.summary.user_added ? ` · 含你加的 ${caps.summary.user_added}` : '')
          : undefined}
        actionSlot={
          <button
            onClick={(e) => { e.preventDefault(); e.stopPropagation(); setInstallOpen((v) => !v) }}
            title="加一个 SKILL(从 GitHub / 手写)"
            style={addBtn}
            onMouseEnter={(e) => { e.currentTarget.style.color = HUNTER.THEME }}
            onMouseLeave={(e) => { e.currentTarget.style.color = HUNTER.INK_F }}
          >
            <Plus size={13} strokeWidth={2.2} />
          </button>
        }
      />

      {installOpen && (
        <div style={{ padding: '0 8px 6px' }}>
          <SkillAddPanel
            categories={skills?.groups.map((g) => g.category) || []}
            onClose={() => setInstallOpen(false)}
            onDone={(msg) => {
              setInstallOpen(false)
              setInstalled(msg)
              listCatalogSkills().then(setSkills).catch(() => {})
              listCapabilities().then(setCaps).catch(() => {})
            }}
          />
        </div>
      )}

      {installed && (
        <div style={okBox} onClick={() => setInstalled('')}>{installed}(点击关闭)</div>
      )}

      {gate !== null && <UnlockModal triggeredBy={gate || undefined} onClose={() => setGate(null)} />}
    </div>
  )
}

// ── ProgressLine 一行进度条 ────────────────────────────

function ProgressLine({ icon, title, summary, href, subtitle, actionSlot }: {
  icon: string
  title: string
  summary?: Summary
  href: string
  subtitle?: string
  actionSlot?: React.ReactNode
}) {
  const total = summary?.total ?? 0
  const ready = summary?.ready ?? 0
  const pct = total > 0 ? Math.round((ready / total) * 100) : 0
  return (
    <div style={progressWrap}>
      <Link href={href} style={progressLink}
            onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.background = HUNTER.PANEL_2 }}
            onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.background = 'transparent' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <span style={{ fontSize: 12 }}>{icon}</span>
          <span style={{ fontSize: 12, fontWeight: 600, color: HUNTER.INK_S, flex: 1 }}>{title}</span>
          <span style={{ fontSize: 10.5, color: HUNTER.INK_F, fontVariantNumeric: 'tabular-nums' }}>
            {summary ? `${ready}/${total}` : '—'}
          </span>
          {actionSlot}
        </div>
        <div style={progressBg}>
          <div style={{ ...progressBar, width: `${pct}%` }} />
        </div>
        {subtitle && <div style={progressSub}>{subtitle}</div>}
      </Link>
    </div>
  )
}

function subOfSources(s: Summary): string {
  if (s.need_key_count) return `${s.need_key_count} 个填 key 即可用`
  if (s.unavailable_count) return `${s.unavailable_count} 个通道未开`
  return '按市场分 · 每类一接口'
}

// ── 样式 ──────────────────────────────────────────

const rootStyle: React.CSSProperties = {
  borderBottom: `1px solid ${HUNTER.LINE}`,
  paddingBottom: 8,
  width: '100%',
  maxWidth: '100%',
  overflowX: 'hidden',
  boxSizing: 'border-box',
}

const headerStyle: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 4,
  padding: '8px 10px 6px',
  boxSizing: 'border-box',
}

const sectionLabel: React.CSSProperties = {
  flex: 1,
  minWidth: 0,
  fontSize: 11,
  fontWeight: 650,
  letterSpacing: 0.3,
  color: HUNTER.INK_S,
}

const twoColGrid: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)',
  gap: 5,
  padding: '0 10px 6px',
  width: '100%',
  boxSizing: 'border-box',
}

const pillBtn: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 5,
  minWidth: 0,
  width: '100%',
  overflow: 'hidden',
  boxSizing: 'border-box',
  padding: '5px 7px',
  background: '#fbfaf5',
  border: `1px solid ${HUNTER.LINE}`,
  borderRadius: 7,
  cursor: 'pointer',
  fontFamily: 'inherit',
  fontSize: 11.5,
  color: HUNTER.INK,
  fontWeight: 550,
  textAlign: 'left',
  transition: 'background .12s, border-color .12s',
}

const pillIcon: React.CSSProperties = {
  flexShrink: 0,
  width: 14,
  height: 14,
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  fontSize: 12,
  lineHeight: 1,
}

const pillText: React.CSSProperties = {
  minWidth: 0,
  flex: 1,
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  whiteSpace: 'nowrap',
}

const miniLink: React.CSSProperties = {
  fontSize: 11,
  color: HUNTER.THEME,
  textDecoration: 'none',
  padding: '2px 6px',
  borderRadius: 4,
  fontFamily: 'inherit',
  flexShrink: 0,
}

const miniBtn: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  background: 'none',
  border: 'none',
  color: HUNTER.INK_F,
  fontSize: 11,
  cursor: 'pointer',
  padding: '2px 4px',
  fontFamily: 'inherit',
  flexShrink: 0,
}

const progressWrap: React.CSSProperties = {
  padding: '0 8px 4px',
}

const progressLink: React.CSSProperties = {
  display: 'block',
  padding: '5px 8px',
  borderRadius: 6,
  textDecoration: 'none',
  color: 'inherit',
  transition: 'background 0.1s',
}

const progressBg: React.CSSProperties = {
  marginTop: 4,
  height: 3,
  background: HUNTER.PANEL_2,
  borderRadius: 2,
  overflow: 'hidden',
}

const progressBar: React.CSSProperties = {
  height: '100%',
  background: HUNTER.SUCCESS,
  transition: 'width 0.3s',
}

const progressSub: React.CSSProperties = {
  marginTop: 3,
  fontSize: 10,
  color: HUNTER.INK_F,
}

const addBtn: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  flexShrink: 0,
  width: 19,
  height: 19,
  borderRadius: 5,
  cursor: 'pointer',
  background: 'transparent',
  border: 'none',
  color: HUNTER.INK_F,
  transition: 'color 0.1s',
}

const okBox: React.CSSProperties = {
  margin: '0 10px 8px',
  padding: '7px 9px',
  borderRadius: 7,
  cursor: 'pointer',
  background: HUNTER.TAG_OK_BG,
  color: HUNTER.TAG_OK_FG,
  fontSize: 11,
  lineHeight: 1.6,
}
