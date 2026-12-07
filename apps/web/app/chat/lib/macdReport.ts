/**
 * 大盘多周期 MACD 背离扫描 → 完整报告生成器（纯函数 · 零依赖）
 *
 * 输入是 `broker_market_scan_index_macd_divergence` 工具返回的 scan JSON，
 * 以及可选的 K 线接口返回（`/api/market/index-macd-divergence/chart`）。
 *
 * 输出两份内容：
 *   - buildMacdReportMarkdown：可下载的 .md（frontmatter 由 reportDetect.downloadReport 加）
 *   - buildMacdReportHtml：单文件 HTML（内联 CSS + CDN ECharts），交给 ArtifactPanel
 *     iframe / 公开页渲染，可打印为 PDF。
 *
 * 红线：
 *   - 所有数字只从 data / chart 取；取不到写 `—`，不补 0、不编造。
 *   - HTML 里所有插入文本都过 esc()；注入脚本的 JSON 过 safeJson()（`<` → <）。
 *   - chart 为空或字段不完整时画灰色占位，绝不画假线。
 *
 * 本文件不 import 任何东西，两仓（hunter / hunter-community）内容保持一致。
 */

const PERIOD_ORDER = ['5m', '15m', '30m', '60m', '1d', '1w'] as const

const PERIOD_LABEL: Record<string, string> = {
  '1m': '1分钟',
  '5m': '5分钟',
  '10m': '10分钟',
  '15m': '15分钟',
  '30m': '30分钟',
  '60m': '60分钟',
  '1d': '日线',
  '45d': '45日线',
  '1w': '周线',
  '1M': '月线',
  '1q': '季线',
  '1y': '年线',
}

const CUSTOM_PERIOD_RE = /^custom:(\d{1,3})m$/

/** 周期的中文名；自定义周期（custom:25m）显示「25分钟」。 */
function periodLabel(p: string): string {
  if (PERIOD_LABEL[p]) return PERIOD_LABEL[p]
  const m = CUSTOM_PERIOD_RE.exec(p)
  return m ? `${Number(m[1])}分钟` : p
}

const PERIOD_SHORT: Record<string, string> = {
  '5m': '5m',
  '15m': '15m',
  '30m': '30m',
  '60m': '60m',
  '1d': '日',
  '1w': '周',
}

/** Hunter 色系（与 app/(zh)/lib/hunter-theme.ts 同值 · 此处内联以保持本文件零依赖） */
const C = {
  theme: '#B06A32',
  copper2: '#D4925A',
  up: '#A4332B',
  dn: '#3F6B40',
  ink: '#211C18',
  inkS: '#4B423A',
  inkF: '#7A6F63',
  line: '#D8CDBA',
  paper: '#FFFDF9',
  paper2: '#EFE8DC',
  paper3: '#FBF1E4',
  bg: '#F7F3EC',
  success: '#2F725B',
  warn: '#B4652A',
  gold: '#C9A227',
}

const LIGHT_STYLE: Record<string, { icon: string; label: string; cls: string; color: string }> = {
  GREEN: { icon: '🟢', label: '机会观察区', cls: 'green', color: '#2F725B' },
  RED: { icon: '🔴', label: '风险防范区', cls: 'red', color: '#A4332B' },
  YELLOW: { icon: '🟡', label: '耐心等待区', cls: 'yellow', color: '#9B571F' },
}

/** 矩阵短标签：只允许这五种，按 status 映射；未知 / 缺失一律 `—` */
const STATUS_SHORT: Record<string, string> = {
  BULLISH_CONFIRMED: '🟢确认',
  BULLISH_BREWING: '🟡孕育',
  BEARISH_CONFIRMED: '🔴顶背离',
  BEARISH_BREWING: '🟡孕育',
  NEUTRAL_BULL: '⚪正常',
  NEUTRAL_BEAR: '⚪正常',
  UNAVAILABLE: '—',
}

const DEFAULT_METRIC_LABELS = ['最高级别', '最强指数', '量能']

