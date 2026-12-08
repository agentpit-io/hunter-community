// opencode HTTP 客户端 · 走 BFF /api/opencode/*
// 复用 hermes 现有 hunter_token JWT

import type { Session, Message } from './types'

const BFF_BASE = '/api/opencode'

function getToken(): string {
  if (typeof window === 'undefined') return ''
  return localStorage.getItem('hunter_token') || ''
}

function authHeaders(): Record<string, string> {
  const token = getToken()
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (token) headers['Authorization'] = `Bearer ${token}`
  return headers
}

async function req<T = any>(
  method: string,
  path: string,
  body?: any,
  opts?: { timeoutMs?: number },
): Promise<T> {
  const url = `${BFF_BASE}${path}`
  // 列表类请求必须有上限：上游半死时 fetch 可能一直挂着，侧边栏会永远停在「加载中...」。
  // 聊天 POST 不设超时（本身可能跑 10 分钟）。
  const controller = opts?.timeoutMs ? new AbortController() : null
  const timer = controller
    ? setTimeout(() => controller.abort(), opts?.timeoutMs || 0)
    : null
  let res: Response
  try {
    res = await fetch(url, {
      method,
      headers: authHeaders(),
      body: body ? JSON.stringify(body) : undefined,
      credentials: 'same-origin',
      cache: 'no-store',
      signal: controller?.signal,
    })
  } catch (e: any) {
    const reason = e?.name === 'AbortError'
      ? `请求超时（${Math.round((opts?.timeoutMs || 0) / 1000)} 秒）`
      : (e?.message || String(e))
    console.error(`[opencodeClient] ${method} ${url} network err:`, e)
    throw new Error(`网络请求失败 · ${method} ${path} · ${reason}`)
  } finally {
    if (timer) clearTimeout(timer)
  }
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    console.error(`[opencodeClient] ${method} ${url} status ${res.status}:`, text.slice(0, 200))
    // 尝试把 BFF 的 typed error 转成对用户友好的中文提示
    // (2026-08-10 · 之前把整段 JSON 抛给用户 · 看不懂)
    let friendly = ''
    try {
      const j = JSON.parse(text)
      if (j?.error === 'upstream_timeout') {
        const sec = Math.round((j.duration_ms || 0) / 1000)
        friendly = `处理超时(${sec} 秒 · 上限 10 分钟)· 请拆分或简化问题后重试`
      } else if (j?.error === 'upstream_unreachable' || j?.error === 'ownership_unavailable') {
        const detail = typeof j?.message === 'string' && j.message.trim() ? `（${j.message.trim()}）` : ''
        friendly = `对话引擎(atomcode)正在预热或暂未就绪${detail} · 若刚启动容器请稍候片刻或刷新页面`
      } else if (j?.error === 'forbidden') {
        friendly = j?.message || '无权访问该对话'
      } else if (j?.error === 'unauthorized') {
        friendly = '需要登录后重试'
      } else if (j?.message) {
        friendly = j.message
      } else if (j?.detail) {
        friendly = String(j.detail).slice(0, 120)
      }
    } catch {
      /* 非 JSON body · 用原文兜底 */
    }
    const msg = friendly || text.slice(0, 120)
    throw new Error(`${method} ${path} · HTTP ${res.status} · ${msg}`)
  }
  const contentType = res.headers.get('content-type') || ''
  if (contentType.includes('application/json')) return res.json()
  return (await res.text()) as any
}

// ─── Sessions ───────────────────────────────────────

export async function listSessions(): Promise<Session[]> {
  const data = await req<Session[] | { data: Session[] }>('GET', '/session', undefined, {
    timeoutMs: 15_000,
  })
  return Array.isArray(data) ? data : (data?.data ?? [])
}

export async function createSession(title?: string): Promise<Session> {
  return req<Session>('POST', '/session', { title: title || '新对话' })
}

export async function getSession(id: string): Promise<Session> {
  return req<Session>('GET', `/session/${encodeURIComponent(id)}`)
}

export async function deleteSession(id: string): Promise<void> {
  await req('DELETE', `/session/${encodeURIComponent(id)}`)
}

// ─── Messages ──────────────────────────────────────

