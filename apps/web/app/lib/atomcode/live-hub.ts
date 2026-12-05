/**
 * LiveHub —— AtomCode `/live` 与网页之间的那一层。
 *
 * 为什么必须有（设计文档 §3.2）：
 *   1. 一条 daemon 只有**一个** `/live` 运行时，绑定**一个**会话；多标签页直接各连各的
 *      会拿到同一条流、还会互相把会话切走。
 *   2. `POST /live/message` **立刻返回**，而前端 `sendMessage` 是 await 到整轮结束才
 *      解锁输入框；不挂住 POST 的话，用户点完发送立刻就能再点，停止按钮也会消失。
 *   3. AtomCode 没有 message / part 这层模型，事件要投影（events.ts）。
 *
 * 切会话**不用 `POST /live/switch_session`**：那条路（`resume_session_with_lease`）
 * 不等 MCP 就绪，正是待办池 P0-10 的根因；`GET /live?session_id=X` 走
 * `ensure_headless_runtime` → `bind_after_mcp_ready`，会等。见设计文档 §2.3 第 4 条。
 */

import { daemonFetch, mcpAllConnected, mcpStatus, openLiveStream } from './daemon.ts'
import { TurnProjector, type OcEvent } from './events.ts'
import { guardText, langGuardEnabled } from './lang.ts'
import { reportUsage } from './usage-report.ts'

interface Subscriber {
  /** 这个浏览器连接能看哪些会话；null = 不限（单用户部署） */
  owned: Set<string> | null
  push: (ev: OcEvent) => void
}

interface HubState {
  bound: string | null
  abort: AbortController | null
  reader: Promise<void> | null
  subs: Set<Subscriber>
  projector: TurnProjector | null
  turnChain: Promise<unknown>
  snapshotWaiters: Array<() => void>
  mcpWarned: boolean
  /** 本轮 daemon 上报的 provider / model（`runtime_info` 事件），用于用量归属。 */
  provider: string
  model: string
}

// Next 在 dev 下会重载模块；挂 globalThis 保证进程里只有一个 hub。
const g = globalThis as any
const state: HubState = g.__hcaLiveHub || (g.__hcaLiveHub = {
  bound: null,
  abort: null,
  reader: null,
  subs: new Set<Subscriber>(),
  projector: null,
  turnChain: Promise.resolve(),
  snapshotWaiters: [],
  mcpWarned: false,
  provider: '',
  model: '',
} as HubState)

// ── 订阅 ────────────────────────────────────────────────────

/**
 * 订阅事件。**按归属过滤，不按当前会话过滤** —— 前端 `useSSE` 自己会按
 * `properties.sessionID` 挑出当前会话的那些，这样就不必改前端去传 `session_id`。
 *
 * @param owned 这个用户拥有的会话 id 集合；null 表示不限（单用户部署）
 */
export function subscribe(owned: Set<string> | null, push: (ev: OcEvent) => void): () => void {
  const sub: Subscriber = { owned, push }
  state.subs.add(sub)
  return () => { state.subs.delete(sub) }
}

function fanout(sessionId: string, events: OcEvent[]): void {
  if (events.length === 0) return
  for (const sub of state.subs) {
    // 归属不明的连接一条都不给 —— 宁可界面不动，也不把别人的对话推过去
    if (sub.owned && !sub.owned.has(sessionId)) continue
    for (const ev of events) {
      try {
        sub.push(ev)
      } catch {
        // 浏览器那头已经断了 —— 下一次 push 会被 route 层清掉，这里不打断其他订阅者
      }
    }
  }
}

/** 往当前会话的订阅者插一条可见提示（不是模型说的话，用引用块标出来）。 */
function notice(sessionId: string, text: string): void {
  const p = state.projector
  if (p && p.sessionId === sessionId && !p.finished) {
    fanout(sessionId, p.project({ type: 'warning', message: text }))
  }
}

// ── 上游 `/live` 连接 ───────────────────────────────────────

function closeUpstream(): void {
  if (state.abort) {
    state.abort.abort()
    state.abort = null
  }
  state.bound = null
  state.reader = null
}

async function pumpLive(res: Response, signal: AbortSignal): Promise<void> {
  const reader = res.body?.getReader()
  if (!reader) return
  const decoder = new TextDecoder()
  let buf = ''
  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      let idx: number
      while ((idx = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, idx).trimEnd()
        buf = buf.slice(idx + 1)
        if (!line.startsWith('data:')) continue     // `: ping` / `: bye` 心跳
        const raw = line.slice(5).trim()
        if (!raw) continue
        let ev: any
        try { ev = JSON.parse(raw) } catch { continue }
        handleLiveEvent(ev)
      }
    }
  } catch (e: any) {
    if (!signal.aborted) console.error('[atomcode] /live 流中断：', String(e?.cause || e))
  } finally {
    try { reader.releaseLock() } catch { /* 已经释放过 */ }
  }
}

