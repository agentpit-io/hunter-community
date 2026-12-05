/** /api/usage/* 与 /api/setup/* 的调用层（模型与用量页）。 */

function token(): string {
  try { return localStorage.getItem('hunter_token') || '' } catch { return '' }
}

function authHeaders(): Record<string, string> {
  const t = token()
  return t ? { Authorization: `Bearer ${t}` } : {}
}

export interface Fx {
  usd_cny: number
  as_of: string
  source: string
  note?: string
}

export interface Totals {
  requests: number
  prompt_tokens: number
  completion_tokens: number
  cached_tokens: number
  estimated_requests: number
  unknown_price_requests: number
  cost_usd: number | null
  cost_cny: number | null
}

export interface Summary extends Totals {
  range: string
  estimated_ratio: number
  fx: Fx
  scope: string
  notes: string[]
}

export interface DailyPoint extends Totals {
  date: string
  estimated_ratio: number
}

export interface Daily {
  days: number
  fx: Fx
  series: DailyPoint[]
  notes: string[]
}

export interface ModelRow extends Totals {
  model: string
  priced: boolean
  estimated_ratio: number
  price?: { input: number; output: number; currency: string; source: string }
}

export interface ModelsResp {
  range: string
  fx: Fx
  models: ModelRow[]
  notes: string[]
}

export interface TaskRow extends Totals {
  task_id: string
  session_id: string
  title: string
  archived: boolean
  sessions_count: number
  wall_duration_ms: number
  model_duration_ms: number
  first_seen: string
  last_active: string
  estimated_ratio: number
}

export interface TasksResp {
  range: string
  tasks: TaskRow[]
  fx: Fx
  definition: string
  notes: string[]
}

export interface SessionEvent {
  ts: string
  source: string
  provider: string
  model: string
  prompt_tokens: number
  completion_tokens: number
  cached_tokens: number
  reasoning_tokens: number
  duration_ms: number
  status: string
  estimated: boolean
  request_id: string | null
  cost_usd: number | null
  cost_cny: number | null
  price_known: boolean
  meta: Record<string, unknown>
}

export interface SessionEventsResp {
  session_id: string
  events: SessionEvent[]
  fx: Fx
  notes: string[]
}

export interface PriceRow {
  input_per_1m: number | null
  output_per_1m: number | null
  currency?: string
  source_url?: string | null
  checked_at?: string | null
  note?: string | string[]
}

export interface PricesResp {
  currency: string
  unit: string
  checked_at: string
  checked_by: string
  models: Record<string, PriceRow>
  fx: Fx
  user_prices: Record<string, { input: number; output: number; currency: string }>
  notes: string[]
}

async function get<T>(path: string): Promise<T> {
  let r: Response
  try {
    r = await fetch(path, { headers: { Accept: 'application/json', ...authHeaders() }, cache: 'no-store' })
  } catch (e) {
    throw new Error(`请求没发出去：${String(e)}`)
  }
  const data = await r.json().catch(() => null)
  if (!r.ok) {
    const d = (data as any)?.detail
    const msg = typeof d === 'string' ? d : (d?.message || `请求失败（HTTP ${r.status}）`)
    throw new Error(msg)
  }
  return data as T
}

export const getSummary = (range: string) => get<Summary>(`/api/usage/summary?range=${range}`)
export const getDaily = (days: number) => get<Daily>(`/api/usage/daily?days=${days}`)
export const getModels = (range: string) => get<ModelsResp>(`/api/usage/models?range=${range}`)
export const getTasks = (range: string) => get<TasksResp>(`/api/usage/tasks?range=${range}`)
export const getSessionEvents = (sid: string) =>
  get<SessionEventsResp>(`/api/usage/session/${encodeURIComponent(sid)}`)
export const getPrices = () => get<PricesResp>('/api/usage/prices')

export async function saveUserPrices(
  models: Record<string, { input_per_1m: number | null; output_per_1m: number | null; currency: string }>,
): Promise<{ ok: true; user_prices: PricesResp['user_prices'] }> {
  let r: Response
  try {
    r = await fetch('/api/usage/prices', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ models }),
      cache: 'no-store',
    })
  } catch (e) {
    throw new Error(`请求没发出去：${String(e)}`)
  }
  const data = await r.json().catch(() => null)
  if (!r.ok) {
    const d = (data as any)?.detail
    throw new Error(typeof d === 'string' ? d : (d?.message || `保存失败（HTTP ${r.status}）`))
  }
  return data
}

// ── 展示格式 ──────────────────────────────────────────────────────

/** 金额：没有单价（null）显示「—」，不是 0。 */
export function money(v: number | null | undefined, symbol: '¥' | '$'): string {
  if (v === null || v === undefined) return '—'
  const abs = Math.abs(v)
  const digits = abs >= 100 ? 2 : abs >= 1 ? 2 : 4
  return `${symbol}${v.toFixed(digits)}`
}

export function tokens(n: number | null | undefined): string {
  const v = Number(n || 0)
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(2)}M`
  if (v >= 1_000) return `${(v / 1_000).toFixed(1)}K`
  return String(v)
}

export function percent(v: number | null | undefined): string {
  return `${((Number(v) || 0) * 100).toFixed(1)}%`
}

export function duration(ms: number | null | undefined): string {
  const v = Math.max(Number(ms) || 0, 0)
  if (v < 1000) return `${v}ms`
  if (v < 60_000) return `${(v / 1000).toFixed(1)}s`
  const m = Math.floor(v / 60_000)
  const s = Math.round((v % 60_000) / 1000)
  return `${m}m${s}s`
}

export function shTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })
}