export async function listMessages(sessionId: string): Promise<Message[]> {
  const data = await req<any>(
    'GET',
    `/session/${encodeURIComponent(sessionId)}/message`,
  )
  const raw = Array.isArray(data) ? data : (data?.data ?? [])
  // opencode 返回 { info: {id, sessionID, role, time, ...}, parts: [...] }
  // 我们的 Message 类型是 { id, role, parts, ... } · 需展平 info 到顶层
  // 否则 reduceEvents 找不到 m.id · 收到 SSE server.connected 后 · filter 会把整个 messages 过滤空
  return raw.map((m: any) => {
    if (m && m.info) {
      return { ...m.info, parts: m.parts || [] }
    }
    return m
  })
}

export interface SendAttachment {
  /** "data:image/png;base64,..." · InputBox 内联读进来 */
  dataUrl: string
  mime: string
  filename: string
}

export interface SendMessageArgs {
  sessionId: string
  text: string
  agent?: string
  model?: { providerID: string; modelID: string }
  /** 已上传解析完毕的文档 file_id 列表（PDF / Excel / Word / Markdown） */
  fileIds?: string[]
  /** 图片附件 · 走 BFF 的 image → text OCR 拦截 · LLM 收到的还是纯文本 part */
  attachments?: SendAttachment[]
  /**
   * 用户在能力库里点选的 SKILL —— **必须显式告诉模型用哪个**。
   *
   * opencode 把每个 SKILL 的 name + description 列给模型,由**模型自己**
   * 按 description 匹配该用哪个。所以用户点了「用它」但消息文本里没提
   * SKILL 名时(自建 SKILL 的模板常常不带名字),模型根本不知道要用它,
   * 就走默认的通用分析流程了 —— 2026-09-09 用户报「我的 SKILL 没生效」。
   *
   * BFF 收到后把它注入 `system` 字段(不进 parts,所以不会出现在可见对话里),
   * 并从转发给 opencode 的 body 里删掉(opencode 不认这个字段)。
   */
  skillKey?: string
}

export async function sendMessage(args: SendMessageArgs): Promise<any> {
  // 图片 part 排在前面 · text 排最后:BFF 会把 image parts 转成 text
  // ([图片 OCR 抽取内容]...) · 顺序上先"图后文"对模型更自然 —— 用户是"先给背
  //  景后提问",翻过来变成"先提问再给一堆 OCR 文字"会显得脱节。
  // opencode 支持 file part {type:"file", mime, url, filename?}, BFF 侧只匹配 image/*。
  const parts: any[] = []
  for (const a of args.attachments || []) {
    parts.push({
      type: 'file',
      mime: a.mime,
      url: a.dataUrl,
      filename: a.filename,
    })
  }
  // text 允许空 —— 仅上传图片场景 · BFF 拿到 OCR 文本后已经能推工具
  parts.push({ type: 'text', text: args.text || '' })

  const body: any = { parts }
  if (args.agent) body.agent = args.agent
  if (args.model) body.model = args.model
  if (args.fileIds && args.fileIds.length > 0) body.file_ids = args.fileIds
  // 见 SendMessageArgs.skillKey 的说明 · BFF 用完即删,不会转发给 opencode
  if (args.skillKey) body.skillKey = args.skillKey
  return req(
    'POST',
    `/session/${encodeURIComponent(args.sessionId)}/message`,
    body,
  )
}

export async function abortSession(sessionId: string): Promise<void> {
  await req('POST', `/session/${encodeURIComponent(sessionId)}/abort`, {})
}

// ─── Providers / Agents (for pickers) ─────────────

export interface ProviderInfo {
  id: string
  name: string
  models: Record<string, { id?: string; name?: string; [k: string]: any }>
}

/** 未配置大模型时 gen-config 写进去的占位模型名(scripts/opencode/gen-config.py)。
 *  它**永远不是用户挑的**:不许留在 localStorage 里,不许进模型选择器,
 *  也不许被当成默认值 —— 选中它发消息只会得到一句「大模型尚未配置」。 */
const PLACEHOLDER_MODEL = 'hunter-unconfigured'

