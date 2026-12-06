'use client'
/**
 * 研究项目列表页 · /research
 *
 * P0：项目卡片（条目数 / 图表数 / 最近收藏 / 最近报告状态）、搜索、新建、打开。
 * 样式沿用 Hunter 米金风（app/lib/hunter-theme.ts），不引新 UI 库。
 */
import { useEffect, useMemo, useState } from 'react'
import { useRouter } from 'next/navigation'
import { ArrowLeft, Folder, Plus, Search, RefreshCw, Star } from 'lucide-react'
import { HUNTER } from '../lib/hunter-theme'
import {
  createProject,
  listProjects,
  ResearchApiError,
  type ResearchProject,
} from '../chat/lib/researchClient'

function fmtDate(value?: string | null): string {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
}

function reportStatusText(status?: string | null): string {
  if (!status) return '未生成报告'
  if (status === 'ready') return '报告已生成'
  if (status === 'generating' || status === 'queued') return '报告生成中'
  if (status === 'failed') return '报告生成失败'
  return status
}

export default function ResearchProjectsPage() {
  const router = useRouter()
  const [ready, setReady] = useState(false)
  const [loading, setLoading] = useState(true)
  const [projects, setProjects] = useState<ResearchProject[]>([])
  const [error, setError] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const [tab, setTab] = useState<'all' | 'active' | 'archived'>('all')
  const [newTitle, setNewTitle] = useState('')
  const [creating, setCreating] = useState(false)

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await listProjects({ limit: 50, status: tab === 'all' ? undefined : tab })
      setProjects(data.items || [])
    } catch (e: any) {
      setError(e?.message || String(e))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      let token = localStorage.getItem('hunter_token')
      if (!token) {
        const { ensureLocalSession } = await import('../lib/localSession')
        token = await ensureLocalSession()
      }
      if (cancelled) return
      if (!token) { router.push('/login'); return }
      setReady(true)
      await load()
    })()
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => { if (ready) void load() /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [tab])

  const filtered = useMemo(() => {
    const key = q.trim().toLowerCase()
    if (!key) return projects
    return projects.filter((p) =>
      p.title.toLowerCase().includes(key) ||
      (p.scope_label || '').toLowerCase().includes(key) ||
      (p.scope_key || '').toLowerCase().includes(key),
    )
  }, [projects, q])

  const handleCreate = async () => {
    const title = newTitle.trim()
    if (!title || creating) return
    setCreating(true)
    setError(null)
    try {
      const p = await createProject({ title })
      setProjects((prev) => [p, ...prev])
      setNewTitle('')
      router.push(`/research/projects/${p.id}`)
    } catch (e: any) {
      if (e instanceof ResearchApiError && e.status === 409) {
        setError('同名项目已存在，请换一个名字。')
      } else {
        setError(e?.message || String(e))
      }
    } finally {
      setCreating(false)
    }
  }

  const tabBtn = (key: 'all' | 'active' | 'archived', label: string) => (
    <button
      type="button"
      onClick={() => setTab(key)}
      style={{
        padding: '6px 13px', borderRadius: 999, fontSize: 12.5, fontWeight: 600,
        border: `1px solid ${tab === key ? HUNTER.THEME : HUNTER.LINE}`,
        background: tab === key ? HUNTER.BRAND_PALE : '#fff',
        color: tab === key ? HUNTER.THEME : HUNTER.INK_F,
        cursor: 'pointer', fontFamily: 'inherit',
      }}
    >
      {label}
    </button>
  )

  return (
    <div style={{ minHeight: '100vh', background: HUNTER.BG, color: HUNTER.INK, fontFamily: HUNTER.SANS }}>
      <style>{`
        .rp-wrap{max-width:1120px;margin:0 auto;padding:24px 20px 60px;}
        .rp-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px;}
        .rp-card{background:${HUNTER.PAPER};border:1px solid ${HUNTER.LINE};border-radius:${HUNTER.R_LG}px;
          padding:16px;display:flex;flex-direction:column;gap:10px;min-width:0;
          transition:box-shadow .15s,border-color .15s;cursor:pointer;}
        .rp-card:hover{border-color:${HUNTER.THEME};box-shadow:${HUNTER.SHADOW};}
        .rp-title{font-family:${HUNTER.SERIF};font-size:17px;font-weight:700;color:${HUNTER.COPPER3};
          overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
        .rp-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;}
        .rp-actions{display:flex;gap:8px;margin-top:auto;padding-top:6px;}
        .rp-btn{padding:6px 12px;border-radius:8px;border:1px solid ${HUNTER.LINE};background:#fff;
          color:${HUNTER.INK_S};font-size:12.5px;font-weight:600;cursor:pointer;font-family:inherit;}
        .rp-btn-primary{background:${HUNTER.THEME};border-color:${HUNTER.THEME};color:#fff;}
        @media(max-width:560px){
          .rp-wrap{padding:16px 12px 48px;}
          .rp-grid{grid-template-columns:1fr;}
          .rp-head{flex-direction:column;align-items:stretch !important;}
          .rp-new{width:100%;}
        }
      `}</style>

      <div className="rp-wrap">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 6 }}>
          <a href="/chat" style={{
            display: 'inline-flex', alignItems: 'center', gap: 5, color: HUNTER.INK_F,
            fontSize: 13, textDecoration: 'none',
          }}>
            <ArrowLeft size={14} /> 返回对话
          </a>
        </div>

        <div className="rp-head" style={{ display: 'flex', alignItems: 'flex-end', gap: 16, marginBottom: 18 }}>
          <div style={{ flex: 1 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Star size={20} style={{ color: HUNTER.THEME }} />
              <h1 style={{
                margin: 0, fontFamily: HUNTER.SERIF, fontSize: 26,
                color: HUNTER.COPPER3, letterSpacing: '.02em',
              }}>研究项目</h1>
            </div>
            <div style={{ fontSize: 13, color: HUNTER.INK_F, marginTop: 6 }}>
              对话里的研究内容逐条收藏到这里；系统按标的 / 主题自动建议项目，导出时每个数字都能回到条目快照里核对。
            </div>
          </div>
          <div className="rp-new" style={{ display: 'flex', gap: 8, minWidth: 280 }}>
            <input
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') void handleCreate() }}
              placeholder="新建项目名称…"
              style={{
                flex: 1, minWidth: 0, padding: '9px 12px', fontSize: 13,
                border: `1px solid ${HUNTER.LINE}`, borderRadius: HUNTER.R_SM,
                background: '#fff', color: HUNTER.INK, outline: 'none', fontFamily: 'inherit',
              }}
            />
            <button type="button" className="rp-btn rp-btn-primary"
              onClick={handleCreate} disabled={creating}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
              <Plus size={14} /> {creating ? '创建中…' : '新建'}
            </button>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 16, flexWrap: 'wrap' }}>
          {tabBtn('all', '全部')}
          {tabBtn('active', '进行中')}
          {tabBtn('archived', '已归档')}
          <div style={{ marginLeft: 'auto', position: 'relative', minWidth: 200, flex: '0 1 260px' }}>
            <Search size={14} style={{ position: 'absolute', left: 10, top: 9, color: HUNTER.INK_F }} />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="搜索项目名 / 范围"
              style={{
                width: '100%', padding: '8px 10px 8px 30px', fontSize: 13,
                border: `1px solid ${HUNTER.LINE}`, borderRadius: HUNTER.R_SM,
                background: '#fff', color: HUNTER.INK, outline: 'none',
                boxSizing: 'border-box', fontFamily: 'inherit',
              }}
            />
          </div>
          <button type="button" className="rp-btn" onClick={() => void load()} title="刷新"
            style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <RefreshCw size={13} /> 刷新
          </button>
        </div>

        {error && (
          <div style={{
            marginBottom: 14, padding: '9px 12px', borderRadius: HUNTER.R_SM,
            background: '#FBEDEA', border: '1px solid #E6C0BA', color: HUNTER.UP, fontSize: 12.5,
          }}>{error}</div>
        )}

        {loading ? (
          <div style={{ padding: '48px 0', textAlign: 'center', color: HUNTER.INK_F, fontSize: 13 }}>
            正在加载研究项目…
          </div>
        ) : filtered.length === 0 ? (
          <div style={{
            padding: '56px 24px', textAlign: 'center', background: HUNTER.PAPER,
            border: `1px dashed ${HUNTER.LINE}`, borderRadius: HUNTER.R_LG,
          }}>
            <Folder size={28} style={{ color: HUNTER.LINE_STRONG }} />
            <div style={{ marginTop: 10, fontFamily: HUNTER.SERIF, fontSize: 16, color: HUNTER.COPPER3 }}>
              {q ? '没有匹配的项目' : '还没有研究项目'}
            </div>
            <div style={{ marginTop: 6, fontSize: 12.5, color: HUNTER.INK_F }}>
              {q ? '换个关键词试试。' : '去对话里点 assistant 消息下的「☆ 收藏」，系统会自动建议项目。'}
            </div>
          </div>
        ) : (
          <div className="rp-grid">
            {filtered.map((p) => (
              <div key={p.id} className="rp-card" role="button" tabIndex={0}
                onClick={() => router.push(`/research/projects/${p.id}`)}
                onKeyDown={(e) => { if (e.key === 'Enter') router.push(`/research/projects/${p.id}`) }}>
                <div className="rp-title" title={p.title}>{p.title}</div>
                <div className="rp-row">
                  {p.scope_label && (
                    <span style={{
                      fontSize: 11, padding: '1px 7px', borderRadius: 999,
                      background: HUNTER.BRAND_PALE, color: HUNTER.THEME,
                      border: `1px solid ${HUNTER.LINE}`, maxWidth: '100%',
                      overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                    }}>{p.scope_label}</span>
                  )}
                  {p.auto_created && (
                    <span style={{
                      fontSize: 11, padding: '1px 7px', borderRadius: 999,
                      background: HUNTER.TAG_WARN_BG, color: HUNTER.TAG_WARN_FG,
                    }}>系统建议</span>
                  )}
                  {p.status === 'archived' && (
                    <span style={{ fontSize: 11, color: HUNTER.INK_F }}>已归档</span>
                  )}
                </div>
                <div style={{ fontSize: 12.5, color: HUNTER.INK_S }}>
                  {p.item_count} 条 · {p.asset_count ?? 0} 张图
                </div>
                <div style={{ fontSize: 11.5, color: HUNTER.INK_F }}>
                  最近收藏 {fmtDate(p.last_captured_at || p.updated_at)} · {reportStatusText(p.last_report_status)}
                </div>
                <div className="rp-actions" onClick={(e) => e.stopPropagation()}>
                  <button type="button" className="rp-btn rp-btn-primary"
                    onClick={() => router.push(`/research/projects/${p.id}`)}>
                    打开
                  </button>
                  <button type="button" className="rp-btn"
                    onClick={() => router.push(`/research/projects/${p.id}?action=report`)}>
                    导出
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
