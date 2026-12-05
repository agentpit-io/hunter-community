/**
 * 对话用量旁路上报（P0 · 方案 5.1）。
 *
 * LiveHub 收到 AtomCode daemon 的 `done` 事件时调用。**必须是旁路**：
 *   · 不 await、不阻塞事件流、不改事件顺序、不缓存；
 *   · 失败只打日志，绝不影响聊天。
 *
 * 写入走 api 的 `/api/internal/llm-usage/event`，用 `HUNTER_INTERNAL_KEY`
 * 共享口令。用户归属由 api 侧查 `chat_session_owner` 决定 —— web 这条链路
 * 不需要也不应该持有用户 JWT。
 */

const API = (process.env.HERMES_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')
const INTERNAL_KEY = process.env.HUNTER_INTERNAL_KEY || ''

let warnedMissingKey = false

export interface DoneStats {
  duration_ms?: number
  rounds?: number
  tool_calls?: number
  prompt_tokens?: number
  completion_tokens?: number
  cached_tokens?: number
}

export interface UsageReport {
  session_id: string
  stats: DoneStats
  provider?: string
  model?: string
  stop_reason?: string
}

/** 异步上报，调用方不要 await。函数自身保证不抛异常。 */
export function reportUsage(report: UsageReport): void {
  if (!INTERNAL_KEY) {
    if (!warnedMissingKey) {
      warnedMissingKey = true
      console.warn('[usage] HUNTER_INTERNAL_KEY 未配置，对话用量不会落库')
    }
    return
  }
  if (!report.session_id || !report.stats || typeof report.stats !== 'object') return

  try {
    void fetch(`${API}/api/internal/llm-usage/event`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Hunter-Internal-Key': INTERNAL_KEY,
      },
      body: JSON.stringify(report),
      cache: 'no-store',
      signal: AbortSignal.timeout(5_000),
    })
      .then((r) => {
        if (!r.ok) console.warn(`[usage] 上报失败 HTTP ${r.status} session=${report.session_id}`)
      })
      .catch((e) => {
        console.warn('[usage] 上报异常（不影响聊天）：', String((e as any)?.message || e))
      })
  } catch (e) {
    // fetch 本身同步抛（极少见）也不能影响调用方
    console.warn('[usage] 上报构造失败（不影响聊天）：', String((e as any)?.message || e))
  }
}