/** 向导 / 一键内置额度热推时写的那个 provider(api `opencode_admin._PROVIDER_ID`)。
 *  按设计它**只有一个真模型** —— 就是 `/config` 里当前选定的那个。
 *
 *  ⚠️ 热推走 mergeDeep,换模型之后旧模型名会一直残留在它的 models 里
 *  (与占位名同一个根因)。2026-09-22 实测到的后果:从 `deepseek-flash` 切到
 *  内置额度 `hunter-chat` 后,浏览器存的 `hunter-llm/deepseek-flash` 仍被判为
 *  「还在清单里 = 有效」,继续拿旧模型名去打内置网关 → 400 model_not_allowed;
 *  选择器里也同时挂着两个模型。所以这个 provider 下**只认当前选定的模型**。 */
const MANAGED_PROVIDER = 'hunter-llm'

const providerOf = (key: string) => key.split('/')[0]
const modelOf = (key: string) => key.split('/').slice(1).join('/')

/** 内置网关模型标识 → 默认中文展示名。
 *
 *  `gemini-4-argon` 是上游仍在使用的**历史别名**，不能改成 `gemini-3.8-argon`
 *  （网关会 404）；这里只把它映射成 3.8 的展示名，标识本身原样保留。
 *  新增内置模型时在这里登记即可，展示逻辑不再依赖「名字里含 3.8 / 4.0」。 */
const BUILTIN_MODEL_DISPLAY_NAMES: Record<string, string> = {
  'hunter-chat': 'Hunter-Gemini 3.8（谷歌 3.8）',
  'hunter-deep': 'Hunter-Gemini 3.8（谷歌 3.8 · 深度推理）',
  'gemini-4-argon': 'Hunter-Gemini 3.8（谷歌 3.8）',
  'gemini-3.8-flash': 'Gemini 3.8 Flash（谷歌 3.8）',
}

/** 上游有时把模型标识原样当 name 返回（`hunter-chat`、`gemini-4-argon`、`gemini-3.8-flash`）。 */
function isRawModelIdentifier(name: string): boolean {
  return /^[a-z0-9]+(?:[._/-][a-z0-9]+)*$/i.test(name.trim())
}

/** 只认「中文人话」为上游可透出的展示名：含中文，且不是原始标识。
 *  旧版英文品牌名不含中文，会落到标识默认名。 */
function isHumanReadableModelName(name: string): boolean {
  return /[㐀-鿿]/.test(name) && !isRawModelIdentifier(name)
}

/** 是否为内置 Gemini 模型（选择器副标题等展示判断用）。 */
export function isBuiltinGeminiModel(modelId: string): boolean {
  return Object.prototype.hasOwnProperty.call(BUILTIN_MODEL_DISPLAY_NAMES, modelId)
}

export function formatModelDisplayName(
  providerId: string,
  modelId: string,
  rawName?: string,
): string {
  const name = (rawName || '').trim()

  // ① 上游已经返回中文人话 → 原样展示（通常比本地兜底更新）。
  if (isHumanReadableModelName(name)) return name

  // ② 内置模型标识 → 固定中文展示名（不依赖名字里是否含 3.8 / 4.0）。
  const builtin = BUILTIN_MODEL_DISPLAY_NAMES[modelId]
  if (builtin) return builtin

  // ③ 其它模型（用户自带 key 等）→ 上游名 / 模型名。
  return name || modelId
}

/**
 * opencode 自己声明的默认模型 · 形如 {"hunter-llm": "gemini-3-flash-preview"}。
 *
 * 开源版的 provider id 和模型名都由用户的 .env 决定(见 scripts/opencode/gen-config.py),
 * 前端不能硬编码 —— 猜错了发消息就是 500 UnknownError,而且报错里完全看不出
 * 是模型名对不上。所以问 opencode 要。
 *
 * 返回 "providerID/modelID";拿不到返回空串,调用方此时**不要**传 model 字段,
 * 让 opencode 用配置文件里的默认值。
 */
