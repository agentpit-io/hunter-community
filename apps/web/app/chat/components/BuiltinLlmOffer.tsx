'use client'

// 「内置大模型额度」已停用（2026-12-13）。
//
// 平台不再随 Hunter 平台 key 赠送大模型额度：这把 key 只放行工具能力
// （行情 / K线 / 财报 / UZI / Kronos），对话与深度分析的模型由用户自己在
// 「设置 → 大模型」里配置（任何 OpenAI 兼容服务都可）。
//
// 这里只处理一种情况：某台实例的库里还留着旧的「内置额度」配置。
// 给一行明确提示，引导用户重跑向导换成自己的模型；不再提供「一键开启」按钮，
// 因为网关那边已经统一 402，点了只会失败。

import { useEffect, useState } from 'react'
import { AlertCircle } from 'lucide-react'
import { HUNTER } from '../../lib/hunter-theme'
import { getStatus, isFail, type LlmStatus } from '../../setup/lib/setupClient'

const box = (bg: string, fg: string): React.CSSProperties => ({
  display: 'flex', gap: 8, padding: '10px 12px', margin: '14px 0',
  borderRadius: HUNTER.R_MD, background: bg, color: fg, fontSize: 12, lineHeight: 1.7,
})

export default function BuiltinLlmOffer() {
  const [stale, setStale] = useState(false)

  useEffect(() => {
    void getStatus().then((s) => {
      if (isFail(s) || !s.authed) return
      setStale(!!(s.llm as LlmStatus)?.builtin)
    })
  }, [])

  if (!stale) return null

  return (
    <div style={box(HUNTER.TAG_WARN_BG, HUNTER.TAG_WARN_FG)}>
      <AlertCircle size={14} style={{ flexShrink: 0, marginTop: 3 }} />
      <span>
        这台实例还在用已停用的<b>内置大模型额度</b>，对话会因为额度关闭而失败。
        请到 <b>设置 → 大模型 → 重新运行初始化向导</b>，选一家服务商并填入你自己的
        API key（任何 OpenAI 兼容服务都可以）。Hunter 平台 key 只用于工具能力，不受影响。
      </span>
    </div>
  )
}