// ── 基础格式化 ───────────────────────────────────────────────────
function num(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

/** 数字 → 固定小数；null / NaN → `—`（注意 0 是合法值，原样输出） */
function fmt(v: unknown, digits = 2): string {
  const n = num(v)
  return n === null ? '—' : n.toFixed(digits)
}

function pct(v: unknown): string {
  const n = num(v)
  if (n === null) return '—'
  return `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`
}

/** 任意值 → 展示文本；null / undefined / 空串 → `—` */
function text(v: unknown): string {
  if (v === null || v === undefined) return '—'
  const s = String(v).trim()
  return s === '' ? '—' : s
}

/** Markdown 表格单元格：转义竖线、压掉换行 */
function mdCell(v: unknown): string {
  return text(v).replace(/\|/g, '\\|').replace(/\r?\n/g, ' ')
}

/** HTML 转义（含引号） */
function esc(v: unknown): string {
  return String(v ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

/** HTML 展示文本：先补 `—` 再转义 */
function hText(v: unknown): string {
  return esc(text(v))
}

/** 注入 <script> 的 JSON：`<` 转义，防止 `</script>` 提前闭合 */
function safeJson(v: unknown): string {
  const json = JSON.stringify(v)
  return json
    .replace(/</g, '\\u003c')
    .split(String.fromCharCode(0x2028)).join('\\u2028')
    .split(String.fromCharCode(0x2029)).join('\\u2029')
}

function nowCst(): string {
  try {
    return new Date().toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })
  } catch {
    return new Date().toISOString()
  }
}

// ── 数据派生（与卡片 IndexMacdDivergenceCard 一致） ───────────────
interface GearSets {
  confirmed: Set<string>
  brewing: Set<string>
  /** 是否有可用的齿轮数据（gear_detail 或 periods 至少一个） */
  available: boolean
  /** 后端是否给了 gear_detail（优先沿用后端分组） */
  fromDetail: boolean
}

function deriveGear(item: any): GearSets {
  const confirmed = new Set<string>()
  const brewing = new Set<string>()
  const gd = item?.gear_detail
  if (gd && typeof gd === 'object') {
    const hasAny =
      'bullish_confirmed_periods' in gd ||
      'bearish_confirmed_periods' in gd ||
      'bullish_brewing_periods' in gd ||
      'bearish_brewing_periods' in gd
    if (hasAny) {
      for (const p of [...(gd.bullish_confirmed_periods || []), ...(gd.bearish_confirmed_periods || [])]) confirmed.add(String(p))
      for (const p of [...(gd.bullish_brewing_periods || []), ...(gd.bearish_brewing_periods || [])]) brewing.add(String(p))
      return { confirmed, brewing, available: true, fromDetail: true }
    }
  }
  const periods = item?.periods
  if (!periods || typeof periods !== 'object') {
    return { confirmed, brewing, available: false, fromDetail: false }
  }
  let usable = false
  for (const [period, info] of Object.entries<any>(periods)) {
    const status = info?.status
    if (!status || status === 'UNAVAILABLE') continue
    usable = true
    if (status.endsWith('_CONFIRMED')) confirmed.add(period)
    else if (status.endsWith('_BREWING')) brewing.add(period)
  }
  return { confirmed, brewing, available: usable, fromDetail: false }
}

interface RadarDim {
  key: string
  name: string
  score: number | null
  note: string
}

/**
 * 四维雷达（与卡片 deriveRadar 同一套确定性规则）：
 * - 空间：|偏离黄金分割位| ≤1.2 → 90；≤2 → 75；≤3 → 60；≤5 → 45；否则 30。
 * - 时间：命中斐波那契窗口 → 90；|距离| ≤1 → 80；≤2 → 65；否则 40。
 * - 同步：≥2 个确认周期 → 90；1 个 → 70；仅孕育 → 50；无 → 30；无可用周期 → null。
 * - 量能：量比 ≥1.5 → 90；≥1.15 → 75；≥0.9 → 55；>0 → 35；否则 null。
 * 缺数据一律 null（图上写 `—`），不凭空造分。
 */
function deriveRadar(item: any): RadarDim[] {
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
  const time = tw.hit_window === true ? 90 : wd === null ? null : Math.abs(wd) <= 1 ? 80 : Math.abs(wd) <= 2 ? 65 : 40

  const hasGear = !!item.gear_detail && 'bullish_confirmed_periods' in item.gear_detail
  const derived = deriveGear(item)
  const confirmedCount = hasGear
    ? (gd.bullish_confirmed_periods || []).length + (gd.bearish_confirmed_periods || []).length
    : derived.confirmed.size
  const brewingCount = hasGear
    ? (gd.bullish_brewing_periods || []).length + (gd.bearish_brewing_periods || []).length
    : derived.brewing.size
  const hasUsablePeriods =
    !!item.periods && Object.values<any>(item.periods).some((p) => !!p?.status && p.status !== 'UNAVAILABLE')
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

/** 齿轮诊断文本：优先后端 gear_chain_summary，否则按周期状态派生 */
function gearDiagnosis(item: any): string {
  const summary = typeof item?.gear_chain_summary === 'string' ? item.gear_chain_summary.trim() : ''
  if (summary) return summary
  const gear = deriveGear(item)
  if (!gear.available) return '—'
  const conf = PERIOD_ORDER.filter((p) => gear.confirmed.has(p)).map((p) => PERIOD_SHORT[p])
  const brew = PERIOD_ORDER.filter((p) => gear.brewing.has(p)).map((p) => PERIOD_SHORT[p])
  const parts: string[] = []
  if (conf.length) parts.push(`确认 ${conf.join('/')}`)
  if (brew.length) parts.push(`孕育 ${brew.join('/')}`)
  return parts.length ? parts.join(' · ') : '六周期均未触发'
}

// ── 九转（TD 序列） ───────────────────────────────────────────────
const TD_BUY = '#2F6F8F'
const TD_SELL = '#7A5AA0'
const TD_RISK = '#B4652A'

interface TdSeriesPoint {
  t: string
  setup: number
  setup_dir?: string | null
  countdown?: number | null
  countdown_dir?: string | null
}

interface TdResult {
  status?: string
  rule_version?: string
  period?: string
  bar_count?: number
  last_bar_t?: string | null
  direction?: string | null
  setup_count?: number
  setup_completed?: boolean
  setup_perfected?: boolean
  setup_completed_at?: string | null
  countdown_count?: number
  countdown_completed?: boolean
  countdown_completed_at?: string | null
  tdst?: number | null
  risk_level?: number | null
  invalidated?: boolean
  invalid_reason?: string
  events?: Array<Record<string, unknown>>
  series?: TdSeriesPoint[]
}

function tdDirOf(v: unknown): 'buy' | 'sell' {
  return v === 'sell' ? 'sell' : 'buy'
}

function tdPointDetail(period: string, s: TdSeriesPoint): string {
  const rows: string[] = []
  if (s.setup) {
    const sell = tdDirOf(s.setup_dir) === 'sell'
    rows.push(`九转 · ${esc(periodLabel(period))} · ${sell ? '卖出' : '买入'}结构 ${s.setup}/9${s.setup === 9 ? '（完成）' : ''}`)
  }
  if (s.countdown) {
    const sell = tdDirOf(s.countdown_dir) === 'sell'
    rows.push(`九转 · ${esc(periodLabel(period))} · ${sell ? '卖出' : '买入'} Countdown ${s.countdown}/13${s.countdown === 13 ? '（完成）' : ''}`)
  }
  return rows.join('<br/>')
}

function tdReportMarkPointData(
  bars: Array<{ t: string; h: number; l: number }>,
  td: TdResult | undefined,
  macdBarIndexes: Set<number>,
): any[] {
  if (!td || td.status !== 'ok' || !Array.isArray(td.series)) return []
  const indexByTime = new Map(bars.map((b, i) => [b.t, i]))
  const out: any[] = []
  for (const s of td.series) {
    const idx = indexByTime.get(s.t)
    if (idx === undefined) continue
    const bar = bars[idx]
    const extra = macdBarIndexes.has(idx) ? 14 : 0
    if (s.setup) {
      const isNine = s.setup === 9
      const sell = tdDirOf(s.setup_dir) === 'sell'
      const color = sell ? TD_SELL : TD_BUY
      const offset = (isNine ? 32 : 18) + extra
      out.push({
        name: `九转${s.setup}`,
        coord: [bar.t, sell ? bar.h : bar.l],
        symbol: 'circle',
        symbolSize: isNine ? 18 : 11,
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
        sigDetail: tdPointDetail(td.period || '', s),
      })
    }
    if (s.countdown) {
      const is13 = s.countdown === 13
      const sell = tdDirOf(s.countdown_dir) === 'sell'
      const color = sell ? TD_SELL : TD_BUY
      const offset = (is13 ? 34 : 31) + extra
      out.push({
        name: `九转${s.countdown}`,
        coord: [bar.t, sell ? bar.h : bar.l],
        symbol: 'circle',
        symbolSize: is13 ? 19 : 11,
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
        sigDetail: tdPointDetail(td.period || '', s),
      })
    }
  }
  return out
}

function tdReportMarkLines(td: TdResult | undefined): any[] {
  if (!td || td.status !== 'ok') return []
  const out: any[] = []
  const buy = td.direction !== 'sell'
  const color = buy ? TD_BUY : TD_SELL
  if (num(td.tdst) !== null) {
    out.push({
      yAxis: td.tdst as number,
      lineStyle: { type: 'dashed', color, width: 1.1, opacity: td.invalidated ? 0.4 : 0.9 },
      label: {
        formatter: `TDST ${buy ? '支撑' : '阻力'} ${fmt(td.tdst)}${td.invalidated ? '（已失效）' : ''}`,
        position: 'insideStartTop',
        fontSize: 9,
        color,
      },
    })
  }
  if (num(td.risk_level) !== null) {
    out.push({
      yAxis: td.risk_level as number,
      lineStyle: { type: 'dotted', color: TD_RISK, width: 1.3 },
      label: {
        formatter: `风险线 ${fmt(td.risk_level)}`,
        position: 'insideStartBottom',
        fontSize: 9,
        color: TD_RISK,
      },
    })
  }
  return out
}

/** 九转清单：只返回有已完成结构的周期；没有就空数组（报告里写「暂无」）。 */
function tdReportRows(bundle: any): Array<Record<string, string>> {
  const periods = bundle?.periods
  if (!periods || typeof periods !== 'object') return []
  const rows: Array<Record<string, string>> = []
  const extra = typeof bundle?.extra_period === 'string' ? bundle.extra_period : ''
  const list: string[] = [...PERIOD_ORDER]
  if (extra && !list.includes(extra)) list.push(extra)
  for (const p of list) {
    const td: TdResult | undefined = periods[p]?.td_summary
    if (!td || td.status !== 'ok' || !td.setup_completed) continue
    const direction = td.direction === 'sell' ? '卖出' : '买入'
    const phase = td.countdown_completed
      ? 'Countdown 13/13'
      : td.countdown_count
        ? `Countdown ${td.countdown_count}/13`
        : 'Setup 9'
    const status = td.invalidated
      ? `已失效（${td.invalid_reason === 'risk_break' ? '风险线被突破' : 'TDST 被突破'}）`
      : '进行中'
    rows.push({
      period: periodLabel(p),
      direction,
      phase,
      perfected: td.setup_perfected ? '是' : '否',
      tdst: fmt(td.tdst),
      risk: fmt(td.risk_level),
      status,
      time: text(td.setup_completed_at),
    })
  }
  return rows
}

// ── K 线图 option（与卡片 buildKlineOption 一致） ─────────────────
interface ChartLike {
  ok?: boolean
  name?: string
  period?: string
  period_label?: string
  synthetic?: string | null
  signal_status?: string
  signal_note?: string | null
  source?: string
  message?: string
  error?: string
  bars?: Array<{ t: string; o: number; h: number; l: number; c: number; v?: number | null }>
  macd?: { dif: number[]; dea: number[]; hist: number[] }
  markers?: {
    p1?: { t: string; price: number | null; dif: number | null }
    p2?: { t: string; price: number | null; dif: number | null }
  }
  levels?: {
    fib_0382?: number | null
    fib_0500?: number | null
    fib_0618?: number | null
    swing_high?: number | null
    swing_low?: number | null
    invalidation?: number | null
  }
  td?: TdResult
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

/** 与卡片一致：ok + 有 bars + macd 三数组长度与 bars 对齐，才算可用 */
function chartUsable(chart: any): chart is ChartLike {
  if (!chart || chart.ok !== true) return false
  const bars = Array.isArray(chart.bars) ? chart.bars : []
  const macd = chart.macd
  return (
    bars.length > 0 &&
    !!macd &&
    Array.isArray(macd.dif) &&
    Array.isArray(macd.dea) &&
    Array.isArray(macd.hist) &&
    macd.dif.length === bars.length &&
    macd.dea.length === bars.length &&
    macd.hist.length === bars.length
  )
}

function chartReason(chart: any): string {
  if (!chart) return 'K线接口未返回数据（图表数据暂未返回）。'
  return text(chart.message || chart.error || '图表数据暂未返回')
}

// ── 跨周期信号（周顶 / 日底 / 60分顶…）落图 ─────────────────────
interface ReportSignal {
  period: string
  tag: string
  label_short?: string
  kind: string
  state: string
  t: string
  price: number
  p1_t?: string | null
  p1_price?: number | null
  dif?: number | null
  period_label?: string
  synthetic?: string | null
}

const PERIOD_RANK: Record<string, number> = {
  '1y': 12, '1q': 11, '1M': 10, '45d': 9, '1w': 6, '1d': 5,
  '60m': 4, '30m': 3, '15m': 2, '10m': 1.6, '5m': 1, '1m': 0.5,
}

function dayOf(t: unknown): string {
  const s = String(t ?? '')
  return s.length >= 10 ? s.slice(0, 10) : s
}

function alignSignalsToBars(
  bars: Array<{ t: string; h: number; l: number }>,
  signals: ReportSignal[],
): Array<{ sig: ReportSignal; barIndex: number }> {
  if (!bars.length || !signals.length) return []
  const dates = bars.map((b) => dayOf(b.t))
  const out: Array<{ sig: ReportSignal; barIndex: number }> = []
  const seen = new Set<string>()
  for (const sig of signals) {
    const sigTime = String(sig.t ?? '')
    const sigDay = dayOf(sigTime)
    if (!sigDay) continue
    let idx = bars.findIndex((b) => String(b.t) === sigTime)
    if (idx < 0) idx = dates.indexOf(sigDay)
    if (idx < 0) {
      for (let i = dates.length - 1; i >= 0; i--) {
        if (dates[i] && dates[i] <= sigDay) {
          idx = i
          break
        }
      }
    }
    if (idx < 0) continue
    const key = `${sig.period}|${sigDay}`
    if (seen.has(key)) continue
    seen.add(key)
    out.push({ sig, barIndex: idx })
  }
  return out
}

function selectReportSignals(
  aligned: Array<{ sig: ReportSignal; barIndex: number }>,
  maxCount: number,
): Array<{ sig: ReportSignal; barIndex: number }> {
  return [...aligned]
    .sort((a, b) => {
      const conf = (b.sig.state === 'confirmed' ? 1 : 0) - (a.sig.state === 'confirmed' ? 1 : 0)
      if (conf) return conf
      const rank = (PERIOD_RANK[b.sig.period] || 0) - (PERIOD_RANK[a.sig.period] || 0)
      if (rank) return rank
      return String(b.sig.t).localeCompare(String(a.sig.t))
    })
    .slice(0, maxCount)
}

function reportSignalDetail(sig: ReportSignal): string {
  const period = periodLabel(sig.period)
  const kind = sig.kind === 'top' ? '顶背离' : '底背离'
  const state = sig.state === 'confirmed' ? '已确认' : '孕育中'
  const synth = sig.synthetic ? `<br/>由${esc(periodLabel(sig.synthetic))}合成` : ''
  return `${esc(period)} · ${kind} · ${state}<br/>${esc(sig.t)} · 价格 ${fmt(sig.price)} · DIF ${fmt(sig.dif, 3)}${synth}`
}

function reportMarkPointData(
  bars: Array<{ t: string; h: number; l: number }>,
  aligned: Array<{ sig: ReportSignal; barIndex: number }>,
): any[] {
  // 同一根 K 线最多 3 个（大周期优先），其余留在信号清单，避免图表边缘裁切
  const perBar = new Map<number, number>()
  const capped = aligned.filter((a) => {
    const n = perBar.get(a.barIndex) || 0
    if (n >= 3) return false
    perBar.set(a.barIndex, n + 1)
    return true
  })
  // 同一根 K 线上多个信号：按「同 bar + 同方向」横向错开（一个字宽约 20）
  const totals = new Map<string, number>()
  for (const a of capped) {
    const k = `${a.barIndex}|${a.sig.kind}`
    totals.set(k, (totals.get(k) || 0) + 1)
  }
  const seen = new Map<string, number>()
  return capped.map(({ sig, barIndex }) => {
    const bar = bars[barIndex]
    const top = sig.kind === 'top'
    const color = top ? C.up : C.dn
    // 报告图内同样只写一个字：顶 / 底
    const label = sig.label_short === '顶' || sig.label_short === '底' ? sig.label_short : top ? '顶' : '底'
    const key = `${barIndex}|${sig.kind}`
    const i = seen.get(key) || 0
    seen.set(key, i + 1)
    const n = totals.get(key) || 1
    const dx = n > 1 ? Math.round((i - (n - 1) / 2) * 22) : 0
    const confirmed = sig.state === 'confirmed'
    return {
      name: label,
      coord: [bar.t, top ? bar.h : bar.l],
      symbol: 'roundRect',
      symbolSize: [20, 18],
      symbolOffset: [dx, top ? -14 : 14],
      itemStyle: confirmed
        ? { color, borderColor: color, borderWidth: 1 }
        : { color: '#fff', borderColor: color, borderWidth: 1.5 },
      label: { formatter: label, color: confirmed ? '#fff' : color, fontSize: 10, fontWeight: 700 },
      sigDetail: reportSignalDetail(sig),
    }
  })
}

function bundleSignals(bundle: any): ReportSignal[] {
  return bundle && Array.isArray(bundle.signals) ? (bundle.signals as ReportSignal[]) : []
}

/** 横轴标签按周期取合适粒度：分钟看时分，日/周看月-日，45日/月/季看年月，年看年份。 */
function periodAxisFormatter(period?: string): (v: string) => string {
  if (period === '1y') return (v: string) => v.slice(0, 4)
  if (period === '45d' || period === '1M' || period === '1q') return (v: string) => v.slice(0, 7)
  if (period && period.endsWith('m')) {
    return (v: string) => (v.length > 10 ? v.slice(11, 16) : v.slice(5))
  }
  return (v: string) => (v.length > 10 ? v.slice(5, 10) : v.slice(5))
}

function buildKlineOption(data: ChartLike, signals: ReportSignal[] = [], selectedPeriod?: string): any {
  const bars = data.bars || []
  const times = bars.map((b) => b.t)
  const closes = bars.map((b) => b.c)
  const macd = data.macd || { dif: [], dea: [], hist: [] }
  const timeSet = new Set(times)

  const candle = bars.map((b) => [b.o, b.c, b.l, b.h])
  const volBars = bars.map((b) => ({
    value: b.v ?? null,
    itemStyle: { color: b.c >= b.o ? C.up : C.dn, opacity: 0.55 },
  }))
  const hist = (macd.hist || []).map((v) => ({
    value: v,
    itemStyle: { color: v >= 0 ? C.up : C.dn },
  }))

  // P1/P2 只留淡虚线，文字全部撤掉；技术细节只进悬浮提示
  const markLines: any[] = []
  const p1 = data.markers?.p1
  const p2 = data.markers?.p2
  if (p1 && timeSet.has(p1.t)) {
    markLines.push({
      xAxis: p1.t,
      lineStyle: { type: 'dashed', color: C.inkF, width: 1, opacity: 0.55 },
      label: { show: false },
    })
  }
  if (p2 && timeSet.has(p2.t)) {
    markLines.push({
      xAxis: p2.t,
      lineStyle: { type: 'dashed', color: C.theme, width: 1, opacity: 0.55 },
      label: { show: false },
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
      lineStyle: { type: 'dotted', color: C.gold, width: 1, opacity: 0.8 },
      label: { formatter: `${name} ${fmt(v)}`, position: 'insideEndTop', fontSize: 9, color: '#8A6D1F' },
    })
  }
  if (num(levels.invalidation) !== null) {
    markLines.push({
      yAxis: levels.invalidation as number,
      lineStyle: { type: 'dotted', color: C.up, width: 1.2 },
      label: { formatter: `失效 ${fmt(levels.invalidation)}`, position: 'insideEndBottom', fontSize: 9, color: C.up },
    })
  }

  // 九转图层：TDST 虚线 / 风险线点线；9、13 用圆形数字，和 MACD 的圆角矩形区分。
  const td = data.td
  markLines.push(...tdReportMarkLines(td))

  // 图内只画当前聚焦周期自己的信号（已确认实心 / 孕育中空心），不混其它周期
  const ownSignals = selectedPeriod ? signals.filter((s) => s.period === selectedPeriod) : signals
  const aligned = alignSignalsToBars(bars, ownSignals)
  const chosen = selectReportSignals(aligned, 8)
  const markPointData = reportMarkPointData(bars, chosen)
  const macdBarIndexes = new Set(chosen.map((a) => a.barIndex))
  const tdPoints = tdReportMarkPointData(bars, td, macdBarIndexes)
  const allMarkPointData = [...markPointData, ...tdPoints]
  const barIndexByTime = new Map(times.map((t, i) => [t, i]))
  const tdByIndex = new Map<number, TdSeriesPoint>()
  if (Array.isArray(td?.series)) {
    for (const s of td!.series!) {
      const idx = barIndexByTime.get(s.t)
      if (idx !== undefined) tdByIndex.set(idx, s)
    }
  }

  const signalsByIndex = new Map<number, ReportSignal[]>()
  for (const a of aligned) {
    const arr = signalsByIndex.get(a.barIndex) || []
    arr.push(a.sig)
    signalsByIndex.set(a.barIndex, arr)
  }
  const tooltipFormatter = (params: any) => {
    const arr = Array.isArray(params) ? params : [params]
    const idx = arr?.[0]?.dataIndex
    const bar = typeof idx === 'number' ? bars[idx] : null
    if (!bar) return ''
    const rows = [`<b>${esc(bar.t)}</b>`, `开 ${fmt(bar.o)} · 高 ${fmt(bar.h)}`, `低 ${fmt(bar.l)} · 收 ${fmt(bar.c)}`]
    if (p1 && p1.t === bar.t) rows.push(`前次钝化点 ${fmt(p1.price)} · DIF ${fmt(p1.dif, 3)}`)
    if (p2 && p2.t === bar.t) rows.push(`后次极值点 ${fmt(p2.price)} · DIF ${fmt(p2.dif, 3)}`)
    for (const s of signalsByIndex.get(idx) || []) {
      rows.push(reportSignalDetail(s))
    }
    const tdp = tdByIndex.get(idx)
    if (tdp) rows.push(tdPointDetail(td?.period || selectedPeriod || '', tdp))
    return rows.join('<br/>')
  }

  return {
    animation: false,
    backgroundColor: 'transparent',
    textStyle: { color: C.inkS, fontSize: 10 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      confine: true,
      textStyle: { fontSize: 11 },
      backgroundColor: 'rgba(255,253,249,.96)',
      borderColor: C.line,
      formatter: tooltipFormatter,
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }], label: { backgroundColor: '#5B5248', fontSize: 10 } },
    grid: [
      { left: 48, right: 64, top: 56, height: '40%' },
      { left: 48, right: 64, top: '64%', height: '15%' },
      { left: 48, right: 64, top: '84%', height: '11%' },
    ],
    xAxis: [
      { type: 'category', data: times, gridIndex: 0, boundaryGap: true, axisLabel: { show: false }, axisLine: { lineStyle: { color: C.line } }, axisTick: { show: false } },
      { type: 'category', data: times, gridIndex: 1, boundaryGap: true, axisLabel: { show: false }, axisLine: { lineStyle: { color: C.line } }, axisTick: { show: false } },
      {
        type: 'category',
        data: times,
        gridIndex: 2,
        boundaryGap: true,
        axisLabel: { fontSize: 9.5, color: C.inkF, hideOverlap: true, formatter: periodAxisFormatter(selectedPeriod) },
        axisLine: { lineStyle: { color: C.line } },
        axisTick: { show: false },
      },
    ],
    yAxis: [
      { gridIndex: 0, scale: true, splitNumber: 3, axisLabel: { fontSize: 9.5, color: C.inkF }, splitLine: { lineStyle: { color: '#EFECE5' } }, axisLine: { show: false }, axisTick: { show: false } },
      { gridIndex: 1, scale: true, splitNumber: 2, axisLabel: { fontSize: 9, color: C.inkF }, splitLine: { lineStyle: { color: '#F2EFE8' } }, axisLine: { show: false }, axisTick: { show: false } },
      { gridIndex: 2, scale: true, splitNumber: 2, axisLabel: { fontSize: 9, color: C.inkF }, splitLine: { show: false }, axisLine: { show: false }, axisTick: { show: false } },
    ],
    dataZoom: [{ type: 'inside', xAxisIndex: [0, 1, 2], start: 0, end: 100, minValueSpan: 20 }],
    series: [
      {
        name: 'K线',
        type: 'candlestick',
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: candle,
        clip: false,
        itemStyle: { color: C.up, color0: C.dn, borderColor: C.up, borderColor0: C.dn },
        markLine: { symbol: ['none', 'none'], silent: true, data: markLines },
        markPoint: allMarkPointData.length
          ? { data: allMarkPointData, tooltip: { formatter: (p: any) => String(p?.data?.sigDetail || '') } }
          : undefined,
      },
      { name: 'MA5', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ma(closes, 5), showSymbol: false, lineStyle: { width: 1, color: '#B06A32' }, itemStyle: { color: '#B06A32' } },
      { name: 'MA10', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ma(closes, 10), showSymbol: false, lineStyle: { width: 1, color: '#3E6B8A' }, itemStyle: { color: '#3E6B8A' } },
      { name: 'MA20', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ma(closes, 20), showSymbol: false, lineStyle: { width: 1, color: '#8A7A63' }, itemStyle: { color: '#8A7A63' } },
      { name: 'MACD柱', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: hist, barWidth: '60%' },
      { name: 'DIF', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: macd.dif || [], showSymbol: false, lineStyle: { width: 1.2, color: '#2B2B2B' }, itemStyle: { color: '#2B2B2B' } },
      { name: 'DEA', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: macd.dea || [], showSymbol: false, lineStyle: { width: 1.2, color: C.gold }, itemStyle: { color: C.gold } },
      { name: '成交量', type: 'bar', xAxisIndex: 2, yAxisIndex: 2, data: volBars, barWidth: '60%' },
    ],
  }
}

function buildRadarOption(itemName: string, dims: RadarDim[]): any {
  return {
    animation: false,
    tooltip: { trigger: 'item', confine: true, textStyle: { fontSize: 11 } },
    radar: {
      indicator: dims.map((d) => ({ name: d.score === null ? `${d.name} —` : `${d.name} ${d.score}`, max: 100 })),
      radius: '64%',
      center: ['50%', '52%'],
      axisName: { fontSize: 11, color: C.inkS },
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
            name: itemName || '—',
            areaStyle: { color: 'rgba(176,106,50,.16)' },
            lineStyle: { color: C.theme, width: 1.6 },
            itemStyle: { color: C.theme },
          },
        ],
      },
    ],
  }
}

