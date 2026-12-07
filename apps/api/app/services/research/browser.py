# -*- coding: utf-8 -*-
"""受控无头浏览器 · 补图截图与 PDF 导出共用。

约束（方案 2.3 / 3.3 / 十一）：
  · 全局并发 1（`RESEARCH_BROWSER_CONCURRENCY`），单次 Chromium 约 200–300MB；
  · 只加载报告 HTML：除本地 ECharts 外，所有外部请求一律中断，避免报告里的
    脚本对外发数据；不带任何用户 Cookie；
  · 先等图表画出来（`#chart canvas`）再等动画稳定，截完检查不是空白图；
  · Playwright 未安装 / Chromium 不存在 → 抛 BrowserUnavailable，由调用方
    降级为“原图缺失”或 503，绝不生成空图 / 假 PDF。
"""
from __future__ import annotations

import importlib.util
import io
import os
import threading
from pathlib import Path
from typing import Iterable, Optional

from loguru import logger

_HERE = Path(__file__).resolve().parent
# api/app/services/research → api
_API_ROOT = _HERE.parents[2]
_LOCAL_ECHARTS = _HERE / "static" / "echarts.min.js"

_BROWSER_SEM = threading.Semaphore(
    max(1, int(os.getenv("RESEARCH_BROWSER_CONCURRENCY", "1") or "1"))
)
_AVAILABLE_CACHE: Optional[bool] = None
_AVAILABLE_LOCK = threading.Lock()


class BrowserUnavailable(RuntimeError):
    """Playwright / Chromium 不可用。"""

    code = "PDF_RENDERER_UNAVAILABLE"


class CaptureFailed(RuntimeError):
    """截图 / 渲染失败，携带可落库的错误码。"""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def _browser_path_env() -> None:
    """没配 PLAYWRIGHT_BROWSERS_PATH 时，自动指向 api/.playwright。

    生产部署把 Chromium 装在仓库内的 `.playwright/`，这样升级 / 重启不会
    丢浏览器；环境变量没同步进 pm2 时也能正常工作。
    """
    if os.getenv("PLAYWRIGHT_BROWSERS_PATH"):
        return
    local = _API_ROOT / ".playwright"
    if local.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(local)


def _launch_kwargs() -> dict:
    kwargs: dict = {
        "headless": True,
        "args": ["--no-sandbox", "--disable-dev-shm-usage"],
    }
    exe = os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
    if exe:
        kwargs["executable_path"] = exe
    return kwargs


def playwright_available() -> bool:
    """Playwright 可导入且 Chromium 可执行文件存在。"""
    global _AVAILABLE_CACHE
    with _AVAILABLE_LOCK:
        if _AVAILABLE_CACHE is not None:
            return _AVAILABLE_CACHE
        if importlib.util.find_spec("playwright") is None:
            _AVAILABLE_CACHE = False
            return False
        _browser_path_env()
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                exe = (
                    os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
                    or p.chromium.executable_path
                )
                _AVAILABLE_CACHE = bool(exe and os.path.exists(exe))
        except Exception as e:  # pragma: no cover - 环境相关
            logger.warning("[research.browser] Playwright 不可用: {}", e)
            _AVAILABLE_CACHE = False
        return _AVAILABLE_CACHE


def _route_handler(route):
    """只放行本地 ECharts；其它外部请求全部中断。"""
    url = route.request.url or ""
    if url.startswith(("data:", "about:", "blob:", "file:")):
        route.continue_()
        return
    if "echarts" in url and _LOCAL_ECHARTS.is_file():
        route.fulfill(
            status=200,
            content_type="application/javascript; charset=utf-8",
            body=_LOCAL_ECHARTS.read_bytes(),
        )
        return
    route.abort()


