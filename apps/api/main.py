from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger
from contextlib import asynccontextmanager
from app.routers import quote, kline, news, fundflow, watchlist, alerts, signals, signal_settings
from app.routers import auth as auth_router
from app.middleware.auth import AuthMiddleware
from app.providers.data_source.hunter_tools import HunterKeyRequired
from app.services.collector import start_collector, stop_collector
from app.services.database import init_db, get_stocks
from app.services.finance_data_client import register_stocks
from app.services import signal_monitor
from app.services.market_time import tz_name
import asyncio
import os

# Hunter Community · when 1, skip background schedulers (collector · signal_monitor
# · gm_alerts · backtest · stocks_catalog seed) that need external creds.
# DDL is ALWAYS run so table-backed features (auth · watchlist · settings)
# work regardless of this flag. Only impacts the polling / scheduled jobs.
HUNTER_MINIMAL_BOOT = os.getenv("HUNTER_MINIMAL_BOOT", "0") == "1"

# HUNTER_API_KEY 缺失是最常见的"静默失败"根因:调 Kronos / 工具 / 数据全 403 ·
# 用户看不出为何 · 排查半天。启动阶段直接 log 醒目 ERROR + /api/health 暴露状态。
# 不阻塞启动 —— 用户仍可在 UI 左下角「解锁全部工具」现填现用。
_HUNTER_API_KEY_CONFIGURED = bool(os.getenv("HUNTER_API_KEY", "").strip())
if not _HUNTER_API_KEY_CONFIGURED:
    logger.error(
        "═" * 60 + "\n"
        "❌ HUNTER_API_KEY 未配置 · 走 hunter 网关的功能(Kronos 预测 / "
        "K 线 / 财报 / 新闻 / 工具 / SKILL) 将全部返回 403\n"
        "   申请: https://hunter.agentpit.io/dev/api-keys  (免费 · 约 30 秒)\n"
        "   填到: .env 里 HUNTER_API_KEY=hunt_tools_xxxx · 然后 docker compose up -d api\n"
        "   或在 UI 左下角「解锁全部工具」现填现用\n"
        + "═" * 60
    )

