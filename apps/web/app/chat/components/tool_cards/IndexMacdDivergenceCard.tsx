'use client'
/**
 * 大盘多周期 MACD 背离哨兵 · 聊天富卡片（P0）
 *
 * 首屏顺序：结论条 → 3 个数字 → 6×6 背离矩阵 → K 线/MACD 主图；
 * 雷达与齿轮链默认折叠，点「展开诊断」再看。
 *
 * 数据口径：
 * - 结论、矩阵、雷达、齿轮链全部来自工具返回的 scan JSON（零额外请求）。
 * - K 线主图走同源 `/api/market/index-macd-divergence/chart`，带 localStorage.hunter_token。
 * - 任何字段拿不到显示 `—` / 灰块 + 原因，绝不画假线、不补 0。
 */
import React, { useEffect, useMemo, useState } from 'react'
import dynamic from 'next/dynamic'
import { ChevronDown, ChevronUp, AlertTriangle, Download } from 'lucide-react'
import { HUNTER } from '../../../lib/hunter-theme'
import ReportPreviewButton from '../ReportPreviewButton'
import { downloadReport } from '../../lib/reportDetect'
import { buildMacdReportHtml, buildMacdReportMarkdown } from '../../lib/macdReport'

// ECharts 动态导入，不抬高 /chat 首包
const ReactECharts = dynamic(() => import('echarts-for-react'), {
  ssr: false,
  loading: () => <div style={{ height: 220, background: '#F2F1EE', borderRadius: 10 }} />,
})

const PERIOD_ORDER = ['5m', '15m', '30m', '60m', '1d', '1w'] as const
const PERIOD_LABEL: Record<string, string> = {
  '5m': '5分钟',
  '15m': '15分钟',
  '30m': '30分钟',
  '60m': '60分钟',
  '1d': '日线',
  '1w': '周线',
}
const PERIOD_SHORT: Record<string, string> = { '5m': '5m', '15m': '15m', '30m': '30m', '60m': '60m', '1d': '日', '1w': '周' }

const LIGHT_STYLE: Record<string, { label: string; color: string; bg: string; border: string }> = {
  GREEN: { label: '机会观察区', color: '#2F725B', bg: '#EEF5F1', border: '#BFD8C8' },
  RED: { label: '风险防范区', color: '#A4332B', bg: '#FBEDEA', border: '#E6C0BA' },
  YELLOW: { label: '耐心等待区', color: '#9B571F', bg: '#F8EEE6', border: '#E8CDB6' },
}

const STATUS_CELL: Record<string, { bg: string; fg: string; dot: string }> = {
  BULLISH_CONFIRMED: { bg: '#DCEEE3', fg: '#2F725B', dot: '●' },
  BULLISH_BREWING: { bg: '#EAF5EE', fg: '#5B9A72', dot: '◐' },
  BEARISH_CONFIRMED: { bg: '#F7DEDB', fg: '#A4332B', dot: '●' },
  BEARISH_BREWING: { bg: '#F8E7DC', fg: '#B4652A', dot: '◐' },
  NEUTRAL_BULL: { bg: '#F5F3EE', fg: '#7A6F63', dot: '○' },
  NEUTRAL_BEAR: { bg: '#F5F3EE', fg: '#7A6F63', dot: '○' },
  UNAVAILABLE: { bg: '#F2F1EE', fg: '#A2A49D', dot: '—' },
}

// ── 类型（与后端 §7.2B / §7.2A 契约一致，字段全部可空） ──────────────
export interface RenderHints {
  signal_light: 'GREEN' | 'RED' | 'YELLOW'
  headline: string
  one_liner: string
  focus_code: string
  focus_period: string
  expected_duration: string
  metrics: Array<{ label: string; value: string; note?: string }>
  upgrade_condition: string
  invalidation: { price: number | null; dif: number | null; text: string }
  chart_periods: string[]
}

export interface PeriodInfo {
  period?: string
  period_label?: string
  status?: string
  status_label?: string
  dif?: number | null
  dea?: number | null
  macd_hist?: number | null
  p1_price?: number | null
  p1_time?: string
  p1_dif?: number | null
  p2_price?: number | null
  p2_time?: string
  p2_dif?: number | null
  invalidation_price?: number | null
  expected_duration?: string
}

export interface GearDetail {
  bullish_confirmed_periods?: string[]
  bullish_brewing_periods?: string[]
  bearish_confirmed_periods?: string[]
  bearish_brewing_periods?: string[]
  [k: string]: unknown
}

export interface IndexItem {
  code: string
  name: string
  latest_price?: number | null
  change_pct?: number | null
  alert_level?: string
  direction?: string
  periods?: Record<string, PeriodInfo>
  confluence?: {
    fibonacci_retracement?: {
      fib_0382?: number | null
      fib_0500?: number | null
      fib_0618?: number | null
      swing_high?: number | null
      swing_low?: number | null
      nearest_level_name?: string
      nearest_level_price?: number | null
      deviation_pct?: number | null
    }
    fibonacci_time_window?: {
      hit_window?: boolean
      window_distance?: number | null
      nearest_fib_window?: number | null
    }
    volume_and_side?: {
      volume_ratio?: number | null
      trading_side?: string
    }
  }
  gear_detail?: GearDetail
}

export interface IndexMacdScanResult {
  ok?: boolean
  skill_id?: string
  scan_time?: string
  overall_alert_level?: string
  render_hints?: RenderHints
  indices?: IndexItem[]
  error?: string
  detail?: string
}

