"""/chat 能力面板 —— 让用户知道"这东西能干什么"。

为什么不直接把 MCP 工具名列给用户看:
    技术上我们有 5 个 MCP 工具(truesource_get_quote / kronos_kronos_forecast …),
    但用户看到 `truesource_get_quote` 既看不懂、也不知道能拿它干嘛。
    所以这里展示的是**能力卡片** —— 用用户的语言描述用途,点一下把提问模板填进输入框。
    底层是 MCP 工具、opencode SKILL、还是一段提示词,用户不需要知道。

三类数据合成一个列表返回:
    ① 内置能力(skills/ 目录下的 SKILL.md)—— 我们维护,所有人一样
    ② 用户对内置能力的覆盖 —— 改名/改模板/关掉(builtin_key 非空)
    ③ 用户自建能力 —— builtin_key 为空
"""
import copy
import json
import logging
import os
import re
import time
from pathlib import Path

import json as _json
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.services import opencode_admin, skill_files, skill_install
from app.services.database import get_conn

log = logging.getLogger(__name__)
router = APIRouter()

# 每人自定义能力上限。
MAX_CUSTOM = int(os.getenv("HUNTER_MAX_CUSTOM_SKILLS", "100"))
MAX_TPL_LEN = 500        # 模板长度上限

# 黄金短名映射表（4~6字以内，彻底杜绝侧栏双列胶囊按钮截断）
SHORT_NAME_MAP: dict[str, str] = {
    "hunter_index_macd_divergence_alert": "大盘背离哨兵",
    "hunter_start_sector_stock_valuation": "真假便宜排雷",
    "hunter_start_company_equity_essence": "赚钱机器体检",
    "hunter_expert_trading_record_exporter": "专家复盘导出",
    "debate": "多专家辩论",
    "stock_deep_analysis": "个股深研",
    "deep_analysis": "个股深研",
    "magic_screener": "魔法选股",
    "stock_screener_builder": "智能选股",
    "forecast": "走势预测",
    "quote": "行情速查",
    "report": "财报要点",
    "compare": "同业对比",
    "thesis": "论点起草",
    "stock_news": "关键新闻",
    "news_signal_digest": "新闻信号",
    "watchlist_daily": "自选日报",
    "watchlist_daily_brief": "自选排雷",
    "portfolio_advice": "组合建议",
    "portfolio_stress": "情景模拟",
    "portfolio_risk_check": "组合风控",
    "risk_profile": "风险画像",
    "fin_daily": "智能模拟盘",
    "daily_market_brief": "市场晨报",
    "announcement_impact": "公告解读",
    "earnings_review": "财报体检",
    "technical_dashboard": "技术面看板",
    "fundamental_scorecard": "基本面评分",
    "after_close_review": "盘后复盘",
    "factor_research": "因子IC检验",
    "etf_dca_planner": "ETF定投",
    "investment_thesis_tracker": "逻辑反证",
    "backtest_quality_auditor": "回测审计",
    "trading_journal": "交易日志",
    "uzi_dcf": "DCF估值",
    "uzi_comps": "同行对标",
    "uzi_lbo": "LBO测试",
    "uzi_segmental_model": "分部建模",
    "uzi_model_update": "模型更新",
    "uzi_initiate": "机构首覆",
    "uzi_ic_memo": "投委备忘",
    "uzi_thesis": "逻辑追踪",
    "uzi_earnings": "财报解读",
    "uzi_catalysts": "催化日历",
    "uzi_screen": "量化筛选",
    "uzi_dd": "尽调清单",
    "uzi_scan_trap": "杀猪盘排查",
    "trap_detector": "杀猪盘排查",
    "uzi_quick_scan": "30秒速判",
    "uzi_panel_only": "评委投票",
    "investor_panel": "大师评审",
    "lhb_analyzer": "龙虎榜分析",
    "uzi_returns": "收益归因",
    "uzi_rebalance": "持仓再平衡",
    "uzi": "投研总调度",
}


def _to_short_name(key: str, raw_name: str) -> str:
    if key in SHORT_NAME_MAP:
        return SHORT_NAME_MAP[key]
    cleaned = raw_name or key
    for prefix in ("UZI · ", "TradingAgents · ", "猎启 · ", "Kronos · ", "智能交易 · ", "魔法筛选器 · ", "UZI "):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):].strip()
    return cleaned[:6] if len(cleaned) > 6 else cleaned