function handleLiveEvent(ev: any): void {
  const t = ev?.type

  if (t === 'snapshot') {
    const waiters = state.snapshotWaiters
    state.snapshotWaiters = []
    for (const w of waiters) w()
    return
  }

  // 本轮实际使用的 provider / model —— done 事件本身不带，靠 runtime_info 记下来。
  if (t === 'runtime_info') {
    if (ev?.provider) state.provider = String(ev.provider)
    if (ev?.model) state.model = String(ev.model)
    return
  }

  // 对话用量旁路上报（P0）。**不 await、不阻塞**：写库失败只记日志，绝不影响聊天。
  // done.stats 是上游真实返回的 usage，source=daemon，estimated=false。
  if (t === 'done') {
    const sid = String(ev?.session_id || state.bound || '')
    const stats = ev?.stats
    if (sid && stats && typeof stats === 'object') {
      reportUsage({
        session_id: sid,
        stats,
        provider: state.provider,
        model: state.model,
        stop_reason: String(ev?.stop_reason || ''),
      })
    }
  }

  // 审批类事件由 hub 自己应答，不进投影（设计文档 §8）
  if (t === 'permission_request') { void answerPermission(ev); return }
  if (t === 'user_input_request') { void answerUserInput(ev); return }
  if (t === 'policy_intervention') { void answerPolicy(ev); return }

  const p = state.projector
  if (!p) return
  const sid = String(ev?.session_id || p.sessionId)
  if (sid !== p.sessionId) return
  fanout(p.sessionId, p.project(ev))
}

// ── 审批：一律自动拒绝 + 可见提示（设计文档 §8.2）──────────────

/**
 * 从一条 `permission_request` 算出「回给 daemon 什么」和「给用户看什么」。
 *
 * 抽成纯函数只为一件事：这条路径**在本发行版里是残余情形**
 * （`.mcp.json` 全配了 autoApprove，工作区外的动作 guard.py 先 deny 了），
 * 端到端很难稳定触发，所以它得能单测。见设计文档 §8.2。
 */
export function permissionDenyPlan(ev: any, httpStatus?: number) {
  const tool = String(ev?.tool_name || '未知工具')
  const reason = String(ev?.reason || '').trim()
  const body: Record<string, any> = { decision: 'deny' }
  if (ev?.tool_name) body.tool_name = ev.tool_name
  const failed = httpStatus != null && !(httpStatus >= 200 && httpStatus < 300)
  return {
    body,
    tool,
    callId: String(ev?.call_id || ''),
    output:
      `已自动拒绝：${tool}\n` +
      (reason ? `原因：${reason}\n` : '') +
      '研究会话默认不执行需要人工批准的动作。要取数请用数据工具；' +
      '确实需要这个操作的话，请在本机部署里放开它。' +
      (failed ? `\n（回复 daemon 失败：HTTP ${httpStatus}）` : ''),
  }
}

async function answerPermission(ev: any): Promise<void> {
  const pre = permissionDenyPlan(ev)
  const r = await daemonFetch('POST', '/live/permission', pre.body, 15_000)
  const plan = permissionDenyPlan(ev, r.status)
  const p = state.projector
  if (!p || p.finished) return
  const callId = plan.callId || `perm_${Date.now()}`
  // 画成一张 error 状态的工具卡：用户看得见「哪个工具被拒了、为什么」
  fanout(p.sessionId, [
    ...p.project({ type: 'tool_start', id: callId, name: plan.tool, arguments: ev?.arguments }),
    ...p.project({
      type: 'tool_result',
      id: callId,
      name: plan.tool,
      success: false,
      output: plan.output,
    }),
  ])
}

/**
 * `user_input_request` 的应答体（待办池 P1-19）。
 *
 * **M5 对着上游源码核过**：`UserInputAnswerReq`（`live_api.rs:2302`）是
 * `{ request_id: u64, declined: bool, selected: Vec<String>, text: Option<String>,
 *    responses: Option<Value> }`，除 `request_id` 外都有 `#[serde(default)]`。
 *
 * M3 那版发的是 `{request_id, session_id, response:{}}` —— 多出来的键 serde 会忽略
 * （没有 `deny_unknown_fields`），所以不会 422，但**语义是错的**：
 * `declined` 默认 false，等于告诉模型"用户回答了，内容是空的"，模型可能据此往下编。
 * 本发行版根本没开这个工具（`ATOMCODE_REQUEST_USER_INPUT=0`），正确语义是
 * **明确拒答**（`declined: true`）。
 */
