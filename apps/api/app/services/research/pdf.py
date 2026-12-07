# -*- coding: utf-8 -*-
"""研究项目研报 · PDF 导出服务。

方案第三章要求：
  1. 服务端无头浏览器 Playwright Chromium 将研报 HTML 渲染为 A4 PDF；
  2. 打印媒体仿真：emulate_media(media="print") 触发 @media print CSS；
  3. 缓存机制：首次下载时生成并写入 pdf_storage_key，记录 pdf_bytes、pdf_generated_at；
  4. 降级机制：Playwright / Chromium 不可用时抛出 BrowserUnavailable，返回 503 与错误码。
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Optional

from loguru import logger

from app.services.research import browser as browser_mod
from app.services.research import projects as projects_mod
from app.services.research import report_renderer
from app.services.research.assets import research_root


def pdf_available() -> bool:
    """检查服务端 Playwright 与 Chromium 是否就绪。"""
    if os.getenv("RESEARCH_PDF_ENABLED", "true").strip().lower() in ("0", "false", "no", "off"):
        return False
    return browser_mod.playwright_available()


def ensure_report_pdf(owner: str, report_row: dict) -> tuple[bytes, str]:
    """确保报告的 PDF 已生成。返回 (pdf_bytes, filename)。

    如果已生成且文件存在，直接读取；否则动态调用无头浏览器渲染并写库。
    """
    if not pdf_available():
        raise browser_mod.BrowserUnavailable("PDF 渲染引擎不可用")

    report_id = str(report_row["id"])
    title = report_row.get("title") or "研报"
    filename = f"{title}.pdf"

    pdf_key = report_row.get("pdf_storage_key")
    if pdf_key:
        cached = report_renderer.read_report_file(pdf_key)
        if cached:
            return cached, filename

    # 需动态渲染：读取 html
    html_key = report_row.get("html_storage_key")
    if not html_key:
        raise ValueError("报告 HTML 存储路径不存在")

    html_bytes = report_renderer.read_report_file(html_key)
    if not html_bytes:
        raise ValueError("报告 HTML 文件不存在")
    html_text = html_bytes.decode("utf-8")

    # 确定输出文件路径
    root = os.path.abspath(research_root())
    rel_key = f"{owner}/{report_row['project_id']}/reports/{report_id}.pdf"
    abs_out_path = os.path.abspath(os.path.join(root, rel_key))

    file_size = browser_mod.html_to_pdf(html_text, abs_out_path)
    now = datetime.now(timezone.utc)

    # 页数统计（可选 PyMuPDF / fitz）
    page_count = None
    try:
        import fitz  # PyMuPDF
        with fitz.open(abs_out_path) as doc:
            page_count = doc.page_count
    except Exception as e:
        logger.debug("[research.pdf] PyMuPDF 获取页数跳过: {}", e)

    conn = projects_mod.connect()
    try:
        with conn:
            with projects_mod.cursor(conn) as cur:
                cur.execute(
                    """UPDATE hunter_research.report
                          SET pdf_storage_key = %s,
                              pdf_bytes = %s,
                              pdf_generated_at = %s,
                              page_count = COALESCE(%s, page_count),
                              updated_at = NOW()
                        WHERE id = %s AND owner_user_id = %s""",
                    (rel_key, file_size, now, page_count,
                     projects_mod._uuid(report_id), owner),
                )
    finally:
        conn.close()

    with open(abs_out_path, "rb") as f:
        data = f.read()
    return data, filename
