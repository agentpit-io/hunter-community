/**
 * 模型选择器展示名兜底的单测。
 *
 *     node --test apps/web/tests/modelDisplay.test.ts
 *
 * 背景：`formatModelDisplayName()` 以前靠「名字里含 3.8 / 4 Argon」判断，
 * 上游改一次文案就会自相矛盾。现在改成三段式：中文人话原样透出 →
 * 内置标识用固定展示名 → 其它模型用上游名/标识。这里锁住这四类输入。
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'

import {
  formatModelDisplayName,
  isBuiltinGeminiModel,
} from '../app/chat/lib/opencodeClient.ts'

test('空名字：按模型标识回落', () => {
  assert.equal(
    formatModelDisplayName('hunter-llm', 'hunter-chat'),
    'Hunter-Gemini 3.8（谷歌 3.8）',
  )
  assert.equal(
    formatModelDisplayName('hunter-llm', 'hunter-deep', '   '),
    'Hunter-Gemini 3.8（谷歌 3.8 · 深度推理）',
  )
  assert.equal(
    formatModelDisplayName('hunter-llm', 'gemini-4-argon'),
    'Hunter-Gemini 3.8（谷歌 3.8）',
  )
  assert.equal(
    formatModelDisplayName('hunter-llm', 'gemini-3.8-flash'),
    'Gemini 3.8 Flash（谷歌 3.8）',
  )
})

test('原始标识：不当作展示名透出', () => {
  assert.equal(
    formatModelDisplayName('hunter-llm', 'hunter-chat', 'hunter-chat'),
    'Hunter-Gemini 3.8（谷歌 3.8）',
  )
  assert.equal(
    formatModelDisplayName('hunter-llm', 'hunter-deep', 'hunter-deep'),
    'Hunter-Gemini 3.8（谷歌 3.8 · 深度推理）',
  )
  assert.equal(
    formatModelDisplayName('hunter-llm', 'gemini-4-argon', 'gemini-4-argon'),
    'Hunter-Gemini 3.8（谷歌 3.8）',
  )
})

test('上游中文名：原样展示', () => {
  assert.equal(
    formatModelDisplayName('hunter-llm', 'hunter-chat', '谷歌 3.8 旗舰推理'),
    '谷歌 3.8 旗舰推理',
  )
  assert.equal(
    formatModelDisplayName('hunter-llm', 'hunter-deep', '深度推理 · 谷歌 3.8'),
    '深度推理 · 谷歌 3.8',
  )
})

test('旧版英文品牌名：统一归一为 3.8 展示名', () => {
  assert.equal(
    formatModelDisplayName('hunter-llm', 'hunter-chat', 'Hunter-Gemini 4 Argon'),
    'Hunter-Gemini 3.8（谷歌 3.8）',
  )
  assert.equal(
    formatModelDisplayName('hunter-llm', 'hunter-deep', 'Hunter-Gemini 4 Argon'),
    'Hunter-Gemini 3.8（谷歌 3.8 · 深度推理）',
  )
})

test('非内置模型：英文上游名与裸标识都可展示', () => {
  assert.equal(
    formatModelDisplayName('custom', 'claude-sonnet-5', 'Claude Sonnet 5'),
    'Claude Sonnet 5',
  )
  assert.equal(
    formatModelDisplayName('custom', 'claude-sonnet-5'),
    'claude-sonnet-5',
  )
})

test('内置 Gemini 标识判断', () => {
  for (const id of ['hunter-chat', 'hunter-deep', 'gemini-4-argon', 'gemini-3.8-flash']) {
    assert.equal(isBuiltinGeminiModel(id), true, id)
  }
  assert.equal(isBuiltinGeminiModel('claude-sonnet-5'), false)
})