export function userInputDeclinePlan(ev: any) {
  return {
    body: {
      request_id: ev?.request_id,
      declined: true,
      selected: [] as string[],
      text: null,
    },
    notice: '模型发起了一次结构化提问，本发行版没有开启这个工具，已明确拒答（不会挂住这一轮）。',
  }
}

/**
 * `policy_intervention` 的应答体（待办池 P1-19）。
 *
 * **M5 对着上游源码核出 M3 那版是错的**：`PolicyInterventionResolutionReq`
 * （`live_api.rs:2353`）是 `{ intervention_id: u64, action: PolicyRecoveryAction }`，
 * `action` **没有 `#[serde(default)]`，是必填**，取值是 snake_case 的四选一：
 * `complete_externally` / `skip_step` / `view_safe_instructions` / `end_task`
 * （`atomcode-kernel/src/event.rs:35`）。
 *
 * M3 那版发的是 `{intervention_id, decision:'deny'}` —— 没有 `action`，
 * axum 的 `Json<T>` 会直接 **422**，介入永远解不掉。
 * 四个动作里没有"拒绝"，语义最接近的是 `end_task`（结束这次任务）。
 *
 * 顺带说明为什么这条到 M5 都没在真实链路上触发过：production 里**只有**
 * `atomcode-capabilities/src/tools/task.rs:695` 会发这个事件（子代理的子工具
 * 碰了凭据/`~/.ssh`/`.env` 才发），而本发行版 `ATOMCODE_SUBAGENT=0` 把子代理关了
 * —— `take_policy_intervention` 的默认实现（`atomcode-kernel/src/tool.rs:268`）恒返回
 * `None`，只有 task 工具覆盖了它。**所以这个事件在本发行版的配置下发不出来。**
 * 这段代码是防上游换实现的保险，不是当前链路上会跑到的分支。
 */
/** 上游 `PolicyRecoveryAction` 的四个取值（snake_case，`event.rs:35`）。 */
const POLICY_ACTIONS = ['end_task', 'skip_step', 'complete_externally', 'view_safe_instructions']

export function policyInterventionPlan(ev: any) {
  // 事件本身带着 `actions`（本次介入**允许**的动作，`live_api.rs:770-774`）。
  // 硬编码 `end_task` 的话，万一这次介入没有提供它，handler 会回
  // `{accepted:false}`（不是 422 —— 422 只在缺 `action` 这种结构错时发生，
  // `live_api.rs:2359`），介入就悬着解不掉。
  // 所以按「优先 end_task，没有就取它给的第一个合法动作」来挑。
  // 枚举是 `#[non_exhaustive]` 的，上游随时可能加取值 —— 只认我们认识的。
  const offered: string[] = Array.isArray(ev?.actions)
    ? ev.actions.map((x: any) => String(x)).filter((x: string) => POLICY_ACTIONS.includes(x))
    : []
  const action = offered.includes('end_task') ? 'end_task' : (offered[0] || 'end_task')
  return {
    body: {
      intervention_id: ev?.intervention_id,
      action,
    },
    notice: `安全策略介入（${String(ev?.code || '未知')}），已按 ${action} 结束本轮。`,
  }
}

async function answerUserInput(ev: any): Promise<void> {
  const plan = userInputDeclinePlan(ev)
  await daemonFetch('POST', '/live/user-input', plan.body, 15_000)
  const p = state.projector
  if (p && !p.finished) notice(p.sessionId, plan.notice)
}

async function answerPolicy(ev: any): Promise<void> {
  const plan = policyInterventionPlan(ev)
  const r = await daemonFetch('POST', '/live/policy-intervention', plan.body, 15_000)
  // **应答要看**：这个端点不靠状态码表达「动作不被接受」，而是 200 + `{accepted:false}`。
  // 不看就会把「没解掉」当成「解掉了」。
  if (!r.ok) {
    console.warn(`[atomcode] 策略介入应答失败：HTTP ${r.status}`)
  } else if (r.data && (r.data as any).accepted === false) {
    console.warn('[atomcode] 策略介入未被接受：', (r.data as any).error || '(无 error 字段)')
  }
  const p = state.projector
  if (p && !p.finished) notice(p.sessionId, plan.notice)
}

// ── 绑定会话 ────────────────────────────────────────────────

async function waitSnapshot(ms: number): Promise<boolean> {
  return new Promise<boolean>((resolve) => {
    let settled = false
    const timer = setTimeout(() => {
      if (settled) return
      settled = true
      resolve(false)
    }, ms)
    state.snapshotWaiters.push(() => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      resolve(true)
    })
  })
}


