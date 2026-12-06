'use client'
import React, { useState } from 'react'
import { ChevronDown, ChevronUp, Wrench, CheckCircle2, XCircle, Loader2, ExternalLink } from 'lucide-react'
import type { MessagePartTool } from '../lib/types'
import { HUNTER } from '../../lib/hunter-theme'
import StockQuickviewCard from './tool_cards/StockQuickviewCard'
import StockNewsCard from './tool_cards/StockNewsCard'
import WatchlistDigestCard from './tool_cards/WatchlistDigestCard'
import PortfolioRebalanceCard from './tool_cards/PortfolioRebalanceCard'
import PortfolioStressCard from './tool_cards/PortfolioStressCard'
import RiskProfileCard from './tool_cards/RiskProfileCard'
import UziDeepAnalysisCard from './tool_cards/UziDeepAnalysisCard'
import IndexMacdDivergenceCard from './tool_cards/IndexMacdDivergenceCard'
import { parseToolOutput } from './tool_cards/shared'

const RICH_CARD_TOOLS = new Set([
  'stock_quickview',
  'stock_news',
  'watchlist_digest',
  'portfolio_rebalance',
  'portfolio_stress',
  'update_risk_profile',
  'stock_deep_analysis',   // Sprint 3 P2 · UZI 深度分析
  'index_macd_divergence_scan',          // 大盘多周期 MACD 背离哨兵
  'broker_index_macd_divergence_scan',   // MCP 前缀防御性登记
  'broker_market_scan_index_macd_divergence',  // broker_market MCP 暴露的扫描工具
])

/**
 * opencode 给 MCP tool 自动加了 `{server}_` 前缀，如
 *   watchlist_mcp.stock_quickview → 前端收到 `watchlist_stock_quickview`
 *   portfolio_mcp.portfolio_stress → 前端收到 `portfolio_portfolio_stress`
 * 剥离已知的 server 前缀，取本名再匹配富卡片 dispatch。
 *
 * AtomCode 底座（AGENT_BACKEND=atomcode）的工具名是 `mcp__{server}__{tool}`。
 * BFF 的适配层已经把它归一成 opencode 的写法了（app/lib/atomcode/events.ts），
 * 这里**再认一次**是防御性的：直连 daemon 调试、或者哪天归一被关掉时，
 * 富卡片不会静默退化成通用卡 —— 那种退化没有任何报错，只是"卡片变丑了"，
 * 很难在回归里发现。
 */
function normalizeToolName(name: string): string {
  const mcp = /^mcp__([^_].*?)__(.+)$/.exec(name)
  if (mcp) name = `${mcp[1]}_${mcp[2]}`
  // 显式认 broker_market 的 scan 工具：裸名 / broker_market_ 前缀 / mcp__ 前缀都归一到同一个 key
  if (
    name === 'broker_market_scan_index_macd_divergence' ||
    name === 'scan_index_macd_divergence'
  ) {
    return 'broker_market_scan_index_macd_divergence'
  }
  for (const prefix of ['watchlist_', 'portfolio_', 'uzi_', 'broker_', 'index_']) {
    if (name.startsWith(prefix)) {
      const rest = name.slice(prefix.length)
      if (RICH_CARD_TOOLS.has(rest)) return rest
    }
  }
  return name
}

// tool 前缀 → SKILL badge 映射（fallback 卡片用 · 让用户看清 tool 归属哪个 SKILL）
type SkillBadge = { label: string; color: string; bg: string }
const SKILL_BADGES: Array<{ match: (n: string) => boolean; badge: SkillBadge }> = [
  { match: (n) => n.startsWith('kronos_'),           badge: { label: 'KRONOS', color: '#7c3aed', bg: '#f3f0ff' } },
  { match: (n) => n.startsWith('uzi_') || n === 'stock_deep_analysis',
                                                     badge: { label: 'UZI',    color: '#7C4A22', bg: '#F6EEE7' } },
  { match: (n) => n.startsWith('watchlist_'),        badge: { label: '自选股', color: '#1d4ed8', bg: '#eff6ff' } },
  { match: (n) => n.startsWith('portfolio_'),        badge: { label: '持仓',   color: '#3F6B40', bg: '#EAF3EB' } },
  { match: (n) => n.includes('index_macd_divergence'), badge: { label: '大盘背离', color: '#B06A32', bg: '#F6EEE7' } },
  { match: (n) => n.startsWith('truesource_'),       badge: { label: '数据源', color: '#525252', bg: '#f5f5f4' } },
]
function pickSkillBadge(toolName: string): SkillBadge | null {
  return SKILL_BADGES.find((s) => s.match(toolName))?.badge ?? null
}

