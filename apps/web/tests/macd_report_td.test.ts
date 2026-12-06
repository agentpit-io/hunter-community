/**
 * 报告里的九转：MD 九转清单 + HTML 图表图例。
 *
 *   npx tsc tests/macd_report_td.test.ts --outDir /tmp/tdcheck-report --module commonjs \
 *     --target es2020 --moduleResolution node --skipLibCheck --strict \
 *     --esModuleInterop --types node
 *   node /tmp/tdcheck-report/tests/macd_report_td.test.js
 */
import assert from 'node:assert/strict'
import { buildMacdReportHtml, buildMacdReportMarkdown } from '../app/chat/lib/macdReport'

const scan = {
  ok: true,
  scan_time: '2026-12-06 10:00:00',
  render_hints: {
    signal_light: 'GREEN',
    headline: '底背离确认',
    one_liner: '测试用报告上下文',
    focus_code: '000300.SH',
    focus_period: '1d',
    expected_duration: '3~5 个交易日',
    metrics: [
      { label: '最高级别', value: '关注', note: '—' },
      { label: '最强指数', value: '沪深300', note: '—' },
      { label: '量能', value: '—', note: '—' },
    ],
    upgrade_condition: '—',
    invalidation: { price: null, dif: null, text: '—' },
    chart_periods: ['1d'],
  },
  indices: [
    {
      code: '000300.SH',
      name: '沪深300',
      latest_price: 4500,
      change_pct: 0.5,
      alert_level: 'WATCH',
      direction: 'BULLISH',
      expected_duration: '3~5 个交易日',
      periods: {
        '1d': { status: 'BULLISH_CONFIRMED', status_label: '底背离确认', dif: 1.2, dea: 1.1 },
      },
      confluence: { fibonacci_retracement: { fib_0382: 4400, fib_0500: 4300, fib_0618: 4200 } },
    },
  ],
}

const tdBuy = {
  status: 'ok',
  rule_version: 'v1-cn',
  period: '1d',
  bar_count: 250,
  last_bar_t: '2026-12-04',
  direction: 'buy',
  setup_count: 9,
  setup_completed: true,
  setup_perfected: true,
  setup_completed_at: '2026-11-25',
  countdown_count: 2,
  countdown_completed: false,
  tdst: 3468.65,
  risk_level: null,
  invalidated: false,
  invalid_reason: '',
  events: [],
  series: [
    { t: '2026-11-25', setup: 9, setup_dir: 'buy' },
    { t: '2026-12-01', setup: 0, countdown: 1, countdown_dir: 'buy' },
    { t: '2026-12-02', setup: 0, countdown: 2, countdown_dir: 'buy' },
  ],
}

const tdSellInvalid = {
  ...tdBuy,
  period: '1w',
  direction: 'buy',
  setup_completed_at: '2026-11-20',
  countdown_count: 0,
  tdst: 3500.83,
  invalidated: true,
  invalid_reason: 'tdst_break',
  series: [{ t: '2026-11-20', setup: 9, setup_dir: 'buy' }],
}

const bundle = {
  ok: true,
  code: '000300.SH',
  name: '沪深300',
  extra_period: null,
  signals: [],
  periods: {
    '1d': { ok: true, period: '1d', td_summary: tdBuy, td: tdBuy },
    '1w': { ok: true, period: '1w', td_summary: tdSellInvalid, td: tdSellInvalid },
  },
}

const bars = [
  { t: '2026-12-01', o: 100, h: 102, l: 99, c: 101, v: 1 },
  { t: '2026-12-02', o: 101, h: 103, l: 100, c: 102, v: 1 },
  { t: '2026-12-03', o: 102, h: 104, l: 101, c: 103, v: 1 },
]
const chart = {
  ok: true,
  name: '沪深300',
  code: '000300.SH',
  period: '1d',
  period_label: '日线',
  bars,
  macd: { dif: [1, 1.1, 1.2], dea: [0.9, 1, 1.1], hist: [0.1, 0.1, 0.1] },
  td: tdBuy,
}

const md = buildMacdReportMarkdown(scan, '', bundle)
assert.ok(md.includes('## 五、九转清单'), 'MD 应有九转清单章节')
assert.ok(
  md.includes('| 日线 | 买入 | Countdown 2/13 | 是 | 3468.65 | — | 进行中 | 2026-11-25 |'),
  'MD 应有日线九转行',
)
assert.ok(
  md.includes('| 周线 | 买入 | Setup 9 | 是 | 3500.83 | — | 已失效（TDST 被突破） | 2026-11-20 |'),
  'MD 应有周线失效行',
)
assert.ok(md.includes('规则版本 v1-cn'), 'MD 应注明规则版本')
const tdSection = md.match(/九转清单[\s\S]*?## 六/)?.[0] || ''
assert.ok(!/胜率\s*\d|概率\s*\d|大概率反转|买点|卖点/.test(tdSection), '九转清单不许写胜率/买点')

const html = buildMacdReportHtml(scan, chart, '', bundle)
assert.ok(html.includes('九转清单（TD 序列 v1-cn）'), 'HTML 应有九转清单')
assert.ok(html.includes('圆形数字=九转计数'), 'HTML 图例应注明圆形数字=九转计数')
assert.ok(html.includes('TDST 支撑 3468.65'), 'HTML 图内应有 TDST 标签')
assert.ok(html.includes('九转 · 日线 · 买入 Countdown 1/13'), 'HTML 悬浮应带九转说明')

console.log('macd_report_td fixture: 全部断言通过')
