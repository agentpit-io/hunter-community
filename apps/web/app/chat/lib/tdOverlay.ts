/**
 * 九转（TD 序列）纯函数 · 前端图表叠加层。
 *
 * 这里只做「把后端算好的计数变成 ECharts markPoint / markLine / 摘要文案」，
 * **不二次计算 Setup / Countdown**。规则口径全部在后端 `td_sequential.py`（v1-cn）。
 *
 * 无 React、无 ECharts 依赖，便于用 tsc 单独编译后跑 fixture 断言。
 */

export interface TdSeriesPoint {
  t: string
  setup: number
  setup_dir?: 'buy' | 'sell' | string | null
  countdown?: number | null
  countdown_dir?: 'buy' | 'sell' | string | null
}

export interface TdEvent {
  type: 'setup9' | 'countdown13' | 'tdst_break' | 'risk_break' | string
  t: string
  price?: number | null
  direction?: 'buy' | 'sell' | string
  perfected?: boolean
  tdst?: number | null
  risk_level?: number | null
}

/** 后端 td_sequential.compute_td_sequential 的返回结构（字段全部可空）。 */
export interface TdResult {
  status: 'ok' | 'insufficient' | 'invalid_data' | string
  rule_version: string
  period: string
  message?: string
  bar_count: number
  last_bar_t?: string | null
  direction?: 'buy' | 'sell' | null
  setup_count: number
  setup_completed: boolean
  setup_perfected: boolean
  setup_completed_at?: string | null
  countdown_count: number
  countdown_completed: boolean
  countdown_completed_at?: string | null
  tdst?: number | null
  risk_level?: number | null
  invalidated: boolean
  invalid_reason?: string
  events?: TdEvent[]
  series?: TdSeriesPoint[]
}

export interface TdBarLike {
  t: string
  h: number
  l: number
}

// 形状与 MACD 顶/底区分：MACD 是圆角矩形，九转是圆形数字；颜色用蓝/紫，避开红绿。
export const TD_BUY = '#2F6F8F'
export const TD_SELL = '#7A5AA0'
export const TD_RISK = '#B4652A'

export function tdDirOf(v: unknown): 'buy' | 'sell' {
  return v === 'sell' ? 'sell' : 'buy'
}

export function tdInvalidReasonText(reason?: string): string {
  return reason === 'risk_break' ? '风险线被突破' : 'TDST 被突破'
}

/** 某根 K 线的九转悬浮说明（只写事实，不写买卖建议）。 */
export function tdPointDetail(labelOf: (p: string) => string, period: string, s: TdSeriesPoint): string {
  const rows: string[] = []
  if (s.setup) {
    const sell = tdDirOf(s.setup_dir) === 'sell'
    rows.push(
      `九转 · ${labelOf(period)} · ${sell ? '卖出' : '买入'}结构 ${s.setup}/9${s.setup === 9 ? '（完成）' : ''}`,
    )
  }
  if (s.countdown) {
    const sell = tdDirOf(s.countdown_dir) === 'sell'
    rows.push(
      `九转 · ${labelOf(period)} · ${sell ? '卖出' : '买入'} Countdown ${s.countdown}/13${s.countdown === 13 ? '（完成）' : ''}`,
    )
  }
  return rows.join('<br/>')
}

/**
 * 九转主图标记。
 * - 默认只画 9 与 13；打开「详细计数」后才画 1~8 / 1~12。
 * - 买入结构画在 K 线下方、卖出结构画在上方（与 MACD 顶/底方向一致）。
 * - 同一根 K 线已有 MACD 矩形时再外移 14px，保证圆形与矩形不压在一起。
 */
