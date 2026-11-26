/**
 * AtomCode daemon 的 HTTP 客户端（只在 Next 服务端用）。
 *
 * 鉴权：daemon 强制 Bearer token（M0 §1.2 实测，无 token 一律 401）。token 由
 * daemon 的 entrypoint 抄到共享卷 `/run/hca/daemon-token`，web 容器只读挂载。
 * 走文件而不是环境变量，是因为 token 是 daemon **自己启动时生成**的，
 * compose 写不进去（见 deploy/Dockerfile.daemon 的 entrypoint）。
 */

import { Agent } from 'undici'

const DAEMON_URL = (process.env.ATOMCODE_DAEMON_URL || 'http://daemon:13456').replace(/\/$/, '')
const TOKEN_FILE = process.env.ATOMCODE_TOKEN_FILE || '/run/hca/daemon-token'
const TOKEN_ENV = (process.env.ATOMCODE_DAEMON_TOKEN || '').trim()

/** 与现有 opencode 分支同样的 10 分钟预算（单条消息可能跑很久）。 */
export const DAEMON_DISPATCHER = new Agent({
  headersTimeout: 600_000,
  bodyTimeout: 600_000,
  connectTimeout: 30_000,
})

let cachedToken = ''
let cachedAt = 0

/** 收到 401 或连接失败时立即失效内存缓存，确保下一次请求重读共享卷最新 token。 */
export function invalidateDaemonToken(): void {
  cachedToken = ''
  cachedAt = 0
}

/**
 * 读取 daemon token。
 * - 默认缓存 5 秒（原 30 秒在 daemon 重启后会导致前端整轮 12 秒重试全部命中旧缓存报 401→502）；
 * - `force = true` 时跳过缓存直接重读文件；
 * - 若 `TOKEN_FILE` 暂不可读或为空，回退尝试同目录下的 `daemon.json`。
 */
export async function daemonToken(force = false): Promise<string> {
  if (TOKEN_ENV) return TOKEN_ENV
  const now = Date.now()
  if (!force && cachedToken && now - cachedAt < 5_000) return cachedToken
  try {
    const { readFile } = await import('node:fs/promises')
    const raw = (await readFile(TOKEN_FILE, 'utf-8')).trim()
    if (raw) {
      cachedToken = raw
      cachedAt = now
      return cachedToken
    }
  } catch (e) {
    console.error('[atomcode] 读不到 daemon token：', TOKEN_FILE, (e as Error).message)
  }
  // 回退尝试同目录 daemon.json
  try {
    const { readFile } = await import('node:fs/promises')
    const { dirname, join } = await import('node:path')
    const jsonPath = join(dirname(TOKEN_FILE), 'daemon.json')
    const parsed = JSON.parse(await readFile(jsonPath, 'utf-8'))
    const tok = typeof parsed?.token === 'string' ? parsed.token.trim() : ''
    if (tok) {
      cachedToken = tok
      cachedAt = now
      return cachedToken
    }
  } catch {
    /* daemon.json 也未就绪时忽略 */
  }
  return cachedToken
}

export interface DaemonResult<T = any> {
  ok: boolean
  status: number
  data: T | null
  text: string
}

const RETRY_DELAYS_MS = [250, 500, 1000, 1500, 2000]

function isTransientNetError(e: any): boolean {
  const msg = `${e?.message || ''} ${e?.cause?.code || ''} ${e?.cause?.message || ''}`
  return (
    msg.includes('ECONNREFUSED') ||
    msg.includes('ECONNRESET') ||
    msg.includes('ENOTFOUND') ||
    msg.includes('EAI_AGAIN') ||
    msg.includes('UND_ERR_SOCKET') ||
    msg.includes('UND_ERR_CONNECT_TIMEOUT') ||
    msg.includes('fetch failed')
  )
}