function fmtArgs(input: any): string {
  if (input == null) return ''
  if (typeof input === 'string') return input
  try {
    const s = JSON.stringify(input)
    return s.length > 60 ? s.slice(0, 60) + '…' : s
  } catch {
    return String(input)
  }
}

interface Props {
  /** 这一轮 assistant 的正文 —— 富卡片用它判断"模型是不是把我复述了一遍",
   *  复述了就默认折叠,没复述就默认展开(见 UziDeepAnalysisCard) */
  turnText?: string
  part: MessagePartTool
  onOpenArtifact?: (part: MessagePartTool) => void
  /** 这条消息 id · MACD 卡片发布公开链接时后端用它校验归属 */
  messageId?: string
  /** 打开右侧完整报告面板（HTML + 可选 markdown 原文） */
  onOpenReport?: (
    text: string,
    sourceMessageId: string,
    artifactType?: 'markdown' | 'html',
    overrideTitle?: string,
    markdownContent?: string,
  ) => void
}

/** 自选股整合 6 tool · 完成时渲染富卡片 · 否则走 fallback 通用卡
 *  opencode 会给 MCP tool 加 server 前缀（portfolio_update_risk_profile 等），
 *  这里剥离前缀取本名匹配。 */
function tryRenderRichCard(
  part: MessagePartTool,
  turnText?: string,
  extras?: { messageId?: string; onOpenReport?: Props['onOpenReport'] },
): React.ReactNode | null {
  const name = normalizeToolName(part.tool)
  if (!RICH_CARD_TOOLS.has(name)) return null
  if (part.state?.status !== 'completed') return null
  const data = parseToolOutput<any>(part.state.output)
  if (!data) return null
  try {
    switch (name) {
      case 'stock_quickview':    return <StockQuickviewCard data={data} />
      case 'stock_news':         return <StockNewsCard data={data} />
      case 'watchlist_digest':   return <WatchlistDigestCard data={data} />
      case 'portfolio_rebalance':return <PortfolioRebalanceCard data={data} />
      case 'portfolio_stress':   return <PortfolioStressCard data={data} />
      case 'update_risk_profile':return <RiskProfileCard data={data} />
      case 'stock_deep_analysis':return <UziDeepAnalysisCard data={data} turnText={turnText} />
      case 'index_macd_divergence_scan':
      case 'broker_market_scan_index_macd_divergence':
        return (
          <IndexMacdDivergenceCard
            data={data}
            messageId={extras?.messageId}
            turnText={turnText}
            onOpenReport={extras?.onOpenReport}
          />
        )
    }
  } catch (e) {
    console.error('[ToolCallCard] rich card render failed:', part.tool, e)
    return null
  }
  return null
}

/**
 * 富卡片渲染错误边界 —— try/catch 只能捕获同步函数调用，无法捕获 React 子组件渲染期异常。
 * 一旦富卡片因非预期数据格式在 render 期抛错，自动回退为通用折叠工具卡，绝不让整个对话页白屏。
 */
class RichCardErrorBoundary extends React.Component<
  { fallback: React.ReactNode; toolName: string; children: React.ReactNode },
  { hasError: boolean }
> {
  constructor(props: { fallback: React.ReactNode; toolName: string; children: React.ReactNode }) {
    super(props)
    this.state = { hasError: false }
  }

  static getDerivedStateFromError(): { hasError: boolean } {
    return { hasError: true }
  }

  componentDidCatch(error: unknown) {
    console.error('[ToolCallCard] rich card render boundary caught:', this.props.toolName, error)
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback
    }
    return this.props.children
  }
}

