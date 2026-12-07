/**
 * 研究项目 API 客户端 · /api/v1/research/*
 *
 * 走同源相对路径，由 apps/web/app/api/[...path]/route.ts 转发到 api 容器。
 * 鉴权沿用现有 hunter_token（localStorage），与服务端 AuthMiddleware 一致。
 */

function getToken(): string {
  if (typeof window === 'undefined') return ''
  return localStorage.getItem('hunter_token') || ''
}

function authHeaders(): Record<string, string> {
  const t = getToken()
  const h: Record<string, string> = { 'Content-Type': 'application/json' }
  if (t) h['Authorization'] = `Bearer ${t}`
  return h
}

export class ResearchApiError extends Error {
  status: number
  detail: any
  constructor(status: number, detail: any, message?: string) {
    super(message || (typeof detail === 'string' ? detail : detail?.message) || `HTTP ${status}`)
    this.status = status
    this.detail = detail
  }
}

async function req<T = any>(method: string, path: string, body?: any): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: authHeaders(),
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store',
  })
  const text = await res.text().catch(() => '')
  let data: any = null
  try { data = text ? JSON.parse(text) : null } catch { data = text }
  if (!res.ok) {
    throw new ResearchApiError(res.status, data?.detail ?? data, data?.detail?.message || data?.message)
  }
  return data as T
}

// ── 类型 ────────────────────────────────────────────────────────────────

export interface ResearchProject {
  id: string
  title: string
  description: string
  status: 'active' | 'archived'
  default_template: string
  scope_key: string
  scope_label: string
  auto_created: boolean
  item_count: number
  asset_count?: number | null
  last_captured_at?: string | null
  last_report_status?: string | null
  last_report_id?: string | null
  created_at?: string
  updated_at?: string
}

export interface ResearchAsset {
  id: string
  role: string
  mime: string
  width?: number
  height?: number
  bytes?: number
  caption: string
  url: string
  meta?: Record<string, any>
}

export interface ResearchItem {
  id: string
  project_id: string
  source_kind: string
  source_key: string
  source_session_id?: string | null
  source_message_id?: string | null
  source_task_id?: string | null
  display_title: string
  title: string
  original_title: string
  user_note: string
  section_key?: string | null
  sort_index: number
  is_included: boolean
  tags: string[]
  artifact_type: 'markdown' | 'html'
  content_md?: string | null
  content_html?: string | null
  content_json?: Record<string, any>
  facts: Record<string, any>
  symbol?: string | null
  symbol_name?: string | null
  market?: string | null
  data_as_of?: string | null
  source_model?: string | null
  captured_at?: string | null
  assets: ResearchAsset[]
}

export interface ProjectDetail extends ResearchProject {
  items: ResearchItem[]
  assets_total?: number
  excluded_count?: number
}

export interface SuggestCandidate {
  project_id: string
  title: string
  item_count: number
  scope_key: string
  scope_label?: string
  auto_created?: boolean
  match?: string
  score?: number
  updated_at?: string | null
}

export interface SuggestResponse {
  scope_key: string
  scope_label: string
  suggested_project_name: string
  candidates: SuggestCandidate[]
  action: 'use_existing' | 'create_new' | 'choose'
  snapshot_title?: string
  data_as_of?: string | null
  asset_count?: number
}

export interface CollectSource {
  session_id?: string
  message_id?: string
  task_id?: string
  artifact_short_id?: string
  file_id?: string
  page_or_sheet?: string | number
}

export interface CollectPayload {
  source_kind: 'chat_message' | 'kpred' | 'debate' | 'artifact' | 'upload' | 'manual'
  source: CollectSource
  snapshot: Record<string, any>
  assets?: Array<{ role: string; data_url: string; caption?: string; meta?: Record<string, any> }>
  tags?: string[]
  user_note?: string
  display_title?: string
}

export interface CollectResult {
  item_id?: string
  project_id?: string
  project_title?: string
  duplicated?: boolean
  created_project?: boolean
  asset_count?: number
  title?: string
  scope_key?: string
  scope_label?: string
  suggested_project_name?: string
  action?: string
  candidates?: SuggestCandidate[]
}

export interface OutlineSection {
  key: string
  title: string
  item_ids: string[]
}

export interface OutlineResponse {
  outline: OutlineSection[]
  sections?: OutlineSection[]
  conflicts: any[]
  citation_map: Record<string, number>
  stats: Record<string, any>
  cached?: boolean
  generated_at?: string
}

export interface ResearchReport {
  report_id: string
  id: string
  project_id: string
  title: string
  status: string
  stats: Record<string, any>
  outline: any
  audit_passed?: boolean | null
  html_bytes?: number
  md_bytes?: number
  pdf_bytes?: number
  generated_at?: string | null
  download_url: string
  downloads?: {
    html: string
    pdf: string
    md: string
  }
  pdf_available?: boolean
  share_short_id?: string | null
  share_published_at?: string | null
  share_expires_at?: string | null
  share_view_count?: number
}

export interface ShareResponse {
  short_id: string
  url: string
  published_at?: string | null
  expires_at?: string | null
  view_count: number
  allow_download?: boolean
}

export interface ShareStatusResponse {
  is_shared: boolean
  short_id?: string | null
  url?: string | null
  published_at?: string | null
  expires_at?: string | null
  revoked_at?: string | null
  view_count: number
  last_viewed_at?: string | null
  allow_download?: boolean
}

// ── 项目 ────────────────────────────────────────────────────────────────

