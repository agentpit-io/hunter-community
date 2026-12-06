'use client'
/**
 * 收藏到研究项目 · 弹窗
 *
 * 流程（方案 5.2.1 / 6.1）：
 *   1. 打开时先调 /projects/suggest，按内容推荐项目；
 *   2. 展示「推荐项目（匹配度）/ 新建建议 / 其它项目」；
 *   3. 用户可改标题、标签、备注，确认后写入；
 *   4. 收藏后显示结果（含“已在项目中”），不静默失败。
 *
 * 自动分拣只给出建议，最终写哪个项目由用户确认 —— 不擅自合并、不混装。
 */
import { useEffect, useMemo, useState } from 'react'
import { Star, X, FolderPlus, Folder, Check, AlertCircle } from 'lucide-react'
import { HUNTER } from '../../lib/hunter-theme'
import {
  collectToProject,
  createProject,
  listProjects,
  suggestProject,
  ResearchApiError,
  type CollectPayload,
  type CollectResult,
  type ResearchProject,
  type SuggestResponse,
} from '../lib/researchClient'

interface Props {
  open: boolean
  payload: CollectPayload | null
  onClose: () => void
  onCollected?: (result: CollectResult) => void
}

function fmtDate(value?: string | null): string {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
}

function matchPct(score?: number): string {
  if (typeof score !== 'number') return ''
  return `${Math.round(Math.max(0, Math.min(1, score)) * 100)}%`
}