interface ChartBar {
  t: string
  o: number
  h: number
  l: number
  c: number
  v?: number | null
}

interface ChartResponse {
  ok: boolean
  error?: string
  message?: string
  code?: string
  name?: string
  period?: string
  period_label?: string
  source?: string
  bars?: ChartBar[]
  macd?: { dif: number[]; dea: number[]; hist: number[] }
  markers?: {
    p1?: { t: string; price: number | null; dif: number | null }
    p2?: { t: string; price: number | null; dif: number | null }
    cross?: { t: string; type: 'golden' | 'dead' | 'none' | string }
  }
  levels?: {
    fib_0382?: number | null
    fib_0500?: number | null
    fib_0618?: number | null
    swing_high?: number | null
    swing_low?: number | null
    invalidation?: number | null
  }
  meta?: { alert_level?: string; direction?: string; expected_duration?: string }
}

// ── 工具函数 ────────────────────────────────────────────────────────
function num(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

function fmt(v: number | null | undefined, digits = 2): string {
  const n = num(v)
  if (n === null) return '—'
  return n.toFixed(digits)
}

function ma(values: number[], n: number): Array<number | null> {
  const out: Array<number | null> = []
  let sum = 0
  for (let i = 0; i < values.length; i++) {
    sum += values[i]
    if (i >= n) sum -= values[i - n]
    out.push(i >= n - 1 ? Number((sum / n).toFixed(3)) : null)
  }
  return out
}

// 5 分钟内存缓存：同一 code/period 重复点选不重复打接口
const CHART_CACHE_MS = 5 * 60 * 1000
const chartCache = new Map<string, { at: number; data: ChartResponse }>()

async function loadChart(code: string, period: string, signal?: AbortSignal): Promise<ChartResponse> {
  const key = `${code}|${period}|120`
  const hit = chartCache.get(key)
  if (hit && Date.now() - hit.at < CHART_CACHE_MS) return hit.data

  const token = typeof window !== 'undefined' ? localStorage.getItem('hunter_token') || '' : ''
  const res = await fetch(
    `/api/market/index-macd-divergence/chart?code=${encodeURIComponent(code)}&period=${encodeURIComponent(period)}&limit=120`,
    { signal, headers: token ? { Authorization: `Bearer ${token}` } : {} },
  )
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  const data = (await res.json()) as ChartResponse
  if (data?.ok) chartCache.set(key, { at: Date.now(), data })
  return data
}

// ── 1. 结论条 ──────────────────────────────────────────────────────
function SignalHeader({ hints, scanTime, source }: { hints: RenderHints; scanTime?: string; source?: string }) {
  const light = LIGHT_STYLE[hints.signal_light] || LIGHT_STYLE.YELLOW
  return (
    <div style={{ border: `1px solid ${light.border}`, background: light.bg, borderRadius: 14, padding: '13px 14px' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <span style={{ fontSize: 11, fontWeight: 700, color: light.color, letterSpacing: '.02em' }}>
          {hints.signal_light === 'GREEN' ? '🟢' : hints.signal_light === 'RED' ? '🔴' : '🟡'} {light.label}
        </span>
        <span style={{ fontSize: 15, fontWeight: 700, color: HUNTER.INK, lineHeight: 1.45 }}>{hints.headline}</span>
      </div>
      <div style={{ marginTop: 6, fontSize: 12.5, color: HUNTER.INK_S, lineHeight: 1.6 }}>{hints.one_liner}</div>
      <div style={{ marginTop: 8, fontSize: 11, color: HUNTER.INK_F, display: 'flex', gap: 10, flexWrap: 'wrap' }}>
        <span>{scanTime ? `更新 ${scanTime}` : '更新时间 —'}</span>
        <span>数据源：{source || '真实指数 K 线'}</span>
        <span>有效期：{hints.expected_duration || '—'}</span>
      </div>
    </div>
  )
}

// ── 2. 三个数字 ────────────────────────────────────────────────────
function MetricRow({ metrics }: { metrics: RenderHints['metrics'] }) {
  const rows = Array.isArray(metrics) ? metrics.slice(0, 3) : []
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 8 }}>
      {rows.map((m, i) => (
        <div key={i} style={{ border: `1px solid ${HUNTER.LINE}`, borderRadius: 12, padding: '10px 11px', background: '#fff', minWidth: 0 }}>
          <div style={{ color: HUNTER.INK_F, fontSize: 11 }}>{m.label}</div>
          <div style={{ fontSize: 16, fontWeight: 700, marginTop: 4, color: HUNTER.INK, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {m.value || '—'}
          </div>
          {m.note && <div style={{ fontSize: 10.5, color: HUNTER.SUCCESS, marginTop: 4, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{m.note}</div>}
        </div>
      ))}
    </div>
  )
}

// ── 3. 六指数 × 六周期矩阵 ─────────────────────────────────────────
function DivergenceMatrix({
  items,
  selectedCode,
  selectedPeriod,
  onSelect,
}: {
  items: IndexItem[]
  selectedCode: string
  selectedPeriod: string
  onSelect: (code: string, period: string) => void
}) {
  if (!items.length) {
    return <div style={{ padding: 12, background: '#F2F1EE', borderRadius: 10, fontSize: 12, color: HUNTER.INK_F }}>矩阵数据暂缺 —</div>
  }
  return (
    <div>
      <div style={{ fontSize: 11.5, color: HUNTER.INK_F, marginBottom: 6 }}>图 1 · 六指数 × 六周期 背离矩阵（点格子切换下方主图）</div>
      <div style={{ overflowX: 'auto', WebkitOverflowScrolling: 'touch', paddingBottom: 2 }}>
        <div style={{ display: 'grid', gridTemplateColumns: `92px repeat(${PERIOD_ORDER.length}, 46px)`, gap: 4, minWidth: 92 + PERIOD_ORDER.length * 50 }}>
          <div />
          {PERIOD_ORDER.map((p) => (
            <div key={p} style={{ fontSize: 10.5, color: HUNTER.INK_F, textAlign: 'center', paddingBottom: 2 }}>
              {PERIOD_SHORT[p]}
            </div>
          ))}
          {items.map((it) => (
            <React.Fragment key={it.code}>
              <button
                type="button"
                onClick={() => onSelect(it.code, selectedPeriod)}
                title={`${it.name} ${fmt(it.latest_price)} (${fmt(it.change_pct)}%)`}
                style={{
                  border: it.code === selectedCode ? `1.5px solid ${HUNTER.THEME}` : '1px solid transparent',
                  background: it.code === selectedCode ? HUNTER.BRAND_PALE : 'transparent',
                  borderRadius: 8,
                  padding: '3px 4px',
                  textAlign: 'left',
                  cursor: 'pointer',
                  minWidth: 0,
                }}
              >
                <div style={{ fontSize: 11.5, fontWeight: 600, color: HUNTER.INK, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{it.name}</div>
                <div style={{ fontSize: 10, color: (num(it.change_pct) ?? 0) > 0 ? HUNTER.UP : (num(it.change_pct) ?? 0) < 0 ? HUNTER.DN : HUNTER.INK_F }}>
                  {fmt(it.latest_price)} {num(it.change_pct) === null ? '—' : `${(num(it.change_pct) as number) >= 0 ? '+' : ''}${fmt(it.change_pct)}%`}
                </div>
              </button>
              {PERIOD_ORDER.map((p) => {
                const info = it.periods?.[p]
                const status = info?.status || 'UNAVAILABLE'
                const cell = STATUS_CELL[status] || STATUS_CELL.UNAVAILABLE
                const selected = it.code === selectedCode && p === selectedPeriod
                return (
                  <button
                    key={p}
                    type="button"
                    onClick={() => onSelect(it.code, p)}
                    title={`${it.name} ${PERIOD_LABEL[p]}：${info?.status_label || '—'}`}
                    style={{
                      width: 46,
                      height: 44,
                      border: selected ? `1.5px solid ${HUNTER.THEME}` : `1px solid ${HUNTER.LINE}`,
                      background: cell.bg,
                      color: cell.fg,
                      borderRadius: 8,
                      fontSize: 15,
                      lineHeight: 1,
                      cursor: 'pointer',
                      padding: 0,
                    }}
                  >
                    {cell.dot}
                  </button>
                )
              })}
            </React.Fragment>
          ))}
        </div>
      </div>
      <div style={{ marginTop: 6, fontSize: 10.5, color: HUNTER.INK_F, lineHeight: 1.6 }}>
        ● 确认 · ◐ 孕育 · ○ 常态 · — 无数据；🟢底背离 / 🔴顶背离 / 🟠顶背离孕育
      </div>
    </div>
  )
}

// ── 4. K 线 + MACD 主图 ────────────────────────────────────────────
function buildKlineOption(data: ChartResponse): any {
  const bars = data.bars || []
  const times = bars.map((b) => b.t)
  const closes = bars.map((b) => b.c)
  const macd = data.macd || { dif: [], dea: [], hist: [] }
  const timeSet = new Set(times)

  const candle = bars.map((b) => [b.o, b.c, b.l, b.h])
  const volBars = bars.map((b, i) => ({
    value: b.v ?? null,
    itemStyle: { color: b.c >= b.o ? HUNTER.UP : HUNTER.DN, opacity: 0.55 },
  }))
  const hist = (macd.hist || []).map((v) => ({
    value: v,
    itemStyle: { color: v >= 0 ? HUNTER.UP : HUNTER.DN },
  }))

  const markLines: any[] = []
  const p1 = data.markers?.p1
  const p2 = data.markers?.p2
  if (p1 && timeSet.has(p1.t)) {
    markLines.push({
      xAxis: p1.t,
      lineStyle: { type: 'dashed', color: HUNTER.INK_F, width: 1 },
      label: { formatter: `P1 ${fmt(p1.price)} / DIF ${fmt(p1.dif, 3)}`, position: 'insideEndTop', fontSize: 9.5, color: HUNTER.INK_S },
    })
  }
  if (p2 && timeSet.has(p2.t)) {
    markLines.push({
      xAxis: p2.t,
      lineStyle: { type: 'dashed', color: HUNTER.THEME, width: 1 },
      label: { formatter: `P2 ${fmt(p2.price)} / DIF ${fmt(p2.dif, 3)}`, position: 'insideEndBottom', fontSize: 9.5, color: HUNTER.THEME },
    })
  }
  const levels = data.levels || {}
  const levelSpecs: Array<[string, number | null | undefined]> = [
    ['0.382', levels.fib_0382],
    ['0.500', levels.fib_0500],
    ['0.618', levels.fib_0618],
  ]
  for (const [name, v] of levelSpecs) {
    if (num(v) === null) continue
    markLines.push({
      yAxis: v as number,
      lineStyle: { type: 'dotted', color: '#C9A227', width: 1, opacity: 0.8 },
      label: { formatter: `${name} ${fmt(v)}`, position: 'insideEndTop', fontSize: 9, color: '#8A6D1F' },
    })
  }
  if (num(levels.invalidation) !== null) {
    markLines.push({
      yAxis: levels.invalidation as number,
      lineStyle: { type: 'dotted', color: HUNTER.UP, width: 1.2 },
      label: { formatter: `失效 ${fmt(levels.invalidation)}`, position: 'insideEndBottom', fontSize: 9, color: HUNTER.UP },
    })
  }

  return {
    animation: false,
    backgroundColor: 'transparent',
    textStyle: { color: HUNTER.INK_S, fontSize: 10 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      confine: true,
      textStyle: { fontSize: 11 },
      backgroundColor: 'rgba(255,253,249,.96)',
      borderColor: HUNTER.LINE,
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }], label: { backgroundColor: '#5B5248', fontSize: 10 } },
    grid: [
      { left: 46, right: 12, top: 10, height: '50%' },
      { left: 46, right: 12, top: '63%', height: '16%' },
      { left: 46, right: 12, top: '83%', height: '12%' },
    ],
    xAxis: [
      { type: 'category', data: times, gridIndex: 0, boundaryGap: true, axisLabel: { show: false }, axisLine: { lineStyle: { color: HUNTER.LINE } }, axisTick: { show: false } },
      { type: 'category', data: times, gridIndex: 1, boundaryGap: true, axisLabel: { show: false }, axisLine: { lineStyle: { color: HUNTER.LINE } }, axisTick: { show: false } },
      {
        type: 'category',
        data: times,
        gridIndex: 2,
        boundaryGap: true,
        axisLabel: { fontSize: 9.5, color: HUNTER.INK_F, hideOverlap: true, formatter: (v: string) => (v.length > 10 ? v.slice(5, 10) : v.slice(5)) },
        axisLine: { lineStyle: { color: HUNTER.LINE } },
        axisTick: { show: false },
      },
    ],
    yAxis: [
      { gridIndex: 0, scale: true, splitNumber: 3, axisLabel: { fontSize: 9.5, color: HUNTER.INK_F }, splitLine: { lineStyle: { color: '#EFECE5' } }, axisLine: { show: false }, axisTick: { show: false } },
      { gridIndex: 1, scale: true, splitNumber: 2, axisLabel: { fontSize: 9, color: HUNTER.INK_F }, splitLine: { lineStyle: { color: '#F2EFE8' } }, axisLine: { show: false }, axisTick: { show: false } },
      { gridIndex: 2, scale: true, splitNumber: 2, axisLabel: { fontSize: 9, color: HUNTER.INK_F }, splitLine: { show: false }, axisLine: { show: false }, axisTick: { show: false } },
    ],
    dataZoom: [{ type: 'inside', xAxisIndex: [0, 1, 2], start: 0, end: 100, minValueSpan: 20 }],
    series: [
      {
        name: 'K线',
        type: 'candlestick',
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: candle,
        itemStyle: { color: HUNTER.UP, color0: HUNTER.DN, borderColor: HUNTER.UP, borderColor0: HUNTER.DN },
        markLine: { symbol: ['none', 'none'], silent: true, data: markLines },
      },
      { name: 'MA5', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ma(closes, 5), showSymbol: false, lineStyle: { width: 1, color: '#B06A32' }, itemStyle: { color: '#B06A32' } },
      { name: 'MA10', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ma(closes, 10), showSymbol: false, lineStyle: { width: 1, color: '#3E6B8A' }, itemStyle: { color: '#3E6B8A' } },
      { name: 'MA20', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ma(closes, 20), showSymbol: false, lineStyle: { width: 1, color: '#8A7A63' }, itemStyle: { color: '#8A7A63' } },
      { name: 'MACD柱', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: hist, barWidth: '60%' },
      { name: 'DIF', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: macd.dif || [], showSymbol: false, lineStyle: { width: 1.2, color: '#2B2B2B' }, itemStyle: { color: '#2B2B2B' } },
      { name: 'DEA', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: macd.dea || [], showSymbol: false, lineStyle: { width: 1.2, color: '#C9A227' }, itemStyle: { color: '#C9A227' } },
      { name: '成交量', type: 'bar', xAxisIndex: 2, yAxisIndex: 2, data: volBars, barWidth: '60%' },
    ],
  }
}

function KlineMacdChart({
  code,
  period,
  periods,
  onPeriodChange,
}: {
  code: string
  period: string
  periods: string[]
  onPeriodChange: (p: string) => void
}) {
  const [loading, setLoading] = useState(true)
  const [data, setData] = useState<ChartResponse | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    const ctrl = new AbortController()
    setLoading(true)
    setError('')
    loadChart(code, period, ctrl.signal)
      .then((res) => {
        if (!alive) return
        setData(res)
        if (!res?.ok) setError(res?.message || res?.error || '该周期数据源暂未返回')
      })
      .catch((e) => {
        if (!alive || (e && e.name === 'AbortError')) return
        setData(null)
        setError('图表数据加载失败，请稍后重试')
      })
      .finally(() => alive && setLoading(false))
    return () => {
      alive = false
      ctrl.abort()
    }
  }, [code, period])

  const bars = data?.bars || []
  const macd = data?.macd
  const chartValid =
    !!data?.ok &&
    bars.length > 0 &&
    !!macd &&
    macd.dif?.length === bars.length &&
    macd.dea?.length === bars.length &&
    (macd.hist?.length || 0) === bars.length

  const option = useMemo(() => (chartValid ? buildKlineOption(data as ChartResponse) : null), [data, chartValid])

  return (
    <div>
      <div style={{ fontSize: 11.5, color: HUNTER.INK_F, marginBottom: 6 }}>
        图 2 · {data?.name || ''} {data?.period_label || PERIOD_LABEL[period] || period} K线 + MACD
      </div>
      <div style={{ display: 'flex', gap: 5, overflowX: 'auto', paddingBottom: 6, WebkitOverflowScrolling: 'touch' }}>
        {(periods.length ? periods : PERIOD_ORDER).map((p) => (
          <button
            key={p}
            type="button"
            onClick={() => onPeriodChange(p)}
            style={{
              flex: '0 0 auto',
              padding: '4px 10px',
              borderRadius: 999,
              fontSize: 11,
              cursor: 'pointer',
              border: p === period ? `1px solid ${HUNTER.THEME}` : `1px solid ${HUNTER.LINE}`,
              background: p === period ? HUNTER.BRAND_PALE : '#fff',
              color: p === period ? HUNTER.COPPER3 : HUNTER.INK_S,
            }}
          >
            {PERIOD_LABEL[p] || p}
          </button>
        ))}
      </div>

      {loading && (
        <div style={{ height: 320, borderRadius: 10, background: 'linear-gradient(90deg,#F2F1EE 25%,#F7F5F0 37%,#F2F1EE 63%)', backgroundSize: '400% 100%', animation: 'macdSkeleton 1.4s ease infinite' }} />
      )}

      {!loading && !chartValid && (
        <div style={{ height: 160, borderRadius: 10, background: '#F2F1EE', border: `1px dashed ${HUNTER.LINE}`, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 6, padding: 12, textAlign: 'center' }}>
          <AlertTriangle size={16} style={{ color: HUNTER.INK_F }} />
          <div style={{ fontSize: 13, fontWeight: 600, color: HUNTER.INK_S }}>— 暂无可用图表数据</div>
          <div style={{ fontSize: 11, color: HUNTER.INK_F }}>{error || '该周期数据源暂未返回'}</div>
        </div>
      )}

      {!loading && chartValid && option && (
        <div style={{ width: '100%', overflow: 'hidden' }}>
          <ReactECharts option={option} style={{ height: 320, width: '100%' }} notMerge lazyUpdate opts={{ renderer: 'canvas' }} />
          <div style={{ fontSize: 10.5, color: HUNTER.INK_F, lineHeight: 1.6 }}>
            蜡烛（红涨绿跌）+ MA5/10/20 · 中段 DIF/DEA/红绿柱 · 下段成交量；P1/P2 与 0.382/0.5/0.618、失效位均为真实计算。
            {data?.source ? ` 数据源：${data.source}` : ''}
          </div>
        </div>
      )}
    </div>
  )
}

// ── 5. 四维共振雷达 ────────────────────────────────────────────────
interface RadarDim {
  key: string
  name: string
  score: number | null
  note: string
}

// 齿轮链在 MCP 紧凑 payload 中常缺 gear_detail，此时从 periods[].status 派生：
// BULLISH_CONFIRMED / BEARISH_CONFIRMED → confirmed；*_BREWING → brewing；
// NEUTRAL_* / UNAVAILABLE 不参与统计。缺 periods 返回空集，调用方保持 `—`，不造数。
function deriveGearFromPeriods(item?: IndexItem): { confirmed: Set<string>; brewing: Set<string> } {
  const confirmed = new Set<string>()
  const brewing = new Set<string>()
  const periods = item?.periods
  if (!periods) return { confirmed, brewing }
  for (const [period, info] of Object.entries(periods)) {
    const status = info?.status
    if (!status || status === 'UNAVAILABLE') continue
    if (status.endsWith('_CONFIRMED')) confirmed.add(period)
    else if (status.endsWith('_BREWING')) brewing.add(period)
  }
  return { confirmed, brewing }
}

// gear_detail 存在时优先沿用后端原始分组（保持原逻辑），缺失才用周期状态派生。
function hasGearDetail(item?: IndexItem): boolean {
  return !!item?.gear_detail && 'bullish_confirmed_periods' in item.gear_detail
}

/**
 * 分数映射规则（全部来自 confluence / gear_detail 的确定性判定字段）：
 * - 空间：|偏离黄金分割位| ≤1.2% → 90；≤2% → 75；≤3% → 60；≤5% → 45；否则 30。
 * - 时间：命中斐波那契窗口 → 90；距窗口 ≤1 → 80；≤2 → 65；否则 40。
 * - 同步：≥2 个确认周期 → 90；1 个 → 70；仅孕育 → 50；无 → 30。
 * - 量能：量比 ≥1.5 → 90；≥1.15 → 75；≥0.9 → 55；>0 → 35。
 * 缺数据一律 null，图上显示 `—`，不凭空造分。
 */
function deriveRadar(item: IndexItem | undefined): RadarDim[] {
  if (!item) {
    return [
      { key: 'space', name: '空间', score: null, note: '—' },
      { key: 'time', name: '时间', score: null, note: '—' },
      { key: 'sync', name: '同步', score: null, note: '—' },
      { key: 'volume', name: '量能', score: null, note: '—' },
    ]
  }
  const conf = item.confluence || {}
  const fib = conf.fibonacci_retracement || {}
  const tw = conf.fibonacci_time_window || {}
  const vs = conf.volume_and_side || {}
  const gd = item.gear_detail || {}

  const dev = num(fib.deviation_pct)
  const absDev = dev === null ? null : Math.abs(dev)
  const space = absDev === null ? null : absDev <= 1.2 ? 90 : absDev <= 2 ? 75 : absDev <= 3 ? 60 : absDev <= 5 ? 45 : 30

  const wd = num(tw.window_distance)
  const time =
    tw.hit_window === true ? 90 : wd === null ? null : Math.abs(wd) <= 1 ? 80 : Math.abs(wd) <= 2 ? 65 : 40

  const bullC = gd.bullish_confirmed_periods || []
  const bearC = gd.bearish_confirmed_periods || []
  const bullB = gd.bullish_brewing_periods || []
  const bearB = gd.bearish_brewing_periods || []
  const hasGear = hasGearDetail(item)
  const derived = deriveGearFromPeriods(item)
  const confirmedCount = hasGear ? bullC.length + bearC.length : derived.confirmed.size
  const brewingCount = hasGear ? bullB.length + bearB.length : derived.brewing.size
  // 缺 periods 或全部 UNAVAILABLE 时保持 `—`，不凭空造分。
  const hasUsablePeriods = !!item.periods && Object.values(item.periods).some((p) => !!p?.status && p.status !== 'UNAVAILABLE')
  const sync = hasGear || hasUsablePeriods ? (confirmedCount >= 2 ? 90 : confirmedCount === 1 ? 70 : brewingCount > 0 ? 50 : 30) : null
  const syncNote = hasGear ? `${confirmedCount} 个确认周期` : hasUsablePeriods ? `${confirmedCount} 个确认周期（按周期状态派生）` : '—'

  const vr = num(vs.volume_ratio)
  const volume = vr === null ? null : vr >= 1.5 ? 90 : vr >= 1.15 ? 75 : vr >= 0.9 ? 55 : vr > 0 ? 35 : null

  return [
    {
      key: 'space',
      name: '空间',
      score: space,
      note: fib.nearest_level_name ? `${fib.nearest_level_name} ${fmt(fib.nearest_level_price)}` : '—',
    },
    {
      key: 'time',
      name: '时间',
      score: time,
      note: tw.nearest_fib_window !== null && tw.nearest_fib_window !== undefined ? `第 ${tw.nearest_fib_window} 日窗` : '—',
    },
    { key: 'sync', name: '同步', score: sync, note: syncNote },
    { key: 'volume', name: '量能', score: volume, note: vr === null ? '—' : `日线量比 ${fmt(vr)}` },
  ]
}

function ResonanceRadar({ item }: { item?: IndexItem }) {
  const dims = useMemo(() => deriveRadar(item), [item])
  const validCount = dims.filter((d) => d.score !== null).length
  if (validCount < 2) {
    return <div style={{ padding: 12, background: '#F2F1EE', borderRadius: 10, fontSize: 12, color: HUNTER.INK_F }}>四维数据不足，雷达图暂不绘制 —</div>
  }
  const option = {
    animation: false,
    tooltip: { trigger: 'item', confine: true, textStyle: { fontSize: 11 } },
    radar: {
      indicator: dims.map((d) => ({ name: d.score === null ? `${d.name} —` : `${d.name} ${d.score}`, max: 100 })),
      radius: '66%',
      center: ['50%', '52%'],
      axisName: { fontSize: 10.5, color: HUNTER.INK_S },
      splitNumber: 4,
      splitArea: { areaStyle: { color: ['#FCFBF7', '#F7F4EC'] } },
      splitLine: { lineStyle: { color: '#E4DFD3' } },
      axisLine: { lineStyle: { color: '#E4DFD3' } },
    },
    series: [
      {
        type: 'radar',
        symbolSize: 4,
        data: [
          {
            value: dims.map((d) => d.score ?? 0),
            name: item?.name || '—',
            areaStyle: { color: 'rgba(176,106,50,.16)' },
            lineStyle: { color: HUNTER.THEME, width: 1.6 },
            itemStyle: { color: HUNTER.THEME },
          },
        ],
      },
    ],
  }
  return (
    <div>
      <div style={{ fontSize: 11.5, color: HUNTER.INK_F, marginBottom: 4 }}>图 3 · 四维共振雷达</div>
      <ReactECharts option={option} style={{ height: 220, width: '100%' }} notMerge lazyUpdate opts={{ renderer: 'canvas' }} />
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0,1fr))', gap: 4 }}>
        {dims.map((d) => (
          <div key={d.key} style={{ fontSize: 10.5, color: HUNTER.INK_S, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {d.name}：{d.score === null ? '—' : d.score} · {d.note}
          </div>
        ))}
      </div>
    </div>
  )
}

// ── 6. 齿轮传导链 ─────────────────────────────────────────────────
function GearChain({
  item,
  selectedPeriod,
  onSelectPeriod,
}: {
  item?: IndexItem
  selectedPeriod: string
  onSelectPeriod: (p: string) => void
}) {
  if (!item) return <div style={{ padding: 12, background: '#F2F1EE', borderRadius: 10, fontSize: 12, color: HUNTER.INK_F }}>齿轮数据暂缺 —</div>
  const gd = item.gear_detail || {}
  const derived = deriveGearFromPeriods(item)
  const confirmed = hasGearDetail(item)
    ? new Set([...(gd.bullish_confirmed_periods || []), ...(gd.bearish_confirmed_periods || [])])
    : derived.confirmed
  const brewing = hasGearDetail(item)
    ? new Set([...(gd.bullish_brewing_periods || []), ...(gd.bearish_brewing_periods || [])])
    : derived.brewing
  return (
    <div>
      <div style={{ fontSize: 11.5, color: HUNTER.INK_F, marginBottom: 6 }}>图 4 · 齿轮传导链（点级别切换主图）</div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 2, overflowX: 'auto', WebkitOverflowScrolling: 'touch', paddingBottom: 4 }}>
        {PERIOD_ORDER.map((p, idx) => {
          const st = item.periods?.[p]?.status || ''
          const isConfirmed = confirmed.has(p)
          const isBrewing = brewing.has(p)
          const color = isConfirmed
            ? st.startsWith('BEARISH')
              ? HUNTER.UP
              : HUNTER.DN
            : isBrewing
              ? '#B4652A'
              : HUNTER.INK_F
          const bg = isConfirmed ? (st.startsWith('BEARISH') ? '#FBEDEA' : '#EAF3EB') : isBrewing ? '#F8EEE6' : '#F5F3EE'
          const mark = isConfirmed ? '✓' : isBrewing ? '◐' : '○'
          return (
            <React.Fragment key={p}>
              <button
                type="button"
                onClick={() => onSelectPeriod(p)}
                style={{
                  flex: '0 0 auto',
                  minWidth: 52,
                  padding: '7px 8px',
                  borderRadius: 9,
                  border: p === selectedPeriod ? `1.5px solid ${HUNTER.THEME}` : `1px solid ${HUNTER.LINE}`,
                  background: bg,
                  color,
                  cursor: 'pointer',
                  fontSize: 11,
                  fontWeight: 600,
                }}
              >
                <div>{PERIOD_SHORT[p]}</div>
                <div style={{ fontSize: 12, marginTop: 2 }}>{mark}</div>
                <div style={{ fontSize: 9.5, fontWeight: 400, marginTop: 1 }}>
                  {isConfirmed ? '确认' : isBrewing ? '孕育' : '未触发'}
                </div>
              </button>
              {idx < PERIOD_ORDER.length - 1 && <span style={{ color: HUNTER.LINE, flex: '0 0 auto', fontSize: 11 }}>›</span>}
            </React.Fragment>
          )
        })}
      </div>
    </div>
  )
}