SKILL_PRESET_META: dict[str, dict] = {
    "hunter_expert_trading_record_exporter": {
        "key": "hunter_expert_trading_record_exporter",
        "name": "专家复盘导出",
        "short_name": "专家复盘导出",
        "full_name": "交易观点全记录PDF导出",
        "display_name": "专家复盘导出",
        "icon": "📑",
        "category": "深度复盘",
        "brand": "实战专家交易观点全记录 · 每日报告总结",
        "source_url": "https://hunter.agentpit.io",
        "tags": ["实战专家复盘", "交易观点全记录", "大盘分析研报", "分时实测验真", "预测台账", "PDF与HTML导出"],
        "summary": "对实战专家每日报告总结、画图截图、技术面四件套、预测台账与实盘操作链，对照大盘日K线与241个1分钟分时真值确定性计算，导出14页A4中国红暖调专业研报级PDF与独立HTML。",
        "hint": "交易观点全记录PDF导出 · 每日报告总结 · 241点分时实测验真 · 对错并列预测台账 · 期权倍数确定性换算 · 14页A4中国红PDF与HTML导出",
        "long_desc": "对实战专家每日报告总结、画图截图、技术面四件套、预测台账与实盘操作链，对照大盘日K线与241个1分钟分时真值确定性计算，导出14页A4中国红暖调专业研报级PDF与独立HTML。",
        "sample_prompt": "请调用实战专家交易观点全记录导出工具，对每日报告总结，对照同期大盘真实日K线与关键变盘日241个1分钟分时真值，按九大标准章节生成中国红暖调专业研报级 HTML 与 A4 PDF 文件。",
        "prompt_tpl": "请调用实战专家交易观点全记录导出工具，对每日报告总结，对照同期大盘真实日K线与关键变盘日241个1分钟分时真值，按九大标准章节生成中国红暖调专业研报级 HTML 与 A4 PDF 文件。",
    },
    "hunter_index_macd_divergence_alert": {
        "key": "hunter_index_macd_divergence_alert",
        "name": "大盘背离哨兵",
        "short_name": "大盘背离哨兵",
        "full_name": "大盘多周期MACD背离哨兵",
        "display_name": "大盘背离哨兵",
        "icon": "📈",
        "category": "快速判断",
        "brand": "实战专家 × HunterCode 智能体投研共创实验室",
        "source_url": "https://hunter.agentpit.io",
        "tags": ["大盘抄底逃顶", "分时与日周共振", "MACD顶底背离", "黄金分割空间", "大白话预警"],
        "summary": "穿透上证/创业板/科创50等六大指数的 5m→15m→30m→60m→日→周全周期 MACD，自动捕捉顶底背离齿轮咬合拐点、反弹能管几天及 0.382/0.5/0.618 空间目标。",
        "hint": "大盘多周期MACD背离哨兵 · 大盘抄底逃顶 · 5m→15m→30m→60m→日→周全周期MACD共振 · 顶底背离齿轮咬合 · 黄金分割空间目标",
        "long_desc": "穿透上证/创业板/科创50等六大指数的 5m→15m→30m→60m→日→周全周期 MACD，自动捕捉顶底背离齿轮咬合拐点、反弹能管几天及 0.382/0.5/0.618 空间目标。",
        "sample_prompt": "帮我扫描当前上证指数、创业板指和科创50的 15分钟/30分钟/60分钟/日线 MACD 是否出现底背离或顶背离共振，并告诉我能管几天、黄金分割支撑阻力位在哪",
        "prompt_tpl": "帮我扫描当前上证指数、创业板指和科创50的 15分钟/30分钟/60分钟/日线 MACD 是否出现底背离或顶背离共振，并告诉我能管几天、黄金分割支撑阻力位在哪",
    },
    "hunter_start_company_equity_essence": {
        "key": "hunter_start_company_equity_essence",
        "icon": "🏭",
        "name": "赚钱机器体检",
        "short_name": "赚钱机器体检",
        "full_name": "猎启 · 买股票买赚钱机器体检",
        "display_name": "赚钱机器体检",
        "brand": "猎启 · Hunter Start",
        "source_url": "https://hunter.agentpit.io",
        "prompt_tpl": "用猎启《股票是什么》「买股票就是买公司赚钱机器」四大雷达与三铁律，帮我全面体检 {股票或板块} 是实打实给股东赚钱分红的真印钞机，还是靠蹭热点讲PPT的亏损空壳",
        "hint": "猎启 · 买股票买赚钱机器体检 · 1%股东资产穿透 · 赚钱机器四环账本 · 现金分红+扩产双引擎 · ROE>15%三铁律 · 改名蹭热点空壳排雷",
        "long_desc": "猎启（Hunter Start · 一分钟看懂投资本质）《股票是什么》核心基本面分析法：破除“盯红绿K线炒代码筹码”的散户死穴，用“100万旗舰店拆1万股”还原股东合伙人身份；飞入企业门店、车间、研发与财务金库，穿透检验①盈利创造力（主营与扣非净利润双增+净现比>100%）、②股东回报率（ROE>15%+连续现金分红收租或高ROE扩产增厚每股净资产）、③业务扎实度（真产品真订单）、④炒作泡沫度（扒皮改名蹭热点、产线停摆巨亏的PPT概念空壳）四大雷达表盘与下单前3秒三大铁律。",
        "category": "综合分析",
    },
    "hunter_start_sector_stock_valuation": {
        "key": "hunter_start_sector_stock_valuation",
        "icon": "🛡️",
        "name": "真假便宜排雷",
        "short_name": "真假便宜排雷",
        "full_name": "猎启 · 板块个股真假便宜排雷",
        "display_name": "真假便宜排雷",
        "brand": "猎启 · Hunter Start",
        "source_url": "https://hunter.agentpit.io",
        "prompt_tpl": "用猎启「一分钟看懂投资本质」五维排雷法，对比分析 {板块或股票} 到底谁是真便宜龙头、谁是高PE假便宜或夕阳低估值陷阱",
        "hint": "猎启 · 板块个股真假便宜排雷 · 破除单股标价迷信 · PE静态回本年限 · 同板块对比 · 净利增速PEG · 夕阳低估值陷阱排雷",
        "long_desc": "猎启（Hunter Start · 一分钟看懂投资本质）核心实战排雷分析法：破除“8元股比120元更便宜”的单股标价幻觉，飞入企业经营实质算清每股年赚利润(EPS)与市盈率静态回本年数(PE)；通过①PE回本年数、②同板块横向对比（严禁跨行业乱比）、③利润增速匹配度(PEG)与分母腰斩排查、④近5年历史估值水位、⑤股权印钞机成色（ROE>15%+净现比>100%+连续分红）五维雷达，一眼分出真便宜龙头与假便宜/夕阳低PE价值陷阱。",
        "category": "综合分析",
    },
}