/**
 * 「模型手里其实没有 MCP 工具」的**行为特征**（待办池 P0-10 / P0-13）。
 *
 * 这一族问题最难受的地方是**没有可观测手段**：`/mcp/status` 全绿 9/9，
 * `/live` 的 snapshot 帧里只有 messages 与会话元数据、**没有当前 runtime 的工具清单**
 * （已请上游补，questions B12），所以发消息前没法判断。
 *
 * 但事后能从**用了什么工具**看出来。失效时模型的行为非常一致：
 * 退化成 `bash` / `glob` / `read_file` / `grep` 在工作区里乱翻，想自己把数据凑出来。
 * M1 §7 那次连发 26 次 bash 烧掉约 102 万 token，M4 §4.3 那次 30 次调用、
 * `stop_reason=max_rounds`、配额差值 982 548 —— 两次都是这个形状。
 *
 * 判据**故意保守**（宁可漏判不可误判，因为误判会白白触发一次 reload）：
 *   · 这一轮至少调了 3 次工具（1～2 次的正常只读操作不算）
 *   · **一个 `mcp__*` 都没有**
 *   · 而且确实用了上面那几个内置兜底工具
 *
 * 命中之后能做的只有两件：**把它打进日志**（这是现在唯一的观测点），
 * 以及 `forceMcpReload()` **无条件**重挂一次，让**下一轮**能恢复
 * （不能用 `ensureMcp()` —— 它开头就是「已全连上就返回」，而 P0-10 的特征恰恰是状态全绿）。
 * 已经烧掉的这一轮救不回来 —— 要在发消息前就拦住，得等上游给工具清单。
 */
const FALLBACK_TOOLS = ['bash', 'bash_start', 'glob', 'read_file', 'grep', 'list_files']

export function looksMcpBlind(tools: string[]): boolean {
  const used = (tools || []).map((t) => String(t || ''))
  if (used.length < 3) return false
  if (used.some((t) => t.startsWith('mcp__'))) return false
  return used.some((t) => FALLBACK_TOOLS.includes(t))
}

/** MCP 第二道保险：上游 `wait_mcp_ready` 有 30 秒上限，2 核机器高负载时可能没等满。 */
async function ensureMcp(sessionId: string): Promise<void> {
  let st = await mcpStatus()
  if (mcpAllConnected(st)) return
  // ⚠️ 这里**曾经**是「连发 3 次 reload，每次只等 60 秒」。
  // M5 浸泡实测：9 个 stdio server 重新 initialize 在 2 核机器上要 2～4 分钟，
  // 而**每发一次 reload 都会把计时清零** —— 连发三次实测从 1/9 掉到 0/9，
  // 停手干等 3 分半反而自己回到 9/9。所以改成「最多两轮、每轮等够」。
  for (let round = 0; round < 2; round++) {
    await daemonFetch('POST', '/mcp/reload', {}, 30_000)
    const deadline = Date.now() + MCP_RELOAD_SETTLE_MS
    while (Date.now() < deadline) {
      st = await mcpStatus()
      if (mcpAllConnected(st)) return
      await new Promise((r) => setTimeout(r, 5000))
    }
  }
  const bad = (st.servers || []).filter((s) => s.status !== 'connected').map((s) => s.name)
  // **不谎报健康**：数据源少了就说少了，让用户知道这一轮的答案可能缺数据
  console.warn('[atomcode] MCP 未全部连上：', bad.join(', '))
  notice(sessionId, `数据源未全部就绪（${bad.join('、') || '未知'}），这一轮可能取不到部分数据。`)
}

