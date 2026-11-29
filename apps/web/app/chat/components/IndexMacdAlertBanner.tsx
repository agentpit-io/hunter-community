'use client'
import { useEffect, useState, useCallback, useRef } from 'react'
import { Activity, ChevronDown, ChevronUp, Sparkles, RefreshCw, ShieldAlert, TrendingUp, X } from 'lucide-react'
import { HUNTER } from '../../lib/hunter-theme'

interface PeriodCapsuleInfo {
  label: string
  status: string
  status_label: string
  dif: number | null
  dea: number | null
  macd_hist?: number | null
  p1_dif?: number | null
  p2_dif?: number | null
  cross_state: string
  expected_duration?: string
  invalidation_price?: number | null
}

interface CoreIndexCapsule {
  code: string
  name: string
  latest_price: number | null
  change_pct: number | null
  alert_level: string
  direction: string
  gear_chain_summary: string
  expected_duration: string
  fib_0382: number | null
  fib_0500: number | null
  fib_0618: number | null
  nearest_fib_name: string
  nearest_fib_price: number | null
  periods: Record<string, PeriodCapsuleInfo>
}

interface AlertCardItem {
  code: string
  name: string
  latest_price: number | null
  change_pct: number | null
  quote_time: string
  triggered: boolean
  alert_level: string
  direction: string
  title: string
  triggered_periods: string[]
  triggered_period_labels: string[]
  focus_period: string
  focus_period_label: string
  status: string
  status_label: string
  dif: number | null
  dea: number | null
  macd_hist: number | null
  p1_price: number | null
  p1_time: string
  p1_dif: number | null
  p2_price: number | null
  p2_time: string
  p2_dif: number | null
  expected_duration: string
  invalidation_price: number | null
  gear_chain_summary: string
  fibonacci_key_level_name: string
  fibonacci_key_level_price: number | null
  fib_0382: number | null
  fib_0500: number | null
  fib_0618: number | null
  time_window_verdict: string
  trading_side: string
  position_cap: string
  volume_ratio: number | null
  action_prompt: string
}

interface AlertsApiResponse {
  ok: boolean
  skill_id: string
  scan_time: string
  triggered_count: number
  market_banner: {
    scan_time: string
    overall_alert_level: string
    triggered_count: number
    has_active_divergence: boolean
    resonance_summary: string
    bottom_divergence_indices: string[]
    top_divergence_indices: string[]
    default_deep_dive_prompt: string
  }
  core_capsules: CoreIndexCapsule[]
  alerts: AlertCardItem[]
}

interface Props {
  /** 点击「立即用猎鹿人深度拆解」时激活 hunter_index_macd_divergence_alert 技能并填入或直接触发深度拆解 */
  onTriggerDeepDive: (prompt: string, skillKey: string, autoSend?: boolean) => void
  /** 当前会话是否已有消息 · 有消息时自动收起为紧凑单行条 */
  hasMessages?: boolean
  /** 当前是否正在流式生成中 · 生成中自动收起为紧凑单行条 */
  isBusy?: boolean
}

const DISMISS_STORAGE_KEY = 'hunter_macd_banner_dismissed'

function formatNum(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—'
  return Number(v).toFixed(digits)
}

function statusShortBadge(status: string): { text: string; bg: string; fg: string; border: string } {
  switch (status) {
    case 'BULLISH_CONFIRMED':
      return { text: '🟢底背离确认', bg: '#ecfdf5', fg: '#047857', border: '#6ee7b7' }
    case 'BULLISH_BREWING':
      return { text: '🟡底背离孕育', bg: '#fefce8', fg: '#a16207', border: '#fde047' }
    case 'BEARISH_CONFIRMED':
      return { text: '🔴顶背离确认', bg: '#fef2f2', fg: '#b91c1c', border: '#fca5a5' }
    case 'BEARISH_BREWING':
      return { text: '🟠顶背离钝化', bg: '#fff7ed', fg: '#c2410c', border: '#fdba74' }
    case 'NEUTRAL_BULL':
      return { text: '多头常态', bg: '#f8fafc', fg: '#334155', border: '#e2e8f0' }
    case 'NEUTRAL_BEAR':
      return { text: '空头常态', bg: '#f8fafc', fg: '#64748b', border: '#e2e8f0' }
    default:
      return { text: '—', bg: '#f8fafc', fg: '#94a3b8', border: '#e2e8f0' }
  }
}