// ── 取数辅助 ─────────────────────────────────────────────────────
interface FocusContext {
  hints: any
  scanTime: string
  items: any[]
  focusItem: any | null
  focusCode: string
  focusPeriod: string
  focusInfo: any | null
  fib: any
  invalidation: any
  metrics: Array<{ label: string; value: string; note: string }>
}

function buildContext(data: any): FocusContext {
  const hints = data?.render_hints && typeof data.render_hints === 'object' ? data.render_hints : {}
  const items: any[] = Array.isArray(data?.indices) ? data.indices : []
  const focusCode = typeof hints.focus_code === 'string' ? hints.focus_code : ''
  const focusPeriod = typeof hints.focus_period === 'string' ? hints.focus_period : ''
  const focusItem = items.find((it) => it && it.code === focusCode) || items[0] || null
  const focusInfo = focusItem?.periods?.[focusPeriod] || null
  const fib = focusItem?.confluence?.fibonacci_retracement || {}
  const invalidation = hints.invalidation && typeof hints.invalidation === 'object' ? hints.invalidation : {}
  const rawMetrics: any[] = Array.isArray(hints.metrics) ? hints.metrics : []
  const metrics = DEFAULT_METRIC_LABELS.map((fallback, i) => ({
    label: text(rawMetrics[i]?.label) === '—' ? fallback : String(rawMetrics[i]?.label),
    value: text(rawMetrics[i]?.value),
    note: text(rawMetrics[i]?.note),
  }))
  return { hints, scanTime: text(data?.scan_time), items, focusItem, focusCode, focusPeriod, focusInfo, fib, invalidation, metrics }
}

