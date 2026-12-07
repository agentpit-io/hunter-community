/**
 * 研究项目研报公开分享页 · /public/research/[shortId]
 *
 * 方案第五章：
 *   - SSR fetch 内部公开接口 GET /api/public/research/reports/{short_id}
 *   - robots: noindex, nofollow
 *   - 顶部品牌栏 + 下载 PDF / Markdown 按钮（受 allow_download 控制）
 *   - 中间 iframe 渲染研报自包含 HTML
 *   - 底部 Hunter 投研工作台 CTA
 */
import type { Metadata } from 'next'
import { notFound } from 'next/navigation'
import Link from 'next/link'
import PublicReportView from './PublicReportView'

interface PublicReport {
  short_id: string
  title: string
  generated_at?: string | null
  view_count: number
  allow_download: boolean
  html_content: string
}

async function fetchReport(shortId: string, host: string, proto: string): Promise<PublicReport | null> {
  const base = process.env.HERMES_API_INTERNAL_URL || `${proto}://${host}`
  try {
    const res = await fetch(`${base}/api/public/research/reports/${encodeURIComponent(shortId)}`, {
      cache: 'no-store',
    })
    if (!res.ok) return null
    return res.json()
  } catch {
    return null
  }
}

async function resolveHost(): Promise<{ host: string; proto: string }> {
  const { headers } = await import('next/headers')
  const h = await headers()
  const host = h.get('host') || 'localhost:3000'
  const proto = h.get('x-forwarded-proto') || (host.startsWith('localhost') ? 'http' : 'https')
  return { host, proto }
}

export async function generateMetadata({ params }: { params: Promise<{ shortId: string }> }): Promise<Metadata> {
  const { shortId } = await params
  const { host, proto } = await resolveHost()
  const report = await fetchReport(shortId, host, proto)
  if (!report) {
    return {
      title: '研报不存在或已失效 · Hunter',
      robots: { index: false, follow: false },
    }
  }
  return {
    title: `${report.title} · Hunter 研报分享`,
    description: `收录于猎鹿人（Hunter）投研档案库。`,
    robots: { index: false, follow: false },
  }
}

export default async function PublicResearchReportPage({ params }: { params: Promise<{ shortId: string }> }) {
  const { shortId } = await params
  const { host, proto } = await resolveHost()
  const report = await fetchReport(shortId, host, proto)
  if (!report) notFound()

  return <PublicReportView report={report} />
}
