/**
 * 九转前端纯函数 fixture 断言（不依赖浏览器）。
 *
 * 运行方式见 docs/开发文档/2026-12-06-TD序列九转整合.md：
 *   npx tsc tests/td_overlay.test.ts --outDir /tmp/tdcheck --module commonjs \
 *     --target es2020 --moduleResolution node --skipLibCheck --strict \
 *     --esModuleInterop --types node
 *   node /tmp/tdcheck/tests/td_overlay.test.js
 */
import assert from 'node:assert/strict'
import {
  TD_BUY,
  TD_SELL,
  buildTdSummaryText,
  tdMarkLines,
  tdMarkPointData,
  type TdResult,
  type TdSeriesPoint,
} from '../app/chat/lib/tdOverlay'

const labelOf = (p: string) => ({ '1d': '日线', '1w': '周线', '30m': '30分钟' } as Record<string, string>)[p] || p
const fmtNum = (v: number | null | undefined) => (v === null || v === undefined ? '—' : Number(v).toFixed(2))
const bars = [
  { t: '2026-12-01', h: 105, l: 95 },
  { t: '2026-12-02', h: 106, l: 94 },
  { t: '2026-12-03', h: 107, l: 93 },
  { t: '2026-12-04', h: 108, l: 92 },
]

function makeTd(over: Partial<TdResult> = {}): TdResult {
  return {
    status: 'ok',
    rule_version: 'v1-cn',
    period: '1d',
    bar_count: 40,
    setup_count: 9,
    setup_completed: true,
    setup_perfected: true,
    setup_completed_at: '2026-12-04',
    countdown_count: 7,
    countdown_completed: false,
    tdst: 92.5,
    risk_level: null,
    invalidated: false,
    invalid_reason: '',
    series: [],
    ...over,
  }
}

const series: TdSeriesPoint[] = [
  { t: '2026-12-01', setup: 1, setup_dir: 'buy' },
  { t: '2026-12-02', setup: 9, setup_dir: 'buy', countdown: 1, countdown_dir: 'buy' },
  { t: '2026-12-03', setup: 0, countdown: 13, countdown_dir: 'buy' },
  { t: '2026-12-04', setup: 3, setup_dir: 'sell' },
]

// 1) 摘要行文案：周期 + 方向 + 完美 + Countdown
assert.equal(
  buildTdSummaryText(makeTd({ series }), labelOf),
  '九转：日线买入结构 9（完美）· Countdown 7/13',
)
assert.equal(
  buildTdSummaryText(
    makeTd({ countdown_completed: true, countdown_count: 13, tdst: 92.5, risk_level: 91, invalidated: true, invalid_reason: 'risk_break' }),
    labelOf,
  ),
  '九转：日线买入结构 9（完美）· Countdown 13/13 · 已失效（风险线被突破）',
)
assert.equal(buildTdSummaryText(makeTd({ setup_completed: false }), labelOf), null)
assert.equal(buildTdSummaryText(makeTd({ status: 'insufficient' }), labelOf), null)

// 2) 默认只画 9 / 13；详细计数打开后才画 1~8 / 1~12
const normal = tdMarkPointData(makeTd({ series }), bars, labelOf, false, new Set())
assert.deepEqual(
  normal.map((p: any) => p.label.formatter),
  ['9', '13'],
)
// 上面 series 的 countdown 1 也在同一根 K 线，默认不画；只有 9 和 13 是关键节点
const onlyKey = tdMarkPointData(
  makeTd({
    series: [
      { t: '2026-12-01', setup: 1, setup_dir: 'buy' },
      { t: '2026-12-02', setup: 9, setup_dir: 'buy' },
      { t: '2026-12-03', setup: 0, countdown: 7, countdown_dir: 'buy' },
      { t: '2026-12-04', setup: 0, countdown: 13, countdown_dir: 'buy' },
    ],
  }),
  bars,
  labelOf,
  false,
  new Set(),
)
assert.deepEqual(onlyKey.map((p: any) => p.label.formatter), ['9', '13'])

const detailed = tdMarkPointData(makeTd({ series }), bars, labelOf, true, new Set())
assert.deepEqual(
  detailed.map((p: any) => p.label.formatter),
  ['1', '9', '1', '13', '3'],
)

// 3) 空数据 / 数据不足不画
assert.deepEqual(tdMarkPointData(null, bars, labelOf, true, new Set()), [])
assert.deepEqual(tdMarkPointData(makeTd({ status: 'insufficient' }), bars, labelOf, true, new Set()), [])
assert.deepEqual(tdMarkPointData(makeTd({ series: [] }), bars, labelOf, true, new Set()), [])

// 4) 买入画在 K 线下方（y 为正），卖出画在上方（y 为负）；颜色区分
const buyNine = onlyKey[0]
const sellThree = detailed[detailed.length - 1]
assert.ok(buyNine.symbolOffset[1] > 0)
assert.equal(buyNine.itemStyle.color, TD_BUY)
assert.ok(sellThree.symbolOffset[1] < 0)
assert.equal(sellThree.itemStyle.borderColor, TD_SELL)
assert.equal(buyNine.symbol, 'circle')

// 5) 同一根 K 线已有 MACD 矩形时，九转再外移 14px
const shifted = tdMarkPointData(makeTd({ series: [{ t: '2026-12-02', setup: 9, setup_dir: 'buy' }] }), bars, labelOf, false, new Set([1]))
assert.equal(shifted[0].symbolOffset[1], buyNine.symbolOffset[1] + 14)

// 6) TDST / 风险线：虚线 + 点线；失效时 TDST 线变淡；空数据不画
const lines = tdMarkLines(makeTd({ risk_level: 91 }), fmtNum)
assert.equal(lines.length, 2)
assert.match(String(lines[0].label.formatter), /^TDST 支撑 92\.50/)
assert.equal(lines[0].lineStyle.type, 'dashed')
assert.match(String(lines[1].label.formatter), /^风险线 91\.00/)
assert.equal(lines[1].lineStyle.type, 'dotted')
assert.equal(tdMarkLines(makeTd({ invalidated: true }), fmtNum)[0].lineStyle.opacity, 0.4)
assert.deepEqual(tdMarkLines(null, fmtNum), [])
assert.deepEqual(tdMarkLines(makeTd({ tdst: null, risk_level: null }), fmtNum), [])

// 7) 卖出结构的 TDST 标签写「阻力」
const sellLines = tdMarkLines(makeTd({ direction: 'sell', tdst: 110 }), fmtNum)
assert.match(String(sellLines[0].label.formatter), /^TDST 阻力 110\.00/)

console.log('td_overlay fixture: 全部断言通过')