# ── 进程级内存缓存（彻底消灭每次请求读磁盘 SKILL.md 文件 + 重复建连开销）──
_SKILL_MD_MEM_CACHE: dict[str, str] = {}
_BUILTIN_ITEMS_CACHE: list[dict] | None = None
_BUILTIN_RESP_BYTES: bytes | None = None
_USER_ROWS_CACHE: dict[str, tuple[float, list[dict]]] = {}
_USER_ROWS_TTL = 30.0
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def _invalidate_skill_caches(user_id: str | None = None) -> None:
    global _BUILTIN_ITEMS_CACHE
    _BUILTIN_ITEMS_CACHE = None
    global _BUILTIN_RESP_BYTES
    _BUILTIN_RESP_BYTES = None
    if user_id:
        _USER_ROWS_CACHE.pop(str(user_id), None)
    else:
        _USER_ROWS_CACHE.clear()


def _read_skill_markdown(key: str) -> str:
    """读取对应技能的完整 SKILL.md 内容（首次读取后常驻进程级内存缓存）。"""
    cached = _SKILL_MD_MEM_CACHE.get(key)
    if cached is not None:
        return cached
    for rel in (
        Path(".hunter/skills") / key / "SKILL.md",
        Path("distro/workspace-template/skills") / key / "SKILL.md",
        Path("skills") / key / "SKILL.md",
    ):
        p = _REPO_ROOT / rel
        if p.is_file():
            try:
                text = p.read_text(encoding="utf-8")
                _SKILL_MD_MEM_CACHE[key] = text
                return text
            except Exception:
                pass
    _SKILL_MD_MEM_CACHE[key] = ""
    return ""