_signal_task = None
_gm_alert_task = None
_backtest_task = None
# ⚠️ 这里原来有一个 `_klines_etl_loop()`（每 10 分钟检查一次触发窗口的进程内
# asyncio 循环）。**M4 已删除**：`01方案 §5.3`「上层调度只有一个权威」——
# 六个交易时点与「什么时候拉 K 线」都归 Temporal（容器 `temporal` +
# `apps/fin-worker`）。取数的实现函数 `klines_etl.run_market` 一个字符没改，
# 由 `POST /api/internal/etl/run-market`（`routers/internal_etl.py`）暴露给
# Temporal 工作流调用。
#
# **不要再把它加回来，也不许在别处补一条兜底 cron / 定时器** ——
# 两套调度器同时存在，就会出现「都以为自己是权威」，而这不会有任何报错。


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _signal_task, _gm_alert_task, _backtest_task

    # ─── R4 · 运行开关与安全边界：启动时把状态打进日志 ───
    #
    # 开关读在 services/fin/switches.py（全仓唯一点）。这里**不缓存**，只是把启动那一刻
    # 的值打出来，让运维一眼看到「这台机器开没开经验库、进化模式是什么」。
    #
    # ⚠️ 硬开关违规（FIN_AUTO_APPLY / FIN_LIVE_ORDER_ENABLED 非 0）**打 ERROR、不退出**：
    #    03 §2 要的是「拒绝启动**或**拒绝请求，并在日志与接口里写明」。选后者 ——
    #    进程活着，GET /v1/fin/runtime 才能用 503 把原因说给前端；退出只剩一条日志。
    try:
        from app.services.fin import switches as _fin_switches
        _hard = _fin_switches.hard_config_errors()
        if _hard:
            logger.error(
                "[fin.switches] 硬开关违规（服务端将拒绝 /api/v1/fin/runtime）：{}",
                "；".join(_hard))
        logger.info(
            "[fin.switches] memory_enabled={} · evolution_mode={} · auto_apply={} · live_order_enabled={}",
            _fin_switches.memory_enabled(),
            _fin_switches.evolution_mode_requested(),
            _fin_switches.ceiling_auto_apply(),
            _fin_switches.live_order_enabled(),
        )
    except Exception as e:      # noqa: BLE001 — 开关状态打印失败不该挡住启动
        logger.warning("[fin.switches] 启动开关检查失败（非致命）：{}", e)

    # ─── Business tables · always ensure (idempotent · no side effects) ───
    try:
        await init_db()
    except Exception as e:
        logger.error("[boot] init_db failed (service will run but table-backed features may 500): {}", e)

    # 用量事件表（幂等 · 服务内部也会懒建，这里提前建好让首条 done.stats 不额外等 DDL）
    try:
        from app.services import llm_usage as _llm_usage
        _llm_usage.ensure_table()
    except Exception as e:  # noqa: BLE001 — 建表失败不该挡住启动
        logger.warning("[boot] llm_usage.ensure_table failed: {}", e)

    # ─── L04 · 策略登记表：把内置策略登记进去（幂等，`ON CONFLICT DO NOTHING`）───
    # 迁移 0049 已建表（api 启动时 `app.migrate` 自动跑）；这里只把内置定义补登一次，
    # 让 `strategy.get` / `active` 一启动就有可解析的版本。失败只记 warning（读路径会自愈）。
    try:
        from app.services.fin import strategy as _strategy
        _c = _strategy.get_conn()
        try:
            with _c.cursor() as _cur:
                _builtins = _strategy.ensure_builtins(_cur)
            _c.commit()
            logger.info("[fin.strategy] 内置策略登记就绪：{} 个", len(_builtins))
        finally:
            _c.close()
    except Exception as e:      # noqa: BLE001 — 登记失败不该挡住启动（读路径自愈）
        logger.warning("[fin.strategy] 内置策略登记失败（非致命，读路径会自愈）：{}", e)

    # 上次崩掉留下的下载任务 —— worker 是进程内的线程,容器一重启它就没了,
    # 而库里状态还是 running。不处理的话页面上永远显示"进行中"然后不动。
    # 标成 paused,用户点一下续跑就接着下(已下载的不会重来)。
    try:
        from app.services.quant.data_job import reclaim_orphans as _reclaim
        _n = _reclaim()
        if _n:
            logger.warning("[data_job] {} 个任务因服务重启中断 · 已标为可续跑", _n)
    except Exception as e:
        logger.warning("[data_job] 回收中断任务失败(非致命): {}", e)

    # ─── 不需要任何凭据的任务 · 在 MINIMAL_BOOT 之前就挂上 ───
    #
    # MINIMAL_BOOT 的本意是"跳过需要外部凭据的后台任务",但它是个一刀切的开关,
    # 把量化的每日因子重算也一起关掉了。后果:开源实例的因子数据停在最后一次
    # 手动回填,**永远不会更新**,而界面上没有任何地方提示(实测停在
    # 2026-07-15,过期一个多月)。
    #
    # 而这条流水线的四步 —— 成分股 / 个股日线 / 指数日线 / 技术因子 ——
    # 全部走 AKShare 直连或腾讯直连,不需要任何 key。它不该被这个开关关掉。
    _local_sched = None
    try:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler as _AS
        from app.services.quant.scheduler import register_local as _reg_local
        _local_sched = _AS(timezone=tz_name("CN_A"))
        _reg_local(_local_sched)
        _local_sched.start()
        logger.info("[quant.local] 每日 17:10 CST 本地流水线已挂载(不需要任何 key)")

        # ⚠ **不要在这里自动下载数据。**
        #
        # 曾经这里有一段"库是空的就立刻跑一遍"。老板的意见是:
        #   「刚下载启动容器自动跑不太好,用户都不知道你就占用他的资源
        #     很不好」
        #
        # 一个用户 docker compose up 只是想看看这东西长什么样,而我们
        # 直接开始下 800 只股票、跑 25 分钟、吃他的带宽和 CPU —— 他既不
        # 知道在跑什么,也没法叫停。
        #
        # 现在改成:什么都不做。用户到「数据」页自己选范围和时长再下。
        # 库是空的时候前端会提示他去下载(见 GET /api/quant/data/overview)。
        #
        # 定时任务仍然挂着,但它只更新**用户已经下过的**股票
        # (以 data_coverage 为准)—— 一只都没下过的实例,它什么都不做。
    except Exception as e:
        logger.warning("[quant.local] 本地流水线挂载失败(非致命): {}", e)

    # ─── 数据与预测两条主线 · 同样不需要外部凭据 · 放在 MINIMAL_BOOT 之前 ───
    #
    # 2026-09-01 从 MINIMAL_BOOT 之后挪上来。原因和上面那条本地流水线一样:
    #
    # 生产上 HUNTER_MINIMAL_BOOT=1,于是这两条**从来没有自动跑过** ——
    # 代码写好了、测试文档里把「16:30 自动跑」列为关键验证项,而实际上
    # 启动日志只有一行 "skipping background schedulers",没有任何地方提示
    # 这两条被关了。表现出来就是:数据停在最后一次手动灌的那天,
    # 预测快照永远只有手动跑出来的那几条。
    #
    # 这两条都不碰外部凭据:
    #   · klines ETL   走腾讯/新浪/akshare 三源直连
    #   · 预测流水线   走 hunter 网关(HUNTER_API_KEY,和主站同一个 key)
    #
    # ⚠️ 代价要说清楚:预测流水线跑的是 `stocks` 表里**所有**启用的票
    # (当前 306 只,含 seed 的沪深300),一轮约 50 分钟,期间持续调
    # 上游 Kronos。要缩小范围就改 scheduler.collect_symbols 的 scope。
    try:
        from app.services.backtest import scheduler as bt_scheduler
        _backtest_task = asyncio.create_task(bt_scheduler.run_loop())
        logger.info("[backtest] 预测流水线已挂载(每交易日 16:30 CST)")
    except Exception as e:
        logger.warning("[backtest] scheduler 启动失败(非致命): {}", e)

    # K 线 ETL 的触发已交给 Temporal（见 main.py 顶部那段说明）。
    # 这里不再挂任何进程内定时器。
    # 魔法筛选器:官方示例「最近一次命中的日子」定时预热(2026-09-16 用户要求)。只读自家日线,
    # 没下载过日线的实例直接跳过;放在 MINIMAL_BOOT 之前,生产开着那个开关
    try:
        from app.services.quant import screen_last_hit as _slh
        _last_hit_task = asyncio.create_task(_slh.prewarm_loop())
        logger.info("[last-hit] 官方示例最近命中日预热已挂载(启动 1 分钟后,每 30 分钟检查一次)")
    except Exception as e:
        logger.warning("[last-hit] 预热挂载失败(非致命): {}", e)

    if HUNTER_MINIMAL_BOOT:
        logger.warning("[hunter-community] HUNTER_MINIMAL_BOOT=1 · skipping background schedulers only (tables OK)")
        yield
        return

    # ─── Background jobs · gated by MINIMAL_BOOT ───
    register_stocks(get_stocks())
    await start_collector()
    _signal_task = asyncio.create_task(signal_monitor.run_monitors())
    from app.services.gm import alert_checker as gm_alert_checker
    try:
        # gm_alerts/gm_alert_hits 启动时统一建表, 避免并发首访触发惰性DDL
        from app.routers.gm.alerts import ensure_tables as _gm_ensure_tables
        _gm_ensure_tables()
    except Exception:
        pass
    _gm_alert_task = asyncio.create_task(gm_alert_checker.run_loop())

    # 启动时同步一次 stocks_catalog (若表空则从 akshare/baseline 初始化)
    # 每日 03:00 CST 由 APScheduler 触发 seed 保持新鲜
    try:
        import sys as _sys, os as _os
        _script_dir = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "scripts")
        if _script_dir not in _sys.path:
            _sys.path.insert(0, _script_dir)
        from seed_stocks_catalog import seed_stocks_catalog as _seed_catalog

        async def _boot_seed_catalog():
            try:
                res = await asyncio.to_thread(_seed_catalog)
                logger.info("[stocks_catalog] boot seed: {}", res)
            except Exception as e:
                logger.warning("[stocks_catalog] boot seed 失败(非致命): {}", e)
        asyncio.create_task(_boot_seed_catalog())

        # 每日 03:00 CST 定时 reseed
        try:
            from apscheduler.schedulers.asyncio import AsyncIOScheduler
            from apscheduler.triggers.cron import CronTrigger
            from app.routers.chat_files import cleanup_expired_chat_files as _cleanup_chat_files
            _catalog_sched = AsyncIOScheduler(timezone=tz_name("CN_A"))
            _catalog_sched.add_job(
                lambda: asyncio.create_task(asyncio.to_thread(_seed_catalog)),
                CronTrigger(hour=3, minute=0),
                id="stocks_catalog_daily_seed", replace_existing=True,
            )
            _catalog_sched.add_job(
                lambda: asyncio.create_task(asyncio.to_thread(_cleanup_chat_files)),
                CronTrigger(hour=4, minute=15),
                id="chat_uploaded_files_daily_cleanup", replace_existing=True,
            )
            # B4 · quant 每日 17:00 CST 重算 16 因子 · 复用同一 scheduler
            try:
                from app.services.quant.scheduler import register as _register_quant
                _register_quant(_catalog_sched)
            except Exception as e:
                logger.warning("[quant.scheduler] 注册失败(非致命): {}", e)
            _catalog_sched.start()
            logger.info("[stocks_catalog+quant] APScheduler 已启动 · catalog 03:00 · quant 17:00 CST")
        except Exception as e:
            logger.warning("[stocks_catalog] APScheduler 启动失败(非致命): {}", e)
    except Exception as e:
        logger.warning("[stocks_catalog] seed 模块加载失败(非致命): {}", e)

    logger.info("Hermes API started")
    yield
    if HUNTER_MINIMAL_BOOT:
        return
    await stop_collector()
    if _signal_task:
        _signal_task.cancel()
    if _gm_alert_task:
        _gm_alert_task.cancel()
    if _backtest_task:
        _backtest_task.cancel()