export async function daemonFetch<T = any>(
  method: string,
  path: string,
  body?: unknown,
  timeoutMs = 60_000,
): Promise<DaemonResult<T>> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    for (let attempt = 0; attempt <= RETRY_DELAYS_MS.length; attempt++) {
      let token = await daemonToken(attempt > 0)
      if (!token && attempt < RETRY_DELAYS_MS.length) {
        invalidateDaemonToken()
        await new Promise((r) => setTimeout(r, RETRY_DELAYS_MS[attempt]))
        token = await daemonToken(true)
      }
      try {
        const res = await fetch(`${DAEMON_URL}${path}`, {
          method,
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: body === undefined ? undefined : JSON.stringify(body),
          cache: 'no-store',
          signal: controller.signal,
          dispatcher: DAEMON_DISPATCHER,
        } as any)
        const text = await res.text()
        // daemon 重启后换了新 token，或者启动初期读到了旧卷残留 token → 清缓存并重读重试
        if (res.status === 401 && attempt < RETRY_DELAYS_MS.length) {
          invalidateDaemonToken()
          await new Promise((r) => setTimeout(r, RETRY_DELAYS_MS[attempt]))
          continue
        }
        let data: any = null
        if (text) {
          try { data = JSON.parse(text) } catch { data = null }
        }
        return { ok: res.ok, status: res.status, data, text }
      } catch (e: any) {
        const aborted = e?.name === 'AbortError'
        if (!aborted && isTransientNetError(e) && attempt < RETRY_DELAYS_MS.length) {
          invalidateDaemonToken()
          await new Promise((r) => setTimeout(r, RETRY_DELAYS_MS[attempt]))
          continue
        }
        console.error(`[atomcode] ${method} ${path} ${aborted ? '超时' : '失败'}：`, String(e?.cause || e))
        return { ok: false, status: aborted ? 504 : 502, data: null, text: String(e?.cause || e) }
      }
    }
    return { ok: false, status: 502, data: null, text: 'retries_exhausted' }
  } finally {
    clearTimeout(timer)
  }
}

/** 打开 `/live` 的 SSE 连接。返回原始 Response，读流的事在 LiveHub 里做。 */
export async function openLiveStream(sessionId: string | null, signal: AbortSignal): Promise<Response> {
  const qs = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''
  let token = await daemonToken()
  let res = await fetch(`${DAEMON_URL}/live${qs}`, {
    headers: { Authorization: `Bearer ${token}`, Accept: 'text/event-stream' },
    cache: 'no-store',
    signal,
    dispatcher: DAEMON_DISPATCHER,
  } as any)
  if (res.status === 401) {
    invalidateDaemonToken()
    token = await daemonToken(true)
    res = await fetch(`${DAEMON_URL}/live${qs}`, {
      headers: { Authorization: `Bearer ${token}`, Accept: 'text/event-stream' },
      cache: 'no-store',
      signal,
      dispatcher: DAEMON_DISPATCHER,
    } as any)
  }
  return res
}

// ── 工作目录 / project_hash ────────────────────────────────────
//
// 会话的增删改查全部挂在 `/projects/{hash}/sessions/...` 下，而 hash 由 daemon
// 按当前工作目录算。单工作区形态（总控已拍板决策 5）下它是常量，缓存 5 分钟即可。

let cachedHash = ''
let hashAt = 0

export async function projectHash(): Promise<string> {
  const now = Date.now()
  if (cachedHash && now - hashAt < 300_000) return cachedHash
  const r = await daemonFetch<{ project_hash?: string }>('GET', '/project', undefined, 15_000)
  const h = r.data?.project_hash || ''
  if (h) {
    cachedHash = h
    hashAt = now
  }
  return h
}

export interface McpStatus {
  servers: Array<{ name?: string; status?: string; tool_count?: number }>
  trusted?: boolean
  blocked?: string[]
}

export async function mcpStatus(): Promise<McpStatus> {
  const r = await daemonFetch<McpStatus>('GET', '/mcp/status', undefined, 15_000)
  return r.data || { servers: [] }
}

/** 全部 connected 才算齐。`servers` 为空也算不齐 —— 空数组通常意味着项目没被信任。 */
export function mcpAllConnected(st: McpStatus): boolean {
  const list = st.servers || []
  return list.length > 0 && list.every((s) => s.status === 'connected')
}