function focusTitle(ctx: FocusContext): string {
  const name = ctx.focusItem?.name ? String(ctx.focusItem.name) : '聚焦指数'
  const code = ctx.focusItem?.code ? String(ctx.focusItem.code) : ctx.focusCode || '—'
  const period = ctx.focusPeriod ? periodLabel(ctx.focusPeriod) : '—'
  return `${name}（${code}）· ${period}`
}

function invalidationLines(ctx: FocusContext): Array<[string, string]> {
  const inv = ctx.invalidation || {}
  const info = ctx.focusInfo || {}
  return [
    ['失效价（信号）', fmt(inv.price)],
    ['失效 DIF（信号）', fmt(inv.dif, 3)],
    ['本周期失效位', fmt(info.invalidation_price)],
    ['失效条件', text(inv.text)],
    ['升级条件', text(ctx.hints.upgrade_condition)],
  ]
}

// ── Markdown ────────────────────────────────────────────────────
export function buildMacdReportMarkdown(data: any, turnText?: string, bundle?: any): string {
  const ctx = buildContext(data)
  const scanTime = text(data?.scan_time)
  const generated = nowCst()
  const light = LIGHT_STYLE[ctx.hints.signal_light] || null
  const lines: string[] = []

  lines.push(`# 大盘背离诊断${scanTime !== '—' ? ` · ${scanTime}` : ''}`)
  lines.push('')
  lines.push(`> 生成时间：${generated}`)
  lines.push(`> 信号灯：${light ? `${light.icon} ${light.label}` : '—'}`)
  lines.push(`> 一句话结论：${text(ctx.hints.one_liner)}`)
  lines.push(`> 有效期：${text(ctx.hints.expected_duration)}`)
  lines.push('')

  // 一、结论
  lines.push('## 一、结论')
  lines.push('')
  lines.push('| 项目 | 结论 | 说明 |')
  lines.push('| --- | --- | --- |')
  for (const m of ctx.metrics) {
    lines.push(`| ${mdCell(m.label)} | ${mdCell(m.value)} | ${mdCell(m.note)} |`)
  }
  lines.push('')
  lines.push(`**结论条**：${text(ctx.hints.headline)}`)
  lines.push('')

  // 二、矩阵
  lines.push('## 二、六指数 × 六周期 背离矩阵')
  lines.push('')
  lines.push(`| 指数 | ${PERIOD_ORDER.map((p) => PERIOD_LABEL[p]).join(' | ')} |`)
  lines.push(`| --- | ${PERIOD_ORDER.map(() => '---').join(' | ')} |`)
  if (ctx.items.length === 0) {
    lines.push(`| — | ${PERIOD_ORDER.map(() => '—').join(' | ')} |`)
  } else {
    for (const item of ctx.items) {
      const cells = PERIOD_ORDER.map((p) => STATUS_SHORT[item?.periods?.[p]?.status] || '—')
      lines.push(`| ${mdCell(item?.name)}（${mdCell(item?.code)}） | ${cells.join(' | ')} |`)
    }
  }
  lines.push('')
  lines.push('图例：🟢确认 · 🟡孕育 · 🔴顶背离 · ⚪正常 · —')
  lines.push('')

  // 三、聚焦指数
  lines.push(`## 三、聚焦指数：${focusTitle(ctx)}`)
  lines.push('')
  lines.push('| 项目 | 数值 |')
  lines.push('| --- | --- |')
  const info = ctx.focusInfo || {}
  lines.push(`| P1 时间 | ${mdCell(info.p1_time)} |`)
  lines.push(`| P1 点位 | ${fmt(info.p1_price)} |`)
  lines.push(`| P1 DIF | ${fmt(info.p1_dif, 3)} |`)
  lines.push(`| P2 时间 | ${mdCell(info.p2_time)} |`)
  lines.push(`| P2 点位 | ${fmt(info.p2_price)} |`)
  lines.push(`| P2 DIF | ${fmt(info.p2_dif, 3)} |`)
  lines.push(`| 0.382 | ${fmt(ctx.fib.fib_0382)} |`)
  lines.push(`| 0.5 | ${fmt(ctx.fib.fib_0500)} |`)
  lines.push(`| 0.618 | ${fmt(ctx.fib.fib_0618)} |`)
  const nearest =
    text(ctx.fib.nearest_level_name) === '—'
      ? '—'
      : `${text(ctx.fib.nearest_level_name)} ${fmt(ctx.fib.nearest_level_price)}（偏离 ${pct(ctx.fib.deviation_pct)}）`
  lines.push(`| 最近黄金分割位 | ${mdCell(nearest)} |`)
  for (const [k, v] of invalidationLines(ctx)) lines.push(`| ${k} | ${mdCell(v)} |`)
  lines.push(`| 有效期 | ${mdCell(ctx.hints.expected_duration)} |`)
  lines.push('')

  // 四、信号清单（周顶 / 日底 / 60分顶…）
  lines.push('## 四、信号清单')
  lines.push('')
  const signList = bundleSignals(bundle)
  if (!bundle) {
    lines.push('> 跨周期信号暂未返回（多周期包接口未返回数据）。')
  } else if (!signList.length) {
    lines.push('> 当前无确认背离，继续观察。')
  } else {
    lines.push('| 周期 | 标签 | 状态 | 时间 | 价位 |')
    lines.push('| --- | --- | --- | --- | --- |')
    for (const s of signList) {
      lines.push(
        `| ${mdCell(periodLabel(s.period))} | ${mdCell(s.tag)} | ${s.state === 'confirmed' ? '已确认' : '孕育中'} | ${mdCell(s.t)} | ${fmt(s.price)} |`,
      )
    }
  }
  lines.push('')

  // 五、九转清单（TD 序列 v1-cn）
  lines.push('## 五、九转清单')
  lines.push('')
  const tdRows = tdReportRows(bundle)
  if (!bundle) {
    lines.push('> 九转数据暂未返回（多周期包接口未返回数据）。')
  } else if (!tdRows.length) {
    lines.push('> 六个核心周期当前没有已完成的九转结构。')
  } else {
    lines.push('| 周期 | 方向 | 阶段 | 完美 | TDST | Risk | 状态 | 时间 |')
    lines.push('| --- | --- | --- | --- | --- | --- | --- | --- |')
    for (const r of tdRows) {
      lines.push(
        `| ${mdCell(r.period)} | ${mdCell(r.direction)} | ${mdCell(r.phase)} | ${mdCell(r.perfected)} | ${mdCell(r.tdst)} | ${mdCell(r.risk)} | ${mdCell(r.status)} | ${mdCell(r.time)} |`,
      )
    }
    lines.push('')
    lines.push('> 规则版本 v1-cn：Setup 9 只是预警，Countdown 13 是更重的衰竭信号；TDST / 风险线被收盘反向突破即失效。九转不构成买卖建议，也不提供胜率或概率。')
  }
  lines.push('')

  // 六、各指数摘要
  lines.push('## 六、各指数摘要')
  lines.push('')
  lines.push('| 指数 | 点位 | 涨跌幅 | 预警等级 | 齿轮诊断 | 有效期 |')
  lines.push('| --- | --- | --- | --- | --- | --- |')
  if (ctx.items.length === 0) {
    lines.push('| — | — | — | — | — | — |')
  } else {
    for (const item of ctx.items) {
      lines.push(
        `| ${mdCell(item?.name)}（${mdCell(item?.code)}） | ${fmt(item?.latest_price)} | ${pct(item?.change_pct)} | ${mdCell(item?.alert_level)} | ${mdCell(gearDiagnosis(item))} | ${mdCell(item?.expected_duration)} |`,
      )
    }
  }
  lines.push('')

  // 七、模型结论
  const turn = typeof turnText === 'string' ? turnText.trim() : ''
  if (turn) {
    lines.push('## 七、模型结论')
    lines.push('')
    lines.push(turn)
    lines.push('')
  }

  // 说明
  lines.push('## 说明')
  lines.push('')
  lines.push('- K线/MACD、雷达、齿轮链图请打开在线报告或导出 PDF 查看。')
  lines.push('- 本报告全部数字来自本次扫描与同源 K 线接口；取不到的字段以 `—` 表示，未做任何补值。')
  lines.push('- 免责声明：仅供技术结构复盘，不构成投资建议。')
  lines.push('')

  return lines.join('\n')
}