def _builtins() -> list[dict]:
    items = [copy.copy(x) for x in skill_files.load_all()]
    seen_keys = set()
    for it in items:
        key = it["key"]
        seen_keys.add(key)
        raw_orig_name = it.get("name") or key
        preset = SKILL_PRESET_META.get(key)
        if preset:
            for k, v in preset.items():
                if v and not it.get(k):
                    it[k] = v
            if preset.get("icon"):
                it["icon"] = preset["icon"]
            if preset.get("category"):
                it["category"] = preset["category"]
            if preset.get("display_name"):
                it["display_name"] = preset["display_name"]
            it["name"] = preset.get("name") or preset.get("display_name") or it.get("name")
            if not it.get("prompt_tpl") and preset.get("sample_prompt"):
                it["prompt_tpl"] = preset["sample_prompt"]
            if not it.get("hint") and preset.get("summary"):
                it["hint"] = preset["summary"]
            if not it.get("long_desc") and preset.get("summary"):
                it["long_desc"] = preset["summary"]
        short_nm = (preset or {}).get("short_name") or _to_short_name(key, it.get("name") or raw_orig_name)
        full_nm = (preset or {}).get("full_name") or raw_orig_name
        it["short_name"] = short_nm
        it["full_name"] = full_nm
        it["name"] = short_nm
    for key, preset in SKILL_PRESET_META.items():
        if key not in seen_keys:
            short_nm = preset.get("short_name") or _to_short_name(key, preset.get("name") or key)
            full_nm = preset.get("full_name") or preset.get("name") or key
            items.append({
                "key": key,
                "builtin": True,
                "icon": preset.get("icon", "📈"),
                "name": short_nm,
                "short_name": short_nm,
                "full_name": full_nm,
                "display_name": short_nm,
                "brand": preset.get("brand", ""),
                "source_url": preset.get("source_url", "https://hunter.agentpit.io"),
                "category": preset.get("category", "快速判断"),
                "prompt_tpl": preset.get("prompt_tpl") or preset.get("sample_prompt") or "",
                "hint": preset.get("hint") or preset.get("summary") or "",
                "long_desc": preset.get("long_desc") or preset.get("summary") or "",
                "playbook": preset.get("long_desc") or preset.get("summary") or "",
                "tags": preset.get("tags", []),
            })
    return items


# 分类展示顺序 · 与 skill_files 保持同一份(那边是加载器的默认值,这里是接口出参)
CATEGORY_ORDER = skill_files.CATEGORY_ORDER

_BUILTIN_BY_KEY = {b["key"]: b for b in _builtins()}
_BUILTIN_KEYS = {b["key"] for b in _builtins()}


def _get_builtin_items_cached() -> list[dict]:
    """构建并缓存默认内置技能列表（< 1ms 直接返回）。"""
    global _BUILTIN_ITEMS_CACHE
    if _BUILTIN_ITEMS_CACHE is not None:
        return _BUILTIN_ITEMS_CACHE
    items: list[dict] = []
    for i, b in enumerate(_builtins()):
        short_nm = b.get("short_name") or _to_short_name(b["key"], b["name"])
        full_nm = b.get("full_name") or b["name"]
        items.append({
            "id": b["key"],
            "key": b["key"],
            "builtin": b.get("builtin", True),
            "icon": b["icon"],
            "name": short_nm,
            "short_name": short_nm,
            "full_name": full_nm,
            "prompt_tpl": b["prompt_tpl"],
            "hint": b["hint"],
            "long_desc": b.get("long_desc", "") or b.get("playbook", ""),
            "content": b.get("playbook", "") or _read_skill_markdown(b["key"]),
            "brand": b.get("brand", ""),
            "source_url": b.get("source_url", ""),
            "category": b.get("category", "其他"),
            "enabled": True,
            "sort_order": i,
        })
    items.sort(key=lambda x: (x["sort_order"], x["name"]))
    _BUILTIN_ITEMS_CACHE = items
    return _BUILTIN_ITEMS_CACHE


def _uid(request: Request) -> str:
    uid = getattr(request.state, "user_id", None)
    if not uid:
        raise HTTPException(401, "需要登录")
    return str(uid)


def _rows(user_id: str) -> list[dict]:
    now = time.monotonic()
    hit = _USER_ROWS_CACHE.get(user_id)
    if hit and (now - hit[0]) < _USER_ROWS_TTL:
        return hit[1]
    c = get_conn(); cur = c.cursor()
    cur.execute("""SELECT id, name, icon, prompt_tpl, enabled, sort_order, builtin_key
                   FROM chat_user_skill WHERE user_id = %s
                   ORDER BY sort_order, id""", (user_id,))
    out = [{"id": r[0], "name": r[1], "icon": r[2], "prompt_tpl": r[3],
            "enabled": r[4], "sort_order": r[5], "builtin_key": r[6]}
           for r in cur.fetchall()]
    c.close()
    _USER_ROWS_CACHE[user_id] = (now, out)
    return out


