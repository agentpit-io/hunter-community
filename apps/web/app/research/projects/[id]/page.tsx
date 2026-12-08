'use client'
/**
 * 研究项目详情页 · /research/projects/[id]
 *
 * P0：条目列表 + 选中预览 + 确定性大纲 + 同步生成 / 预览 / 下载 HTML 研报。
 * 条目快照不可改；这里只改展示层（标题 / 批注 / 是否纳入导出）。
 */
import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { useParams, useRouter } from 'next/navigation'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  ArrowLeft, FileText, ListTree, Loader2, Download, Eye, Save,
  Trash2, RefreshCw, AlertCircle, CheckCircle2, Share2, Camera, Copy, Check, X,
} from 'lucide-react'
import { HUNTER } from '../../../lib/hunter-theme'
import {
  buildOutline, createReport, createReportShare, deleteItem, downloadReportFile,
  fetchAssetObjectUrl, getProject, getReportShare, patchItem, revokeReportShare,
  captureResearchItem, ResearchApiError,
  type OutlineResponse, type ProjectDetail, type ResearchAsset,
  type ResearchItem, type ResearchReport, type ShareStatusResponse,
} from '../../../chat/lib/researchClient'

function fmt(value: any): string {
  if (value === null || value === undefined || value === '') return '—'
  return String(value)
}

/** 股票编码旁一律带上名称：688111 → 金山办公（688111）。 */
function fmtSymbol(code: any, name: any): string {
  const c = fmt(code)
  const n = fmt(name)
  if (c === '—') return '—'
  return n === '—' || n === c ? c : `${n}（${c}）`
}

/** 只列出真正抓到的条目事实；空字段直接不显示，避免整屏「—」噪声。 */
function buildFactRows(item: any): { label: string; value: string }[] {
  if (!item) return []
  const f = item.facts || {}
  const expected = f.expected_return_pct !== null && f.expected_return_pct !== undefined
    && f.expected_return_pct !== '' ? `${f.expected_return_pct}%` : '—'
  const asOf = fmt(item.data_as_of)
  const rows: [string, string][] = [
    ['标的', fmtSymbol(f.symbol || item.symbol, f.symbol_name || item.symbol_name)],
    ['市场', fmt(f.market || item.market)],
    ['评级 / 决策', fmt(f.rating || f.decision)],
    ['综合评分', fmt(f.composite_score)],
    ['预期收益', expected],
    ['数据时间', asOf === '—' ? '—' : asOf + (f.data_as_of_source === 'created_at'
      ? '（原始数据时间缺失，此为报告生成时间）' : '')],
  ]
  return rows.filter(([, value]) => value && value !== '—')
    .map(([label, value]) => ({ label, value }))
}

function fmtTime(value?: string | null): string {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit',
  })
}

const SOURCE_LABEL: Record<string, string> = {
  chat_message: '对话', kpred: 'Kronos 预测', debate: '多专家辩论',
  artifact: 'Artifact', upload: '上传文件', manual: '手动',
}

function AssetThumb({ asset }: { asset: ResearchAsset }) {
  const [url, setUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let cancelled = false
    void fetchAssetObjectUrl(asset.id)
      .then((u) => { if (cancelled) { URL.revokeObjectURL(u); return } setUrl(u) })
      .catch(() => { if (!cancelled) setFailed(true) })
    return () => { cancelled = true }
  }, [asset.id])
  useEffect(() => () => { if (url) URL.revokeObjectURL(url) }, [url])
  if (failed) {
    return <div style={{ fontSize: 11, color: HUNTER.INK_F }}>原图缺失</div>
  }
  if (!url) {
    return <div style={{ width: 72, height: 50, background: HUNTER.PAPER2, borderRadius: 4 }} />
  }
  return (
    <a href={url} target="_blank" rel="noreferrer" title={asset.caption || asset.role}>
      <img src={url} alt={asset.caption || asset.role}
        style={{
          width: 72, height: 50, objectFit: 'cover', borderRadius: 4,
          border: `1px solid ${HUNTER.LINE}`, display: 'block',
        }} />
    </a>
  )
}