/**
 * 这台实例**当前真正在用**的模型(`GET /config` 的 `model` 字段)。
 *
 * ⚠️ 为什么不能只看 `/config/providers` 的 `default`:首启向导热生效走的是
 * opencode 的 `updateGlobal`,而它是 **mergeDeep** —— 旧模型名会一直累积在
 * provider 的 models 里(M1 交接第 3 条),`default` 取的是里面的第一个,
 * 于是向导配好之后 `default.hunter-llm` 仍然是占位名 `hunter-unconfigured`。
 * 2026-09-18 M2 实测:向导说配好了,浏览器却拿着占位名发消息,页面底部标着
 * `hunter-unconfigured`,而 opencode 全局配置里明明是新模型。
 *
 * `/config` 的 `model` 是「这台实例选定的那个」,和 opencode 自己在不传 model
 * 时用的值完全一致 —— 这才是该问的地方。
 */
export async function currentModelKey(): Promise<string> {
  try {
    const data = await req<any>('GET', '/config')
    const m = data?.model
    if (typeof m === 'string' && m.includes('/')) return m
  } catch (e) {
    console.warn('[opencodeClient] currentModelKey failed:', e)
  }
  return ''
}

export async function defaultModelKey(): Promise<string> {
  // 先问「当前选定的那个」,它才是真相(见 currentModelKey 的注释)
  const cur = await currentModelKey()
  if (cur && cur.split('/').slice(1).join('/') !== PLACEHOLDER_MODEL) return cur
  try {
    const data = await req<any>('GET', '/config/providers')
    const def = data?.default
    if (def && typeof def === 'object') {
      // 与 listProviders / resolveModelKey 一致 · 过滤 opencode zen(用户不能用)
      const ids: string[] = (data.providers || [])
        .filter((p: any) => p.id !== 'opencode')
        .map((p: any) => p.id)
      const pick = ids.find((id) => def[id] && def[id] !== PLACEHOLDER_MODEL)
      if (pick) return `${pick}/${def[pick]}`
    }
  } catch (e) {
    console.warn('[opencodeClient] defaultModelKey failed:', e)
  }
  return ''
}

/**
 * 校验存在 localStorage 里的模型选择,失效就换成默认值。
 *
 * 为什么需要:早期版本默认写死 'oneapi/gemini-3.5-flash'(生产实例的 provider id),
 * 已经存进老用户浏览器了。改默认值救不了他们 —— 代码只在 localStorage 为空时才用
 * 新默认。他们每次发消息都是 500 UnknownError,而报错里看不出是模型名对不上,
 * 只能靠"清浏览器缓存"这种没人猜得到的操作。
 *
 * 所以拿实时的 provider 清单校验一遍,对不上就换掉并覆写 localStorage —— 自愈,
 * 用户无感。
 */
export async function resolveModelKey(saved: string | null): Promise<string> {
  try {
    const data = await req<any>('GET', '/config/providers')
    // 与 listProviders 保持一致 · 过滤掉 OpenCode Zen(内置无 key · tool schema 不兼容会 400)
    // 这里必须过滤 · 否则 saved='opencode/xxx' 会通过校验被继续使用 · UI 显示但发消息必挂
    const providers: any[] = (data?.providers || []).filter((p: any) => p.id !== 'opencode')
    // ⚠️ **占位模型名要先排掉,不能走下面那条"还在清单里就算有效"。**
    //
    // 首启向导热生效走的是 opencode 的 `updateGlobal`,它是 mergeDeep —— 旧模型名
    // 会**一直累积**在 provider 的 models 里(M1 交接第 3 条)。所以向导配好之后
    // `hunter-unconfigured` 仍然出现在 /config/providers 的清单里,校验"还有效"就
    // 直接通过了,浏览器继续拿着它发消息,用户看到的是:向导说配好了、
    // 第一条消息却回「大模型尚未配置」。2026-09-18 M2 实测踩到。
    if (saved && saved.split('/').slice(1).join('/') === PLACEHOLDER_MODEL) saved = null
    // 托管 provider 下只认当前选定的模型(见 MANAGED_PROVIDER 的注释)
    const curKey = await currentModelKey()
    if (saved && providerOf(saved) === MANAGED_PROVIDER
        && curKey && providerOf(curKey) === MANAGED_PROVIDER && saved !== curKey) saved = null
    if (saved) {
      const [pid, ...rest] = saved.split('/')
      const mid = rest.join('/')
      const p = providers.find((x) => x.id === pid)
      if (p && mid && (p.models || {})[mid]) return saved      // 还有效
    }
    // 存的那个用不了 → 回到「这台实例当前选定的模型」(同 defaultModelKey 的理由:
    // `default` 会被累积下来的占位名占住)
    const cur = curKey
    if (cur && cur.split('/').slice(1).join('/') !== PLACEHOLDER_MODEL) return cur
    const def = data?.default
    if (def && typeof def === 'object') {
      const ids: string[] = providers.map((p) => p.id)
      const pick = ids.find((id) => def[id] && def[id] !== PLACEHOLDER_MODEL)
      if (pick) return `${pick}/${def[pick]}`
    }
  } catch (e) {
    console.warn('[opencodeClient] resolveModelKey failed:', e)
  }
  return ''
}

