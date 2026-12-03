"""纯图片/截图简易解析器（支持 .png / .jpg / .jpeg / .webp）。
为避免服务端解析器遇到图片报 400 不支持文件类型，将图片直接转为结构化 ParsedDocument，
支持作为附件在对话中正常挂载与传递。
"""
from __future__ import annotations

import base64
from pathlib import Path

from app.services.doc_parser.base import ParsedDocument, ParsedPage


def parse_image_bytes(raw_bytes: bytes, filename: str) -> ParsedDocument:
    ext = Path(filename).suffix.lower().lstrip(".") or "png"
    mime_type = "image/png" if ext == "png" else f"image/{ext}"
    b64_str = base64.b64encode(raw_bytes).decode("ascii")
    data_url = f"data:{mime_type};base64,{b64_str}"

    page_content = f"![{filename}]({data_url})"
    page = ParsedPage(
        page_no=1,
        page_title="图片附件",
        content_md=page_content,
        char_count=len(page_content),
        table_count=0,
        has_table=False,
        used_ocr=False,
    )

    return ParsedDocument(
        filename=filename,
        file_ext=ext,
        total_pages=1,
        total_chars=len(page_content),
        table_count=0,
        ocr_page_count=0,
        inject_mode="full",
        toc=[],
        detected_stocks=[],
        summary_md=f"[已上传图片/截图附件: {filename}]",
        full_md=page_content,
        pages=[page],
        extra_meta={"kind": "image", "mime": mime_type, "data_url": data_url},
    )
