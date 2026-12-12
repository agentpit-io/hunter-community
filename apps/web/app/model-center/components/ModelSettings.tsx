'use client'
// 模型设置页签 · 复用现有 /api/setup/*（读配置 / 三项检测 / 保存热生效）。
//
// 环境变量锁定时**只读**并写明原因 —— 写进库也不会生效（runtime_config 里环境变量优先）。
// 三项检测不通过不给保存：存一份没测过的配置，问题会推迟到用户发第一条消息时才暴露。

import { useEffect, useMemo, useState } from 'react'
import {
  Loader2, CheckCircle2, XCircle, AlertTriangle, Lock, Save, RefreshCw, Cpu,
  ExternalLink, Server,
} from 'lucide-react'
import { HUNTER } from '../../lib/hunter-theme'
import {
  getStatus, getPresets, testLlm, saveLlm, applyLlm, isFail,
  type SetupStatus, type Preset, type PresetDoc, type TestResult,
} from '../../setup/lib/setupClient'
import { getPrices, saveUserPrices, type PricesResp } from '../lib/usageClient'

interface Draft {
  base_url: string
  model: string
  api_key: string
  sanitize: string
  builtin: boolean
}

const SRC_CN: Record<string, string> = { env: '环境变量', db: '网页配置', none: '未配置' }