export async function listProviders(): Promise<ProviderInfo[]> {
  try {
    const [data, cur] = await Promise.all([
      req<any>('GET', '/config/providers'), currentModelKey(),
    ])
    // 真实结构: {providers: [{id, name, models: {...}}]}
    if (data?.providers && Array.isArray(data.providers)) {
      const list: ProviderInfo[] = data.providers
        // 隐藏 OpenCode Zen · 镜像内置无 key 模型 · 用户点了会 401 · 不该出现在 ModelPicker
        .filter((p: any) => p.id !== 'opencode')
        .map((p: any) => ({
          id: p.id,
          name: p.name || p.id,
          // 占位名不进选择器 —— 它在向导热生效之后会作为 mergeDeep 的残留一直留在
          // models 里(M1 遗留问题 #3 的同一个根因),用户点中它只会得到
          // 一句「大模型尚未配置」。容器重启后 gen-config 整份重写才会真正清掉。
          models: Object.fromEntries(
            Object.entries(p.models || {})
              .filter(([mid]) => mid !== PLACEHOLDER_MODEL)
              .map(([mid, m]: [string, any]) => [
                mid,
                {
                  ...(m || {}),
                  name: formatModelDisplayName(p.id, mid, m?.name),
                },
              ]),
          ),
        }))
      // 托管 provider 只留当前选定的那个(换模型后的 mergeDeep 残留不进选择器)。
      // 拿不到当前模型、或它不在清单里时原样返回 —— 宁可多显示,不可显示空。
      if (cur && providerOf(cur) === MANAGED_PROVIDER) {
        const mid = modelOf(cur)
        for (const p of list) {
          if (p.id === MANAGED_PROVIDER && p.models[mid]) p.models = { [mid]: p.models[mid] }
        }
      }
      return list
    }
    if (Array.isArray(data)) return data
  } catch (e) {
    console.warn('[opencodeClient] listProviders failed:', e)
  }
  return []
}

export interface AgentInfo {
  name: string
  description?: string
  mode?: string
  native?: boolean
  model?: { providerID?: string; modelID?: string }
}

export async function listAgents(): Promise<AgentInfo[]> {
  try {
    // 真实 endpoint 是 /agent (不是 /config/agents)
    const data = await req<AgentInfo[]>('GET', '/agent')
    if (Array.isArray(data)) return data
  } catch (e) {
    console.warn('[opencodeClient] listAgents failed:', e)
  }
  // 兜底
  return [
    { name: 'build', description: '任务执行 · 默认 agent' },
    { name: 'plan', description: '规划 · 拆解 · 不执行' },
  ]
}

// ─── Session config ops ─────────────────────────

export async function switchSessionAgent(sessionId: string, agentName: string): Promise<any> {
  return req('POST', `/api/session/${encodeURIComponent(sessionId)}/agent`, {
    agent: agentName,
  })
}

export async function switchSessionModel(
  sessionId: string,
  providerID: string,
  modelID: string,
): Promise<any> {
  return req('POST', `/api/session/${encodeURIComponent(sessionId)}/model`, {
    model: { providerID, modelID },
  })
}

export async function renameSession(sessionId: string, title: string): Promise<any> {
  return req('PATCH', `/session/${encodeURIComponent(sessionId)}`, { title })
}
