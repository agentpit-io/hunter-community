# -*- coding: utf-8 -*-
"""研究资产 · 图片校验、重编码、落盘与鉴权读取。

安全边界（方案 5.2 第 5 步、9.2）：
  · 只接受 image/png、image/jpeg、image/webp；
  · 单张原始数据 ≤ 5MB，单条 ≤ 8 张，合计 ≤ 15MB；
  · 用 Pillow 打开并重新编码为 WebP（最长边 1600px、质量 85），
    剥离 EXIF 与任何潜在脚本；不把原始上传字节直接落盘；
  · 目录形如 {HUNTER_RESEARCH_DIR}/{owner}/{project}/{item}/，
    读取走鉴权接口，不挂公开静态目录。
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
from typing import Optional

from loguru import logger

ALLOWED_MIME = {"image/png", "image/jpeg", "image/webp"}
ALLOWED_ROLES = {
    "kline", "score", "factors", "prediction_table",
    "full_page", "uploaded_page", "cover", "other",
}
MAX_ONE_BYTES = 5 * 1024 * 1024
MAX_COUNT = 8
MAX_TOTAL_BYTES = 15 * 1024 * 1024
MAX_EDGE = 1600
WEBP_QUALITY = 85

_DATA_URL_RE = re.compile(r"^data:(image/(?:png|jpeg|jpg|webp));base64,(.+)$", re.IGNORECASE | re.S)


class AssetError(ValueError):
    """资产不合法：消息直接给前端看（HTTP 422）。"""


def research_root() -> str:
    # 每次读取环境变量：测试与本地 dev 可以指到 /tmp，不污染默认路径。
    return os.getenv("HUNTER_RESEARCH_DIR", "/var/hunter-research")


def _safe_seg(value: str) -> str:
    s = re.sub(r"[^0-9A-Za-z._@\-]+", "_", str(value or "unknown"))
    return s[:120] or "unknown"


def _decode_data_url(data_url: str) -> tuple[str, bytes]:
    m = _DATA_URL_RE.match((data_url or "").strip())
    if not m:
        raise AssetError("图片格式不支持：只允许 PNG / JPEG / WebP 的 data URL")
    mime = m.group(1).lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    try:
        raw = base64.b64decode(m.group(2), validate=True)
    except Exception:
        raise AssetError("图片 base64 解码失败")
    if not raw:
        raise AssetError("图片内容为空")
    if len(raw) > MAX_ONE_BYTES:
        raise AssetError(f"单张图片超过 5MB（当前 {len(raw) / 1024 / 1024:.1f}MB）")
    return mime, raw


def _reencode(raw: bytes) -> tuple[bytes, str, int, int]:
    """重新编码为 WebP，返回 (bytes, mime, width, height)。"""
    try:
        from PIL import Image
    except ImportError as e:      # pragma: no cover - 依赖缺失时明确失败，不静默存原图
        raise AssetError(f"服务端缺少 Pillow，无法安全处理图片：{e}")

    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception:
        raise AssetError("图片无法解析（内容可能已损坏）")

    fmt = (img.format or "").upper()
    if fmt not in {"PNG", "JPEG", "WEBP"}:
        raise AssetError(f"图片格式不支持：{fmt or '未知'}")

    if max(img.size) > MAX_EDGE:
        img.thumbnail((MAX_EDGE, MAX_EDGE))
    if img.mode in {"RGBA", "LA", "P"}:
        # WebP 支持透明；P 模式先转 RGBA，避免调色板丢失
        img = img.convert("RGBA" if img.mode in {"RGBA", "LA", "P"} else "RGB")
    elif img.mode not in {"RGB", "L"}:
        img = img.convert("RGB")

    out = io.BytesIO()
    try:
        img.save(out, format="WEBP", quality=WEBP_QUALITY, method=4)
    except Exception as e:      # pragma: no cover - 个别 Pillow 构建不支持 WebP
        raise AssetError(f"服务端图片重编码失败：{e}")
    data = out.getvalue()
    if len(data) > MAX_ONE_BYTES:
        # 极端情况下重编码后仍超限，再压一次
        out = io.BytesIO()
        img.save(out, format="WEBP", quality=60, method=4)
        data = out.getvalue()
    return data, "image/webp", img.size[0], img.size[1]


def save_assets(cur, owner_user_id: str, project_id: str, item_id: str,
                assets: Optional[list[dict]]) -> list[dict]:
    """校验并保存一批资产；返回落库后的摘要列表。

    任何一张不合法都会抛 AssetError（由路由翻成 422）；调用方负责事务回滚。
    前端未提供图片时传空列表 —— 不生成占位图、不造假图。
    """
    assets = assets or []
    if not assets:
        return []
    if len(assets) > MAX_COUNT:
        raise AssetError(f"单条最多收藏 {MAX_COUNT} 张图（当前 {len(assets)} 张）")

    total_raw = 0
    prepared: list[dict] = []
    for idx, a in enumerate(assets):
        if not isinstance(a, dict):
            raise AssetError("资产条目格式不正确")
        data_url = a.get("data_url") or ""
        mime, raw = _decode_data_url(data_url)
        total_raw += len(raw)
        if total_raw > MAX_TOTAL_BYTES:
            raise AssetError("单条收藏的图片合计超过 15MB")
        data, out_mime, width, height = _reencode(raw)
        role = str(a.get("role") or "other").strip().lower()
        if role not in ALLOWED_ROLES:
            role = "other"
        prepared.append({
            "role": role,
            "data": data,
            "mime": out_mime,
            "width": width,
            "height": height,
            "sha256": hashlib.sha256(data).hexdigest(),
            "caption": str(a.get("caption") or "")[:500],
            "meta": a.get("meta") if isinstance(a.get("meta"), dict) else {},
            "sort_index": int(a.get("sort_index") if a.get("sort_index") is not None else idx),
        })

    root = research_root()
    rel_dir = os.path.join(_safe_seg(owner_user_id), str(project_id), str(item_id))
    abs_dir = os.path.join(root, rel_dir)
    os.makedirs(abs_dir, exist_ok=True)

    out: list[dict] = []
    for idx, a in enumerate(prepared):
        filename = f"{a['role']}_{idx}.webp"
        rel_key = os.path.join(rel_dir, filename).replace(os.sep, "/")
        abs_path = os.path.join(root, rel_key)
        with open(abs_path, "wb") as f:
            f.write(a["data"])
        meta = dict(a["meta"])
        # capture=client：明确记录“这张图是前端截图上传的”，与未来服务端截图区分。
        meta.setdefault("capture", "client")
        cur.execute(
            """
            INSERT INTO hunter_research.item_asset
              (item_id, owner_user_id, role, storage_key, mime, width, height,
               bytes, sha256, caption, sort_index, meta)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
            RETURNING id
            """,
            (item_id, owner_user_id, a["role"], rel_key, a["mime"], a["width"],
             a["height"], len(a["data"]), a["sha256"], a["caption"],
             a["sort_index"], json.dumps(meta, ensure_ascii=False)),
        )
        row = cur.fetchone()
        asset_id = row["id"] if isinstance(row, dict) else row[0]
        out.append({
            "asset_id": str(asset_id),
            "role": a["role"],
            "mime": a["mime"],
            "width": a["width"],
            "height": a["height"],
            "bytes": len(a["data"]),
            "caption": a["caption"],
            "capture": meta.get("capture"),
        })
    logger.info("[research] 资产落盘 item={} count={} dir={}", item_id, len(out), abs_dir)
    return out


def load_asset_bytes(storage_key: str) -> Optional[bytes]:
    """按相对 key 读取资产；路径越界直接拒绝。"""
    key = (storage_key or "").replace("\\", "/").lstrip("/")
    if not key or ".." in key.split("/"):
        return None
    root = os.path.abspath(research_root())
    path = os.path.abspath(os.path.join(root, key))
    if not path.startswith(root + os.sep):
        return None
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def to_data_url(mime: str, data: bytes) -> str:
    return f"data:{mime or 'image/webp'};base64," + base64.b64encode(data).decode("ascii")