/**
 * **无条件**重挂一次 MCP（P0-10 的已验证绕法）。
 *
 * 与 `ensureMcp()` 的区别：后者是「没全连上才修」，而 P0-10 的特征是
 * **`/mcp/status` 全绿、模型却看不见工具** —— 按状态判断永远不会触发。
 *
 * 绕法出自 M1 §7 的受控实验：`POST /mcp/reload` **并且等到 MCP 真的重新连上**，
 * 模型才能重新看见 28 个 `mcp__*`。只 reload 不等没用。
 *
 * ## M5 的 4 小时浸泡把这个函数的第一版打穿了（必读，改之前先看完）
 *
 * 浸泡第 16 轮真实复现了 P0-10（8 次工具调用全是 `read_file`/`bash`，
 * 而发消息前 `/mcp/status` 是 9/9）。检测正确、重挂也发出去了，**然后事情变得更糟**：
 *
 *   · 重挂之后 9 个 stdio server 同时重新 initialize，2 核机器上实测要 **2～4 分钟**；
 *   · 第一版只等 60 秒，而且只在状态是 `connecting` 时等 —— 超时后它们变成 `error`，
 *     循环**立刻退出**，函数打一行「仍有未连上的」就返回了；
 *   · 更要命的是**没有节流**：再来一轮 P0-10（或运维手动重试）就再发一次 reload，
 *     而每次 reload 都把 initialize 的计时**清零**。实测连发三次 → 从 1/9 掉到 **0/9**。
 *   · 最后什么都不做、干等 3 分半，自己回到 **9/9**。
 *
 * 也就是说：**第一版把「一轮的间歇失效」变成了「持续失效」**，而它本来是来救场的。
 * 证据：`docs/evidence/M5/p0-10-浸泡里真实复现-兜底反而变成持续失效.txt`。
 *
 * 所以现在有三道约束，缺一不可：
 *   1. **单飞**（single-flight）：同一时刻只允许一次重挂在跑，后来者共用同一个 promise；
 *   2. **冷却**：距上次重挂不足 `MCP_RELOAD_COOLDOWN_MS` 就不再发 —— 宁可这一轮不修，
 *      也绝不把还在 initialize 的 server 再打断一次；
 *   3. **等够**：等到全连上或 `MCP_RELOAD_SETTLE_MS`（默认 240 秒，比实测的 2～4 分钟留了余量），
 *      而且 `error` 也算「还在安定中」—— 因为进程其实活着，只是 daemon 先判了超时。
 */
export const MCP_RELOAD_COOLDOWN_MS = Number(process.env.HCA_MCP_RELOAD_COOLDOWN_MS || 5 * 60_000)
export const MCP_RELOAD_SETTLE_MS = Number(process.env.HCA_MCP_RELOAD_SETTLE_MS || 240_000)

let mcpReloadInFlight: Promise<void> | null = null
let mcpReloadLastAt = 0

/** 只给测试用：把节流状态清干净。 */
export function _resetMcpReloadThrottle(): void {
  mcpReloadInFlight = null
  mcpReloadLastAt = 0
}

/** 现在还能不能发重挂 → (能不能, 不能的原因)。抽出来单测，因为判错的代价是把 MCP 打死。 */
export function mcpReloadAllowed(now: number, lastAt: number, inFlight: boolean,
                                 cooldownMs = MCP_RELOAD_COOLDOWN_MS): { ok: boolean; why?: string } {
  if (inFlight) return { ok: false, why: '已有一次重挂在跑（单飞）' }
  if (lastAt > 0 && now - lastAt < cooldownMs) {
    return { ok: false, why: `距上次重挂只过了 ${Math.round((now - lastAt) / 1000)} 秒，冷却期 ${Math.round(cooldownMs / 1000)} 秒` }
  }
  return { ok: true }
}

async function forceMcpReload(): Promise<void> {
  const gate = mcpReloadAllowed(Date.now(), mcpReloadLastAt, mcpReloadInFlight !== null)
  if (!gate.ok) {
    // **这不是失败，是刻意不做**：还在 initialize 的 server 被再打断一次会更糟（见上面的注释）。
    console.warn(`[atomcode] 这次不重挂 MCP —— ${gate.why}`)
    return mcpReloadInFlight ?? undefined
  }
  mcpReloadLastAt = Date.now()
  mcpReloadInFlight = (async () => {
    try {
      const r = await daemonFetch('POST', '/mcp/reload', {}, 30_000)
      if (!r.ok) {
        console.warn(`[atomcode] 强制重挂 MCP 失败：HTTP ${r.status}`)
        return
      }
      const deadline = Date.now() + MCP_RELOAD_SETTLE_MS
      let st = await mcpStatus()
      while (Date.now() < deadline && !mcpAllConnected(st)) {
        await new Promise((res) => setTimeout(res, 5000))
        st = await mcpStatus()
      }
      const bad = (st.servers || []).filter((x) => x.status !== 'connected').map((x) => x.name)
      const secs = Math.round((Date.now() - mcpReloadLastAt) / 1000)
      console.warn(bad.length
        ? `[atomcode] 强制重挂等了 ${secs} 秒仍有未连上的：${bad.join(', ')}。`
          + `**不要立刻再发一次** —— 实测再发会把 initialize 计时清零、越修越坏，`
          + `干等通常 2～4 分钟自己会好（冷却期 ${Math.round(MCP_RELOAD_COOLDOWN_MS / 1000)} 秒内不会再发）。`
        : `[atomcode] 强制重挂完成（${secs} 秒），MCP 全部 connected（下一轮应当能看见工具）`)
    } finally {
      mcpReloadInFlight = null
    }
  })()
  return mcpReloadInFlight
}