// ── HTML ────────────────────────────────────────────────────────
function hKv(k: string, v: string): string {
  return `<div class="kv"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`
}

function hSection(title: string, body: string, extraClass = ''): string {
  return `<h2 class="${extraClass}">${esc(title)}</h2>${body}`
}

function gearSegments(ctx: FocusContext): string {
  const item = ctx.focusItem
  if (!item) {
    return '<div class="chart-empty"><div class="ce-title">齿轮数据暂缺 —</div><div class="ce-note">本次扫描未返回指数周期数据。</div></div>'
  }
  const gear = deriveGear(item)
  const segs: string[] = []
  PERIOD_ORDER.forEach((p, idx) => {
    const status = item?.periods?.[p]?.status || ''
    const confirmed = gear.confirmed.has(p)
    const brewing = gear.brewing.has(p)
    let cls = ''
    let mark = '○'
    let label = '未触发'
    if (confirmed) {
      cls = status.startsWith('BEARISH') ? 'confirmed bear' : 'confirmed bull'
      mark = '✓'
      label = '确认'
    } else if (brewing) {
      cls = 'brewing'
      mark = '◐'
      label = '孕育'
    }
    segs.push(
      `<div class="gear-seg ${cls}"><div class="p">${esc(PERIOD_SHORT[p])}</div><div class="m">${mark}</div><div class="t">${label}</div></div>`,
    )
    if (idx < PERIOD_ORDER.length - 1) segs.push('<span class="gear-arrow">›</span>')
  })
  return `<div class="gear">${segs.join('')}</div>`
}