# FastAPI Swagger + OpenAPI closed by default · they leak full API surface.
# Ops who want them can set HUNTER_ENABLE_DOCS=1 (behind their own auth layer).
_ENABLE_DOCS = os.getenv("HUNTER_ENABLE_DOCS", "0") == "1"
app = FastAPI(
    title="Hunter 财经聚合 API",
    lifespan=lifespan,
    docs_url="/docs" if _ENABLE_DOCS else None,
    redoc_url="/redoc" if _ENABLE_DOCS else None,
    openapi_url="/openapi.json" if _ENABLE_DOCS else None,
)

# 「需要 Hunter key」是可预期的业务状态,不是服务器错误。统一在这里翻译成结构化
# 响应,免得每个用到取数的路由各写一遍 try/except —— 漏一个就是一个裸 500,
# 而 MCP 把 500 交给模型,模型只会说"服务异常",用户永远不知道差一把免费 key。
@app.exception_handler(HunterKeyRequired)
async def _hunter_key_required(request, exc: HunterKeyRequired):
    from fastapi.responses import JSONResponse
    return JSONResponse(
        status_code=200,   # 200 是有意的:这是给模型看的"结果",不是传输失败
        content={
            "error": "hunter_key_required",
            "message": str(exc),
            "apply_url": exc.apply_url,
            # 冗余一份禁令:模型有时只读 message、有时扫全字段,两边都放命中率更高
            "must_not": "禁止编造任何价格/涨跌幅/成交额/时间戳,你没有这只股票的数据",
        },
    )