/**
 * daemon 是不是换了一个进程（重启过）。
 *
 * ## 这是 M5 找到的 **P0-10 的第一个可复现触发条件**
 *
 * M4 那次「模型手里没有 MCP 工具」受控复现没能复现，一直只能事后从工具序列认。
 * M5 收尾部署时撞上了可稳定复现的一条：
 *
 *   1. `docker compose restart daemon`（运维修 MCP 时很自然会做的事）；
 *   2. web 容器**不重启** —— BFF 的 live-hub 还attach 在旧进程那条 `/live` 上；
 *   3. 之后每一轮：`/mcp/status` 是 9/9，而模型手里**一个 `mcp__*` 都没有**，
 *      退化成 `read_file` / `bash` / `web_search` 自己找数。实测连着两轮都是这样
 *      （305 s 与 567 s，各烧掉 26 万 / 95 万 token）；
 *   4. **`docker compose restart web` 之后立刻正常**（同一个问题走 `watchlist_stock_quickview`，
 *      403 s、真实报价 1253.80 元 +0.10%）。
 *
 * daemon 的 `GET /health` 每个进程返回不同的 `instance_id`，所以这件事**是可观测的** ——
 * 这也是目前唯一一个能在**发消息之前**就判出来的 P0-10 触发条件
 * （其余情形仍然要等上游给工具清单，questions B12）。
 *
 * 判出来之后不需要重挂 MCP，只要**把绑定丢掉重新绑**：新进程的 runtime 是干净的。
 */
let daemonInstanceId: string | null = null

/** 只给测试用。 */
export function _resetDaemonInstance(): void { daemonInstanceId = null }

/** 比较两个 instance_id → 要不要重新绑。首次见到不算重启。 */
export function daemonRestarted(prev: string | null, now: string | null): boolean {
  if (!now) return false          // 取不到就别瞎判（拿不到写不知道，不猜）
  if (!prev) return false         // 第一次见到，记下来就好
  return prev !== now
}

async function noteDaemonInstance(): Promise<boolean> {
  let now: string | null = null
  try {
    const r = await daemonFetch('GET', '/health', undefined, 10_000)
    if (r.ok) now = (r.data as any)?.instance_id ?? null
  } catch { /* 取不到就当没重启，不影响这一轮 */ }
  const restarted = daemonRestarted(daemonInstanceId, now)
  if (now) daemonInstanceId = now
  return restarted
}

async function bind(sessionId: string): Promise<void> {
  // daemon 换进程了就**必须**重新绑：旧的那条 /live 还连着，但它后面已经没有
  // 挂载好 MCP 的 runtime 了 —— 这正是 P0-10 的表现（见上面的注释）。
  if (await noteDaemonInstance()) {
    console.warn('[atomcode] daemon 换了进程（instance_id 变了）—— 丢掉旧的 /live 绑定重连。'
      + '不这么做的话，接下来每一轮模型手里都不会有 MCP 工具（P0-10 的一个可复现触发条件）。')
    closeUpstream()
    state.bound = null
  }
  if (state.bound === sessionId && state.abort) return
  closeUpstream()
  const abort = new AbortController()
  state.abort = abort
  const snapshot = waitSnapshot(60_000)
  let res: Response
  // ── 「cannot replace an active live runtime」要能恢复（M4 实测撞到）──────────
  //
  // 上游 `native_live.rs:394-401`：换绑 session 时，如果**当前那个 runtime**
  // 处于 InTurn / WaitingApproval / Reconfiguring，就整个拒绝，
  // HTTP 404 + body `{"error":"cannot replace an active live runtime"}`。
  //
  // 两种情况会撞上：
  //   · 真的有一轮在跑（我们自己这个进程里的 —— state.projector 还没 finished）；
  //   · **孤儿 runtime**：上一个消费者（调试脚本、被 kill 的进程、崩掉的容器）
  //     把 daemon 留在 InTurn 上就走了。这时整个网页会一直报
  //     `upstream_unreachable`，谁也用不了 —— M4 回归里就是这么被卡住的。
  //
  // 处理：自己这边确实在跑 → 明说在忙（决策 10 的语义）；否则判定是孤儿，
  // `POST /live/stop` 收掉它再重试。单工作区形态下（已拍板决策 5）网页是唯一
  // 合法消费者，所以"孤儿"这个判断是站得住的。
  for (let attempt = 0; ; attempt += 1) {
    try {
      res = await openLiveStream(sessionId, abort.signal)
    } catch (e: any) {
      state.abort = null
      throw new Error(`连不上 daemon 的 /live：${String(e?.cause || e)}`)
    }
    if (res.ok && res.body) break
    const body = await res.text().catch(() => '')
    const occupied = res.status === 404 && /cannot replace an active live runtime/.test(body)
    if (!occupied || attempt >= 3) {
      state.abort = null
      if (occupied) {
        throw new Error('daemon 的 /live 被另一个还在生成的会话占着，收不回来（试了 4 次）。'
          + '本发行版同一时刻只跑一个回合；等它结束，或在那个会话里点停止。')
      }
      throw new Error(`daemon /live 返回 HTTP ${res.status}${body ? `：${body.slice(0, 200)}` : ''}`)
    }
    const mine = !!state.projector && !state.projector.finished
    if (mine) {
      state.abort = null
      throw new Error('另一个会话正在生成，暂时切不过去 —— 等它结束再试。')
    }
    console.warn('[atomcode] /live 被一个孤儿 runtime 占着（没人在等它），POST /live/stop 收掉重试')
    await daemonFetch('POST', '/live/stop', undefined, 15_000)
    await new Promise((r) => setTimeout(r, 800 * (attempt + 1)))
  }
  state.reader = pumpLive(res, abort.signal)
  if (!(await snapshot)) {
    closeUpstream()
    throw new Error('60 秒内没收到 /live 的 snapshot，会话没绑上')
  }
  state.bound = sessionId
  await ensureMcp(sessionId)
}