export default function ResearchProjectDetailPage() {
  const params = useParams<{ id: string }>()
  const router = useRouter()
  const projectId = String(params?.id || '')

  const [ready, setReady] = useState(false)
  const [loading, setLoading] = useState(true)
  const [project, setProject] = useState<ProjectDetail | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [outline, setOutline] = useState<OutlineResponse | null>(null)
  const [report, setReport] = useState<ResearchReport | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [noteDraft, setNoteDraft] = useState('')
  const [titleDraft, setTitleDraft] = useState('')
  const [saving, setSaving] = useState(false)
  const [capturing, setCapturing] = useState(false)
  const [outlining, setOutlining] = useState(false)
  const [generating, setGenerating] = useState(false)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const previewUrlRef = useRef<string | null>(null)

  // 分享弹窗状态
  const [shareModalOpen, setShareModalOpen] = useState(false)
  const [shareLoading, setShareLoading] = useState(false)
  const [shareStatus, setShareStatus] = useState<ShareStatusResponse | null>(null)
  const [shareDays, setShareDays] = useState<number>(30)
  const [shareCopied, setShareCopied] = useState(false)

  const selected = useMemo(
    () => project?.items.find((i) => i.id === selectedId) || null,
    [project, selectedId],
  )
  const factRows = useMemo(() => buildFactRows(selected), [selected])

  const setPreview = (blobUrl: string | null) => {
    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current)
    previewUrlRef.current = blobUrl
    setPreviewUrl(blobUrl)
  }

  useEffect(() => () => {
    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current)
  }, [])

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      const p = await getProject(projectId)
      setProject(p)
      if (!selectedId && p.items?.length) setSelectedId(p.items[0].id)
    } catch (e: any) {
      setError(e?.message || String(e))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      // 生产仓没有 localSession（社区版单用户模式）；沿用全站 hunter_token + /login 流程。
      const token = localStorage.getItem('hunter_token')
      if (cancelled) return
      if (!token) { router.push('/login'); return }
      setReady(true)
      await load()
    })()
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId])

  useEffect(() => {
    if (!selected) return
    setNoteDraft(selected.user_note || '')
    setTitleDraft(selected.display_title || '')
  }, [selected?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const updateLocalItem = (next: ResearchItem) => {
    setProject((prev) => prev ? {
      ...prev,
      items: prev.items.map((i) => i.id === next.id ? next : i),
    } : prev)
  }

  const handleToggleInclude = async (item: ResearchItem) => {
    try {
      const next = await patchItem(item.id, { is_included: !item.is_included })
      updateLocalItem({ ...item, ...next })
      setOutline(null)
    } catch (e: any) {
      setError(e?.message || String(e))
    }
  }

  const handleSaveItem = async () => {
    if (!selected || saving) return
    setSaving(true)
    setError(null)
    try {
      const next = await patchItem(selected.id, {
        user_note: noteDraft,
        display_title: titleDraft,
      })
      updateLocalItem({ ...selected, ...next })
      setNotice('已保存')
      setTimeout(() => setNotice(null), 1800)
    } catch (e: any) {
      setError(e?.message || String(e))
    } finally {
      setSaving(false)
    }
  }

  const handleDeleteItem = async (item: ResearchItem) => {
    if (!window.confirm(`删除条目「${item.title}」？原始快照会一起软删。`)) return
    try {
      await deleteItem(item.id)
      setProject((prev) => prev ? {
        ...prev,
        items: prev.items.filter((i) => i.id !== item.id),
        item_count: Math.max(0, prev.item_count - 1),
      } : prev)
      if (selectedId === item.id) setSelectedId(null)
      setOutline(null)
    } catch (e: any) {
      setError(e?.message || String(e))
    }
  }

  const handleOutline = async () => {
    if (outlining) return
    setOutlining(true)
    setError(null)
    try {
      setOutline(await buildOutline(projectId))
    } catch (e: any) {
      setError(e?.message || String(e))
    } finally {
      setOutlining(false)
    }
  }

  const handleCaptureItem = async (itemId: string) => {
    if (capturing) return
    setCapturing(true)
    setError(null)
    setNotice(null)
    try {
      const res = await captureResearchItem(itemId)
      if (res.new_asset_count > 0) {
        setNotice(`已补齐 ${res.new_asset_count} 张图表`)
      } else if (res.asset_count > 0) {
        setNotice(`图表已存在（共 ${res.asset_count} 张）`)
      } else {
        setNotice(`未提取到图表: ${res.error || '未找到图表元素'}`)
      }
      await load()
    } catch (e: any) {
      setError(e?.message || String(e))
    } finally {
      setCapturing(false)
    }
  }

  const handleOpenShare = async () => {
    if (!report) return
    setShareModalOpen(true)
    setShareLoading(true)
    try {
      const status = await getReportShare(report.report_id)
      setShareStatus(status)
    } catch {
      setShareStatus(null)
    } finally {
      setShareLoading(false)
    }
  }

  const handleCreateShare = async () => {
    if (!report) return
    setShareLoading(true)
    setError(null)
    try {
      const res = await createReportShare(report.report_id, shareDays)
      setShareStatus({
        is_shared: true,
        short_id: res.short_id,
        url: res.url,
        published_at: res.published_at,
        expires_at: res.expires_at,
        view_count: res.view_count,
        allow_download: res.allow_download,
      })
      setNotice('已生成分享链接')
    } catch (e: any) {
      setError(e?.message || String(e))
    } finally {
      setShareLoading(false)
    }
  }

  const handleRevokeShare = async () => {
    if (!report || !window.confirm('确定撤销该分享链接？撤销后旧链接将立即失效变 404。')) return
    setShareLoading(true)
    try {
      await revokeReportShare(report.report_id)
      setShareStatus((prev) => prev ? { ...prev, is_shared: false, url: null } : null)
      setNotice('已撤销公开分享')
    } catch (e: any) {
      setError(e?.message || String(e))
    } finally {
      setShareLoading(false)
    }
  }

  const handleCopyShareUrl = async () => {
    if (!shareStatus?.url) return
    try {
      await navigator.clipboard.writeText(shareStatus.url)
      setShareCopied(true)
      setTimeout(() => setShareCopied(false), 1500)
    } catch {}
  }

  const handleReport = async () => {
    if (generating) return
    setGenerating(true)
    setError(null)
    setNotice(null)
    try {
      const r = await createReport(projectId)
      setReport(r)
      setNotice('研报已生成')
      // 预览：带 Authorization 取 blob，再交给 iframe
      try {
        const res = await fetch(r.download_url, {
          headers: { Authorization: `Bearer ${localStorage.getItem('hunter_token') || ''}` },
          cache: 'no-store',
        })
        if (res.ok) setPreview(URL.createObjectURL(await res.blob()))
      } catch { /* 预览失败不影响下载 */ }
    } catch (e: any) {
      setError(e?.message || String(e))
    } finally {
      setGenerating(false)
    }
  }

  useEffect(() => {
    if (!ready) return
    if (typeof window !== 'undefined' && window.location.search.includes('action=report')) {
      void handleReport()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready])

  if (!ready || (loading && !project)) {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: HUNTER.BG, color: HUNTER.INK_F }}>
        加载中…
      </div>
    )
  }

  if (!project) {
    return (
      <div style={{ minHeight: '100vh', background: HUNTER.BG, padding: 32, color: HUNTER.INK }}>
        <a href="/research" style={{ color: HUNTER.THEME }}>← 返回项目列表</a>
        <div style={{ marginTop: 14, color: HUNTER.UP }}>{error || '项目不存在或无权访问'}</div>
      </div>
    )
  }

  const includedCount = project.items.filter((i) => i.is_included).length
  const assetCount = project.items.reduce((n, i) => n + (i.assets?.length || 0), 0)

  return (
    <div style={{ minHeight: '100vh', background: HUNTER.BG, color: HUNTER.INK, fontFamily: HUNTER.SANS }}>
      <style>{`
        .rd-wrap{max-width:1280px;margin:0 auto;padding:20px 18px 60px;}
        .rd-grid{display:grid;grid-template-columns:280px minmax(0,1fr) 300px;gap:14px;align-items:start;}
        .rd-panel{background:${HUNTER.PAPER};border:1px solid ${HUNTER.LINE};border-radius:${HUNTER.R_LG}px;}
        .rd-item{padding:10px 12px;border-bottom:1px solid ${HUNTER.LINE};cursor:pointer;min-width:0;}
        .rd-item:last-child{border-bottom:none;}
        .rd-item.active{background:${HUNTER.BRAND_PALE};box-shadow:inset 3px 0 0 ${HUNTER.THEME};}
        .rd-item-title{font-size:13px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
        .rd-item-meta{font-size:11px;color:${HUNTER.INK_F};margin-top:2px;}
        .rd-btn{padding:6px 11px;border-radius:8px;border:1px solid ${HUNTER.LINE};background:#fff;
          color:${HUNTER.INK_S};font-size:12.5px;font-weight:600;cursor:pointer;font-family:inherit;
          display:inline-flex;align-items:center;gap:5px;}
        .rd-btn-primary{background:${HUNTER.THEME};border-color:${HUNTER.THEME};color:#fff;}
        .rd-btn:disabled{opacity:.55;cursor:default;}
        .rd-kv{display:grid;grid-template-columns:96px minmax(0,1fr);gap:4px 10px;font-size:12.5px;}
        .rd-kv b{color:${HUNTER.INK_F};font-weight:500;}
        @media(max-width:1080px){
          .rd-grid{grid-template-columns:240px minmax(0,1fr);}
          .rd-right{grid-column:1 / -1;}
        }
        @media(max-width:760px){
          .rd-wrap{padding:14px 10px 48px;}
          .rd-grid{grid-template-columns:1fr;}
          .rd-right{grid-column:auto;}
          .rd-hide-mobile{display:none;}
        }
      `}</style>

      <div className="rd-wrap">
        <div style={{ marginBottom: 12 }}>
          <a href="/research" style={{
            display: 'inline-flex', alignItems: 'center', gap: 5,
            color: HUNTER.INK_F, fontSize: 13, textDecoration: 'none',
          }}>
            <ArrowLeft size={14} /> 研究项目
          </a>
        </div>

        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 14, flexWrap: 'wrap', marginBottom: 14 }}>
          <div style={{ flex: 1, minWidth: 220 }}>
            <h1 style={{
              margin: 0, fontFamily: HUNTER.SERIF, fontSize: 25,
              color: HUNTER.COPPER3, lineHeight: 1.3,
            }}>{project.title}</h1>
            <div style={{ marginTop: 6, fontSize: 12.5, color: HUNTER.INK_F, display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
              <span>{project.item_count} 条研究 · {assetCount} 张图 · 导出 {includedCount} 条</span>
              {project.scope_label && <span>范围：{project.scope_label}</span>}
              {project.auto_created && <span>系统建议项目</span>}
              {project.items.some((i) => (i.assets?.length || 0) === 0 && ['kpred', 'debate', 'artifact'].includes(i.source_kind)) && (
                <span style={{ color: '#D97706', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  <span>缺失图 {project.items.filter((i) => (i.assets?.length || 0) === 0 && ['kpred', 'debate', 'artifact'].includes(i.source_kind)).length} 条</span>
                </span>
              )}
            </div>
            {project.description && (
              <div style={{ marginTop: 6, fontSize: 12.5, color: HUNTER.INK_S }}>{project.description}</div>
            )}
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="rd-btn" onClick={() => void load()} disabled={loading}>
              <RefreshCw size={13} /> 刷新
            </button>
            <button type="button" className="rd-btn" onClick={handleOutline} disabled={outlining}>
              {outlining ? <Loader2 size={13} className="spin" /> : <ListTree size={13} />}
              {outlining ? '生成中…' : '生成大纲'}
            </button>
            <button type="button" className="rd-btn rd-btn-primary" onClick={handleReport} disabled={generating}>
              {generating ? <Loader2 size={13} /> : <FileText size={13} />}
              {generating ? '生成中…' : '生成研报'}
            </button>
            {report && (
              <>
                <button type="button" className="rd-btn"
                  onClick={() => void downloadReportFile(report.report_id, `${project.title}-研报.html`, 'html')}>
                  <Download size={13} /> 下载 HTML
                </button>
                <button type="button" className="rd-btn"
                  onClick={() => void downloadReportFile(report.report_id, `${project.title}-研报.pdf`, 'pdf')}>
                  <Download size={13} /> 下载 PDF
                </button>
                <button type="button" className="rd-btn"
                  onClick={() => void downloadReportFile(report.report_id, `${project.title}-研报.md`, 'md')}>
                  <Download size={13} /> 下载 MD
                </button>
                <button type="button" className="rd-btn" onClick={handleOpenShare}>
                  <Share2 size={13} /> 分享链接
                </button>
              </>
            )}
          </div>
        </div>

        {error && (
          <div style={{
            marginBottom: 12, padding: '9px 12px', borderRadius: HUNTER.R_SM,
            background: '#FBEDEA', border: '1px solid #E6C0BA', color: HUNTER.UP,
            fontSize: 12.5, display: 'flex', gap: 6, alignItems: 'center',
          }}>
            <AlertCircle size={14} /> {error}
          </div>
        )}
        {notice && (
          <div style={{
            marginBottom: 12, padding: '9px 12px', borderRadius: HUNTER.R_SM,
            background: HUNTER.TAG_OK_BG, border: `1px solid ${HUNTER.LINE}`,
            color: HUNTER.SUCCESS, fontSize: 12.5, display: 'flex', gap: 6, alignItems: 'center',
          }}>
            <CheckCircle2 size={14} /> {notice}
          </div>
        )}

        <div className="rd-grid">
          {/* 左 · 条目列表 */}
          <div className="rd-panel">
            <div style={{
              padding: '10px 12px', borderBottom: `1px solid ${HUNTER.LINE}`,
              fontSize: 12, fontWeight: 700, color: HUNTER.COPPER3,
              display: 'flex', justifyContent: 'space-between',
            }}>
              <span>条目（{project.items.length}）</span>
              <span style={{ color: HUNTER.INK_F, fontWeight: 500 }}>点击预览</span>
            </div>
            {project.items.length === 0 ? (
              <div style={{ padding: '28px 14px', textAlign: 'center', color: HUNTER.INK_F, fontSize: 12.5 }}>
                还没有条目。去对话里点「☆ 收藏」。
              </div>
            ) : project.items.map((item) => (
              <div key={item.id}
                className={`rd-item${selectedId === item.id ? ' active' : ''}`}
                role="button" tabIndex={0}
                onClick={() => setSelectedId(item.id)}
                onKeyDown={(e) => { if (e.key === 'Enter') setSelectedId(item.id) }}
                style={{ opacity: item.is_included ? 1 : 0.55 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <input type="checkbox" checked={item.is_included}
                    onClick={(e) => e.stopPropagation()}
                    onChange={() => void handleToggleInclude(item)}
                    title={item.is_included ? '纳入导出' : '不纳入导出'}
                    style={{ accentColor: HUNTER.THEME, flexShrink: 0 }} />
                  <div className="rd-item-title" title={item.title}>{item.title}</div>
                </div>
                <div className="rd-item-meta">
                  {SOURCE_LABEL[item.source_kind] || item.source_kind}
                  {item.symbol ? ` · ${fmtSymbol(item.symbol, item.symbol_name)}` : ''}
                  {' · '}{fmt(item.data_as_of)}
                </div>
                {item.assets?.length > 0 && (
                  <div style={{ display: 'flex', gap: 4, marginTop: 6 }}>
                    {item.assets.slice(0, 3).map((a) => <AssetThumb key={a.id} asset={a} />)}
                  </div>
                )}
              </div>
            ))}
          </div>

          {/* 中 · 预览 */}
          <div className="rd-panel" style={{ minWidth: 0 }}>
            {!selected ? (
              <div style={{ padding: '60px 20px', textAlign: 'center', color: HUNTER.INK_F, fontSize: 13 }}>
                左侧选择一条研究内容查看快照。
              </div>
            ) : (
              <div style={{ padding: 16 }}>
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10, flexWrap: 'wrap' }}>
                  <div style={{ flex: 1, minWidth: 200 }}>
                    <input
                      value={titleDraft}
                      onChange={(e) => setTitleDraft(e.target.value)}
                      placeholder={selected.title}
                      style={{
                        width: '100%', padding: '7px 9px', fontSize: 15, fontWeight: 700,
                        fontFamily: HUNTER.SERIF, color: HUNTER.COPPER3,
                        border: `1px solid ${HUNTER.LINE}`, borderRadius: HUNTER.R_SM,
                        background: '#fff', boxSizing: 'border-box', outline: 'none',
                      }}
                    />
                    <div style={{ fontSize: 11.5, color: HUNTER.INK_F, marginTop: 5 }}>
                      {SOURCE_LABEL[selected.source_kind] || selected.source_kind}
                      {' · 收藏 '}{fmtTime(selected.captured_at)}
                      {' · 数据时间 '}{fmt(selected.data_as_of)}
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                    {['kpred', 'debate', 'artifact'].includes(selected.source_kind) && (
                      <button
                        type="button"
                        className="rd-btn"
                        onClick={() => void handleCaptureItem(selected.id)}
                        disabled={capturing}
                        title="从快照 HTML 重新截取图表资产"
                      >
                        <Camera size={13} /> {capturing ? '截图中…' : '补图'}
                      </button>
                    )}
                    <button type="button" className="rd-btn" onClick={handleSaveItem} disabled={saving}>
                      <Save size={13} /> {saving ? '保存中…' : '保存'}
                    </button>
                    <button type="button" className="rd-btn" onClick={() => void handleDeleteItem(selected)}
                      title="删除条目（软删）">
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>

                <div style={{ marginTop: 14, display: 'grid', gridTemplateColumns: 'minmax(0,1fr)', gap: 14 }}>
                  {factRows.length > 0 && (
                    <div>
                      <div style={{ fontSize: 11, letterSpacing: '.12em', color: HUNTER.INK_F, fontWeight: 700, marginBottom: 6 }}>
                        条目事实（报告只引用这里）
                      </div>
                      <div className="rd-kv">
                        {factRows.map((row) => (
                          <Fragment key={row.label}>
                            <b>{row.label}</b><span>{row.value}</span>
                          </Fragment>
                        ))}
                      </div>
                    </div>
                  )}

                  <div>
                    <div style={{ fontSize: 11, letterSpacing: '.12em', color: HUNTER.INK_F, fontWeight: 700, marginBottom: 6 }}>
                      我的批注（会进入报告的对应条目）
                    </div>
                    <textarea
                      value={noteDraft}
                      onChange={(e) => setNoteDraft(e.target.value)}
                      rows={2}
                      placeholder="例如：这条当时判断错了，保留作反例…"
                      style={{
                        width: '100%', padding: '8px 10px', fontSize: 12.5,
                        border: `1px solid ${HUNTER.LINE}`, borderRadius: HUNTER.R_SM,
                        background: '#fff', color: HUNTER.INK, fontFamily: 'inherit',
                        resize: 'vertical', boxSizing: 'border-box', outline: 'none',
                      }}
                    />
                  </div>

                  <div>
                    <div style={{ fontSize: 11, letterSpacing: '.12em', color: HUNTER.INK_F, fontWeight: 700, marginBottom: 6 }}>
                      内容预览（原始快照）
                    </div>
                    <div style={{
                      border: `1px solid ${HUNTER.LINE}`, borderRadius: HUNTER.R_SM,
                      background: '#fff', padding: 10, maxHeight: 620, overflow: 'auto',
                    }}>
                      {selected.artifact_type === 'html' && selected.content_html ? (
                        <iframe
                          srcDoc={selected.content_html}
                          sandbox="allow-scripts"
                          title={selected.title}
                          style={{ width: '100%', height: 520, border: 'none', background: '#fff' }}
                        />
                      ) : selected.content_md ? (
                        <div style={{ fontSize: 13, lineHeight: 1.75 }}>
                          <ReactMarkdown remarkPlugins={[remarkGfm]}>{selected.content_md}</ReactMarkdown>
                        </div>
                      ) : (
                        <div style={{ color: HUNTER.INK_F, fontSize: 12.5 }}>
                          —（原报告未提供正文）
                        </div>
                      )}
                    </div>
                    {selected.assets?.length > 0 && (
                      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
                        {selected.assets.map((a) => <AssetThumb key={a.id} asset={a} />)}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* 右 · 大纲 / 报告 */}
          <div className="rd-panel rd-right" style={{ padding: 14 }}>
            <div style={{ fontSize: 12, fontWeight: 700, color: HUNTER.COPPER3, marginBottom: 8 }}>
              报告大纲
            </div>
            {!outline ? (
              <div style={{ fontSize: 12.5, color: HUNTER.INK_F }}>
                点「生成大纲」按标的 / 主题 / 时间自动分组（代码规则，不调用大模型）。
              </div>
            ) : (
              <>
                <div style={{ fontSize: 11.5, color: HUNTER.INK_F, marginBottom: 8 }}>
                  {outline.stats?.items ?? 0} 条 · {outline.stats?.assets ?? 0} 张图 ·
                  缺失图 {outline.stats?.missing_assets ?? 0} 条 ·
                  冲突 {outline.stats?.conflicts ?? 0}
                </div>
                <ol style={{ margin: 0, paddingLeft: 18, fontSize: 12.5 }}>
                  {(outline.outline || []).map((sec) => (
                    <li key={sec.key} style={{ marginBottom: 6 }}>
                      <span style={{ fontWeight: 600 }}>{sec.title}</span>
                      <span style={{ color: HUNTER.INK_F }}> · {sec.item_ids.length} 条</span>
                    </li>
                  ))}
                </ol>
              </>
            )}

            <div style={{ marginTop: 18, fontSize: 12, fontWeight: 700, color: HUNTER.COPPER3, marginBottom: 8 }}>
              研报
            </div>
            {!report ? (
              <div style={{ fontSize: 12.5, color: HUNTER.INK_F }}>
                同步生成自包含 HTML（CSS 内联、图片 Base64），双击可离线打开。
              </div>
            ) : (
              <>
                <div style={{ fontSize: 12, color: HUNTER.SUCCESS, marginBottom: 6 }}>
                  状态：{report.status === 'ready' ? '已生成' : report.status}
                </div>
                <div style={{ fontSize: 11.5, color: HUNTER.INK_F, marginBottom: 8 }}>
                  {report.stats?.items ?? 0} 条 · {report.stats?.assets ?? 0} 张图 ·
                  {report.html_bytes ? ` ${Math.round(Number(report.html_bytes) / 1024)} KB` : ''}
                </div>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  <button type="button" className="rd-btn rd-btn-primary"
                    onClick={() => void downloadReportFile(report.report_id, `${project.title}-研报.html`)}>
                    <Download size={13} /> 下载 HTML
                  </button>
                  {previewUrl && (
                    <a className="rd-btn" href={previewUrl} target="_blank" rel="noreferrer"
                      style={{ textDecoration: 'none' }}>
                      <Eye size={13} /> 预览
                    </a>
                  )}
                </div>
                {previewUrl && (
                  <iframe src={previewUrl} title="研报预览"
                    style={{
                      width: '100%', height: 360, border: `1px solid ${HUNTER.LINE}`,
                      borderRadius: HUNTER.R_SM, marginTop: 10, background: '#fff',
                    }} />
                )}
                <div style={{ fontSize: 11, color: HUNTER.INK_F, marginTop: 10, lineHeight: 1.6 }}>
                  支持 HTML / PDF / Markdown 导出与公开分享链接。
                </div>
              </>
            )}
          </div>
        </div>
      </div>

      {/* 分享管理弹窗 */}
      {shareModalOpen && (
        <div style={{
          position: 'fixed', inset: 0, zIndex: 999, background: 'rgba(0,0,0,0.45)',
          display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16,
        }}>
          <div style={{
            background: '#fff', borderRadius: HUNTER.R_LG, width: '100%', maxWidth: 480,
            boxShadow: '0 10px 30px rgba(0,0,0,0.18)', overflow: 'hidden',
          }}>
            <div style={{
              padding: '14px 18px', borderBottom: `1px solid ${HUNTER.LINE}`,
              display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            }}>
              <span style={{ fontWeight: 700, fontSize: 14, color: HUNTER.INK }}>研报公开分享</span>
              <button type="button" onClick={() => setShareModalOpen(false)}
                style={{ background: 'none', border: 'none', cursor: 'pointer', color: HUNTER.INK_F }}>
                <X size={16} />
              </button>
            </div>

            <div style={{ padding: '18px' }}>
              <div style={{ fontSize: 12.5, color: HUNTER.INK_S, marginBottom: 14 }}>
                任何人凭链接均可查看本份研报自包含图文。请注意：研报将包含您在条目中填写的个人批注。
              </div>

              {shareStatus?.is_shared && shareStatus.url ? (
                <div>
                  <div style={{
                    padding: '10px 12px', background: HUNTER.BG, border: `1px solid ${HUNTER.LINE}`,
                    borderRadius: HUNTER.R_SM, fontSize: 12, marginBottom: 12, wordBreak: 'break-all',
                    display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8,
                  }}>
                    <span>{shareStatus.url}</span>
                    <button type="button" className="rd-btn" onClick={handleCopyShareUrl}>
                      {shareCopied ? <Check size={12} color={HUNTER.SUCCESS} /> : <Copy size={12} />}
                      {shareCopied ? '已复制' : '复制'}
                    </button>
                  </div>
                  <div style={{ fontSize: 11.5, color: HUNTER.INK_F, marginBottom: 14 }}>
                    已浏览 {shareStatus.view_count} 次 · {shareStatus.expires_at ? `到期时间: ${fmtTime(shareStatus.expires_at)}` : '永久有效'}
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <button type="button" className="rd-btn" onClick={handleCreateShare} disabled={shareLoading}>
                      重新生成链接
                    </button>
                    <button type="button" className="rd-btn" onClick={handleRevokeShare} disabled={shareLoading}
                      style={{ color: HUNTER.UP, borderColor: '#F5C6CB' }}>
                      撤销公开链接
                    </button>
                  </div>
                </div>
              ) : (
                <div>
                  <div style={{ marginBottom: 14 }}>
                    <label style={{ fontSize: 12, fontWeight: 600, color: HUNTER.INK_S, display: 'block', marginBottom: 6 }}>
                      链接有效期
                    </label>
                    <select
                      value={shareDays}
                      onChange={(e) => setShareDays(Number(e.target.value))}
                      style={{
                        width: '100%', padding: '7px 9px', fontSize: 13,
                        border: `1px solid ${HUNTER.LINE}`, borderRadius: HUNTER.R_SM,
                        background: '#fff', outline: 'none',
                      }}
                    >
                      <option value={7}>7 天</option>
                      <option value={30}>30 天</option>
                      <option value={90}>90 天</option>
                      <option value={0}>永久有效</option>
                    </select>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                    <button type="button" className="rd-btn" onClick={() => setShareModalOpen(false)}>
                      取消
                    </button>
                    <button type="button" className="rd-btn rd-btn-primary" onClick={handleCreateShare} disabled={shareLoading}>
                      {shareLoading ? '生成中…' : '创建公开链接'}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