export default function ToolCallCard({ part, onOpenArtifact, turnText, messageId, onOpenReport }: Props) {
  // 遵守 React Hooks 规则：useState 必须在任何条件 return 之前调用
  const [open, setOpen] = useState(false)
  const state = part.state
  const args = fmtArgs(state?.input)
  const status = state?.status
  const output = state?.output
  const hasLargeOutput = output && typeof output === 'string' && output.length > 200

  const dur = state?.time?.start && state?.time?.end
    ? state.time.end - state.time.start
    : null

  const fallbackCard = (
    <div style={{ margin: '10px 0' }}>
      <div
        onClick={() => setOpen(!open)}
        style={{
          padding: '10px 14px',
          background: '#f7f5ef',
          borderRadius: 12,
          fontSize: 13,
          color: HUNTER.INK_S,
          cursor: 'pointer',
          display: 'flex',
          alignItems: 'center',
          gap: 10,
          transition: 'background 0.1s',
        }}
        onMouseEnter={(e) => (e.currentTarget.style.background = '#f0ede2')}
        onMouseLeave={(e) => (e.currentTarget.style.background = '#f7f5ef')}
      >
        {status === 'error' ? (
          <XCircle size={14} style={{ color: HUNTER.UP, flexShrink: 0 }} />
        ) : status === 'completed' ? (
          <CheckCircle2 size={14} style={{ color: HUNTER.DN, flexShrink: 0 }} />
        ) : (
          <Loader2 size={14} style={{ color: HUNTER.THEME, flexShrink: 0, animation: 'spin 1.2s linear infinite' }} />
        )}

        <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0, flex: 1 }}>
          <Wrench size={12} style={{ color: HUNTER.INK_F, flexShrink: 0 }} />
          {(() => {
            const sb = pickSkillBadge(part.tool)
            return sb ? (
              <span
                style={{
                  padding: '1px 6px',
                  borderRadius: 4,
                  background: sb.bg,
                  color: sb.color,
                  fontSize: 10,
                  fontWeight: 700,
                  letterSpacing: '.03em',
                  flexShrink: 0,
                  lineHeight: '14px',
                }}
              >
                {sb.label}
              </span>
            ) : null
          })()}
          <span
            style={{
              fontFamily: 'ui-monospace, "SF Mono", Menlo, monospace',
              fontSize: 12,
              color: HUNTER.INK,
              fontWeight: 500,
            }}
          >
            {part.tool}
          </span>
          {args && (
            <span
              style={{
                fontFamily: 'ui-monospace, "SF Mono", Menlo, monospace',
                fontSize: 11.5,
                color: HUNTER.INK_F,
                minWidth: 0,
                flex: 1,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
            >
              {args}
            </span>
          )}
        </div>

        {dur != null && (
          <span style={{ fontSize: 11, color: HUNTER.INK_F, flexShrink: 0 }}>{dur}ms</span>
        )}

        {hasLargeOutput && onOpenArtifact && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              onOpenArtifact(part)
            }}
            title="在右侧查看"
            style={{
              background: 'transparent',
              border: 'none',
              color: HUNTER.INK_F,
              cursor: 'pointer',
              padding: 2,
              display: 'flex',
              alignItems: 'center',
            }}
            onMouseEnter={(e) => (e.currentTarget.style.color = HUNTER.THEME)}
            onMouseLeave={(e) => (e.currentTarget.style.color = HUNTER.INK_F)}
          >
            <ExternalLink size={12} />
          </button>
        )}

        {open ? (
          <ChevronUp size={13} style={{ color: HUNTER.INK_F, flexShrink: 0 }} />
        ) : (
          <ChevronDown size={13} style={{ color: HUNTER.INK_F, flexShrink: 0 }} />
        )}
      </div>

      {open && (
        <div
          style={{
            marginTop: 4,
            padding: '12px 14px',
            background: '#fbfaf5',
            borderRadius: 10,
            fontSize: 12,
            fontFamily: 'ui-monospace, "SF Mono", Menlo, monospace',
            color: HUNTER.INK_S,
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-word',
            maxHeight: 340,
            overflowY: 'auto',
            lineHeight: 1.55,
          }}
        >
          <div style={{ color: HUNTER.INK_F, fontWeight: 600, marginBottom: 6, fontSize: 10 }}>INPUT</div>
          {state?.input != null ? (
            <div style={{ marginBottom: 12 }}>{JSON.stringify(state.input, null, 2)}</div>
          ) : (
            <div style={{ marginBottom: 12, opacity: 0.5 }}>(no input)</div>
          )}
          <div style={{ color: HUNTER.INK_F, fontWeight: 600, marginBottom: 6, fontSize: 10 }}>OUTPUT</div>
          {output ? (
            <div>{typeof output === 'string' ? output : JSON.stringify(output, null, 2)}</div>
          ) : (
            <div style={{ opacity: 0.5 }}>(pending / no output)</div>
          )}
        </div>
      )}
    </div>
  )

  // 富卡片优先 · 7 tool 之一且完成时直接渲染（由 ErrorBoundary 兜底保护）
  const rich = tryRenderRichCard(part, turnText, { messageId, onOpenReport })
  if (rich) {
    return (
      <RichCardErrorBoundary fallback={fallbackCard} toolName={part.tool}>
        {rich}
      </RichCardErrorBoundary>
    )
  }

  return fallbackCard
}
