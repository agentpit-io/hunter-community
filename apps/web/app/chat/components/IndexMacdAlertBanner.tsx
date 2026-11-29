'use client'
import { useEffect, useState, useCallback } from 'react'
import { Activity, ChevronDown, ChevronUp, Sparkles, RefreshCw, ShieldAlert, TrendingUp } from 'lucide-react'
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
}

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

export default function IndexMacdAlertBanner({ onTriggerDeepDive }: Props) {
  const [data, setData] = useState<AlertsApiResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [expanded, setExpanded] = useState(true)
  const [selectedCode, setSelectedCode] = useState<string>('000001.SH')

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
    onTriggerDeepDive(promptText, 'hunter_index_macd_divergence_alert', true)
  }

  return (
    <div
      data-testid="index-macd-alert-banner"
      style={{
        margin: '8px 16px 4px',
        borderRadius: 12,
        border: `1px solid ${borderColor}`,
        background: '#ffffff',
        boxShadow: '0 4px 16px rgba(40,35,27,0.05)',
        overflow: 'hidden',
        flexShrink: 0,
        zIndex: 20,
      }}
    >
      {/* 顶栏：哨兵标题 + 三大核心指数实时胶囊摘要 + 一键拆解按钮 + 展开/收起 */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '8px 14px',
          background: headerBg,
          borderBottom: expanded ? `1px solid ${HUNTER.LINE}` : 'none',
          gap: 10,
          flexWrap: 'wrap',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, flexWrap: 'wrap' }}>
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 5,
              padding: '3px 8px',
              borderRadius: 6,
              fontSize: 12,
              fontWeight: 700,
              background: hasTriggered ? (isBull ? '#059669' : '#d97706') : HUNTER.COPPER3,
              color: '#ffffff',
            }}
          >
            {hasTriggered ? <ShieldAlert size={13} /> : <Activity size={13} />}
            大盘多周期 MACD 背离哨兵
          </span>

          <span style={{ fontSize: 12, fontWeight: 600, color: HUNTER.INK }}>
            {data.market_banner.resonance_summary}
          </span>

          <span style={{ fontSize: 11, color: HUNTER.INK_F }}>
            ({data.scan_time} 实测真值)
          </span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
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
              gap: 5,
              padding: '5px 11px',
              borderRadius: 8,
              border: 'none',
              background: isBull ? '#059669' : isBear ? '#d97706' : HUNTER.COPPER3,
              color: '#ffffff',
              fontSize: 12,
              fontWeight: 650,
              cursor: 'pointer',
              boxShadow: '0 2px 6px rgba(0,0,0,0.10)',
            }}
          >
            <Sparkles size={13} />
            立即用猎鹿人深度拆解
          </button>

          <button
            type="button"
            onClick={() => void fetchAlerts()}
            title="刷新大盘多周期MACD真值"
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: 26,
              height: 26,
              borderRadius: 6,
              border: `1px solid ${HUNTER.LINE}`,
              background: '#fff',
              color: HUNTER.INK_S,
              cursor: 'pointer',
            }}
          >
            <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
          </button>

          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 3,
              padding: '3px 8px',
              borderRadius: 6,
              border: `1px solid ${HUNTER.LINE}`,
              background: '#fff',
              color: HUNTER.INK_S,
              fontSize: 11,
              cursor: 'pointer',
            }}
          >
            {expanded ? (
              <>
                收起 <ChevronUp size={12} />
              </>
            ) : (
              <>
                展开哨兵 <ChevronDown size={12} />
              </>
            )}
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