export default function ModelSettings() {
  const [status, setStatus] = useState<SetupStatus | null>(null)
  const [presets, setPresets] = useState<Preset[]>([])
  const [prices, setPrices] = useState<PricesResp | null>(null)
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(true)
  const [draft, setDraft] = useState<Draft>({ base_url: '', model: '', api_key: '', sanitize: 'auto', builtin: false })
  const [result, setResult] = useState<TestResult | null>(null)
  const [testToken, setTestToken] = useState('')
  const [testing, setTesting] = useState(false)
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState('')
  const [priceIn, setPriceIn] = useState('')
  const [priceOut, setPriceOut] = useState('')
  const [priceCur, setPriceCur] = useState('USD')
  const [savingPrice, setSavingPrice] = useState(false)

  const load = async () => {
    setLoading(true); setErr('')
    const [st, pr, pc] = await Promise.all([
      getStatus(), getPresets(), getPrices().catch(() => null),
    ])
    setLoading(false)
    if (isFail(st)) { setErr(st.message); return }
    setStatus(st)
    if (!isFail(pr)) setPresets(pr.presets || [])
    if (pc) setPrices(pc)
    const llm: any = (st as any).llm || {}
    setDraft({
      base_url: llm.base_url || '',
      model: llm.model || '',
      api_key: '',
      sanitize: llm.sanitize || 'auto',
      builtin: !!llm.builtin,
    })
  }

  useEffect(() => { void load() }, [])

  const llm: any = (status as any)?.llm || {}
  const locked = !!llm.env_locked
  const lockedItems: Record<string, string> = llm.locked_items || {}
  const lockedNames = Object.entries(lockedItems).filter(([, v]) => v === 'env')
    .map(([k]) => ({ base_url: 'LLM_BASE_URL', api_key: 'LLM_API_KEY', model: 'LLM_DEFAULT_MODEL' }[k] || k))

  // 已保存过 key 时，检测允许留空（api 会用库里那把）
  const canTest = !!(draft.base_url.trim() && draft.model.trim()
    && (draft.api_key.trim() || llm.configured)) && !testing

  const currentBuiltinPrice = useMemo(() => {
    if (!draft.model) return null
    const p = prices?.models?.[draft.model]
    if (!p || p.input_per_1m == null || p.output_per_1m == null) return null
    return p
  }, [draft.model, prices])

  const userPrice = draft.model ? prices?.user_prices?.[draft.model] : undefined

  const pickPreset = (p: Preset) => {
    setTestToken(''); setResult(null); setMsg('')
    setDraft({
      base_url: p.base_url || '',
      model: p.model || '',
      api_key: draft.api_key,
      sanitize: p.builtin ? '0' : (p.sanitize || 'auto'),
      builtin: !!p.builtin,
    })
  }

  const runTest = async () => {
    if (!canTest) return
    setTesting(true); setErr(''); setMsg(''); setResult(null); setTestToken('')
    const r = await testLlm(draft.base_url.trim(), draft.api_key.trim(), draft.model.trim())
    setTesting(false)
    if (isFail(r)) { setErr(r.message); return }
    setResult(r)
    setTestToken(r.test_token || '')
    if (r.sanitize_suggest) setDraft((d) => ({ ...d, sanitize: r.sanitize_suggest }))
  }

  const save = async () => {
    if (!testToken || saving) return
    setSaving(true); setErr(''); setMsg('')
    const r = await saveLlm({
      base_url: draft.base_url.trim(), api_key: draft.api_key.trim(),
      model: draft.model.trim(), sanitize: draft.sanitize || 'auto',
      test_token: testToken, builtin: draft.builtin,
    })
    if (isFail(r)) {
      setSaving(false); setErr(r.message)
      if ((r as any).data?.reason) setTestToken('')
      return
    }
    // 保存后热生效；失败不算保存失败，如实告诉用户点了「重新生效」还可以再试。
    const applied = await applyLlm()
    setSaving(false)
    setTestToken(''); setResult(null)
    if (isFail(applied)) {
      setMsg(`已保存，但热生效失败：${applied.message}。可点「重新生效」重试。`)
    } else {
      setMsg('已保存并热生效。')
    }
    await load()
  }

  const reapply = async () => {
    setMsg('')
    const r = await applyLlm()
    setMsg(isFail(r) ? `热生效失败：${r.message}` : '已重新下发配置。')
  }

  const savePrice = async () => {
    if (!draft.model.trim()) return
    setSavingPrice(true); setErr(''); setMsg('')
    try {
      await saveUserPrices({
        [draft.model.trim()]: {
          input_per_1m: priceIn.trim() === '' ? null : Number(priceIn),
          output_per_1m: priceOut.trim() === '' ? null : Number(priceOut),
          currency: priceCur,
        },
      })
      setMsg('单价已保存，看板会优先用你填的单价。')
      const pc = await getPrices().catch(() => null)
      if (pc) setPrices(pc)
    } catch (e: any) {
      setErr(e?.message || String(e))
    } finally {
      setSavingPrice(false)
    }
  }

  if (loading) {
    return <div style={loadingStyle}><Loader2 size={16} style={{ animation: 'mcspin 1s linear infinite' }} /> 读取当前模型配置…</div>
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {err && <div style={errStyle}>{err}</div>}
      {msg && <div style={okStyle}>{msg}</div>}

      {/* 当前状态 */}
      <section style={card}>
        <h2 style={h2}><Server size={15} /> 当前模式</h2>
        <div style={grid3}>
          <Fact label="模式" value={
            llm.builtin ? '官方内置额度（已停用）'
              : llm.source === 'env' ? '自带服务商（环境变量）'
              : llm.source === 'db' ? '自带服务商（网页配置）' : '未配置'
          } />
          <Fact label="模型" value={llm.display_name && llm.display_name !== llm.model
            ? `${llm.display_name}（${llm.model || '—'}）` : (llm.model || '—')} />
          <Fact label="接口地址" value={llm.base_url || '—'} mono />
          <Fact label="API key" value={llm.api_key_masked || '—'} mono />
          <Fact label="配置来源" value={SRC_CN[llm.source] || llm.source || '—'} />
          <Fact label="schema 清洗" value={llm.sanitize || '—'} />
        </div>
        {locked && (
          <div style={lockBox}>
            <Lock size={14} style={{ flexShrink: 0, marginTop: 2 }} />
            <div>
              <b>这台实例的大模型配置由部署目录的 .env 管理</b>
              {lockedNames.length > 0 && <>（{lockedNames.join('、')}）</>}。
              这里只能查看，网页改不了 —— 要换模型请修改 .env 后重启 api 容器。
              <div style={{ color: HUNTER.INK_F, marginTop: 4 }}>
                这是有意的：环境变量优先级最高，写进数据库也不会生效，假装能改只会让人白忙。
              </div>
            </div>
          </div>
        )}
        <div style={{ display: 'flex', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
          <button onClick={() => void load()} style={ghostBtn}><RefreshCw size={13} /> 刷新状态</button>
          {!locked && llm.configured && (
            <button onClick={() => void reapply()} style={ghostBtn}><RefreshCw size={13} /> 重新生效</button>
          )}
        </div>
      </section>

      {/* 服务商预设 */}
      {!locked && (
        <section style={card}>
          <h2 style={h2}><Cpu size={15} /> 服务商预设</h2>
          <p style={sub}>点一张卡片填入地址与模型名；key 仍由你自己填写。预设只帮助填地址，不包含任何 key。</p>
          <div style={presetGrid}>
            {presets.map((p) => {
              const active = draft.model === p.model && draft.base_url === p.base_url
              return (
                <button key={p.id} onClick={() => pickPreset(p)}
                  style={{ ...presetCard, borderColor: active ? HUNTER.THEME : HUNTER.LINE,
                           background: active ? HUNTER.BRAND_PALE : '#fff' }}>
                  <div style={{ fontSize: 13, fontWeight: 600, color: HUNTER.INK }}>{p.vendor || p.title}</div>
                  <div style={{ fontSize: 11.5, color: HUNTER.INK_F, marginTop: 3, minHeight: 30, lineHeight: 1.6 }}>
                    {p.builtin ? '官方网关 · 只需一把平台 key' : (p.base_url || '自定义地址')}
                  </div>
                  <div style={{ fontSize: 11, color: HUNTER.COPPER3, marginTop: 4, fontFamily: 'monospace' }}>
                    {p.model || '自定义模型'}
                  </div>
                  {p.apply_url && (
                    <a href={p.apply_url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}
                       style={{ fontSize: 11, color: HUNTER.THEME, marginTop: 6, display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                      申请 key <ExternalLink size={10} />
                    </a>
                  )}
                </button>
              )
            })}
          </div>
        </section>
      )}

      {/* 参数与检测 */}
      {!locked && (
        <section style={card}>
          <h2 style={h2}><Cpu size={15} /> 连接参数</h2>
          <div style={formGrid}>
            <Field label="接口地址 base_url">
              <input value={draft.base_url} onChange={(e) => { setDraft({ ...draft, base_url: e.target.value }); setTestToken('') }}
                placeholder="https://api.example.com/v1" style={input} />
            </Field>
            <Field label="模型名 model">
              <input value={draft.model} onChange={(e) => { setDraft({ ...draft, model: e.target.value }); setTestToken('') }}
                placeholder="deepseek-v4-pro" style={input} />
            </Field>
            <Field label="API key（留空则用已保存的）">
              <input type="password" value={draft.api_key} onChange={(e) => { setDraft({ ...draft, api_key: e.target.value }); setTestToken('') }}
                placeholder={llm.api_key_masked ? `已保存 ${llm.api_key_masked}` : '粘贴你的 key'} style={input} />
            </Field>
            <Field label="schema 清洗">
              <select value={draft.sanitize} onChange={(e) => setDraft({ ...draft, sanitize: e.target.value })} style={input}>
                <option value="auto">auto（按模型名自动）</option>
                <option value="1">1 · 强制清洗</option>
                <option value="0">0 · 不清洗</option>
              </select>
            </Field>
          </div>
          <div style={{ display: 'flex', gap: 10, marginTop: 12, flexWrap: 'wrap' }}>
            <button onClick={() => void runTest()} disabled={!canTest} style={primaryBtn(!canTest)}>
              {testing ? <><Loader2 size={13} style={{ animation: 'mcspin 1s linear infinite' }} /> 检测中…（最长约 85 秒）</> : '三项检测'}
            </button>
            <button onClick={() => void save()} disabled={!testToken || saving} style={primaryBtn(!testToken || saving)}>
              {saving ? '保存中…' : <><Save size={13} /> 保存并热生效</>}
            </button>
          </div>
          <p style={sub}>
            保存前必须三项检测全部通过。检测不通过就保存，问题会推迟到你发第一条消息时才暴露，
            那时候看到的只是「没有回复」。
          </p>

          {result && (
            <div style={{ marginTop: 12 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <Tag ok={result.ok}>{result.ok ? '三项全部通过' : '未通过'}</Tag>
                <span style={{ fontSize: 12, color: HUNTER.INK_F }}>总耗时 {(result.elapsed_ms / 1000).toFixed(2)} 秒</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 10 }}>
                {result.checks.map((c, i) => (
                  <div key={i} style={{ border: `1px solid ${HUNTER.LINE}`, borderRadius: 8, padding: '8px 10px', background: c.ok ? HUNTER.PAPER : HUNTER.PAPER3 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
                      {c.ok ? <CheckCircle2 size={14} color={HUNTER.SUCCESS} /> : <XCircle size={14} color={HUNTER.UP} />}
                      <b style={{ fontSize: 13 }}>{i + 1}. {c.name}</b>
                      <span style={{ fontSize: 12, color: HUNTER.INK_F }}>{(c.elapsed_ms / 1000).toFixed(2)} 秒</span>
                    </div>
                    <div style={{ fontSize: 12.5, color: HUNTER.INK_S, marginTop: 3 }}>{c.message}</div>
                    {c.warn && (
                      <div style={{ fontSize: 12, color: HUNTER.TAG_WARN_FG, marginTop: 4, display: 'flex', gap: 5 }}>
                        <AlertTriangle size={12} style={{ flexShrink: 0, marginTop: 2 }} /> {c.warn}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {/* 单价 */}
      <section style={card}>
        <h2 style={h2}>单价（用于费用看板）</h2>
        <p style={sub}>
          单位：{prices?.unit === 'per_1m_tokens' ? '每百万 Token' : prices?.unit || '每百万 Token'}，币种可选 USD / CNY。
          你填的单价优先于内置表；留空且内置表也没有时，金额显示「—」，只统计 Token。
          按你填的单价核算，不等于服务商账单。
        </p>
        <div style={{ fontSize: 12.5, color: HUNTER.INK_S, marginBottom: 10 }}>
          当前模型 <b>{draft.model || '（未填）'}</b>：
          {userPrice
            ? <> 你填的单价 <b>{userPrice.input} / {userPrice.output} {userPrice.currency}</b></>
            : currentBuiltinPrice
              ? <> 内置官方单价 <b>{currentBuiltinPrice.input_per_1m} / {currentBuiltinPrice.output_per_1m} USD</b>（{currentBuiltinPrice.checked_at || '日期不明'} 核对）</>
              : <> 没有可查单价 —— 看板金额会显示「—」</>}
        </div>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <Field label="输入单价 / 1M"><input value={priceIn} onChange={(e) => setPriceIn(e.target.value)} placeholder="如 0.75" style={{ ...input, width: 120 }} /></Field>
          <Field label="输出单价 / 1M"><input value={priceOut} onChange={(e) => setPriceOut(e.target.value)} placeholder="如 3.75" style={{ ...input, width: 120 }} /></Field>
          <Field label="币种">
            <select value={priceCur} onChange={(e) => setPriceCur(e.target.value)} style={{ ...input, width: 100 }}>
              <option value="USD">USD</option><option value="CNY">CNY</option>
            </select>
          </Field>
          <button onClick={() => void savePrice()} disabled={!draft.model.trim() || savingPrice} style={primaryBtn(!draft.model.trim() || savingPrice)}>
            {savingPrice ? '保存中…' : '保存单价'}
          </button>
        </div>
        <p style={{ ...sub, marginTop: 8 }}>
          汇率：1 USD = {prices?.fx?.usd_cny ?? 7.2} CNY · {prices?.fx?.as_of || '—'} · 可配置（管理员）。
          汇率是配置值，不是实时行情。
        </p>
      </section>
    </div>
  )
}

// ── 小组件与样式 ─────────────────────────────────────────────────

function Fact({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ fontSize: 11.5, color: HUNTER.INK_F }}>{label}</div>
      <div style={{ fontSize: 13, color: HUNTER.INK, marginTop: 2, wordBreak: 'break-all', fontFamily: mono ? 'monospace' : 'inherit' }}>{value}</div>
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12, color: HUNTER.INK_F }}>
      {label}{children}
    </label>
  )
}

function Tag({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  return <span style={{
    padding: '2px 8px', borderRadius: 999, fontSize: 11.5, fontWeight: 600,
    background: ok ? HUNTER.TAG_OK_BG : '#FBEDEA', color: ok ? HUNTER.TAG_OK_FG : HUNTER.UP,
  }}>{children}</span>
}

const card: React.CSSProperties = { background: '#fff', border: `1px solid ${HUNTER.LINE}`, borderRadius: 12, padding: '14px 16px' }
const h2: React.CSSProperties = { display: 'flex', alignItems: 'center', gap: 7, fontSize: 14, fontWeight: 600, color: HUNTER.INK, margin: '0 0 10px' }
const sub: React.CSSProperties = { fontSize: 12, color: HUNTER.INK_F, lineHeight: 1.8, margin: '8px 0 0' }
const grid3: React.CSSProperties = { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }
const formGrid: React.CSSProperties = { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12 }
const presetGrid: React.CSSProperties = { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(190px, 1fr))', gap: 10, marginTop: 10 }
const presetCard: React.CSSProperties = { textAlign: 'left', border: `1px solid ${HUNTER.LINE}`, borderRadius: 10, padding: '10px 12px', cursor: 'pointer', fontFamily: 'inherit' }
const input: React.CSSProperties = { width: '100%', boxSizing: 'border-box', padding: '7px 9px', border: `1px solid ${HUNTER.LINE}`, borderRadius: 8, fontSize: 13, color: HUNTER.INK, background: '#fff', fontFamily: 'inherit' }
const errStyle: React.CSSProperties = { padding: '9px 12px', borderRadius: 8, border: `1px solid ${HUNTER.UP}`, color: HUNTER.UP, fontSize: 13, background: '#fff' }
const okStyle: React.CSSProperties = { padding: '9px 12px', borderRadius: 8, border: `1px solid ${HUNTER.SUCCESS}`, color: HUNTER.SUCCESS, fontSize: 13, background: '#fff' }
const loadingStyle: React.CSSProperties = { display: 'flex', alignItems: 'center', gap: 8, padding: 24, fontSize: 13, color: HUNTER.INK_F }
const lockBox: React.CSSProperties = { display: 'flex', gap: 8, marginTop: 12, padding: '10px 12px', borderRadius: 8, border: `1px solid ${HUNTER.TAG_WARN_FG}`, background: HUNTER.PAPER3, color: HUNTER.INK_S, fontSize: 12.5, lineHeight: 1.8 }
const ghostBtn: React.CSSProperties = { display: 'inline-flex', alignItems: 'center', gap: 5, padding: '6px 11px', fontSize: 12.5, borderRadius: 8, border: `1px solid ${HUNTER.LINE}`, background: '#fff', color: HUNTER.INK_S, cursor: 'pointer', fontFamily: 'inherit' }
function primaryBtn(disabled: boolean): React.CSSProperties {
  return { display: 'inline-flex', alignItems: 'center', gap: 5, padding: '7px 13px', fontSize: 12.5, borderRadius: 8, border: `1px solid ${HUNTER.THEME}`, background: disabled ? HUNTER.PAPER2 : HUNTER.THEME, color: disabled ? HUNTER.INK_F : '#fff', cursor: disabled ? 'not-allowed' : 'pointer', fontFamily: 'inherit' }
}