export default function IndexMacdAlertBanner({ onTriggerDeepDive, hasMessages = false, isBusy = false }: Props) {
  const [data, setData] = useState<AlertsApiResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [collapsed, setCollapsed] = useState<boolean>(() => Boolean(hasMessages || isBusy))
  const [dismissed, setDismissed] = useState<boolean>(false)
  const [selectedCode, setSelectedCode] = useState<string>('000001.SH')

  const prevHasMessagesRef = useRef<boolean>(hasMessages)
  const prevIsBusyRef = useRef<boolean>(isBusy)

  useEffect(() => {
    try {
      if (typeof window !== 'undefined' && sessionStorage.getItem(DISMISS_STORAGE_KEY) === '1') {
        setDismissed(true)
      }
    } catch {
      /* ignore sessionStorage error */
    }
  }, [])

  // 当会话从无消息变为有消息（如切换进有历史记录的会话、或发出第一条消息），或从空闲变为生成中，自动收起为单行紧凑条
  useEffect(() => {
    const becameHasMessages = !prevHasMessagesRef.current && hasMessages
    const becameBusy = !prevIsBusyRef.current && isBusy
    if (becameHasMessages || becameBusy) {
      setCollapsed(true)
    } else if (!hasMessages && !isBusy && prevHasMessagesRef.current) {
      // 切换到全新空会话时默认恢复展开
      setCollapsed(false)
    }
    prevHasMessagesRef.current = hasMessages
    prevIsBusyRef.current = isBusy
  }, [hasMessages, isBusy])

  const fetchAlerts = useCallback(async () => {
    setLoading(true)
    try {
      const res = await fetch('/api/market/index-macd-divergence/alerts?include_watch=true', {
        cache: 'no-store',
      })
      if (!res.ok) return
      const json: AlertsApiResponse = await res.json()
      if (json && json.ok) {
        setData(json)
        if (json.alerts && json.alerts.length > 0) {
          const firstTriggered = json.alerts.find((a) => a.triggered) || json.alerts[0]
          setSelectedCode((prev) => {
            if (json.alerts.some((a) => a.code === prev)) return prev
            return firstTriggered.code
          })
        }
      }
    } catch {
      /* 静默容错，绝不伪造数据 */
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void fetchAlerts()
    // 盘中每 60 秒自动轮询刷新一次
    const timer = setInterval(() => {
      void fetchAlerts()
    }, 60_000)
    return () => clearInterval(timer)
  }, [fetchAlerts])

  if (!data || !data.core_capsules || data.core_capsules.length === 0) {
    return null
  }

  const activeAlert =
    data.alerts.find((a) => a.code === selectedCode) ||
    data.alerts.find((a) => a.triggered) ||
    data.alerts[0]

  const hasTriggered = data.triggered_count > 0
  const isBull = activeAlert?.direction === 'BULLISH'
  const isBear = activeAlert?.direction === 'BEARISH'

  const borderColor = isBull
    ? '#10b981'
    : isBear
      ? '#f59e0b'
      : '#d6c7b2'
  const headerBg = isBull
    ? 'linear-gradient(90deg, rgba(16,185,129,0.10) 0%, rgba(255,255,255,0.96) 100%)'
    : isBear
      ? 'linear-gradient(90deg, rgba(245,158,11,0.12) 0%, rgba(255,255,255,0.96) 100%)'
      : 'linear-gradient(90deg, rgba(181,107,45,0.08) 0%, rgba(255,255,255,0.98) 100%)'

  const handleDeepDiveClick = (promptText: string) => {
    // 点击「深度拆解」后立即自动收起为单行紧凑胶囊条，把屏幕让给下方的投研分析输出
    setCollapsed(true)
    onTriggerDeepDive(promptText, 'hunter_index_macd_divergence_alert', true)
  }

  const handleDismiss = () => {
    setDismissed(true)
    try {
      if (typeof window !== 'undefined') {
        sessionStorage.setItem(DISMISS_STORAGE_KEY, '1')
      }
    } catch {
      /* ignore */
    }
  }

  const handleRestore = () => {
    setDismissed(false)
    setCollapsed(false)
    try {
      if (typeof window !== 'undefined') {
        sessionStorage.removeItem(DISMISS_STORAGE_KEY)
      }
    } catch {
      /* ignore */
    }
  }

  // 已彻底关闭态：仅在滚动流顶部右侧留一个极小巧不占地的迷你胶囊入口
  if (dismissed) {
    return (
      <div
        style={{
          display: 'flex',
          justifyContent: 'flex-end',
          padding: '6px 16px 0',
        }}
      >
        <button
          type="button"
          data-testid="macd-banner-restore-btn"
          onClick={handleRestore}
          title="点击展开大盘多周期 MACD 背离哨兵"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 5,
            height: 24,
            padding: '0 10px',
            borderRadius: 999,
            border: `1px solid ${borderColor}`,
            background: '#faf8f5',
            color: HUNTER.INK_S,
            fontSize: 11,
            fontWeight: 600,
            cursor: 'pointer',
            boxShadow: '0 1px 3px rgba(0,0,0,0.04)',
          }}
        >
          <span
            style={{
              width: 6,
              height: 6,
              borderRadius: '50%',
              background: hasTriggered ? (isBull ? '#059669' : '#d97706') : HUNTER.COPPER3,
              display: 'inline-block',
            }}
          />
          📈 背离哨兵
          {hasTriggered ? ` (${data.triggered_count})` : ''}
        </button>
      </div>
    )
  }

  const expanded = !collapsed

  return (
    <div
      data-testid="index-macd-alert-banner"
      data-collapsed={collapsed ? 'true' : 'false'}
      style={{
        margin: collapsed ? '6px 16px 2px' : '8px 16px 4px',
        borderRadius: collapsed ? 9 : 12,
        border: `1px solid ${borderColor}`,
        background: '#ffffff',
        boxShadow: collapsed ? '0 1px 4px rgba(40,35,27,0.04)' : '0 4px 16px rgba(40,35,27,0.05)',
        overflow: 'hidden',
        flexShrink: 0,
      }}
    >
      {/* 顶栏：哨兵标题 + 三大核心指数实时胶囊摘要 + 一键拆解按钮 + 展开/收起 + 关闭 */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: collapsed ? '5px 12px' : '8px 14px',
          minHeight: collapsed ? 36 : undefined,
          background: headerBg,
          borderBottom: expanded ? `1px solid ${HUNTER.LINE}` : 'none',
          gap: 8,
          flexWrap: collapsed ? 'nowrap' : 'wrap',
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            minWidth: 0,
            flex: 1,
            overflow: 'hidden',
            flexWrap: collapsed ? 'nowrap' : 'wrap',
          }}
        >
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              padding: collapsed ? '2px 7px' : '3px 8px',
              borderRadius: 6,
              fontSize: 11,
              fontWeight: 700,
              background: hasTriggered ? (isBull ? '#059669' : '#d97706') : HUNTER.COPPER3,
              color: '#ffffff',
              whiteSpace: 'nowrap',
              flexShrink: 0,
            }}
          >
            {hasTriggered ? <ShieldAlert size={12} /> : <Activity size={12} />}
            大盘多周期 MACD 背离哨兵
          </span>

          {/* 收起态下内联展示 3 个核心指数的极简涨跌胶囊 */}
          {collapsed ? (
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                overflow: 'hidden',
                whiteSpace: 'nowrap',
              }}
            >
              {data.core_capsules.map((cap) => {
                const pct = cap.change_pct
                const isUp = pct !== null && pct >= 0
                const priceColor = pct === null ? HUNTER.INK : isUp ? '#d92d20' : '#067647'
                return (
                  <span
                    key={cap.code}
                    onClick={() => {
                      setSelectedCode(cap.code)
                      setCollapsed(false)
                    }}
                    title="点击展开查看多周期背离详情"
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 4,
                      padding: '1px 7px',
                      borderRadius: 999,
                      background: 'rgba(255,255,255,0.85)',
                      border: `1px solid ${HUNTER.LINE}`,
                      fontSize: 11,
                      cursor: 'pointer',
                    }}
                  >
                    <strong style={{ color: HUNTER.INK }}>{cap.name}</strong>
                    <span style={{ color: priceColor, fontWeight: 650 }}>
                      {pct !== null ? `${pct >= 0 ? '+' : ''}${formatNum(pct)}%` : '—'}
                    </span>
                  </span>
                )
              })}
              <span
                style={{
                  fontSize: 11,
                  color: HUNTER.INK_S,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {data.market_banner.resonance_summary}
              </span>
            </div>
          ) : (
            <>
              <span style={{ fontSize: 12, fontWeight: 600, color: HUNTER.INK }}>
                {data.market_banner.resonance_summary}
              </span>

              <span style={{ fontSize: 11, color: HUNTER.INK_F }}>
                ({data.scan_time} 实测真值)
              </span>
            </>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
          <button
            type="button"
            data-testid="index-macd-deep-dive-btn"
            onClick={() =>
              handleDeepDiveClick(
                activeAlert?.action_prompt || data.market_banner.default_deep_dive_prompt,
              )
            }
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              padding: collapsed ? '3px 9px' : '5px 11px',
              borderRadius: 7,
              border: 'none',
              background: isBull ? '#059669' : isBear ? '#d97706' : HUNTER.COPPER3,
              color: '#ffffff',
              fontSize: 11,
              fontWeight: 650,
              cursor: 'pointer',
              boxShadow: '0 2px 6px rgba(0,0,0,0.08)',
              whiteSpace: 'nowrap',
            }}
          >
            <Sparkles size={12} />
            {collapsed ? '深度拆解' : '立即用猎鹿人深度拆解'}
          </button>

          {!collapsed && (
            <button
              type="button"
              onClick={() => void fetchAlerts()}
              title="刷新大盘多周期MACD真值"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                width: 24,
                height: 24,
                borderRadius: 6,
                border: `1px solid ${HUNTER.LINE}`,
                background: '#fff',
                color: HUNTER.INK_S,
                cursor: 'pointer',
              }}
            >
              <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
            </button>
          )}

          <button
            type="button"
            data-testid="macd-banner-toggle-btn"
            onClick={() => setCollapsed((v) => !v)}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 2,
              padding: '3px 8px',
              borderRadius: 6,
              border: `1px solid ${HUNTER.LINE}`,
              background: '#fff',
              color: HUNTER.INK_S,
              fontSize: 11,
              cursor: 'pointer',
              whiteSpace: 'nowrap',
            }}
          >
            {expanded ? (
              <>
                收起 <ChevronUp size={12} />
              </>
            ) : (
              <>
                展开 <ChevronDown size={12} />
              </>
            )}
          </button>

          <button
            type="button"
            data-testid="macd-banner-close-btn"
            onClick={handleDismiss}
            title="彻底关闭背离哨兵（可在右上角随时重新唤出）"
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 2,
              padding: '3px 8px',
              borderRadius: 6,
              border: `1px solid ${HUNTER.LINE}`,
              background: '#fff',
              color: HUNTER.INK_S,
              fontSize: 11,
              cursor: 'pointer',
              whiteSpace: 'nowrap',
            }}
          >
            <X size={12} />
            关闭
          </button>
        </div>
      </div>

      {/* 展开区：3 大核心指数（上证指数 / 创业板指 / 科创50）的 15m/30m/60m/日线 实时状态胶囊 + 当前选中指数关键真值详情 */}
      {expanded && (
        <div style={{ padding: '10px 14px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          {/* 三大核心指数状态胶囊网格 */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))',
              gap: 10,
            }}
          >
            {data.core_capsules.map((cap) => {
              const isSelected = cap.code === activeAlert?.code
              const pct = cap.change_pct
              const isUp = pct !== null && pct >= 0
              const priceColor = pct === null ? HUNTER.INK : isUp ? '#d92d20' : '#067647'
              return (
                <div
                  key={cap.code}
                  data-testid={`index-macd-capsule-${cap.code}`}
                  onClick={() => setSelectedCode(cap.code)}
                  style={{
                    padding: '9px 12px',
                    borderRadius: 10,
                    border: isSelected ? `1.5px solid ${HUNTER.COPPER3}` : `1px solid ${HUNTER.LINE}`,
                    background: isSelected ? 'rgba(181,107,45,0.04)' : '#fafafa',
                    cursor: 'pointer',
                    transition: 'all 0.15s ease',
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      marginBottom: 6,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <TrendingUp size={13} style={{ color: HUNTER.COPPER3 }} />
                      <span style={{ fontSize: 13, fontWeight: 700, color: HUNTER.INK }}>
                        {cap.name}
                      </span>
                      <span style={{ fontSize: 11, color: HUNTER.INK_F }}>{cap.code}</span>
                    </div>
                    <div style={{ fontSize: 13, fontWeight: 700, color: priceColor }}>
                      {formatNum(cap.latest_price)}{' '}
                      <span style={{ fontSize: 11 }}>
                        ({pct !== null ? `${pct >= 0 ? '+' : ''}${formatNum(pct)}%` : '—'})
                      </span>
                    </div>
                  </div>

                  {/* 15m / 30m / 60m / 日线 四周期胶囊 */}
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                    {(['15m', '30m', '60m', '1d'] as const).map((pk) => {
                      const p = cap.periods?.[pk]
                      const badge = statusShortBadge(p?.status || 'UNAVAILABLE')
                      return (
                        <span
                          key={pk}
                          title={`${p?.label || pk}: ${p?.status_label || '—'} | DIF=${formatNum(p?.dif, 2)} DEA=${formatNum(p?.dea, 2)}`}
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 3,
                            padding: '2px 6px',
                            borderRadius: 5,
                            fontSize: 11,
                            background: badge.bg,
                            color: badge.fg,
                            border: `1px solid ${badge.border}`,
                            fontWeight: 500,
                          }}
                        >
                          <strong>{p?.label || pk}:</strong> {badge.text}
                        </span>
                      )
                    })}
                  </div>
                </div>
              )
            })}
          </div>

          {/* 选中指数的预警真值摘要条 */}
          {activeAlert && (
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: 10,
                padding: '8px 12px',
                borderRadius: 8,
                background: '#f8fafc',
                border: '1px solid #e2e8f0',
                fontSize: 12,
                color: HUNTER.INK,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
                <span>
                  <strong>{activeAlert.name} ({activeAlert.code})</strong> ·{' '}
                  <span style={{ color: HUNTER.COPPER3, fontWeight: 650 }}>
                    {activeAlert.triggered && activeAlert.triggered_period_labels.length > 0
                      ? `${activeAlert.triggered_period_labels.join('/')} ${
                          activeAlert.direction === 'BULLISH' ? '底背离' : '顶背离'
                        }`
                      : `${activeAlert.focus_period_label} 实时监测`}
                  </span>
                </span>

                <span>
                  <strong>DIF 轨迹：</strong>
                  {activeAlert.p1_dif !== null
                    ? `${formatNum(activeAlert.p1_dif, 2)} → ${formatNum(activeAlert.dif, 2)}`
                    : `当前 DIF ${formatNum(activeAlert.dif, 2)} / DEA ${formatNum(activeAlert.dea, 2)}`}
                </span>

                <span>
                  <strong>预计有效时长：</strong>
                  {activeAlert.expected_duration || '—'}
                </span>

                <span>
                  <strong>黄金分割关键位：</strong>
                  {activeAlert.fibonacci_key_level_name}{' '}
                  <strong>{formatNum(activeAlert.fibonacci_key_level_price)}</strong>
                  （0.382位:{formatNum(activeAlert.fib_0382)} / 0.5位:{formatNum(activeAlert.fib_0500)} / 0.618位:{formatNum(activeAlert.fib_0618)}）
                </span>

                {activeAlert.invalidation_price !== null && (
                  <span>
                    <strong>防守失效位：</strong>
                    {formatNum(activeAlert.invalidation_price)}
                  </span>
                )}
              </div>

              <button
                type="button"
                data-testid="index-macd-card-deep-dive-btn"
                onClick={() => handleDeepDiveClick(activeAlert.action_prompt)}
                style={{
                  padding: '4px 10px',
                  borderRadius: 6,
                  border: `1px solid ${HUNTER.COPPER3}`,
                  background: '#fff',
                  color: HUNTER.COPPER3,
                  fontSize: 11,
                  fontWeight: 650,
                  cursor: 'pointer',
                  whiteSpace: 'nowrap',
                }}
              >
                深度拆解 {activeAlert.name} →
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