export function listProjects(params: {
  offset?: number; limit?: number; status?: string; q?: string
} = {}): Promise<{ items: ResearchProject[]; total: number }> {
  const qs = new URLSearchParams()
  if (params.offset) qs.set('offset', String(params.offset))
  if (params.limit) qs.set('limit', String(params.limit))
  if (params.status) qs.set('status', params.status)
  if (params.q) qs.set('q', params.q)
  return req('GET', `/api/v1/research/projects${qs.toString() ? `?${qs}` : ''}`)
}

export function createProject(body: {
  title: string; description?: string; scope_key?: string; scope_label?: string
  default_template?: string
}): Promise<ResearchProject> {
  return req('POST', '/api/v1/research/projects', body)
}

export function getProject(id: string): Promise<ProjectDetail> {
  return req('GET', `/api/v1/research/projects/${encodeURIComponent(id)}`)
}

export function patchProject(id: string, body: Partial<ResearchProject>): Promise<ResearchProject> {
  return req('PATCH', `/api/v1/research/projects/${encodeURIComponent(id)}`, body)
}

export function deleteProject(id: string): Promise<any> {
  return req('DELETE', `/api/v1/research/projects/${encodeURIComponent(id)}`)
}

// ── 推荐 / 收藏 ─────────────────────────────────────────────────────────

export function suggestProject(payload: CollectPayload): Promise<SuggestResponse> {
  return req('POST', '/api/v1/research/projects/suggest', payload)
}

export function collect(payload: CollectPayload & { project_id?: string | null; auto_create?: boolean }): Promise<CollectResult> {
  return req('POST', '/api/v1/research/collect', payload)
}

export function collectToProject(projectId: string, payload: CollectPayload): Promise<CollectResult> {
  return req('POST', `/api/v1/research/projects/${encodeURIComponent(projectId)}/items`, payload)
}

export function collectBatch(projectId: string, body: {
  items: CollectPayload[]
  auto_route?: boolean
  auto_create?: boolean
  preview?: boolean
}): Promise<any> {
  return req('POST', `/api/v1/research/projects/${encodeURIComponent(projectId)}/items:batch`, body)
}

export function listItems(projectId: string): Promise<{ items: ResearchItem[]; count: number }> {
  return req('GET', `/api/v1/research/projects/${encodeURIComponent(projectId)}/items`)
}

export function patchItem(itemId: string, body: {
  display_title?: string; user_note?: string; tags?: string[]
  sort_index?: number; is_included?: boolean; section_key?: string
}): Promise<ResearchItem> {
  return req('PATCH', `/api/v1/research/items/${encodeURIComponent(itemId)}`, body)
}

export function deleteItem(itemId: string): Promise<any> {
  return req('DELETE', `/api/v1/research/items/${encodeURIComponent(itemId)}`)
}

export function getCollected(sessionId: string, messageIds: string[]): Promise<{ items: Record<string, string[]> }> {
  const qs = new URLSearchParams({ session_id: sessionId, message_ids: messageIds.join(',') })
  return req('GET', `/api/v1/research/collected?${qs}`)
}

// ── 大纲 / 报告 ─────────────────────────────────────────────────────────

export function buildOutline(projectId: string): Promise<OutlineResponse> {
  return req('POST', `/api/v1/research/projects/${encodeURIComponent(projectId)}/outline`, {
    template: 'equity_research_v1',
    force: true,
  })
}

export function createReport(projectId: string, options: Record<string, any> = {}): Promise<ResearchReport> {
  return req('POST', `/api/v1/research/projects/${encodeURIComponent(projectId)}/reports`, {
    template: 'equity_research_v1',
    options: { include_cover: true, include_toc: true, disclaimer: true, ...options },
  })
}

export function getReport(reportId: string): Promise<ResearchReport> {
  return req('GET', `/api/v1/research/reports/${encodeURIComponent(reportId)}`)
}

/** 资产/下载接口要带 Authorization，不能直接 <img src> / <a href>。 */
async function fetchBlob(path: string): Promise<Blob> {
  const res = await fetch(path, { headers: authHeaders(), cache: 'no-store' })
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    throw new ResearchApiError(res.status, text)
  }
  return res.blob()
}

export async function fetchAssetObjectUrl(assetId: string): Promise<string> {
  const blob = await fetchBlob(`/api/v1/research/assets/${encodeURIComponent(assetId)}`)
  return URL.createObjectURL(blob)
}

export async function downloadReportFile(
  reportId: string,
  filename?: string,
  format: 'html' | 'pdf' | 'md' = 'html',
): Promise<void> {
  const blob = await fetchBlob(
    `/api/v1/research/reports/${encodeURIComponent(reportId)}/download?format=${encodeURIComponent(format)}`,
  )
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename || `research-report.${format}`
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

export function createReportShare(
  reportId: string,
  expiresInDays: number = 30,
  rotate: boolean = false,
  allowDownload: boolean = true,
): Promise<ShareResponse> {
  return req('POST', `/api/v1/research/reports/${encodeURIComponent(reportId)}/share`, {
    expires_in_days: expiresInDays,
    rotate,
    allow_download: allowDownload,
  })
}

export function getReportShare(reportId: string): Promise<ShareStatusResponse> {
  return req('GET', `/api/v1/research/reports/${encodeURIComponent(reportId)}/share`)
}

export function revokeReportShare(reportId: string): Promise<{ revoked: boolean }> {
  return req('DELETE', `/api/v1/research/reports/${encodeURIComponent(reportId)}/share`)
}

export function captureResearchItem(itemId: string): Promise<{
  item_id: string
  already_captured: boolean
  captured: boolean
  asset_count: number
  new_asset_count: number
  assets: Array<{ role: string; caption: string }>
  asset_capture: string
  error?: string | null
}> {
  return req('POST', `/api/v1/research/items/${encodeURIComponent(itemId)}/capture`)
}

