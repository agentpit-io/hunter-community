'use client'

import Link from 'next/link'
import { Copy, Check, Download, FileText } from 'lucide-react'
import { useState } from 'react'
import { HUNTER } from '../../../lib/hunter-theme'

interface PublicReport {
  short_id: string
  title: string
  generated_at?: string | null
  view_count: number
  allow_download: boolean
  html_content: string
}

function fmtDate(iso?: string | null): string {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString('zh-CN', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}

export default function PublicReportView({ report }: { report: PublicReport }) {
  const [copied, setCopied] = useState(false)

  const handleCopyLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {}
  }

  return (
    <div
      style={{
        minHeight: '100vh',
        background: HUNTER.BG,
        fontFamily: HUNTER.SANS,
        color: HUNTER.INK,
        display: 'flex',
        flexDirection: 'column',
      }}
    >
      {/* 品牌顶栏 */}
      <header
        style={{
          background: HUNTER.HEADER_BG,
          color: '#F1EAD6',
          padding: '12px 24px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          borderBottom: '1px solid rgba(255,255,255,0.08)',
          flexShrink: 0,
        }}
      >
        <Link
          href="/"
          style={{ display: 'flex', alignItems: 'center', gap: 10, textDecoration: 'none', color: '#F1EAD6' }}
        >
          <div
            style={{
              width: 30,
              height: 30,
              borderRadius: 8,
              background: HUNTER.THEME,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: 14,
              fontWeight: 800,
              color: '#fff',
              fontFamily: HUNTER.SERIF,
            }}
          >
            猎
          </div>
          <div>
            <div style={{ fontFamily: HUNTER.SERIF, fontSize: 15, fontWeight: 700 }}>
              Hunter · 猎鹿人投研档案
            </div>
            <div style={{ fontSize: 10, color: 'rgba(241,234,214,0.6)', marginTop: 1 }}>
              公开研究报告
            </div>
          </div>
        </Link>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <button
            type="button"
            onClick={handleCopyLink}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              padding: '6px 12px',
              background: 'rgba(255,255,255,0.08)',
              border: '1px solid rgba(255,255,255,0.15)',
              borderRadius: 6,
              color: copied ? '#B6E4B7' : '#F1EAD6',
              fontSize: 12,
              fontFamily: 'inherit',
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            {copied ? <Check size={12} /> : <Copy size={12} />}
            {copied ? '已复制' : '复制链接'}
          </button>
        </div>
      </header>

      {/* 元信息条与下载工具条 */}
      <div
        style={{
          padding: '12px 24px',
          background: HUNTER.PAPER,
          borderBottom: `1px solid ${HUNTER.LINE}`,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 12,
          flexShrink: 0,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <span
            style={{
              padding: '2px 7px',
              background: '#EAF3EB',
              color: HUNTER.DN,
              borderRadius: 3,
              fontSize: 10,
              fontWeight: 700,
              letterSpacing: '0.05em',
            }}
          >
            RESEARCH REPORT
          </span>
          <span style={{ fontFamily: HUNTER.SERIF, fontWeight: 700, color: HUNTER.INK, fontSize: 14 }}>
            {report.title}
          </span>
          <span style={{ fontSize: 11.5, color: HUNTER.INK_F }}>
            生成于 {fmtDate(report.generated_at)} · 浏览 {report.view_count} 次
          </span>
        </div>

        {report.allow_download && (
          <div style={{ display: 'flex', gap: 8 }}>
            <a
              href={`/api/public/research/reports/${encodeURIComponent(report.short_id)}/pdf`}
              download
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 5,
                padding: '5px 12px',
                borderRadius: 6,
                background: HUNTER.THEME,
                color: '#fff',
                fontSize: 12,
                fontWeight: 600,
                textDecoration: 'none',
              }}
            >
              <Download size={13} /> 下载 PDF
            </a>
            <a
              href={`/api/public/research/reports/${encodeURIComponent(report.short_id)}/md`}
              download
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 5,
                padding: '5px 12px',
                borderRadius: 6,
                background: '#fff',
                border: `1px solid ${HUNTER.LINE}`,
                color: HUNTER.INK_S,
                fontSize: 12,
                fontWeight: 600,
                textDecoration: 'none',
              }}
            >
              <FileText size={13} /> 下载 Markdown
            </a>
          </div>
        )}
      </div>

      {/* 报告主体展示 */}
      <div style={{ flex: 1, width: '100%', background: '#F7F3EC', padding: '16px 0' }}>
        <div style={{ maxWidth: '1000px', margin: '0 auto', background: '#fff', boxShadow: '0 4px 20px rgba(0,0,0,0.06)' }}>
          <iframe
            srcDoc={report.html_content}
            sandbox="allow-scripts"
            title={report.title}
            style={{
              width: '100%',
              minHeight: '85vh',
              border: 'none',
              display: 'block',
            }}
          />
        </div>
      </div>

      {/* 底部 CTA */}
      <footer
        style={{
          background: HUNTER.PAPER,
          borderTop: `1px solid ${HUNTER.LINE}`,
          padding: '24px 20px',
          textAlign: 'center',
          fontSize: 13,
          color: HUNTER.INK_F,
        }}
      >
        <div style={{ marginBottom: 8, fontWeight: 600, color: HUNTER.INK }}>
          使用 Hunter（猎鹿人）投研工作台，对话研究自动分拣、一键汇编图文研报。
        </div>
        <Link
          href="/"
          style={{
            color: HUNTER.THEME,
            textDecoration: 'none',
            fontWeight: 700,
          }}
        >
          立即体验 Hunter →
        </Link>
      </footer>
    </div>
  )
}