@router.get("/chat/skills")
@router.get("/v1/skills")
async def list_skills(request: Request):
    """合成后的能力列表(内置 + 用户覆盖 + 自建),按 sort_order 排。"""
    base_builtins = _get_builtin_items_cached()
    uid = getattr(request.state, "user_id", None)
    if uid:
        try:
            rows = _rows(str(uid))
        except Exception as e:
            log.warning("[chat] 读能力列表失败: %s", e)
            rows = []
    else:
        rows = []

    if not rows:
        global _BUILTIN_RESP_BYTES
        if _BUILTIN_RESP_BYTES is None:
            _BUILTIN_RESP_BYTES = _json.dumps({
                "items": base_builtins,
                "skills": base_builtins,
                "custom_count": 0,
                "max_custom": MAX_CUSTOM,
                "category_order": CATEGORY_ORDER,
            }, ensure_ascii=False).encode("utf-8")
        return Response(content=_BUILTIN_RESP_BYTES, media_type="application/json")

    override = {r["builtin_key"]: r for r in rows if r["builtin_key"]}
    custom = [r for r in rows if not r["builtin_key"]]

    items: list[dict] = []
    for b in base_builtins:
        ov = override.get(b["key"])
        if not ov:
            items.append(b)
            continue
        item_copy = copy.copy(b)
        ov_name = ov.get("name")
        short_nm = _to_short_name(b["key"], ov_name or b["name"])
        item_copy.update({
            "id": ov["id"],
            "icon": ov.get("icon") or b["icon"],
            "name": short_nm,
            "short_name": short_nm,
            "prompt_tpl": ov.get("prompt_tpl") or b["prompt_tpl"],
            "enabled": ov["enabled"],
            "sort_order": ov["sort_order"],
        })
        items.append(item_copy)

    for r in custom:
        c_key = f"custom:{r['id']}"
        c_short = _to_short_name(c_key, r["name"])
        items.append({
            "key": c_key,
            "builtin": False,
            "icon": r["icon"],
            "name": r["name"],
            "short_name": c_short,
            "full_name": r["name"],
            "prompt_tpl": r["prompt_tpl"],
            "hint": "",
            "brand": "",
            "source_url": "",
            "category": "我的能力",
            "enabled": r["enabled"],
            "sort_order": r["sort_order"] or (100 + r["id"]),
            "id": r["id"],
        })

    items.sort(key=lambda x: (x["sort_order"], x["name"]))
    return {
        "items": items,
        "skills": items,
        "custom_count": len(custom),
        "max_custom": MAX_CUSTOM,
        "category_order": CATEGORY_ORDER,
    }


@router.get("/chat/skills/detail/{key}")
@router.get("/v1/skills/{key}")
async def get_skill_detail(key: str):
    """内置能力详情（公开无需登录 · 供 /skills/[key] 页 SSR/CSR 读）。

    自定义能力属于用户私有 · 不在这里公开 · 前端不做详情页入口。
    """
    b = _BUILTIN_BY_KEY.get(key) or {x["key"]: x for x in _builtins()}.get(key)
    if not b:
        raise HTTPException(404, "能力不存在或非公开")
    short_nm = b.get("short_name") or _to_short_name(key, b["name"])
    return {
        "id": b["key"],
        "key": b["key"],
        "icon": b["icon"],
        "name": short_nm,
        "short_name": short_nm,
        "full_name": b.get("full_name") or b["name"],
        "brand": b.get("brand", ""),
        "category": b.get("category", ""),
        "source_url": b.get("source_url", ""),
        "prompt_tpl": b["prompt_tpl"],
        "sample_prompt": b.get("sample_prompt") or b["prompt_tpl"],
        "summary": b.get("summary") or b.get("long_desc", ""),
        "hint": b["hint"],
        "long_desc": b.get("long_desc", ""),
        "content": b.get("playbook", "") or _read_skill_markdown(key),
        "tools": b.get("tools", b.get("needs_tools", [])),
    }


class SkillIn(BaseModel):
    """自建能力的表单。"""
    name: str
    icon: str = "⭐"
    prompt_tpl: str
    slug: str | None = None
    description: str | None = None
    category: str | None = None
    needs_tools: list[str] = []
    needs_data: list[str] = []
    body: str | None = None          # Markdown 方法论正文