def _png_is_usable(raw: bytes) -> bool:
    """非空、尺寸合理、不是纯色白图。"""
    if not raw or len(raw) < 800:
        return False
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(raw)).convert("RGB")
        width, height = img.size
        if width < 40 or height < 30:
            return False
        extrema = img.getextrema()
        return any(mx - mn > 8 for mn, mx in extrema)
    except Exception:
        return False


def screenshot_selectors(
    html: str,
    selectors: Iterable[tuple[str, str]],
    wait_selector: Optional[str] = "#chart canvas",
    timeout_ms: int = 15000,
    settle_ms: int = 800,
) -> list[dict]:
    """打开 HTML，按选择器截图。

    返回 `[{"role", "selector", "png"}]`；一张都截不到时抛 CaptureFailed。
    """
    if not html:
        raise CaptureFailed("no_html", "报告没有 HTML 内容")
    if not playwright_available():
        raise BrowserUnavailable("Playwright / Chromium 未安装")

    _browser_path_env()
    from playwright.sync_api import TimeoutError as PWTimeout
    from playwright.sync_api import sync_playwright

    selectors = list(selectors)
    with _BROWSER_SEM:
        with sync_playwright() as p:
            browser = p.chromium.launch(**_launch_kwargs())
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.route("**/*", _route_handler)
                try:
                    page.set_content(html, wait_until="networkidle", timeout=timeout_ms)
                except PWTimeout:
                    # 有资源被中断时 networkidle 可能不收敛；DOM 已就绪就继续。
                    logger.warning("[research.browser] set_content 等待超时，继续尝试截图")
                if wait_selector:
                    try:
                        page.wait_for_selector(wait_selector, timeout=min(8000, timeout_ms))
                    except PWTimeout:
                        logger.warning(
                            "[research.browser] 未等到选择器 {}，继续尝试其它区域",
                            wait_selector,
                        )
                page.wait_for_timeout(settle_ms)

                out: list[dict] = []
                for attempt in range(2):
                    out = []
                    for selector, role in selectors:
                        el = page.query_selector(selector)
                        if el is None:
                            continue
                        try:
                            png = el.screenshot(type="png")
                        except Exception as e:
                            logger.warning(
                                "[research.browser] 截图失败 selector={} err={}", selector, e
                            )
                            continue
                        if _png_is_usable(png):
                            out.append({"role": role, "selector": selector, "png": png})
                    if out:
                        break
                    if attempt == 0:
                        page.wait_for_timeout(600)

                if not out:
                    raise CaptureFailed(
                        "no_chart_selector",
                        "没有找到可截图的图表区域（或截图为空白）",
                    )
                return out
            finally:
                browser.close()


def html_to_pdf(html: str, out_path: str, timeout_ms: int = 30000) -> int:
    """把报告 HTML 渲染成 A4 PDF，返回文件字节数。"""
    if not html:
        raise CaptureFailed("no_html", "报告没有 HTML 内容")
    if not playwright_available():
        raise BrowserUnavailable("Playwright / Chromium 未安装")

    _browser_path_env()
    from playwright.sync_api import TimeoutError as PWTimeout
    from playwright.sync_api import sync_playwright

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with _BROWSER_SEM:
        with sync_playwright() as p:
            browser = p.chromium.launch(**_launch_kwargs())
            try:
                page = browser.new_page()
                page.route("**/*", _route_handler)
                try:
                    page.set_content(html, wait_until="load", timeout=timeout_ms)
                except PWTimeout:
                    raise CaptureFailed("pdf_render_timeout", "PDF 渲染超时")
                page.emulate_media(media="print")
                page.pdf(
                    path=out_path,
                    format="A4",
                    print_background=True,
                    prefer_css_page_size=True,
                    margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
                )
            except PWTimeout:
                raise CaptureFailed("pdf_render_timeout", "PDF 渲染超时")
            finally:
                browser.close()
    size = os.path.getsize(out_path)
    if size <= 0:
        try:
            os.remove(out_path)
        except OSError:
            pass
        raise CaptureFailed("pdf_render_failed", "PDF 文件为空")
    return size