function signalSection(ctx: FocusContext): string {
  const light = LIGHT_STYLE[ctx.hints.signal_light]
  const cls = light ? light.cls : 'yellow'
  const pill = light ? `${light.icon} ${light.label}` : '—'
  return `<section class="signal ${cls}">
  <div class="signal-top"><span class="pill">${esc(pill)}</span><span class="headline">${hText(ctx.hints.headline)}</span></div>
  <p class="one-liner">${hText(ctx.hints.one_liner)}</p>
  <div class="signal-meta"><span>有效期：${hText(ctx.hints.expected_duration)}</span><span>扫描时间：${esc(ctx.scanTime)}</span></div>
</section>`
}

function cardSection(ctx: FocusContext): string {
  const cards = ctx.metrics
    .map(
      (m) => `<div class="card"><div class="l">${esc(m.label)}</div><div class="v">${esc(m.value)}</div><div class="n">${esc(m.note)}</div></div>`,
    )
    .join('')
  return `<div class="cards">${cards}</div>`
}

function matrixSection(ctx: FocusContext): string {
  const head = `<tr><th>指数</th>${PERIOD_ORDER.map((p) => `<th class="c">${esc(PERIOD_LABEL[p])}</th>`).join('')}</tr>`
  const rows = ctx.items.length
    ? ctx.items
        .map((item) => {
          const cells = PERIOD_ORDER.map((p) => {
            const short = STATUS_SHORT[item?.periods?.[p]?.status] || '—'
            return `<td class="c">${esc(short)}</td>`
          }).join('')
          return `<tr><td>${hText(item?.name)}<span class="sub">${hText(item?.code)}</span></td>${cells}</tr>`
        })
        .join('')
    : `<tr><td>—</td>${PERIOD_ORDER.map(() => '<td class="c">—</td>').join('')}</tr>`
  return `<div class="table-scroll"><table class="matrix"><thead>${head}</thead><tbody>${rows}</tbody></table></div>
<div class="legend">🟢确认 · 🟡孕育 · 🔴顶背离 · ⚪正常 · — 无数据</div>`
}

function focusSection(ctx: FocusContext): string {
  const info = ctx.focusInfo || {}
  const left = [
    hKv('P1 时间', text(info.p1_time)),
    hKv('P1 点位', fmt(info.p1_price)),
    hKv('P1 DIF', fmt(info.p1_dif, 3)),
    hKv('P2 时间', text(info.p2_time)),
    hKv('P2 点位', fmt(info.p2_price)),
    hKv('P2 DIF', fmt(info.p2_dif, 3)),
  ].join('')
  const fib = [
    hKv('0.382', fmt(ctx.fib.fib_0382)),
    hKv('0.5', fmt(ctx.fib.fib_0500)),
    hKv('0.618', fmt(ctx.fib.fib_0618)),
    hKv('最近黄金分割位', `${text(ctx.fib.nearest_level_name)} ${fmt(ctx.fib.nearest_level_price)}（偏离 ${pct(ctx.fib.deviation_pct)}）`),
    hKv('波段高 / 低', `${fmt(ctx.fib.swing_high)} / ${fmt(ctx.fib.swing_low)}`),
  ].join('')
  const inv = invalidationLines(ctx).map(([k, v]) => hKv(k, v)).join('')
  return `<div class="focus-grid">
  <div class="focus-card"><div class="fc-title">背离点</div>${left}</div>
  <div class="focus-card"><div class="fc-title">黄金分割</div>${fib}</div>
  <div class="focus-card wide"><div class="fc-title">失效位与升级条件</div>${inv}</div>
</div>`
}

function klineSection(chart: any, signals: ReportSignal[] = []): string {
  if (!chartUsable(chart)) {
    return `<div class="chart-card"><div class="chart-empty"><div class="ce-title">图表数据暂未返回 —</div><div class="ce-note">${esc(chartReason(chart))}</div></div></div>`
  }
  const title = `${text(chart.name)} ${text(chart.period_label || periodLabel(chart.period || ''))} K线 + MACD`
  const note = chart.source ? `数据源：${esc(chart.source)}` : ''
  // 图内只标聚焦周期；统计也按同一口径，避免把其它周期的信号算进来
  const own = chart.period ? signals.filter((s) => s.period === chart.period) : signals
  const marked = own.filter((s) => s.state === 'confirmed').length
  const signalNote = chart.signal_note ? `<div class="chart-note" style="color:#4B423A">${esc(chart.signal_note)}</div>` : ''
  const tdNote = chart.td && chart.td.status === 'ok'
    ? ` · <span class="lg-td">圆形数字=九转计数</span>（9/13 为关键节点，蓝圈买入、紫圈卖出；虚线 TDST、点线风险线）`
    : ''
  return `<div class="chart-card"><div class="chart-title">${esc(title)}</div>${signalNote}
<div class="legend"><span class="lg-up">红标「顶」=顶背离（风险）</span> · <span class="lg-dn">绿标「底」=底背离（机会）</span> · 空心=孕育中 · 实心=已确认${marked ? ` · 本图已标 ${marked} 个确认信号` : ''}${tdNote}</div>
<div id="kline" class="chart"></div><div class="chart-note">蜡烛（红涨绿跌）+ MA5/10/20 · 中段 DIF/DEA/红绿柱 · 下段成交量；图内只标当前周期，顶/底两个字来自后端背离判定，九转 9/13 来自 TD 序列 v1-cn，悬浮查看周期、状态、点位与计数。${note}</div></div>`
}