app.add_middleware(AuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

app.include_router(quote.router, prefix="/api")
app.include_router(kline.router, prefix="/api")
app.include_router(news.router, prefix="/api")
app.include_router(fundflow.router, prefix="/api")
app.include_router(watchlist.router, prefix="/api")
app.include_router(auth_router.router, prefix="/api")
app.include_router(alerts.router, prefix="/api")
app.include_router(signals.router, prefix="/api")
app.include_router(signal_settings.router, prefix="/api")
from app.routers import signal_report
app.include_router(signal_report.router, prefix="/api")
from app.routers import online_analysis
app.include_router(online_analysis.router, prefix="/api")
from app.routers import kpred
app.include_router(kpred.router, prefix="/api")
from app.routers import preference
app.include_router(preference.router, prefix="/api")
from app.routers import portfolio
app.include_router(portfolio.router, prefix="/api")
from app.routers import truesource
app.include_router(truesource.router, prefix="/api")
from app.routers import discover
app.include_router(discover.router, prefix="/api")
from app.routers import research_assistant
app.include_router(research_assistant.router, prefix="/api")
from app.routers import admin_etl
app.include_router(admin_etl.router, prefix="/api")
# M4：K 线 ETL 的触发与交易日历改由 Temporal（fin-worker）经内网端点调用。
# `01方案 §5.3`「上层调度只有一个权威」——进程内 ETL 循环已删除。
from app.routers import internal_etl
app.include_router(internal_etl.router, prefix="/api")

# P4 · Per-user SaaS accelerator config
from app.routers import settings as settings_router
app.include_router(settings_router.router, prefix="/api")

# ── Agent Chat V2 · 主对话多智能体调度 ──
from app.routers import agent_chat
app.include_router(agent_chat.router, prefix="/api")

# ── 美港股独立端（gm = Global Markets） ──
from app.routers.gm import watchlist as gm_watchlist
from app.routers.gm import quote as gm_quote
from app.routers.gm import kline as gm_kline
from app.routers.gm import discover as gm_discover
from app.routers.gm import kpred as gm_kpred
from app.routers.gm import news as gm_news
from app.routers.gm import research as gm_research
from app.routers.gm import scout as gm_scout
from app.routers.gm import messages as gm_messages
from app.routers.gm import recap as gm_recap
from app.routers.gm import portfolio as gm_portfolio
from app.routers.gm import guardian as gm_guardian
from app.routers.gm import alerts as gm_alerts
from app.routers.gm import assistant as gm_assistant
app.include_router(gm_watchlist.router, prefix="/api/gm")
app.include_router(gm_quote.router, prefix="/api/gm")
app.include_router(gm_kline.router, prefix="/api/gm")
app.include_router(gm_discover.router, prefix="/api/gm")
app.include_router(gm_kpred.router, prefix="/api/gm")
app.include_router(gm_news.router, prefix="/api/gm")
app.include_router(gm_research.router, prefix="/api/gm")
app.include_router(gm_scout.router, prefix="/api/gm")
app.include_router(gm_messages.router, prefix="/api/gm")
app.include_router(gm_recap.router, prefix="/api/gm")
app.include_router(gm_portfolio.router, prefix="/api/gm")
app.include_router(gm_guardian.router, prefix="/api/gm")
app.include_router(gm_alerts.router, prefix="/api/gm")
app.include_router(gm_assistant.router, prefix="/api/gm")

# ── 地缘冲突数据(geo, 与gm平级) ──
from app.routers.geo import overview as geo_overview
app.include_router(geo_overview.router, prefix="/api/geo")

# ── 预测回测(准确性 + 重叠一致性归因) ──
from app.routers import backtest as backtest_router
app.include_router(backtest_router.router, prefix="/api")

# ── 量化策略(因子/选股/回测) · Phase A · doc/11量化策略/quant-strategy-tech-plan.md ──
from app.routers import quant as quant_router
app.include_router(quant_router.router, prefix="/api")

# 数据中心 · /api/quant/data/* · 单独一个 router(quant.py 已 600+ 行)
from app.routers import quant_data as quant_data_router
app.include_router(quant_data_router.router, prefix="/api")

# ── /chat 会话归属(用户隔离的权威数据源, 供 web BFF 调用) ──
from app.routers import chat_session as chat_session_router
app.include_router(chat_session_router.router, prefix="/api")

# ── /chat 多格式文件导入(PDF / Excel / Word / Markdown)与翻页检索 ──
from app.routers import chat_files as chat_files_router
app.include_router(chat_files_router.router, prefix="/api")

# ── /chat 能力面板(内置能力 + 用户自定义) ──
from app.routers import chat_skill as chat_skill_router
app.include_router(chat_skill_router.router, prefix="/api")

# ── 持仓建议 Phase 0 · MCP 桥接（暴露给 /opt/opencode-mcp/*_mcp.py 反调）──
from app.routers import internal_tools as internal_tools_router
app.include_router(internal_tools_router.router, prefix="/api")

# ── OCR 桥接 · 供 web BFF 拦截用户上传截图后抽文本(批量加自选走这条链)──
from app.routers import internal_ocr as internal_ocr_router
app.include_router(internal_ocr_router.router, prefix="/api")

# ── 用户自定义 MCP · P0 MVP · 用户可自加 Polygon/Alpha Vantage/自研 MCP ──
from app.routers import user_mcp as user_mcp_router
from app.routers import internal_user_mcp as internal_user_mcp_router
app.include_router(user_mcp_router.router, prefix="/api")
app.include_router(internal_user_mcp_router.router, prefix="/api")

# ── 用户自定义数据源 · `_21` 步 2 —— 「用户脱离我们也能玩转」的落点 ──
# 与 user_mcp 并列注册:两者是三层能力模型里相邻的两层
# (数据源层 / 工具层),用户自带能力的入口也应该挨在一起
from app.routers import user_sources as user_sources_router
app.include_router(user_sources_router.router, prefix="/api")

# ── hunter-UZI-Skill 集成 · Sprint 3 P2 · chat 深度分析 tool ──
# 平台自有能力的 MCP 桥接(_12 Step 3)· K线预测/情报 等原来只有 HTTP 接口、
# 模型够不着的能力,经这里暴露成 /api/internal/cap/* 再包成 MCP
from app.routers import internal_capabilities as internal_cap_router
app.include_router(internal_cap_router.router, prefix="/api")

from app.routers import internal_uzi as internal_uzi_router
app.include_router(internal_uzi_router.router, prefix="/api")

# ── 用户 SKILL 导出 · 供 opencode 的 `skills.urls` 拉取(M1 子任务 D)──
# 云平台上 api 与 opencode 不能共用一个卷,用户装的 SKILL 模型看不到;
# 改由 opencode 原生的 URL 拉取解决,见 routers/internal_skills.py 开头
from app.routers import internal_skills as internal_skills_router
app.include_router(internal_skills_router.router, prefix="/api")

# 大模型配置下发给 opencode 容器(M1 · 设计方案 3.3)
from app.routers import internal_runtime as internal_runtime_router
app.include_router(internal_runtime_router.router, prefix="/api")

# 首启向导(M2 · 设计方案第四节)· /api/setup/*
# 鉴权不走 JWT 中间件(向导要在"还没有账号"时可用),自己一套门禁见 routers/setup.py。
# `/api/setup/` 已加进 middleware/auth.py 的 _PUBLIC_PREFIXES —— 那只是让 JWT
# 中间件放行,真正的鉴权在每个 handler 的 `_guard`。
from app.routers import setup as setup_router
app.include_router(setup_router.router, prefix="/api")

# ── 模型与用量 · 用量事件表 / 看板接口 / 对话 done.stats 内部写入 ──
# `/api/usage/*` 走 JWT；`/api/internal/llm-usage/*` 走 HUNTER_INTERNAL_KEY。
from app.routers import llm_usage as llm_usage_router
app.include_router(llm_usage_router.router, prefix="/api")
app.include_router(llm_usage_router.internal_router, prefix="/api")

# ── 用户画像与记忆体 + admin 用户洞察后台 ──
# ── 平台 key 门控 · 开源版解锁全部工具与 SKILL ──
from app.routers import hunter_unlock as hunter_unlock_router
app.include_router(hunter_unlock_router.router, prefix="/api")

from app.routers import user_profile as user_profile_router
app.include_router(user_profile_router.router, prefix="/api")

# ── Artifact 发布 · 公开链接系统 (Claude 风) ──
from app.routers import artifact as artifact_router
app.include_router(artifact_router.router, prefix="/api")

# ── Chat 多专家辩论 SKILL · TradingAgents 移植 · 复用 agents/ ──
from app.routers import chat_debate as chat_debate_router
app.include_router(chat_debate_router.router, prefix="/api")

# ── Chat Kronos 预测 SKILL · HTML 富可视化(Sprint E) ──
from app.routers import chat_kpred as chat_kpred_router
app.include_router(chat_kpred_router.router, prefix="/api")

# ── 能力目录 · 三层模型(数据源/工具箱/SKILL)的查询入口 ──
from app.routers import catalog as catalog_router
app.include_router(catalog_router.router, prefix="/api")

# ── 能力分组改名 · 写接口单独一个前缀 ──
# 不能挂在 /api/catalog/ 下:那个前缀在 middleware 里是免登录的,
# 写操作放进去会变成谁都能改。这里走默认的硬鉴权。
from app.routers import capability_groups as capability_groups_router
app.include_router(capability_groups_router.router, prefix="/api")

# ── 智能炒股 · 项目与开户（一期 M1）· /api/v1/fin/* ──
# 走默认硬鉴权（不在 middleware 的免登录前缀里）；账本表见 db/migrations/0023_fin_core.sql
from app.routers import fin_project as fin_project_router
app.include_router(fin_project_router.router, prefix="/api")

# ── 智能炒股 · 每日报告（一期 M5）· 生成走内网口令、读走 JWT ──
from app.routers import fin_report as fin_report_router
app.include_router(fin_report_router.router, prefix="/api")

# ── 智能炒股 · 发布（五期 L07）· publish.submit/get + 待核实队列 · JWT ──
from app.routers import fin_publish as fin_publish_router
app.include_router(fin_publish_router.router, prefix="/api")

# M6：四个正文页的读模型与自动交易页的三个控制（总开关 / 策略 / 风险档位）
from app.routers import fin_dashboard as fin_dashboard_router
app.include_router(fin_dashboard_router.router, prefix="/api")

# M7：数据面（统一行情结构 + 标的元数据），内网口令，只读
from app.routers import fin_data as fin_data_router
app.include_router(fin_data_router.router, prefix="/api")

# R2：统一经验系统（记忆服务）· 内网口令写 / JWT 读 —— 唯一入口。
# 唯一碰「经验三张表」的路由；过滤在服务端（app/services/fin/memory.py），
# 这里只判通道与翻错误码。
from app.routers import fin_memory as fin_memory_router
app.include_router(fin_memory_router.router, prefix="/api")

# R3：复核（复盘）回路 · 内网口令，只读 / 产出候选（写经验仍走 fin_memory 的唯一入口）。
from app.routers import fin_review as fin_review_router
app.include_router(fin_review_router.router, prefix="/api")

# R4：运行开关与安全边界 · 只读运行时快照（前端读开关的唯一来源）。
# 开关本身读在 services/fin/switches.py（全仓唯一点）；这里只把它暴露成一个接口。
from app.routers import fin_runtime as fin_runtime_router
app.include_router(fin_runtime_router.router, prefix="/api")

# L04：自有策略服务 · 内网口令（`strategy.submit/get/cancel` + 只读 active）。
# 业务在 services/fin/strategy.py（唯一服务模块）；**不写 fin_param**（生效仍走 control 唯一入口）。
from app.routers import fin_strategy as fin_strategy_router
app.include_router(fin_strategy_router.router, prefix="/api")

# R6：受控自进化 · 提案层 · 内网口令提交（写）/ JWT 列出（读，供 R9 界面）。
# 闸门（白名单 / 证据 / param_diff / 方向 · 红线 8 / regime）全在
# services/fin/evolution.py（唯一入口）；这里只判通道与翻错误码。
from app.routers import fin_evolution as fin_evolution_router
app.include_router(fin_evolution_router.router, prefix="/api")

# M2：P0 八大日常股民 SKILL、每日三段式工作流（盘前/盘中/盘后）与三大工作台 API
from app.routers import daily_workflows as daily_workflows_router
app.include_router(daily_workflows_router.router, prefix="/api")

# M4：用户单独授权的券商账户只读连接器（OAuth AES-256-GCM 凭证托管）、一键撤销与交割单导入 API
from app.routers import broker_connector as broker_connector_router
app.include_router(broker_connector_router.router, prefix="/api")
app.include_router(broker_connector_router.internal_router, prefix="/api")

# 大盘指数多周期与分时 MACD 顶底背离共振哨兵 API（/api/market/index-macd-divergence）
from app.routers import market as market_router
app.include_router(market_router.router, prefix="/api")

# 研究项目 · 对话研究收藏 / 自动分拣 / 图文研报 HTML 导出（P0）
# 鉴权沿用 AuthMiddleware：/api/v1/research/* 不在公开前缀里，未登录 401。
from app.routers import research_project as research_project_router
app.include_router(research_project_router.router, prefix="/api")

@app.get("/api/health")
async def health():
    # hunter_api_key 字段让 docker healthcheck 和运维一眼看出 SaaS 功能可不可用
    # missing 时不返 503(不阻塞 web depends_on) · 但明确暴露状态
    return {
        "status": "ok",
        "service": "hunter",
        "hunter_api_key": "configured" if _HUNTER_API_KEY_CONFIGURED else "missing",
    }