// ── 回合 ────────────────────────────────────────────────────


/**
 * 出口语言守卫（待办池 P1-21）——回合结束、正文终态已定时跑一遍。
 *
 * 为什么放在这里而不是 hook：AtomCode 的 8 个 hook 事件里没有「助手正文写完」
 * 这个点（`Stop` 拿不到正文），而 BFF 本来就坐在 SSE 流上。
 *
 * 逐个文本 part 送检而不是整段送检：一轮里文本被工具调用切成好几段，
 * 整段送检再整段替换会把「文字—工具卡—文字」的版式压成一段。
 *
 * **任何失败都不影响这一轮**：guardText 自己吞异常返回原文，这里再包一层。
 */
async function applyLangGuard(sessionId: string, p: TurnProjector): Promise<void> {
  if (!langGuardEnabled()) return
  try {
    for (const part of [...p.textParts]) {
      const r = await guardText(part.text)
      if (r.changed) {
        fanout(sessionId, [p.replaceTextPart(part.id, r.text)])
        console.warn(`[hca-lang] 出口守卫改写了 ${part.id}（${part.text.length} → ${r.text.length} 字）`)
      }
    }
  } catch (e) {
    console.warn('[hca-lang] 出口守卫整体失败，原文照常：', (e as Error)?.message)
  }
}

export interface TurnResult {
  ok: boolean
  messageId: string
  stopReason: string | null
  text: string
  error?: string
}

const TURN_TIMEOUT_MS = Number(process.env.ATOMCODE_TURN_TIMEOUT_MS || 570_000)

/**
 * 跑一个回合，**等到整轮结束才 resolve**（与 opencode 的 `POST /session/{id}/message` 对齐）。
 * 同一时刻只跑一个回合 —— `/live` 是 daemon 全局单例（设计文档 §9 限制 1）。
 */