export function tdMarkPointData(
  td: TdResult | null | undefined,
  bars: TdBarLike[],
  labelOf: (p: string) => string,
  showDetail: boolean,
  macdBarIndexes: Set<number> = new Set(),
): any[] {
  if (!td || td.status !== 'ok' || !Array.isArray(td.series)) return []
  const indexByTime = new Map(bars.map((b, i) => [b.t, i]))
  const out: any[] = []
  for (const s of td.series) {
    const idx = indexByTime.get(s.t)
    if (idx === undefined) continue
    const bar = bars[idx]
    const extra = macdBarIndexes.has(idx) ? 14 : 0

    if (s.setup && (s.setup === 9 || showDetail)) {
      const isNine = s.setup === 9
      const sell = tdDirOf(s.setup_dir) === 'sell'
      const color = sell ? TD_SELL : TD_BUY
      const offset = (isNine ? 32 : 18) + extra
      const size = isNine ? 18 : 11
      out.push({
        name: `九转${s.setup}`,
        coord: [bar.t, sell ? bar.h : bar.l],
        symbol: 'circle',
        symbolSize: size,
        symbolOffset: [0, sell ? -offset : offset],
        itemStyle: isNine
          ? { color, borderColor: color, borderWidth: 1 }
          : { color: '#fff', borderColor: color, borderWidth: 1.1 },
        label: {
          formatter: String(s.setup),
          color: isNine ? '#fff' : color,
          fontSize: isNine ? 10 : 7.5,
          fontWeight: 700,
        },
        sigDetail: tdPointDetail(labelOf, td.period || '', s),
      })
    }

    if (s.countdown && (s.countdown === 13 || showDetail)) {
      const is13 = s.countdown === 13
      const sell = tdDirOf(s.countdown_dir) === 'sell'
      const color = sell ? TD_SELL : TD_BUY
      const offset = (is13 ? 34 : 31) + extra
      const size = is13 ? 19 : 11
      out.push({
        name: `九转${s.countdown}`,
        coord: [bar.t, sell ? bar.h : bar.l],
        symbol: 'circle',
        symbolSize: size,
        symbolOffset: [0, sell ? -offset : offset],
        itemStyle: is13
          ? { color, borderColor: '#fff', borderWidth: 1 }
          : { color: '#fff', borderColor: color, borderWidth: 1.1 },
        label: {
          formatter: String(s.countdown),
          color: is13 ? '#fff' : color,
          fontSize: is13 ? 10 : 7.5,
          fontWeight: 700,
        },
        sigDetail: tdPointDetail(labelOf, td.period || '', s),
      })
    }
  }
  return out
}

/** TDST（结构线）与 Risk Level（风险线）：虚线 / 点线，标签贴右端。 */
export function tdMarkLines(
  td: TdResult | null | undefined,
  fmtNum: (v: number | null | undefined) => string,
): any[] {
  if (!td || td.status !== 'ok') return []
  const out: any[] = []
  const buy = td.direction !== 'sell'
  const color = buy ? TD_BUY : TD_SELL
  if (td.tdst !== null && td.tdst !== undefined && Number.isFinite(Number(td.tdst))) {
    out.push({
      yAxis: Number(td.tdst),
      lineStyle: { type: 'dashed', color, width: 1.1, opacity: td.invalidated ? 0.4 : 0.9 },
      label: {
        formatter: `TDST ${buy ? '支撑' : '阻力'} ${fmtNum(td.tdst)}${td.invalidated ? '（已失效）' : ''}`,
        position: 'insideStartTop',
        fontSize: 9,
        color,
      },
    })
  }
  if (
    td.risk_level !== null &&
    td.risk_level !== undefined &&
    Number.isFinite(Number(td.risk_level))
  ) {
    out.push({
      yAxis: Number(td.risk_level),
      lineStyle: { type: 'dotted', color: TD_RISK, width: 1.3 },
      label: {
        formatter: `风险线 ${fmtNum(td.risk_level)}`,
        position: 'insideStartBottom',
        fontSize: 9,
        color: TD_RISK,
      },
    })
  }
  return out
}

/** 摘要行：九转：日线买入结构 9（完美）· Countdown 7/13。没有已完成结构返回 null。 */
export function buildTdSummaryText(
  td: TdResult | null | undefined,
  labelOf: (p: string) => string,
): string | null {
  if (!td || td.status !== 'ok' || !td.setup_completed) return null
  const direction = td.direction === 'sell' ? '卖出' : '买入'
  let text = `${labelOf(td.period)}${direction}结构 9${td.setup_perfected ? '（完美）' : ''}`
  const suffix: string[] = []
  if (td.countdown_completed) suffix.push('Countdown 13/13')
  else if (td.countdown_count > 0) suffix.push(`Countdown ${td.countdown_count}/13`)
  if (td.invalidated) suffix.push(`已失效（${tdInvalidReasonText(td.invalid_reason)}）`)
  if (suffix.length) text += `· ${suffix.join(' · ')}`
  return `九转：${text}`
}