function signalListSection(bundle: any): string {
  const signals: ReportSignal[] = bundleSignals(bundle)
  if (!bundle) {
    return `<div class="chart-empty" style="height:auto;padding:16px"><div class="ce-title">跨周期信号暂未返回</div><div class="ce-note">多周期包接口未返回数据；本报告 K 线仍为单周期接口结果。</div></div>`
  }
  if (!signals.length) {
    return `<div class="chart-empty" style="height:auto;padding:16px"><div class="ce-title">当前无确认背离，继续观察</div><div class="ce-note">核心周期均未产出顶/底背离信号。</div></div>`
  }
  const rows = signals
    .map(
      (s) => `<tr><td>${esc(periodLabel(s.period))}</td><td class="c"><span class="sig-tag ${s.kind === 'top' ? 'sig-top' : 'sig-bottom'}${s.state === 'confirmed' ? '' : ' sig-brew'}">${esc(s.tag)}</span></td><td class="c">${s.state === 'confirmed' ? '已确认' : '孕育中'}</td><td>${esc(text(s.t))}</td><td>${esc(fmt(s.price))}</td></tr>`,
    )
    .join('')
  return `<div class="table-scroll"><table class="summary"><thead><tr><th>周期</th><th class="c">标签</th><th class="c">状态</th><th>时间</th><th>价位</th></tr></thead><tbody>${rows}</tbody></table></div>`
}

function tdListSection(bundle: any): string {
  if (!bundle) {
    return `<div class="chart-empty" style="height:auto;padding:16px"><div class="ce-title">九转数据暂未返回</div><div class="ce-note">多周期包接口未返回数据；本报告 K 线仍为单周期接口结果。</div></div>`
  }
  const rows = tdReportRows(bundle)
  if (!rows.length) {
    return `<div class="chart-empty" style="height:auto;padding:16px"><div class="ce-title">六个核心周期当前没有已完成的九转结构</div><div class="ce-note">Setup 9 / Countdown 13 均未形成，时间维度暂无信号。</div></div>`
  }
  const body = rows
    .map(
      (r) => `<tr><td>${esc(r.period)}</td><td class="c">${esc(r.direction)}</td><td class="c">${esc(r.phase)}</td><td class="c">${esc(r.perfected)}</td><td>${esc(r.tdst)}</td><td>${esc(r.risk)}</td><td>${esc(r.status)}</td><td>${esc(r.time)}</td></tr>`,
    )
    .join('')
  return `<div class="table-scroll"><table class="summary"><thead><tr><th>周期</th><th class="c">方向</th><th class="c">阶段</th><th class="c">完美</th><th>TDST</th><th>Risk</th><th>状态</th><th>时间</th></tr></thead><tbody>${body}</tbody></table></div>
<div class="legend">规则版本 v1-cn：Setup 9 只是预警，Countdown 13 是更重的衰竭信号；TDST / 风险线被收盘反向突破即失效。九转不构成买卖建议，也不提供胜率或概率。</div>`
}

function radarSection(ctx: FocusContext, dims: RadarDim[]): string {
  const validCount = dims.filter((d) => d.score !== null).length
  const notes = dims
    .map((d) => `<span class="radar-note">${esc(d.name)}：${d.score === null ? '—' : d.score} · ${esc(d.note)}</span>`)
    .join('')
  const chartHtml =
    validCount < 2
      ? `<div class="chart-empty"><div class="ce-title">四维数据不足，雷达图暂不绘制 —</div><div class="ce-note">缺数据的维度以“—”标注，不补分。</div></div>`
      : `<div id="radar" class="chart chart-radar"></div>`
  return `<div class="chart-card"><div class="chart-title">${hText(ctx.focusItem?.name)} 四维共振雷达</div>${chartHtml}<div class="radar-notes">${notes}</div></div>`
}

function summarySection(ctx: FocusContext): string {
  const head = '<tr><th>指数</th><th>点位</th><th>涨跌幅</th><th>预警等级</th><th>齿轮诊断</th><th>有效期</th></tr>'
  const rows = ctx.items.length
    ? ctx.items
        .map(
          (item) => `<tr><td>${hText(item?.name)}<span class="sub">${hText(item?.code)}</span></td><td>${esc(fmt(item?.latest_price))}</td><td>${esc(pct(item?.change_pct))}</td><td>${hText(item?.alert_level)}</td><td>${esc(gearDiagnosis(item))}</td><td>${hText(item?.expected_duration)}</td></tr>`,
        )
        .join('')
    : '<tr><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td></tr>'
  return `<div class="table-scroll"><table class="summary"><thead>${head}</thead><tbody>${rows}</tbody></table></div>`
}

const HTML_CSS = `
:root{--theme:${C.theme};--copper2:${C.copper2};--up:${C.up};--dn:${C.dn};--ink:${C.ink};--ink-s:${C.inkS};--ink-f:${C.inkF};--line:${C.line};--paper:${C.paper};--paper2:${C.paper2};--paper3:${C.paper3};--bg:${C.bg};--success:${C.success};--warn:${C.warn}}
*{box-sizing:border-box;margin:0;padding:0}
html,body{background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;font-size:14px;line-height:1.6;-webkit-font-smoothing:antialiased}
.wrap{max-width:1100px;margin:0 auto;padding:26px 30px 52px}
.report-head{border-bottom:2px solid var(--theme);padding-bottom:14px;margin-bottom:18px}
.brand{font-size:11px;letter-spacing:.18em;color:var(--theme);font-weight:700}
h1{font-family:"Songti SC","Source Han Serif SC",Georgia,serif;font-size:25px;font-weight:700;margin-top:6px;line-height:1.35}
.meta{display:flex;gap:18px;flex-wrap:wrap;font-size:11.5px;color:var(--ink-f);margin-top:8px}
.signal{border:1px solid var(--line);border-radius:14px;padding:15px 17px;margin-bottom:16px}
.signal.green{background:#EEF5F1;border-color:#BFD8C8}
.signal.red{background:#FBEDEA;border-color:#E6C0BA}
.signal.yellow{background:#F8EEE6;border-color:#E8CDB6}
.signal-top{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.pill{font-size:11.5px;font-weight:700;color:var(--theme);white-space:nowrap}
.headline{font-size:17px;font-weight:700;line-height:1.45}
.one-liner{font-size:13px;color:var(--ink-s);margin-top:8px}
.signal-meta{display:flex;gap:16px;flex-wrap:wrap;font-size:11px;color:var(--ink-f);margin-top:8px}
.cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px 14px;min-width:0}
.card .l{font-size:11px;color:var(--ink-f)}
.card .v{font-size:18px;font-weight:700;margin-top:4px;color:var(--ink);overflow-wrap:anywhere}
.card .n{font-size:10.5px;color:var(--success);margin-top:4px;overflow-wrap:anywhere}
h2{font-family:"Songti SC","Source Han Serif SC",Georgia,serif;font-size:17px;font-weight:700;margin:28px 0 12px;padding-left:10px;border-left:4px solid var(--theme);line-height:1.4}
.table-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
table{width:100%;border-collapse:collapse;background:#fff;font-size:12.5px}
th,td{border:1px solid var(--line);padding:7px 8px;text-align:left;vertical-align:top}
th{background:var(--paper3);font-weight:600;color:var(--ink-s);white-space:nowrap}
td.c,th.c{text-align:center;white-space:nowrap}
td .sub{display:block;font-size:10px;color:var(--ink-f);font-weight:400}
.legend{font-size:11px;color:var(--ink-f);margin-top:6px;line-height:1.7}
.lg-up{color:var(--up);font-weight:600}
.lg-dn{color:var(--dn);font-weight:600}
.lg-td{color:${TD_BUY};font-weight:600}
.sig-tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11px;font-weight:700;color:#fff;white-space:nowrap}
.sig-top{background:var(--up)}
.sig-bottom{background:var(--dn)}
.sig-brew{background:transparent;border:1px dashed currentColor}
.sig-top.sig-brew{color:var(--up)}
.sig-bottom.sig-brew{color:var(--dn)}
.focus-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.focus-card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px 14px;min-width:0}
.focus-card.wide{grid-column:1 / -1}
.fc-title{font-size:12px;font-weight:700;color:var(--theme);margin-bottom:6px}
.kv{display:flex;justify-content:space-between;gap:14px;padding:5px 0;border-bottom:1px dashed #EFE8DC;font-size:12.5px}
.kv:last-child{border-bottom:none}
.kv .k{color:var(--ink-f);flex:0 0 auto}
.kv .v{font-weight:600;text-align:right;overflow-wrap:anywhere}
.chart-card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.chart-title{font-size:12.5px;font-weight:600;color:var(--ink-s);margin-bottom:8px}
.chart{width:100%;height:380px}
.chart-radar{height:300px}
.chart-note{font-size:10.5px;color:var(--ink-f);line-height:1.65;margin-top:6px}
.radar-notes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 14px;margin-top:6px}
.radar-note{font-size:10.5px;color:var(--ink-s);overflow-wrap:anywhere}
.chart-empty{height:180px;display:flex;flex-direction:column;align-items:center;justify-content:center;background:#F2F1EE;border:1px dashed var(--line);border-radius:10px;color:var(--ink-f);text-align:center;padding:14px}
.chart-empty .ce-title{font-size:13px;font-weight:600;color:var(--ink-s)}
.chart-empty .ce-note{font-size:11px;margin-top:6px}
.gear{display:flex;align-items:center;gap:4px;overflow-x:auto;background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px}
.gear-seg{flex:1 1 0;min-width:64px;border-radius:10px;border:1px solid var(--line);padding:8px 6px;text-align:center;background:#F5F3EE;color:var(--ink-f)}
.gear-seg .p{font-size:11px;font-weight:600}
.gear-seg .m{font-size:15px;margin-top:2px;line-height:1.2}
.gear-seg .t{font-size:10px;margin-top:1px}
.gear-seg.confirmed.bull{background:#EAF3EB;color:var(--dn);border-color:#BFD8BF}
.gear-seg.confirmed.bear{background:#FBEDEA;color:var(--up);border-color:#E6C0BA}
.gear-seg.brewing{background:#F8EEE6;color:var(--warn);border-color:#E8CDB6}
.gear-arrow{color:var(--line);font-size:12px;flex:0 0 auto}
.turn{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 16px;font-size:13px;color:var(--ink-s);line-height:1.8;white-space:pre-wrap;overflow-wrap:anywhere}
.note{background:#FFF8EC;border-left:3px solid var(--copper2);border-radius:4px;padding:8px 12px;font-size:12px;color:var(--ink-s);margin-top:10px}
.foot{margin-top:34px;padding-top:14px;border-top:1px dashed var(--line);font-size:11px;color:var(--ink-f);line-height:1.85}
.foot p+p{margin-top:3px}
@media (max-width:720px){
  .wrap{padding:16px 14px 36px}
  .cards{grid-template-columns:1fr}
  .focus-grid{grid-template-columns:1fr}
  .radar-notes{grid-template-columns:1fr}
  h1{font-size:21px}
  .chart{height:300px}
}
@media print{
  @page{size:A4;margin:14mm 12mm}
  html,body{background:#fff !important}
  .wrap{max-width:100%;padding:0}
  .no-print{display:none !important}
  .signal,.card,.focus-card,.chart-card,.gear,.turn,.chart-empty{break-inside:avoid;page-break-inside:avoid}
  h2{break-after:avoid;page-break-after:avoid}
  tr,td,th{break-inside:avoid;page-break-inside:avoid}
  .table-scroll{overflow:visible}
  .chart{height:340px}
  .chart-radar{height:280px}
  .foot{break-before:avoid;page-break-before:avoid}
}
`