def _validate(name: str, tpl: str) -> tuple[str, str]:
    name = (name or "").strip()
    tpl = (tpl or "").strip()
    if not name:
        raise HTTPException(400, "名称不能为空")
    if not tpl:
        raise HTTPException(400, "提问模板不能为空")
    if len(name) > 20:
        raise HTTPException(400, "名称最多 20 字")
    if len(tpl) > MAX_TPL_LEN:
        raise HTTPException(400, f"模板最多 {MAX_TPL_LEN} 字")
    return name, tpl


def _slugify(display: str, given: str | None) -> str:
    """给定就用给定的;否则从显示名生成一个安全的目录名。"""
    if given:
        return given.strip().lower()
    s = re.sub(r"[^a-z0-9_]+", "_", (display or "").strip().lower()).strip("_")
    if s and s[0].isdigit():
        s = "s_" + s
    return s or f"skill_{int(time.time())}"


async def _after_write() -> dict:
    """写完文件之后让 opencode 重扫,并把结果如实带给前端。"""
    _invalidate_skill_caches()
    r = await run_in_threadpool(opencode_admin.refresh_skills)
    if r.get("ok"):
        return {"synced": True, "skill_count": r.get("count")}
    return {"synced": False, "needs_restart": True,
            "message": opencode_admin.restart_hint(), "reason": r.get("reason", "")}


@router.post("/chat/skills")
async def create_skill(body: SkillIn, request: Request):
    """新建自定义能力 —— **写文件,不写数据库**。"""
    uid = _uid(request)
    name, tpl = _validate(body.name, body.prompt_tpl)
    existing = [s for s in _builtins() if not s.get("builtin", True)]
    if len(existing) >= MAX_CUSTOM:
        raise HTTPException(
            400, f"已有 {len(existing)} 个自定义能力,上限 {MAX_CUSTOM} —— "
                 f"删掉不用的,或调 HUNTER_MAX_CUSTOM_SKILLS")

    slug = _slugify(name, body.slug)
    if any(s["key"] == slug for s in _builtins() if s.get("builtin", True)):
        raise HTTPException(400, f"{slug} 与内置能力重名 —— 换个名字,"
                                 f"或到「管理」里直接改那个内置能力")
    try:
        skill_files.save({
            "name": slug, "display_name": name, "icon": (body.icon or "⭐")[:4],
            "description": body.description or "", "category": body.category or "其他",
            "prompt_tpl": tpl, "needs_tools": body.needs_tools,
            "needs_data": body.needs_data, "origin": "ui",
        }, body.body or "")
    except skill_files.SkillWriteError as e:
        raise HTTPException(400, str(e))
    _invalidate_skill_caches(uid)
    return {"ok": True, "key": slug, **await _after_write()}


class SkillPatch(BaseModel):
    name: str | None = None
    icon: str | None = None
    prompt_tpl: str | None = None
    enabled: bool | None = None
    sort_order: int | None = None
    description: str | None = None
    description_zh: str | None = None
    category: str | None = None
    body: str | None = None