export function runTurn(sessionId: string, promptText: string, displayText: string): Promise<TurnResult> {
  // ── 已拍板决策 10（总控规则，M3 U-11 的答复）：接受「同一时刻只能一个人在生成」，
  //    但**界面在忙时要给出明确提示**。
  //
  // 回合是串在 state.turnChain 上的，所以第二个人发消息时原来的表现是「什么都不动」——
  // 用户不知道自己在排队，只会以为坏了。这里在入队的那一刻就把 projector 建好、
  // 先把用户消息和一条排队提示推给他，等前一轮结束再真正开跑。
  //
  // projector 提到 run 外面是为了**共用同一个 assistant 消息 id**：
  // 要是排队提示用一个新 projector，界面上会出现两条助手消息。
  const startedAt = Date.now()
  const projector = new TurnProjector({ sessionId, startedAt })
  const busyElsewhere = !!state.projector && !state.projector.finished
  let begun = false
  if (busyElsewhere) {
    const other = state.projector!.sessionId === sessionId ? '这个对话' : '另一个对话'
    fanout(sessionId, projector.begin(displayText))
    fanout(sessionId, projector.project({
      type: 'warning',
      message: `${other}正在生成 —— 本发行版同一时刻只跑一个回合（daemon 的 /live 是全局单例）。` +
               `你这条已排队，前一轮结束后会自动开始，不用重发。`,
    }))
    begun = true
  }

  const run = async (): Promise<TurnResult> => {
    state.projector = projector
    try {
      await bind(sessionId)
    } catch (e: any) {
      state.projector = null
      return { ok: false, messageId: projector.assistantMsgId, stopReason: null, text: '', error: String(e?.message || e) }
    }

    if (!begun) fanout(sessionId, projector.begin(displayText))

    const sent = await daemonFetch<{ accepted?: boolean; disposition?: string }>(
      'POST', '/live/message', { message: promptText, session_id: sessionId }, 60_000,
    )
    if (!sent.ok || sent.data?.accepted === false) {
      const why = sent.ok ? `daemon 拒绝了这条消息：${sent.text.slice(0, 200)}` : `HTTP ${sent.status}：${sent.text.slice(0, 200)}`
      fanout(sessionId, projector.project({ type: 'error', message: why }))
      fanout(sessionId, projector.finish('rejected'))
      state.projector = null
      return { ok: false, messageId: projector.assistantMsgId, stopReason: 'rejected', text: '', error: why }
    }

    // ⚠️ 超时要从**真正开跑**算起，不是从入队算起（决策 10 把 startedAt 提前到了入队那一刻，
    // 直接用它会让排在后面的回合把超时预算耗在等待上）。
    const deadline = Date.now() + TURN_TIMEOUT_MS
    while (!projector.finished && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 120))
    }
    if (!projector.finished) {
      // 超时：把界面从生成态放出来，并如实说明。不假装它结束了。
      await daemonFetch('POST', '/live/stop', undefined, 15_000)
      fanout(sessionId, projector.project({
        type: 'warning',
        message: `本轮超过 ${Math.round(TURN_TIMEOUT_MS / 1000)} 秒仍未结束，已请求停止。`,
      }))
      fanout(sessionId, projector.finish('timeout'))
      state.projector = null
      return { ok: false, messageId: projector.assistantMsgId, stopReason: 'timeout', text: projector.assistantText, error: 'turn_timeout' }
    }

    state.projector = null
    // 正文终态已定 → 出口语言守卫（待办池 P1-21）。放在 state.projector 清掉之后，
    // 这样守卫万一慢一点也不会把「正在生成」的状态多挂几秒。
    await applyLangGuard(sessionId, projector)

    // 事后判一次「模型手里是不是根本没有 MCP 工具」（待办池 P0-10 / P0-13）。
    // 救不回这一轮，但能把它变成一条**看得见的日志**，并让下一轮恢复。
    if (looksMcpBlind(projector.toolsUsed)) {
      console.warn(
        `[atomcode] ⚠️ 疑似 P0-10：会话 ${sessionId} 这一轮调了 ${projector.toolsUsed.length} 次工具、` +
        `一个 mcp__* 都没有（${projector.toolsUsed.join(', ')}）。` +
        `/mcp/status 很可能仍是全绿 —— 这正是它看不出来的那种失效。正在强制重挂 MCP。`,
      )
      // ⚠️ 这里**不能**用 ensureMcp()：它开头就是「已经全连上就直接返回」，
      // 而 P0-10 的特征恰恰是 **status 全绿但模型看不见工具**，
      // 用它等于什么都不做。必须无条件 reload。
      await forceMcpReload()
    }
    return {
      ok: !projector.error,
      messageId: projector.assistantMsgId,
      stopReason: projector.stopReason,
      text: projector.assistantText,
      error: projector.error?.message,
    }
  }

  const queued = state.turnChain.then(run, run)
  // 串成链，但不让一次失败把后面的回合全带崩
  state.turnChain = queued.then(() => undefined, () => undefined)
  return queued
}

/** 停止生成。只停「当前绑定的那个会话」的那一轮 —— 回合是串行的，不会误停别人。 */
export async function stopTurn(sessionId: string): Promise<{ ok: boolean; accepted: boolean }> {
  const p = state.projector
  if (!p || p.sessionId !== sessionId) return { ok: true, accepted: false }
  p.markAborted()
  const r = await daemonFetch<{ accepted?: boolean }>('POST', '/live/stop', undefined, 15_000)
  return { ok: r.ok, accepted: !!r.data?.accepted }
}

/** 这个会话现在是不是正在生成（给 route 层判断「能不能删 / 能不能切」用）。 */
export function isBusy(sessionId?: string): boolean {
  const p = state.projector
  if (!p || p.finished) return false
  return sessionId ? p.sessionId === sessionId : true
}

/** 会话被删掉时把绑定放掉，否则下次 bind 会连到一个已经不存在的会话上。 */
export function forgetSession(sessionId: string): void {
  if (state.bound === sessionId) closeUpstream()
}