export default function CollectToProjectModal({ open, payload, onClose, onCollected }: Props) {
  const [loading, setLoading] = useState(false)
  const [suggest, setSuggest] = useState<SuggestResponse | null>(null)
  const [projects, setProjects] = useState<ResearchProject[]>([])
  const [selected, setSelected] = useState<string>('new')
  const [newTitle, setNewTitle] = useState('')
  const [title, setTitle] = useState('')
  const [tagText, setTagText] = useState('')
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [result, setResult] = useState<CollectResult | null>(null)

  useEffect(() => {
    if (!open || !payload) return
    let cancelled = false
    setLoading(true)
    setError(null)
    setResult(null)
    setSuggest(null)
    setProjects([])
    setTitle(String(payload.snapshot?.title || ''))
    setTagText((payload.tags || payload.snapshot?.tags || []).join(' '))
    setNote(String(payload.user_note || ''))
    Promise.all([
      suggestProject(payload),
      listProjects({ limit: 50 }),
    ])
      .then(([sg, list]) => {
        if (cancelled) return
        setSuggest(sg)
        setProjects(list.items || [])
        if (sg.action === 'use_existing' && sg.candidates?.[0]) {
          setSelected(sg.candidates[0].project_id)
        } else {
          setSelected('new')
        }
        setNewTitle(sg.suggested_project_name || '')
      })
      .catch((e: any) => {
        if (cancelled) return
        setError(e?.message || String(e))
      })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [open, payload])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !submitting) onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, submitting, onClose])

  const candidateIds = useMemo(
    () => new Set((suggest?.candidates || []).map((c) => c.project_id)),
    [suggest],
  )
  const otherProjects = useMemo(
    () => projects.filter((p) => !candidateIds.has(p.id)),
    [projects, candidateIds],
  )

  if (!open || !payload) return null

  const assetCount = payload.assets?.length || 0
  const dataAsOf = payload.snapshot?.data_as_of
  const captureMissing = payload.snapshot?.capture === 'missing' || (assetCount === 0 && /kpred|debate/.test(payload.source_kind))

  const body = (withAssets: boolean): CollectPayload => ({
    ...payload,
    assets: withAssets ? payload.assets : undefined,
    tags: tagText.split(/[\s,，]+/).map((s) => s.trim()).filter(Boolean).slice(0, 30),
    user_note: note.slice(0, 2000),
    display_title: title.trim() === String(payload.snapshot?.title || '').trim() ? '' : title.trim(),
  })

  const submit = async (withAssets = true) => {
    if (submitting) return
    setSubmitting(true)
    setError(null)
    try {
      let projectId = selected
      if (selected === 'new') {
        const created = await createProject({
          title: newTitle.trim() || suggest?.suggested_project_name || '研究项目',
          scope_key: suggest?.scope_key || '',
          scope_label: suggest?.scope_label || '',
        })
        projectId = created.id
      }
      const r = await collectToProject(projectId, body(withAssets))
      setResult(r)
      onCollected?.(r)
    } catch (e: any) {
      if (e instanceof ResearchApiError && e.status === 409) {
        const detail = e.detail || {}
        if (detail.error === 'duplicate_title') {
          setError('同名项目已存在，请在「其它项目」里选择或换一个名字。')
          const list = await listProjects({ limit: 50 }).catch(() => null)
          if (list) setProjects(list.items || [])
        } else if (detail.error === 'multiple_candidates') {
          setError('同一研究范围有多个项目，请选择要收藏到哪一个。')
          setSuggest((prev) => prev ? { ...prev, candidates: detail.candidates || prev.candidates, action: 'choose' } : prev)
          setSelected('new')
        } else {
          setError(e.message)
        }
      } else if (e instanceof ResearchApiError && e.status === 422 && withAssets && assetCount > 0) {
        setError(`${e.message}。可以只收藏文字。`)
      } else {
        setError(e?.message || String(e))
      }
    } finally {
      setSubmitting(false)
    }
  }

  const overlay: React.CSSProperties = {
    position: 'fixed', inset: 0, zIndex: 260,
    background: 'rgba(33,28,24,0.42)',
    display: 'flex', alignItems: 'center', justifyContent: 'center',
    padding: 12,
  }
  const card: React.CSSProperties = {
    width: 'min(560px, 100%)', maxHeight: '90vh', overflowY: 'auto',
    background: HUNTER.PAPER, borderRadius: HUNTER.R_LG,
    border: `1px solid ${HUNTER.LINE}`, boxShadow: HUNTER.SHADOW,
    color: HUNTER.INK, fontFamily: HUNTER.SANS,
  }
  const sectionTitle: React.CSSProperties = {
    fontSize: 11, letterSpacing: '.12em', color: HUNTER.INK_F,
    textTransform: 'uppercase', fontWeight: 700, margin: '16px 0 6px',
  }
  const rowBase: React.CSSProperties = {
    display: 'flex', alignItems: 'center', gap: 8, width: '100%',
    padding: '9px 10px', borderRadius: HUNTER.R_SM,
    border: `1px solid ${HUNTER.LINE}`, background: '#fff',
    cursor: 'pointer', textAlign: 'left', fontFamily: 'inherit',
    color: HUNTER.INK, fontSize: 13, marginBottom: 6,
  }
  const inputStyle: React.CSSProperties = {
    width: '100%', padding: '8px 10px', fontSize: 13,
    border: `1px solid ${HUNTER.LINE}`, borderRadius: HUNTER.R_SM,
    background: '#fff', color: HUNTER.INK, fontFamily: 'inherit',
    outline: 'none', boxSizing: 'border-box',
  }

  return (
    <div style={overlay} onMouseDown={(e) => { if (e.target === e.currentTarget && !submitting) onClose() }}>
      <div style={card} role="dialog" aria-modal="true" aria-label="收藏到研究项目">
        {/* 头部 */}
        <div style={{
          display: 'flex', alignItems: 'center', gap: 8,
          padding: '14px 16px', borderBottom: `1px solid ${HUNTER.LINE}`,
          position: 'sticky', top: 0, background: HUNTER.PAPER, zIndex: 2,
        }}>
          <Star size={16} style={{ color: HUNTER.THEME }} />
          <div style={{ fontWeight: 700, fontSize: 15 }}>收藏到研究项目</div>
          <button type="button" onClick={onClose} disabled={submitting}
            aria-label="关闭"
            style={{ marginLeft: 'auto', background: 'none', border: 'none', cursor: 'pointer', color: HUNTER.INK_F }}>
            <X size={18} />
          </button>
        </div>

        <div style={{ padding: '4px 16px 16px' }}>
          {result ? (
            <div style={{ padding: '20px 0' }}>
              <div style={{
                display: 'flex', alignItems: 'center', gap: 8,
                color: HUNTER.SUCCESS, fontWeight: 700, fontSize: 14,
              }}>
                <Check size={18} />
                {result.duplicated ? '这条已经在项目里了' : '已收藏'}
              </div>
              <div style={{ marginTop: 8, fontSize: 13, color: HUNTER.INK_S }}>
                项目：{result.project_title || projects.find((p) => p.id === result.project_id)?.title || '研究项目'}
                {result.asset_count ? ` · ${result.asset_count} 张图` : ''}
              </div>
              <div style={{ display: 'flex', gap: 8, marginTop: 18 }}>
                {result.project_id && (
                  <a href={`/research/projects/${result.project_id}`}
                    style={{
                      padding: '8px 14px', borderRadius: HUNTER.R_SM,
                      background: HUNTER.THEME, color: '#fff', fontSize: 13,
                      fontWeight: 600, textDecoration: 'none',
                    }}>
                    查看项目
                  </a>
                )}
                <button type="button" onClick={onClose}
                  style={{
                    padding: '8px 14px', borderRadius: HUNTER.R_SM,
                    border: `1px solid ${HUNTER.LINE}`, background: '#fff',
                    color: HUNTER.INK_S, fontSize: 13, cursor: 'pointer',
                  }}>
                  完成
                </button>
              </div>
            </div>
          ) : loading ? (
            <div style={{ padding: '28px 0', color: HUNTER.INK_F, fontSize: 13 }}>正在匹配研究项目…</div>
          ) : (
            <>
              {/* 推荐 */}
              <div style={sectionTitle}>推荐（按内容自动匹配）</div>
              {suggest?.candidates?.length ? (
                suggest.candidates.map((c) => {
                  const active = selected === c.project_id
                  return (
                    <button key={c.project_id} type="button"
                      onClick={() => setSelected(c.project_id)}
                      style={{
                        ...rowBase,
                        borderColor: active ? HUNTER.THEME : HUNTER.LINE,
                        background: active ? HUNTER.BRAND_PALE : '#fff',
                      }}>
                      <span style={{
                        width: 14, height: 14, borderRadius: '50%',
                        border: `2px solid ${active ? HUNTER.THEME : HUNTER.LINE}`,
                        display: 'inline-block', flexShrink: 0,
                        boxShadow: active ? `inset 0 0 0 3px ${HUNTER.BRAND_PALE}` : 'none',
                        background: active ? HUNTER.THEME : 'transparent',
                      }} />
                      <span style={{ flex: 1, minWidth: 0 }}>
                        <span style={{ display: 'block', fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {c.title}
                        </span>
                        <span style={{ fontSize: 11, color: HUNTER.INK_F }}>
                          {c.item_count} 条 · 范围：{c.scope_label || c.scope_key}
                        </span>
                      </span>
                      {matchPct(c.score) && (
                        <span style={{ fontSize: 11, color: HUNTER.THEME, fontWeight: 700 }}>
                          匹配 {matchPct(c.score)}
                        </span>
                      )}
                    </button>
                  )
                })
              ) : (
                <div style={{ fontSize: 12, color: HUNTER.INK_F, marginBottom: 6 }}>
                  这个研究范围还没有项目，建议新建一个。
                </div>
              )}

              {/* 新建 */}
              <button type="button" onClick={() => setSelected('new')}
                style={{
                  ...rowBase,
                  borderColor: selected === 'new' ? HUNTER.THEME : HUNTER.LINE,
                  background: selected === 'new' ? HUNTER.BRAND_PALE : '#fff',
                }}>
                <FolderPlus size={15} style={{ color: HUNTER.THEME, flexShrink: 0 }} />
                <span style={{ flex: 1, minWidth: 0 }}>
                  <span style={{ display: 'block', fontWeight: 600 }}>新建项目</span>
                  <span style={{ fontSize: 11, color: HUNTER.INK_F }}>
                    {suggest?.scope_key ? `范围：${suggest.scope_label || suggest.scope_key}` : '系统会按标的 / 主题自动命名'}
                  </span>
                </span>
              </button>
              {selected === 'new' && (
                <input
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="项目名称（系统建议，可改）"
                  style={{ ...inputStyle, marginBottom: 10 }}
                />
              )}

              {/* 其它项目 */}
              {otherProjects.length > 0 && (
                <>
                  <div style={sectionTitle}>其它项目</div>
                  <div style={{ maxHeight: 180, overflowY: 'auto' }}>
                    {otherProjects.map((p) => {
                      const active = selected === p.id
                      return (
                        <button key={p.id} type="button" onClick={() => setSelected(p.id)}
                          style={{
                            ...rowBase,
                            borderColor: active ? HUNTER.THEME : HUNTER.LINE,
                            background: active ? HUNTER.BRAND_PALE : '#fff',
                          }}>
                          <Folder size={14} style={{ color: HUNTER.INK_F, flexShrink: 0 }} />
                          <span style={{ flex: 1, minWidth: 0 }}>
                            <span style={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                              {p.title}
                            </span>
                            <span style={{ fontSize: 11, color: HUNTER.INK_F }}>
                              {p.item_count} 条 · 最近 {fmtDate(p.last_captured_at || p.updated_at)}
                              {p.auto_created ? ' · 系统建议' : ''}
                            </span>
                          </span>
                        </button>
                      )
                    })}
                  </div>
                </>
              )}

              {/* 标题 / 标签 / 备注 */}
              <div style={sectionTitle}>本条内容</div>
              <label style={{ fontSize: 12, color: HUNTER.INK_S }}>标题</label>
              <input value={title} onChange={(e) => setTitle(e.target.value)}
                style={{ ...inputStyle, margin: '4px 0 10px' }} />
              <label style={{ fontSize: 12, color: HUNTER.INK_S }}>标签（空格分隔）</label>
              <input value={tagText} onChange={(e) => setTagText(e.target.value)}
                placeholder="个股研究 Kronos"
                style={{ ...inputStyle, margin: '4px 0 10px' }} />
              <label style={{ fontSize: 12, color: HUNTER.INK_S }}>备注（可选）</label>
              <textarea value={note} onChange={(e) => setNote(e.target.value)}
                rows={2} placeholder="我自己的一句话…"
                style={{ ...inputStyle, margin: '4px 0 4px', resize: 'vertical' }} />

              <div style={{
                marginTop: 10, padding: '8px 10px', background: HUNTER.PAPER3,
                borderRadius: HUNTER.R_SM, fontSize: 12, color: HUNTER.INK_S,
                border: `1px solid ${HUNTER.LINE}`,
              }}>
                将收藏：文字{assetCount ? ` + ${assetCount} 张图` : ''}
                {captureMissing ? '（图表未截到，只收藏文字；不会生成假图）' : ''}
                <br />
                数据时间：{dataAsOf || '—（原报告未提供）'}
              </div>

              {error && (
                <div style={{
                  display: 'flex', gap: 6, alignItems: 'flex-start',
                  marginTop: 10, padding: '8px 10px', borderRadius: HUNTER.R_SM,
                  background: '#FBEDEA', border: '1px solid #E6C0BA',
                  color: HUNTER.UP, fontSize: 12,
                }}>
                  <AlertCircle size={14} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span style={{ flex: 1 }}>{error}</span>
                  {assetCount > 0 && (
                    <button type="button" onClick={() => submit(false)} disabled={submitting}
                      style={{
                        border: `1px solid ${HUNTER.UP}`, background: 'transparent',
                        color: HUNTER.UP, borderRadius: 4, padding: '2px 8px',
                        fontSize: 11, cursor: 'pointer', whiteSpace: 'nowrap',
                      }}>
                      只收藏文字
                    </button>
                  )}
                </div>
              )}

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 16 }}>
                <button type="button" onClick={onClose} disabled={submitting}
                  style={{
                    padding: '8px 16px', borderRadius: HUNTER.R_SM,
                    border: `1px solid ${HUNTER.LINE}`, background: '#fff',
                    color: HUNTER.INK_S, fontSize: 13, cursor: 'pointer',
                  }}>
                  取消
                </button>
                <button type="button" onClick={() => submit(true)} disabled={submitting}
                  style={{
                    padding: '8px 18px', borderRadius: HUNTER.R_SM, border: 'none',
                    background: submitting ? HUNTER.COPPER2 : HUNTER.THEME,
                    color: '#fff', fontSize: 13, fontWeight: 700,
                    cursor: submitting ? 'default' : 'pointer',
                  }}>
                  {submitting ? '收藏中…' : '收藏'}
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
