'use client'
// 用量与费用页签 · 今日概览 / 7·30 天趋势 / 模型明细 / 一级任务（P0 = 会话）/ 会话明细。
//
// 口径与后端一致：金额按「逐条 token × 当时单价」求和后折算人民币；
// 没有单价的请求只出 token，金额一律显示「—」，绝不显示 0。

import { useEffect, useMemo, useState } from 'react'
import ReactECharts from 'echarts-for-react'
import { Loader2, AlertTriangle, ChevronRight, ArrowLeft, Info } from 'lucide-react'
import { HUNTER } from '../../lib/hunter-theme'
import {
  getSummary, getDaily, getModels, getTasks, getSessionEvents,
  money, tokens, percent, duration, shTime,
  type Summary, type Daily, type ModelsResp, type TasksResp, type SessionEventsResp, type TaskRow,
} from '../lib/usageClient'

const RANGES = [
  { key: 'today', label: '今日' },
  { key: '7d', label: '近 7 天' },
  { key: '30d', label: '近 30 天' },
]

export default function UsagePanel() {
  const [range, setRange] = useState('today')
  const [days, setDays] = useState(7)
  const [summary, setSummary] = useState<Summary | null>(null)
  const [daily, setDaily] = useState<Daily | null>(null)
  const [models, setModels] = useState<ModelsResp | null>(null)
  const [tasks, setTasks] = useState<TasksResp | null>(null)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [selected, setSelected] = useState<TaskRow | null>(null)
  const [events, setEvents] = useState<SessionEventsResp | null>(null)
  const [eventsLoading, setEventsLoading] = useState(false)

  useEffect(() => {
    let alive = true
    setLoading(true); setErr('')
    Promise.all([getSummary(range), getModels(range), getTasks(range)])
      .then(([s, m, t]) => {
        if (!alive) return
        setSummary(s); setModels(m); setTasks(t)
      })
      .catch((e) => { if (alive) setErr(e?.message || String(e)) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [range])

  useEffect(() => {
    let alive = true
    getDaily(days)
      .then((d) => { if (alive) setDaily(d) })
      .catch((e) => { if (alive) setErr(e?.message || String(e)) })
    return () => { alive = false }
  }, [days])

  const openSession = async (t: TaskRow) => {
    setSelected(t); setEvents(null); setEventsLoading(true); setErr('')
    try {
      setEvents(await getSessionEvents(t.session_id))
    } catch (e: any) {
      setErr(e?.message || String(e))
    } finally {
      setEventsLoading(false)
    }
  }

  const chartOption = useMemo(() => {
    const series = daily?.series || []
    return {
      animation: false,
      color: [HUNTER.THEME, HUNTER.DN],
      grid: { left: 52, right: 58, top: 38, bottom: 30 },
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#fff',
        borderColor: HUNTER.LINE,
        textStyle: { color: HUNTER.INK, fontSize: 12 },
        formatter: (ps: any[]) => {
          const i = ps?.[0]?.dataIndex ?? 0
          const p = series[i]
          if (!p) return ''
          return [
            `<b>${p.date}</b>`,
            `请求 ${p.requests} 条`,
            `输入 ${tokens(p.prompt_tokens)} · 输出 ${tokens(p.completion_tokens)}`,
            `费用 ${money(p.cost_cny, '¥')} / ${money(p.cost_usd, '$')}`,
            `估算占比 ${percent(p.estimated_ratio)}`,
          ].join('<br/>')
        },
      },
      legend: { data: ['费用 ¥', 'Token'], right: 8, top: 4, textStyle: { fontSize: 11, color: HUNTER.INK_F } },
      xAxis: {
        type: 'category',
        data: series.map((x) => x.date.slice(5)),
        axisLine: { lineStyle: { color: HUNTER.LINE } },
        axisLabel: { fontSize: 11, color: HUNTER.INK_F },
      },
      yAxis: [
        {
          type: 'value', name: '¥', nameTextStyle: { fontSize: 11, color: HUNTER.INK_F },
          splitLine: { lineStyle: { color: '#EFE8DC' } }, axisLabel: { fontSize: 11, color: HUNTER.INK_F },
        },
        {
          type: 'value', name: 'Token', nameTextStyle: { fontSize: 11, color: HUNTER.INK_F },
          splitLine: { show: false },
          axisLabel: { fontSize: 11, color: HUNTER.INK_F, formatter: (v: number) => tokens(v) },
        },
      ],
      series: [
        {
          name: '费用 ¥', type: 'bar', barMaxWidth: 24,
          data: series.map((x) => x.cost_cny),
          itemStyle: { color: HUNTER.THEME, borderRadius: [3, 3, 0, 0] },
        },
        {
          name: 'Token', type: 'line', yAxisIndex: 1, smooth: true, symbolSize: 5,
          data: series.map((x) => x.prompt_tokens + x.completion_tokens),
          lineStyle: { width: 2 }, itemStyle: { color: HUNTER.DN },
        },
      ],
    }
  }, [daily])

  const fx = summary?.fx || daily?.fx

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {err && <div style={errStyle}>{err}</div>}

      {/* 区间切换 + 汇率 */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        {RANGES.map((r) => (
          <button key={r.key} onClick={() => setRange(r.key)}
            style={{ ...pill, borderColor: range === r.key ? HUNTER.THEME : HUNTER.LINE,
                     background: range === r.key ? HUNTER.BRAND_PALE : '#fff',
                     color: range === r.key ? HUNTER.COPPER3 : HUNTER.INK_S }}>
            {r.label}
          </button>
        ))}
        <div style={{ flex: 1 }} />
        {fx && (
          <span style={{ fontSize: 11.5, color: HUNTER.INK_F }}>
            汇率 {fx.usd_cny.toFixed(2)} · {fx.as_of} · 可配置
          </span>
        )}
      </div>

      {/* 今日概览 —— 区间为今日时标题就是「今日」，其余是所选区间 */}
      <div style={cardsGrid}>
        <Card title={range === 'today' ? '今日费用' : '区间费用'}
          value={money(summary?.cost_cny, '¥')}
          sub={`$${summary?.cost_usd != null ? summary.cost_usd.toFixed(4) : '—'}`}
          hint={summary && summary.unknown_price_requests > 0
            ? `${summary.unknown_price_requests} 条无单价，未计入金额` : undefined} />
        <Card title="请求数" value={summary ? String(summary.requests) : '—'}
          sub={summary ? `估算 ${summary.estimated_requests} 条` : ''} />
        <Card title="输入 / 输出 Token"
          value={summary ? `${tokens(summary.prompt_tokens)} / ${tokens(summary.completion_tokens)}` : '—'}
          sub={summary ? `缓存 ${tokens(summary.cached_tokens)}` : ''} />
        <Card title="估算占比" value={summary ? percent(summary.estimated_ratio) : '—'}
          sub={summary ? `${summary.estimated_requests}/${summary.requests} 条标「估算」` : ''} />
      </div>

      {/* 趋势 */}
      <section style={card}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <h2 style={h2}>每日趋势</h2>
          <div style={{ flex: 1 }} />
          {[7, 30].map((d) => (
            <button key={d} onClick={() => setDays(d)}
              style={{ ...pill, padding: '3px 10px',
                       borderColor: days === d ? HUNTER.THEME : HUNTER.LINE,
                       background: days === d ? HUNTER.BRAND_PALE : '#fff',
                       color: days === d ? HUNTER.COPPER3 : HUNTER.INK_S }}>
              {d} 天
            </button>
          ))}
        </div>
        <p style={sub}>柱 = 每日费用（¥）；线 = 每日总 Token。按上海时区切日。</p>
        {daily ? <ReactECharts option={chartOption} style={{ height: 300, width: '100%' }} notMerge /> : <Skeleton h={300} />}
        <Notes notes={daily?.notes || []} />
      </section>

      {/* 模型明细 */}
      <section style={card}>
        <h2 style={h2}>模型明细</h2>
        {models ? (
          <div style={tableWrap}>
            <table style={table}>
              <thead><tr>
                <Th>模型</Th><Th>请求</Th><Th>输入</Th><Th>输出</Th><Th>费用（¥ / $）</Th><Th>估算</Th><Th>单价</Th>
              </tr></thead>
              <tbody>
                {models.models.length === 0 && <tr><td colSpan={7} style={emptyTd}>这个区间还没有用量记录。</td></tr>}
                {models.models.map((m) => (
                  <tr key={m.model}>
                    <Td><span style={{ fontFamily: 'monospace', fontSize: 12 }}>{m.model}</span></Td>
                    <Td>{m.requests}</Td>
                    <Td>{tokens(m.prompt_tokens)}</Td>
                    <Td>{tokens(m.completion_tokens)}</Td>
                    <Td>
                      {money(m.cost_cny, '¥')} <span style={{ color: HUNTER.INK_F }}>/ {money(m.cost_usd, '$')}</span>
                      {m.unknown_price_requests > 0 && (
                        <div style={{ fontSize: 10.5, color: HUNTER.TAG_WARN_FG }}>
                          {m.unknown_price_requests} 条无单价
                        </div>
                      )}
                    </Td>
                    <Td>{m.estimated_requests > 0 ? <EstTag n={m.estimated_requests} /> : '—'}</Td>
                    <Td>{m.price ? `${m.price.input}/${m.price.output} ${m.price.currency}` : '—'}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Skeleton h={120} />}
        <Notes notes={models?.notes || []} />
      </section>

      {/* 一级任务 = 会话（P0） */}
      <section style={card}>
        <h2 style={h2}>一级任务 / 会话</h2>
        <p style={sub}>{tasks?.definition || 'P0：一个会话 = 一个一级任务。'} 点击一行查看会话明细。</p>
        {tasks ? (
          <div style={tableWrap}>
            <table style={table}>
              <thead><tr>
                <Th>任务 / 会话</Th><Th>请求</Th><Th>输入 / 输出</Th>
                <Th>耗时（墙钟 / 模型）</Th><Th>费用（¥ / $）</Th><Th>最近活跃</Th><Th />
              </tr></thead>
              <tbody>
                {tasks.tasks.length === 0 && <tr><td colSpan={7} style={emptyTd}>这个区间还没有会话用量。</td></tr>}
                {tasks.tasks.map((t) => (
                  <tr key={t.task_id} onClick={() => void openSession(t)} style={{ cursor: 'pointer' }}>
                    <Td>
                      <div style={{ color: HUNTER.INK, fontWeight: 500 }}>{t.title || '（未命名会话）'}</div>
                      <div style={{ fontSize: 10.5, color: HUNTER.INK_F, fontFamily: 'monospace' }}>{t.session_id}</div>
                    </Td>
                    <Td>{t.requests}</Td>
                    <Td>{tokens(t.prompt_tokens)} / {tokens(t.completion_tokens)}</Td>
                    <Td>{duration(t.wall_duration_ms)} / {duration(t.model_duration_ms)}</Td>
                    <Td>
                      {money(t.cost_cny, '¥')} <span style={{ color: HUNTER.INK_F }}>/ {money(t.cost_usd, '$')}</span>
                      {t.unknown_price_requests > 0 && (
                        <div style={{ fontSize: 10.5, color: HUNTER.TAG_WARN_FG }}>{t.unknown_price_requests} 条无单价</div>
                      )}
                    </Td>
                    <Td>{shTime(t.last_active)}</Td>
                    <Td><ChevronRight size={14} color={HUNTER.INK_F} /></Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Skeleton h={140} />}
        <Notes notes={tasks?.notes || []} />
      </section>

      {/* 会话明细 */}
      {selected && (
        <section style={card}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <button onClick={() => { setSelected(null); setEvents(null) }} style={ghostBtn}><ArrowLeft size={13} /> 返回</button>
            <h2 style={{ ...h2, margin: 0 }}>会话明细 · {selected.title || selected.session_id}</h2>
          </div>
          <p style={sub}>
            墙钟耗时 {duration(selected.wall_duration_ms)}（首条事件到末条事件）·
            模型耗时合计 {duration(selected.model_duration_ms)}。
            两者口径不同，不混用。
          </p>
          {eventsLoading && <Skeleton h={120} />}
          {events && (
            <div style={{ ...tableWrap, marginTop: 10 }}>
              <table style={table}>
                <thead><tr>
                  <Th>时间（上海）</Th><Th>来源</Th><Th>模型</Th><Th>输入 / 输出</Th>
                  <Th>耗时</Th><Th>费用（¥ / $）</Th><Th>状态</Th>
                </tr></thead>
                <tbody>
                  {events.events.length === 0 && <tr><td colSpan={7} style={emptyTd}>没有事件。</td></tr>}
                  {events.events.map((e, i) => (
                    <tr key={e.request_id || i}>
                      <Td>{shTime(e.ts)}</Td>
                      <Td>{e.source}</Td>
                      <Td><span style={{ fontFamily: 'monospace', fontSize: 11.5 }}>{e.model || '—'}</span></Td>
                      <Td>{tokens(e.prompt_tokens)} / {tokens(e.completion_tokens)}</Td>
                      <Td>{duration(e.duration_ms)}</Td>
                      <Td>
                        {money(e.cost_cny, '¥')} <span style={{ color: HUNTER.INK_F }}>/ {money(e.cost_usd, '$')}</span>
                        {e.estimated && <EstTag n={1} />}
                      </Td>
                      <Td>{e.status}</Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <Notes notes={events?.notes || []} />
        </section>
      )}

      {loading && <div style={{ fontSize: 12, color: HUNTER.INK_F, display: 'flex', alignItems: 'center', gap: 6 }}>
        <Loader2 size={13} style={{ animation: 'mcspin 1s linear infinite' }} /> 正在刷新用量…
      </div>}
    </div>
  )
}

// ── 小组件与样式 ─────────────────────────────────────────────────

function Card({ title, value, sub, hint }: { title: string; value: string; sub?: string; hint?: string }) {
  return (
    <div style={card}>
      <div style={{ fontSize: 11.5, color: HUNTER.INK_F }}>{title}</div>
      <div style={{ fontSize: 22, fontWeight: 650, color: HUNTER.INK, marginTop: 4, lineHeight: 1.2 }}>{value}</div>
      {sub && <div style={{ fontSize: 11.5, color: HUNTER.INK_F, marginTop: 3 }}>{sub}</div>}
      {hint && <div style={{ fontSize: 10.5, color: HUNTER.TAG_WARN_FG, marginTop: 3 }}>{hint}</div>}
    </div>
  )
}

function EstTag({ n }: { n: number }) {
  return <span style={{
    display: 'inline-block', marginLeft: 5, padding: '0 5px', borderRadius: 4,
    fontSize: 10, background: HUNTER.TAG_WARN_BG, color: HUNTER.TAG_WARN_FG,
  }}>估算{n > 1 ? `×${n}` : ''}</span>
}

function Notes({ notes }: { notes: string[] }) {
  if (!notes.length) return null
  return (
    <div style={{ marginTop: 10, fontSize: 11.5, color: HUNTER.INK_F, lineHeight: 1.8 }}>
      {notes.map((n, i) => (
        <div key={i} style={{ display: 'flex', gap: 5 }}>
          <Info size={12} style={{ flexShrink: 0, marginTop: 3 }} /> <span>{n}</span>
        </div>
      ))}
    </div>
  )
}

function Skeleton({ h }: { h: number }) {
  return <div style={{ height: h, borderRadius: 8, background: HUNTER.PAPER2, marginTop: 10 }} />
}

function Th({ children }: { children?: React.ReactNode }) {
  return <th style={{ textAlign: 'left', padding: '7px 8px', fontSize: 11.5, color: HUNTER.INK_F, fontWeight: 500, whiteSpace: 'nowrap' }}>{children}</th>
}
function Td({ children }: { children?: React.ReactNode }) {
  return <td style={{ padding: '7px 8px', fontSize: 12, color: HUNTER.INK_S, borderTop: `1px solid ${HUNTER.LINE}`, verticalAlign: 'top' }}>{children}</td>
}

const card: React.CSSProperties = { background: '#fff', border: `1px solid ${HUNTER.LINE}`, borderRadius: 12, padding: '13px 15px' }
const cardsGrid: React.CSSProperties = { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }
const h2: React.CSSProperties = { fontSize: 14, fontWeight: 600, color: HUNTER.INK, margin: '0 0 4px' }
const sub: React.CSSProperties = { fontSize: 11.5, color: HUNTER.INK_F, lineHeight: 1.8, margin: '2px 0 8px' }
const tableWrap: React.CSSProperties = { width: '100%', overflowX: 'auto' }
const table: React.CSSProperties = { width: '100%', borderCollapse: 'collapse', minWidth: 720 }
const emptyTd: React.CSSProperties = { padding: '14px 8px', fontSize: 12.5, color: HUNTER.INK_F, textAlign: 'center' }
const pill: React.CSSProperties = { padding: '4px 12px', fontSize: 12, borderRadius: 999, border: `1px solid ${HUNTER.LINE}`, background: '#fff', cursor: 'pointer', fontFamily: 'inherit' }
const ghostBtn: React.CSSProperties = { display: 'inline-flex', alignItems: 'center', gap: 5, padding: '5px 10px', fontSize: 12, borderRadius: 8, border: `1px solid ${HUNTER.LINE}`, background: '#fff', color: HUNTER.INK_S, cursor: 'pointer', fontFamily: 'inherit' }
const errStyle: React.CSSProperties = { padding: '9px 12px', borderRadius: 8, border: `1px solid ${HUNTER.UP}`, color: HUNTER.UP, fontSize: 13, background: '#fff', display: 'flex', gap: 6, alignItems: 'center' }