export function buildMacdReportHtml(data: any, chart: any | null, turnText?: string, bundle?: any): string {
  const ctx = buildContext(data)
  const scanTime = text(data?.scan_time)
  const generated = nowCst()
  const light = LIGHT_STYLE[ctx.hints.signal_light]
  const usable = chartUsable(chart)
  const reportSignals = bundleSignals(bundle)
  const klineOption = usable ? buildKlineOption(chart, reportSignals, ctx.focusPeriod) : null

  const dims = deriveRadar(ctx.focusItem)
  const radarValid = dims.filter((d) => d.score !== null).length >= 2
  const radarOption = radarValid ? buildRadarOption(ctx.focusItem?.name || '—', dims) : null

  const title = `大盘背离诊断${scanTime !== '—' ? ` · ${scanTime}` : ''}`
  const turn = typeof turnText === 'string' ? turnText.trim() : ''

  const parts: string[] = []
  parts.push(`<header class="report-head">
  <div class="brand">猎鹿人 · HUNTER</div>
  <h1>${esc(title)}</h1>
  <div class="meta"><span>扫描时间：${esc(scanTime)}</span><span>生成时间：${esc(generated)}</span><span>数据源：真实指数 K 线</span></div>
</header>`)
  parts.push(signalSection(ctx))
  parts.push(cardSection(ctx))
  parts.push(hSection('六指数 × 六周期 背离矩阵', matrixSection(ctx)))
  parts.push(hSection(`聚焦指数 · ${focusTitle(ctx)}`, focusSection(ctx)))
  parts.push(hSection('K线 / MACD 主图', klineSection(chart, reportSignals)))
  parts.push(hSection('跨周期信号清单', signalListSection(bundle)))
  parts.push(hSection('九转清单（TD 序列 v1-cn）', tdListSection(bundle)))
  parts.push(hSection('四维共振雷达', radarSection(ctx, dims)))
  parts.push(hSection('齿轮传导链', gearSegments(ctx)))
  parts.push(hSection('各指数摘要', summarySection(ctx)))
  if (turn) parts.push(hSection('模型结论', `<div class="turn">${esc(turn)}</div>`))
  parts.push(`<footer class="foot">
  <p>K线/MACD、雷达、齿轮链图已内嵌于本报告；导出 PDF 请使用浏览器打印（A4）。</p>
  <p>扫描时间 ${esc(scanTime)} · 信号灯 ${esc(light ? light.label : '—')} · 有效期 ${esc(text(ctx.hints.expected_duration))}</p>
  <p>免责声明：仅供技术结构复盘，不构成投资建议。所有数字来自本次扫描与同源 K 线接口，取不到的字段以“—”表示，未做补值。</p>
</footer>`)

  const scriptBody = `
(function () {
  var klineOption = ${klineOption ? safeJson(klineOption) : 'null'};
  var radarOption = ${radarOption ? safeJson(radarOption) : 'null'};
  var charts = [];

  function reportHeight() {
    var h = Math.max(
      document.documentElement.scrollHeight,
      document.body.scrollHeight,
      document.documentElement.offsetHeight,
      document.body.offsetHeight
    );
    try { window.parent.postMessage({ type: 'hunter-artifact-height', height: h }, '*'); } catch (e) {}
  }

  function showChartError(el) {
    if (!el) return;
    el.innerHTML = '<div class="chart-empty"><div class="ce-title">图表库未能加载 —</div><div class="ce-note">ECharts CDN 不可达，本次未绘制图表。</div></div>';
    el.style.height = 'auto';
  }

  function initChart(id, option) {
    var el = document.getElementById(id);
    if (!el || !option) return null;
    if (typeof echarts === 'undefined') { showChartError(el); return null; }
    try {
      var c = echarts.init(el);
      c.setOption(option);
      return c;
    } catch (e) {
      showChartError(el);
      return null;
    }
  }

  function boot() {
    var k = initChart('kline', klineOption);
    if (k) charts.push(k);
    var r = initChart('radar', radarOption);
    if (r) charts.push(r);
    reportHeight();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }

  window.addEventListener('load', function () { reportHeight(); setTimeout(reportHeight, 200); });
  window.addEventListener('resize', function () {
    for (var i = 0; i < charts.length; i++) { try { charts[i].resize(); } catch (e) {} }
    reportHeight();
  });
  [16, 100, 300, 600, 1000, 1500, 2500, 4000].forEach(function (d) { setTimeout(reportHeight, d); });
})();
`

  return `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>${esc(title)}</title>
<style>${HTML_CSS}</style>
</head>
<body>
<div class="wrap">
${parts.join('\n')}
</div>
<!-- ECharts 加载链 · jsdelivr 在境内常被 RST(ERR_CONNECTION_RESET):国内 npm 镜像优先 → jsdelivr 兜底 -->
<script src="https://registry.npmmirror.com/echarts/5.5.1/files/dist/echarts.min.js"></script>
<script>window.echarts || document.write('<script src="https://cdn.jsdelivr.net/npm/echarts@5.5.1/dist/echarts.min.js"><\\/script>')</script>
<script>${scriptBody}</script>
</body>
</html>`
}
