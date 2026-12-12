'use client'
// /model-center · 模型与用量（P0）
//
// 顶部一级入口「模型与用量」落在这里。两个页签：
//   1. 模型设置 —— 复用 /api/setup/*，三项检测、保存热生效、环境变量锁定只读
//   2. 用量与费用 —— 今日概览 / 7·30 天趋势 / 模型明细 / 会话聚合与明细

import { useEffect, useState } from 'react'
import TopNav from '../components/TopNav'
import AuthGuard from '../components/AuthGuard'
import { HUNTER } from '../lib/hunter-theme'
import { getStatus, isFail } from '../setup/lib/setupClient'
import { getSummary, money } from './lib/usageClient'
import ModelSettings from './components/ModelSettings'
import UsagePanel from './components/UsagePanel'

type Tab = 'settings' | 'usage'

export default function ModelCenterPage() {
  const [tab, setTab] = useState<Tab>('settings')
  const [model, setModel] = useState('')
  const [mode, setMode] = useState('')
  const [todayCny, setTodayCny] = useState<number | null | undefined>(undefined)

  const refreshHeader = async () => {
    const [st, sum] = await Promise.all([
      getStatus().catch(() => null),
      getSummary('today').catch(() => null),
    ])
    if (st && !isFail(st)) {
      const llm: any = (st as any).llm || {}
      setModel(llm.display_name || llm.model || '未配置')
      setMode(llm.builtin ? '官方内置额度（已停用）' : llm.source === 'env' ? '自带服务商（.env）'
        : llm.source === 'db' ? '自带服务商（网页）' : '未配置')
    }
    if (sum) setTodayCny(sum.cost_cny)
  }

  useEffect(() => { void refreshHeader() }, [tab])

  return (
    <div style={wrap}>
      <style>{`@keyframes mcspin{to{transform:rotate(360deg)}}`}</style>
      <AuthGuard />
      <TopNav active="model-center" />
      <main style={main}>
        <header style={header}>
          <div style={{ minWidth: 0 }}>
            <h1 style={title}>模型与用量</h1>
            <p style={subtitle}>
              当前模型 <b style={{ color: HUNTER.INK }}>{model || '读取中…'}</b>
              {mode && <> · {mode}</>}
              {' · '}今日费用 <b style={{ color: HUNTER.INK }}>{todayCny === undefined ? '…' : money(todayCny, '¥')}</b>
            </p>
          </div>
        </header>

        <div style={tabsBar}>
          <TabBtn active={tab === 'settings'} onClick={() => setTab('settings')}>模型设置</TabBtn>
          <TabBtn active={tab === 'usage'} onClick={() => setTab('usage')}>用量与费用</TabBtn>
        </div>

        {tab === 'settings'
          ? <ModelSettings />
          : <UsagePanel />}

        <p style={foot}>
          说明：金额按「逐条 token × 当时单价」核算后按配置汇率折算人民币，
          不等于服务商账单；没有单价的请求只统计 Token，金额显示「—」。
          汇率是配置值，页面会标出生效日期。
        </p>
      </main>
    </div>
  )
}

function TabBtn({ active, onClick, children }: {
  active: boolean; onClick: () => void; children: React.ReactNode
}) {
  return (
    <button onClick={onClick} style={{
      padding: '7px 16px', fontSize: 13, borderRadius: 8, cursor: 'pointer', fontFamily: 'inherit',
      border: `1px solid ${active ? HUNTER.THEME : HUNTER.LINE}`,
      background: active ? HUNTER.THEME : '#fff',
      color: active ? '#fff' : HUNTER.INK_S,
      fontWeight: active ? 600 : 400,
    }}>{children}</button>
  )
}

const wrap: React.CSSProperties = { minHeight: '100vh', background: HUNTER.BG, fontFamily: HUNTER.SANS }
const main: React.CSSProperties = {
  maxWidth: 1200, margin: '0 auto', padding: '20px 20px 60px',
  display: 'flex', flexDirection: 'column', gap: 14,
}
const header: React.CSSProperties = { display: 'flex', alignItems: 'flex-end', gap: 16, flexWrap: 'wrap' }
const title: React.CSSProperties = { fontSize: 20, fontWeight: 650, color: HUNTER.INK, margin: 0, fontFamily: HUNTER.SERIF }
const subtitle: React.CSSProperties = { fontSize: 12.5, color: HUNTER.INK_F, margin: '4px 0 0', lineHeight: 1.8 }
const tabsBar: React.CSSProperties = { display: 'flex', gap: 8, flexWrap: 'wrap' }
const foot: React.CSSProperties = { fontSize: 11.5, color: HUNTER.INK_F, lineHeight: 1.9, marginTop: 4 }