@router.patch("/chat/skills/{key}")
async def update_skill(key: str, body: SkillPatch, request: Request):
    """改能力。key 为内置 key(quote/forecast…)或 custom:{id}。"""
    uid = _uid(request)
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    if not patch:
        return {"ok": True}
    if "name" in patch or "prompt_tpl" in patch:
        n, t = _validate(patch.get("name") or "占位", patch.get("prompt_tpl") or "占位")
        if "name" in patch:
            patch["name"] = n
        if "prompt_tpl" in patch:
            patch["prompt_tpl"] = t
    if "icon" in patch:
        patch["icon"] = patch["icon"][:4]

    user_dir = skill_files.USER_SKILLS_DIR / key
    if not key.startswith("custom:") and (user_dir / "SKILL.md").is_file():
        try:
            fm, body_md = skill_files._parse_frontmatter(
                (user_dir / "SKILL.md").read_text(encoding="utf-8"))
        except Exception as e:                       # noqa: BLE001
            raise HTTPException(500, f"读取失败: {e}")
        h = fm.get("hunter") if isinstance(fm.get("hunter"), dict) else {}
        h = h or {}
        merged = {
            "name": key,
            "display_name": patch.get("name") or h.get("display_name") or key,
            "icon": patch.get("icon") or h.get("icon") or "⭐",
            "description": patch.get("description") or fm.get("description") or "",
            "description_zh": patch.get("description_zh") or h.get("description_zh") or "",
            "category": patch.get("category") or h.get("category") or "其他",
            "prompt_tpl": patch.get("prompt_tpl") or h.get("prompt_tpl") or "",
            "needs_tools": h.get("needs_tools") or [],
            "needs_data": h.get("needs_data") or [],
            "brand": h.get("brand") or "",
            "source_url": h.get("source_url") or "",
            "origin": str(fm.get("origin") or h.get("origin") or "ui"),
        }
        new_body = patch.get("body")
        if new_body is None:
            new_body = re.sub(r"^\s*#\s+[^\n]*\n+", "", body_md, count=1)
        try:
            skill_files.save(merged, new_body)
        except skill_files.SkillWriteError as e:
            raise HTTPException(400, str(e))
        _invalidate_skill_caches(uid)
        return {"ok": True, **await _after_write()}

    c = get_conn(); cur = c.cursor()
    if key.startswith("custom:"):
        try:
            rid = int(key.split(":", 1)[1])
        except ValueError:
            raise HTTPException(400, "无效的能力 id")
        sets = ", ".join(f"{k} = %s" for k in patch)
        cur.execute(f"""UPDATE chat_user_skill SET {sets}, updated_at = NOW()
                        WHERE id = %s AND user_id = %s""",
                    list(patch.values()) + [rid, uid])
        n = cur.rowcount
        c.commit(); c.close()
        _invalidate_skill_caches(uid)
        if not n:
            raise HTTPException(404, "能力不存在")
        return {"ok": True}

    all_b = _builtins()
    if key not in {x["key"] for x in all_b}:
        c.close()
        raise HTTPException(404, "能力不存在")

    base = next(b for b in all_b if b["key"] == key)
    cur.execute("""INSERT INTO chat_user_skill
                     (user_id, name, icon, prompt_tpl, enabled, sort_order, builtin_key)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (user_id, builtin_key) WHERE builtin_key <> ''
                   DO NOTHING""",
                (uid, base["name"], base["icon"], base["prompt_tpl"], True,
                 all_b.index(base), key))
    sets = ", ".join(f"{k} = %s" for k in patch)
    cur.execute(f"""UPDATE chat_user_skill SET {sets}, updated_at = NOW()
                    WHERE user_id = %s AND builtin_key = %s""",
                list(patch.values()) + [uid, key])
    c.commit(); c.close()
    _invalidate_skill_caches(uid)
    return {"ok": True}


@router.delete("/chat/skills/{key}")
async def delete_skill(key: str, request: Request):
    """删自定义能力。内置能力不能删,只能关(PATCH enabled=false)。"""
    uid = _uid(request)

    if key.startswith("custom:"):
        try:
            rid = int(key.split(":", 1)[1])
        except ValueError:
            raise HTTPException(400, "无效的能力 id")
        c = get_conn(); cur = c.cursor()
        cur.execute("DELETE FROM chat_user_skill WHERE id = %s AND user_id = %s", (rid, uid))
        n = cur.rowcount
        c.commit(); c.close()
        _invalidate_skill_caches(uid)
        if not n:
            raise HTTPException(404, "能力不存在")
        return {"ok": True}

    if not skill_files.is_user_skill(key):
        raise HTTPException(400, "内置能力不能删除,可在管理里关闭")
    if not skill_files.delete(key):
        raise HTTPException(404, "能力不存在")
    _invalidate_skill_caches(uid)
    return {"ok": True, **await _after_write()}


@router.post("/chat/skills/reset")
async def reset_skills(request: Request):
    """恢复内置能力的默认状态(只删覆盖记录,自建的保留)。"""
    uid = _uid(request)
    c = get_conn(); cur = c.cursor()
    cur.execute("DELETE FROM chat_user_skill WHERE user_id = %s AND builtin_key <> ''", (uid,))
    n = cur.rowcount
    c.commit(); c.close()
    _invalidate_skill_caches(uid)
    return {"ok": True, "reset": n}


# ══════════════════════════════════════════════════════════════
# 从 GitHub 装 SKILL(_18)
# ══════════════════════════════════════════════════════════════

class RepoIn(BaseModel):
    repo: str


class InstallIn(BaseModel):
    repo: str
    paths: list[str]


@router.post("/chat/skills/inspect")
async def inspect_repo(body: RepoIn, request: Request):
    """探测 GitHub 仓库 —— **不下载内容**,只读目录树与候选 SKILL.md 的头部。"""
    _uid(request)
    try:
        return skill_install.inspect(body.repo)
    except skill_install.InstallError as e:
        raise HTTPException(400, str(e))