// ── 主卡片 ─────────────────────────────────────────────────────────
interface IndexMacdCardProps {
  data: IndexMacdScanResult
  /** 这条 assistant 消息 id · 发布公开链接时后端用它校验归属 */
  messageId?: string
  /** 这一轮模型的正文 · 报告「模型结论」段直接引用 */
  turnText?: string
  /** 打开右侧 ArtifactPanel · 第 5 个参数是给面板「Download as MD」用的 markdown */
  onOpenReport?: (
    text: string,
    sourceMessageId: string,
    artifactType?: 'markdown' | 'html',
    overrideTitle?: string,
    markdownContent?: string,
  ) => void
}

export default function IndexMacdDivergenceCard({ data, messageId, turnText, onOpenReport }: IndexMacdCardProps) {
  const hints = data?.render_hints
  const items = useMemo(() => (Array.isArray(data?.indices) ? data.indices : []), [data])
  const [selectedCode, setSelectedCode] = useState(hints?.focus_code || items[0]?.code || '000001.SH')
  const [selectedPeriod, setSelectedPeriod] = useState(hints?.focus_period || '60m')
  const [showDiag, setShowDiag] = useState(false)
  /** 生成完整报告时的按钮 loading · 取图失败不阻断（HTML 走灰块占位） */
  const [reportLoading, setReportLoading] = useState(false)
  const [reportError, setReportError] = useState('')
  const [reportNotice, setReportNotice] = useState('')

  const selectedItem = useMemo(() => items.find((it) => it.code === selectedCode) || items[0], [items, selectedCode])
  const periods = hints?.chart_periods?.length ? hints.chart_periods : [...PERIOD_ORDER]
  const invalidation = hints?.invalidation

  /**
   * 生成完整报告（HTML）+ markdown 交给右侧面板。
   * 图表取数失败不阻断：buildMacdReportHtml 会画「图表数据暂未返回」灰块。
   * 聚焦指数用 render_hints.focus_code / focus_period（与卡片当前点选无关）。
   */
  const openFullReport = async () => {
    if (reportLoading) return
    setReportError('')
    setReportNotice('')
    setReportLoading(true)
    try {
      const focusCode = hints?.focus_code || items[0]?.code || ''
      const focusPeriod = hints?.focus_period || '60m'
      let chart: ChartResponse | null = null
      if (focusCode) {
        try {
          chart = await loadChart(focusCode, focusPeriod)
        } catch {
          chart = null // 不阻断 · HTML 用占位
        }
      }
      const md = buildMacdReportMarkdown(data, turnText)
      const html = buildMacdReportHtml(data, chart, turnText)
      if (!onOpenReport) throw new Error('当前页面未提供报告面板')
      onOpenReport(html, messageId || '', 'html', `大盘背离诊断 · ${data.scan_time || ''}`, md)
    } catch (e: any) {
      setReportError(`完整报告生成失败：${e?.message || '未知错误'}，请重试或先下载 Markdown`)
    } finally {
      setReportLoading(false)
    }
  }

  const handleDownloadMd = () => {
    setReportError('')
    try {
      const md = buildMacdReportMarkdown(data, turnText)
      downloadReport(md, { sessionTitle: '大盘背离诊断' })
      setReportNotice('Markdown 已开始下载')
      setTimeout(() => setReportNotice(''), 3000)
    } catch {
      setReportError('Markdown 生成失败，请重试')
    }
  }

  if (!data?.ok || !hints) {
    return (
      <div style={{ border: `1px solid ${HUNTER.LINE}`, borderRadius: 14, padding: 14, background: '#FBF9F4' }}>
        <div style={{ fontWeight: 700, fontSize: 14, color: HUNTER.INK }}>大盘 MACD 背离扫描暂不可用</div>
        <div style={{ marginTop: 6, fontSize: 12, color: HUNTER.INK_F }}>{data?.error || data?.detail || '— 本次未拿到扫描结果'}</div>
      </div>
    )
  }

  return (
    <div
      style={{
        width: '100%',
        maxWidth: '100%',
        minWidth: 0,
        overflow: 'hidden',
        border: `1px solid ${HUNTER.LINE}`,
        borderRadius: 16,
        background: HUNTER.PAPER,
        padding: 12,
        boxSizing: 'border-box',
        fontFamily: HUNTER.SANS,
      }}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <SignalHeader hints={hints} scanTime={data.scan_time} />
        <MetricRow metrics={hints.metrics} />
        <DivergenceMatrix
          items={items}
          selectedCode={selectedCode}
          selectedPeriod={selectedPeriod}
          onSelect={(code, period) => {
            setSelectedCode(code)
            setSelectedPeriod(period)
          }}
        />
        <KlineMacdChart
          code={selectedCode}
          period={selectedPeriod}
          periods={periods}
          onPeriodChange={setSelectedPeriod}
        />

        <div>
          <button
            type="button"
            onClick={() => setShowDiag((v) => !v)}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              border: `1px solid ${HUNTER.LINE}`,
              background: '#fff',
              borderRadius: 10,
              padding: '7px 12px',
              fontSize: 12,
              color: HUNTER.INK_S,
              cursor: 'pointer',
            }}
          >
            {showDiag ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
            {showDiag ? '收起诊断' : '展开诊断（雷达 / 齿轮链）'}
          </button>
          {showDiag && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginTop: 10 }}>
              <ResonanceRadar item={selectedItem} />
              <GearChain item={selectedItem} selectedPeriod={selectedPeriod} onSelectPeriod={setSelectedPeriod} />
            </div>
          )}
        </div>

        {/* 完整报告入口 · 与截图红框一致：预览 / 下载 Markdown（PDF、公开链接在右侧面板内） */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {reportLoading ? (
            <button
              type="button"
              disabled
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 10,
                padding: '11px 16px',
                background: 'linear-gradient(90deg, #f8f5ec 0%, #f0ede2 100%)',
                border: `1px solid ${HUNTER.LINE}`,
                borderLeft: `4px solid ${HUNTER.LINE}`,
                borderRadius: 10,
                color: HUNTER.INK_S,
                fontSize: 13,
                fontWeight: 600,
                marginTop: 16,
                marginBottom: 4,
                width: '100%',
                maxWidth: 560,
                fontFamily: 'inherit',
                cursor: 'wait',
                opacity: 0.75,
              }}
            >
              <AlertTriangle size={15} />
              <span style={{ flex: 1, textAlign: 'left' }}>⏳ 正在生成完整报告（含 K线 / 雷达 / 齿轮链）…</span>
            </button>
          ) : (
            <ReportPreviewButton artifactType="html" onOpen={openFullReport} />
          )}

          <button
            type="button"
            onClick={handleDownloadMd}
            style={{
              alignSelf: 'flex-start',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 6,
              padding: '7px 14px',
              background: '#fff',
              border: `1px solid ${HUNTER.LINE}`,
              borderRadius: 9,
              color: HUNTER.INK_S,
              fontSize: 12.5,
              fontWeight: 600,
              fontFamily: 'inherit',
              cursor: 'pointer',
            }}
          >
            <Download size={13} />
            下载 Markdown
          </button>

          {reportError && (
            <div style={{ fontSize: 11.5, color: HUNTER.UP, lineHeight: 1.6 }}>{reportError}</div>
          )}
          {reportNotice && (
            <div style={{ fontSize: 11.5, color: HUNTER.SUCCESS, lineHeight: 1.6 }}>{reportNotice}</div>
          )}
        </div>

        <div style={{ borderTop: `1px dashed ${HUNTER.LINE}`, paddingTop: 9, fontSize: 10.5, color: HUNTER.INK_F, lineHeight: 1.65 }}>
          <div>升级条件：{hints.upgrade_condition || '—'}</div>
          <div>失效条件：{invalidation?.text || '—'}</div>
          <div style={{ marginTop: 4 }}>仅供技术结构复盘，不构成投资建议</div>
        </div>
      </div>
    </div>
  )
}