@router.post("/chat/skills/install")
async def install_from_repo(body: InstallIn, request: Request):
    """按 inspect 的结果装选中的 skill。可执行文件一律跳过。"""
    uid = _uid(request)
    existing = [s for s in _builtins() if not s.get("builtin", True)]
    if len(existing) + len(body.paths) > MAX_CUSTOM:
        over = len(existing) + len(body.paths) - MAX_CUSTOM
        raise HTTPException(
            400,
            f"你已有 {len(existing)} 个能力,这个仓要装 {len(body.paths)} 个,"
            f"合计超出上限 {MAX_CUSTOM} 共 {over} 个 —— "
            f"少勾 {over} 个,或先删掉不用的")
    try:
        installed = skill_install.install(body.repo, body.paths)
    except skill_install.InstallError as e:
        raise HTTPException(400, str(e))
    _invalidate_skill_caches(uid)
    return {"ok": True, "installed": installed, **await _after_write()}


# ══════════════════════════════════════════════════════════════
# `_23` · 暂存区的确认与落盘
# ══════════════════════════════════════════════════════════════

class StagedCommitIn(BaseModel):
    names: list[str] | None = None


# ══════════════════════════════════════════════════════════════
# `_24` §5 · 推荐安装
# ══════════════════════════════════════════════════════════════

_REC_PATH = os.getenv("HUNTER_RECOMMEND_FILE", "/opt/hunter-data/recommended-skills.json")


@router.get("/chat/skills/recommended")
async def list_recommended(request: Request):
    """推荐清单 —— **零 GitHub API 调用**。"""
    try:
        with open(_REC_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {"items": [], "checked_at": "", "missing": True}
    except Exception as e:                                    # noqa: BLE001
        raise HTTPException(500, f"推荐清单读不出来:{e}")

    items = [i for i in (data.get("items") or []) if i.get("repo")]

    try:
        installed = set()
        for sk in skill_files.load_all():
            if sk.get("builtin", True):
                continue
            o = (sk.get("origin") or "").strip().lower()
            if o.startswith("github:"):
                installed.add(o[7:].split("@")[0])
        for i in items:
            i["installed"] = i["repo"].lower() in installed
    except Exception:                                          # noqa: BLE001
        for i in items:
            i["installed"] = False

    need = sum(int(i.get("total") or 0) for i in items)
    try:
        installed_n = len([x for x in skill_files.load_all()
                           if not x.get("builtin", True)])
    except Exception:                                          # noqa: BLE001
        installed_n = 0
    if need > MAX_CUSTOM:
        log.error("[recommended] 推荐清单合计 %d 个 SKILL,超过上限 %d —— "
                  "用户按清单全装会被拦下。改大 MAX_CUSTOM 或精简清单",
                  need, MAX_CUSTOM)

    return {
        "items": items,
        "checked_at": data.get("checked_at", ""),
        "note": data.get("note", ""),
        "capacity": {
            "installed": installed_n,
            "max": MAX_CUSTOM,
            "remaining": max(0, MAX_CUSTOM - installed_n),
            "need_for_all": need,
            "fits": need + installed_n <= MAX_CUSTOM,
        },
        "rejected": data.get("rejected") or [],
    }


@router.get("/chat/skills/staged")
async def get_staged(request: Request):
    """确认卡的数据源 —— **返回正文全文,不截断**。"""
    from app.services import skill_stage
    return skill_stage.peek(_uid(request))


@router.post("/chat/skills/staged/commit")
async def commit_staged(body: StagedCommitIn, request: Request):
    """用户确认 → 落盘。"""
    uid = _uid(request)
    from app.services import skill_stage

    existing = [s for s in _builtins() if not s.get("builtin", True)]
    got = skill_stage.peek(uid)
    want = len(body.names) if body.names else got["total"]
    if len(existing) + want > MAX_CUSTOM:
        raise HTTPException(
            400,
            f"最多 {MAX_CUSTOM} 个自定义能力(现有 {len(existing)},这批 {want})· "
            f"可以在确认卡上只勾选需要的几个,或先删掉不用的")
    try:
        res = skill_stage.commit(uid, body.names)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _invalidate_skill_caches(uid)
    return {"ok": True, **res, **await _after_write()}


@router.post("/chat/skills/staged/discard")
async def discard_staged(body: StagedCommitIn, request: Request):
    from app.services import skill_stage
    return {"discarded": skill_stage.discard(_uid(request))}
