'use client'
// 右侧详情面板 · 按 3 类不同展示 · 320px 可折叠
import { useState } from 'react'
import { HUNTER } from '../../lib/hunter-theme'
import type {
  DataSourceItem, ToolItem, CatalogSkillItem, CapabilityItem, CapabilityGroup,
} from '../../chat/lib/catalogClient'
import { statusDot } from '../../chat/lib/catalogClient'
import GroupPicker from './GroupPicker'

interface Props {
  source?: DataSourceItem
  /** 合并后的能力项(`_22` 步 3)· 工具与 SKILL 共用一个详情视图 */
  cap?: CapabilityItem
  onUseCap?: (item: CapabilityItem) => void
  tool?: ToolItem
  skill?: CatalogSkillItem
  onClose: () => void
  /** SKILL 详情底部"填入 chat"按钮点击回调 · 未传则不显示 */
  onPickSkillToChat?: (item: CatalogSkillItem) => void
  /** 用户源被测试/删除后回调 · 让列表重新拉一次(计数与状态会变) */
  onChanged?: () => void
  /** 当前全部能力分组 · 给「移动到别的组」那个下拉用(要带 display_name) */
  capGroups?: CapabilityGroup[]
  /** 把一个能力移到某组 · 传空串 = 恢复默认分组。未传则不显示移动入口 */
  onMoveCap?: (itemKey: string, category: string) => Promise<void>
}

export default function DetailPane({ source, cap, onUseCap, tool, skill, onClose, onPickSkillToChat, onChanged, capGroups, onMoveCap }: Props) {
  const empty = !source && !cap && !tool && !skill
  return (
    <aside style={paneStyle}>
      <div style={headStyle}>
        <span style={{ fontSize: 13, fontWeight: 600 }}>
          {source ? '数据源详情'
            : cap ? (cap.kind === 'tool' ? '工具详情' : 'SKILL 详情')
            : tool ? '工具详情' : skill ? 'SKILL 详情' : '选中一项以查看'}
        </span>
        <button onClick={onClose} style={closeBtnStyle} title="收起">×</button>
      </div>
      <div style={{ padding: '12px 16px', overflowY: 'auto', flex: 1 }}>
        {empty && <div style={{ color: HUNTER.INK_F, fontSize: 12 }}>点左侧任一卡片查看详情</div>}
        {source && <SourceDetail item={source} onChanged={onChanged} />}
        {cap && <CapDetail item={cap} onUse={onUseCap} onChanged={onChanged}
                           capGroups={capGroups} onMoveCap={onMoveCap} />}
        {tool && <ToolDetail item={tool} />}
        {skill && <SkillDetail item={skill} onPickToChat={onPickSkillToChat} />}
      </div>
    </aside>
  )
}

function SourceDetail({ item, onChanged }: { item: DataSourceItem; onChanged?: () => void }) {
  const dot = statusDot(item.status)
  return (
    <div style={{ fontSize: 12, color: HUNTER.INK_S }}>
      <Row label="名称" value={item.name} />
      <Row label="市场" value={item.market_label || item.market} />
      <Row label="类型" value={item.kind_label || item.kind} />
      <Row label="提供方" value={item.provider} />
      <Row label="状态" value={
        <span><span style={{ color: dot.color }}>●</span> {dot.label}</span>
      } />
      {item.health && (
        <>
          <Divider />
          <div style={{ fontSize: 11, color: HUNTER.INK_F, marginBottom: 4 }}>健康度</div>
          <Row label="采样" value={`${item.health.samples} 次`} small />
          <Row label="成功率" value={`${(item.health.success_rate * 100).toFixed(1)}%`} small />
          {item.health.avg_ms != null && <Row label="平均延迟" value={`${item.health.avg_ms} ms`} small />}
          {item.health.last_error && (
            <Row label="上次错误" value={<code style={codeStyle}>{item.health.last_error}</code>} small />
          )}
        </>
      )}
      <Divider />
      <Row label="覆盖" value={item.volume_hint || '—'} />
      <Row label="需要 key" value={item.requires_key ? '是' : '否'} />
      {item.note && <Row label="说明" value={item.note} />}
      <Divider />
      {item.owner === 'user'
        ? <UserSourceActions item={item} onChanged={onChanged} />
        : <div style={{ fontSize: 11, color: HUNTER.SOFT }}>
            官方源 · 健康度由真实调用被动统计,无需手工测试
          </div>}
    </div>
  )
}

/** 用户自接的源 —— 测试 / 停用 / 删除。
 *
 * 「测一次」是老板明确要的:「接入后支持测试,点一下看看能不能连通」。
 * 它跑的是**完整链路**(连通 + 字段映射),不只是 ping ——
 * 连得通但映射不出价格的源,取数时照样降级,而用户会以为它是好的。
 * 后端把这两步分开报,因为用户的下一步动作完全不同。 */
function UserSourceActions({ item, onChanged }: {
  item: DataSourceItem
  onChanged?: () => void
}) {
  const [busy, setBusy] = useState('')
  const [res, setRes] = useState<any>(null)
  const id = item.key.startsWith('user.') ? item.key.slice(5) : ''
  // 用户源的 available 就是库里的 enabled(见 source_catalog._user_sources)
  const on = item.available

  async function call(method: string, path: string, body?: any) {
    const h: Record<string, string> = { 'Content-Type': 'application/json' }
    const t = typeof window !== 'undefined' ? localStorage.getItem('hunter_token') || '' : ''
    if (t) h['Authorization'] = `Bearer ${t}`
    const r = await fetch(`/api/user_sources${path}`, {
      method, headers: h, cache: 'no-store',
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    const d = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(d?.detail || `HTTP ${r.status}`)
    return d
  }

  async function test() {
    setBusy('test'); setRes(null)
    try { setRes(await call('POST', `/${id}/test`)) }
    catch (e: any) { setRes({ ok: false, stage: 'error', reason: e.message }) }
    finally { setBusy(''); onChanged?.() }
  }

  // 停用开关。
  //
  // 删除确认里一直写着「只是想暂时停用的话,在详情里关掉开关即可」,
  // 而**详情里根本没有这个开关** —— 产品经理照着找,自然找不到。
  // 后端一直是齐的:`user_data_sources.enabled` + `PATCH /{id}`,
  // 只是没人接上去。停用后源仍然列出来(标灰),地址和 key 都留着。
  async function toggle() {
    setBusy('toggle'); setRes(null)
    try {
      await call('PATCH', `/${id}`, { enabled: !on })
      onChanged?.()
    } catch (e: any) {
      setRes({ ok: false, stage: 'error', reason: e.message })
    } finally { setBusy('') }
  }

  async function remove() {
    if (!window.confirm(`删除「${item.name}」?地址和 key 都会一并删掉,无法恢复。\n\n` +
                        `删掉之后要重新填一遍地址和 key —— key 我们只回显末 4 位,`
                        + `等于你得去翻原始凭证。只是想暂时停用的话,点旁边的「停用」即可。`)) return
    setBusy('del')
    try { await call('DELETE', `/${id}`); onChanged?.() }
    catch (e: any) { setRes({ ok: false, stage: 'error', reason: e.message }) }
    finally { setBusy('') }
  }

  return (
    <div>
      <div style={{ display: 'flex', gap: 6, marginBottom: res ? 8 : 0 }}>
        <button onClick={test} disabled={!!busy} style={{ ...actBtn, flex: 1 }}>
          {busy === 'test' ? '测试中…' : '⚡ 测一次'}
        </button>
        <button onClick={toggle} disabled={!!busy} style={{ ...actBtn }}
                title={on ? '停用后取数不再走它,地址和 key 都留着' : '重新启用'}>
          {busy === 'toggle' ? '…' : on ? '停用' : '启用'}
        </button>
        <button onClick={remove} disabled={!!busy} style={{ ...actBtn, color: '#9B3A22' }}>
          删除
        </button>
      </div>

      {res && (
        <div style={res.ok ? testOk : testWarn}>
          <div style={{ fontWeight: 600, marginBottom: 3 }}>
            {res.ok ? '✅ 通了' : res.stage === 'mapping' ? '⚠️ 连得通,但读不懂返回' : '⚠️ 连不上'}
            {res.duration_ms != null && ` · ${res.duration_ms}ms`}
          </div>
          {res.hint && <div style={{ marginBottom: res.reason || res.mapped ? 4 : 0 }}>{res.hint}</div>}
          {res.reason && <code style={codeStyle}>{res.reason}</code>}
          {res.mapped && (
            <pre style={preStyle}>{JSON.stringify(res.mapped, null, 1)}</pre>
          )}
          {/* 映射失败时把原始返回摆出来 —— 那是用户判断"该改映射还是换来源"
              唯一的依据,也是步 6 填自定义映射时要照着看的东西 */}
          {res.sample && (
            <>
              <div style={{ fontSize: 10.5, color: HUNTER.INK_F, margin: '5px 0 2px' }}>
                上游原始返回
              </div>
              <pre style={preStyle}>{res.sample}</pre>
            </>
          )}
        </div>
      )}
    </div>
  )
}

const actBtn: React.CSSProperties = {
  padding: '6px 12px', fontSize: 11.5, borderRadius: 7, cursor: 'pointer',
  background: HUNTER.PAPER, color: HUNTER.INK_S,
  border: `1px solid ${HUNTER.LINE}`, fontFamily: 'inherit',
}
const testOk: React.CSSProperties = {
  padding: '7px 9px', borderRadius: 6, fontSize: 11, lineHeight: 1.6,
  background: '#EAF4EE', color: '#2F6A4F',
}
const testWarn: React.CSSProperties = {
  padding: '7px 9px', borderRadius: 6, fontSize: 11, lineHeight: 1.6,
  background: HUNTER.TAG_WARN_BG, color: HUNTER.TAG_WARN_FG,
}
const preStyle: React.CSSProperties = {
  margin: '3px 0 0', padding: '5px 7px', borderRadius: 4, maxHeight: 160,
  overflow: 'auto', background: HUNTER.PAPER, border: `1px solid ${HUNTER.LINE}`,
  fontSize: 10, lineHeight: 1.45, color: HUNTER.INK_S,
  fontFamily: 'ui-monospace, Menlo, monospace',
  whiteSpace: 'pre-wrap', wordBreak: 'break-all',
}

/** 合并后的能力详情 —— 工具与 SKILL 共用(`_22` 步 3)。
 *
 *  两者展示的字段几乎一样(名字/类目/说明/提问模板/依赖),
 *  区别只在 kind_label 那一行。分成两个组件写会让"改一处忘另一处"
 *  变成常态 —— 这两天已经因为同一份知识散落多处吃过几次亏。 */
function CapDetail({ item, onUse, onChanged, capGroups, onMoveCap }: {
  item: CapabilityItem; onUse?: (i: CapabilityItem) => void; onChanged?: () => void
  capGroups?: CapabilityGroup[]
  onMoveCap?: (itemKey: string, category: string) => Promise<void>
}) {
  const blocked = item.status !== 'ready'
  return (
    <div style={{ fontSize: 12, color: HUNTER.INK_S }}>
      <Row label="名称" value={<span>{item.icon} {item.name}</span>} />
      <Row label="类型" value={item.kind === 'tool' ? '🔧 直接执行' : '📋 带方法论'} />
      <Row label="类目" value={
        <GroupPicker item={item} groups={capGroups || []} onMove={onMoveCap} />
      } />
      {item.brand && <Row label="出处" value={item.brand} />}
      <Row label="来源" value={item.builtin ? '内置' : '你自己加的'} />
      {item.slow && <Row label="耗时" value="⏱ 较长(30s+)" />}
      <Divider />
      <SkillHintRow item={item} onChanged={onChanged} />
      {/* 提问模板放在最显眼处 —— 用户要判断的是"点了会发生什么",
          模板就是答案,而且他还能照着改成自己的问法 */}
      <PromptTplRow item={item} onChanged={onChanged} />
      {blocked && item.blocked_by.length > 0 && (
        <>
          <Divider />
          <Row label="依赖未就绪"
               value={<span style={{ color: HUNTER.UP }}>{item.blocked_by.join(', ')}</span>} />
        </>
      )}
      {/* 缺附属文件 —— 这类 SKILL 装了也用不了,必须在点「用它」之前说清楚。
          和「依赖未就绪」分开写:那个是我们的工具没接好(等我们),
          这个是这份 SKILL 本身不完整(用户只能去装全或换一个)。 */}
      {(item.missing_refs?.length ?? 0) > 0 && (
        <>
          <Divider />
          <div style={{
            padding: '9px 11px', borderRadius: 7,
            background: '#FDF3DC', border: '1px solid #E3C89A',
            fontSize: 11.5, color: '#8A5A1B', lineHeight: 1.85,
          }}>
            <b>⚠ 这个能力装不全,现在用不了</b>
            <div style={{ marginTop: 4 }}>
              它的正文引用了 {item.missing_refs!.length} 个附属文件,
              而我们只装了 <code>SKILL.md</code>:
            </div>
            <div style={{ marginTop: 5 }}>
              {item.missing_refs!.map((f) => (
                <code key={f} style={{
                  display: 'inline-block', margin: '2px 4px 0 0', padding: '1px 5px',
                  background: '#F4F1EC', borderRadius: 3, fontSize: 10.5,
                }}>{f}</code>
              ))}
            </div>
            <div style={{ marginTop: 6, color: HUNTER.INK_F }}>
              模型读到「见 xxx.md」会去找,找不到就卡住 —— 表现是点了没反应。
              安装时本该顺着引用一并装好,这几个没装上说明仓库里也没有、
              或者文件太大被跳过了。重装一次通常能解决。
            </div>
          </div>
        </>
      )}
      {/* 引用了脚本 —— 跟上面那块**必须分开**。上面是缺件(我们的 bug,重装能好),
          这块是安全策略的结果:脚本在容器里能读 .env、发外网、删文件,所以一律不装。
          不写清楚理由的话,用户会当成同一个故障一直等我们修,而这个永远不会修。
          注意措辞不能说"用不了" —— 方法论正文是能用的,只是脚本那几步跑不了。 */}
      {(item.blocked_refs?.length ?? 0) > 0 && (
        <>
          <Divider />
          <div style={{
            padding: '9px 11px', borderRadius: 7,
            background: '#F4F1EC', border: '1px solid #DDD6CC',
            fontSize: 11.5, color: HUNTER.INK_F, lineHeight: 1.85,
          }}>
            <b>ⓘ 其中 {item.blocked_refs!.length} 个脚本步骤没有安装</b>
            <div style={{ marginTop: 5 }}>
              {item.blocked_refs!.map((f) => (
                <code key={f} style={{
                  display: 'inline-block', margin: '2px 4px 0 0', padding: '1px 5px',
                  background: '#FFF', borderRadius: 3, fontSize: 10.5,
                }}>{f}</code>
              ))}
            </div>
            <div style={{ marginTop: 6 }}>
              出于安全,我们只装文档、不装可执行文件 ——
              脚本跑在容器里能读环境变量、发外网、删文件,装第三方仓库的脚本风险太大。
              <b>方法论部分照常可用</b>,只有需要跑脚本的那几步做不了。
            </div>
          </div>
        </>
      )}

      <Divider />
      <button onClick={() => onUse?.(item)} disabled={!item.prompt_tpl}
              title="用这个工具开一个新对话"
              style={{ ...useBtnBig, opacity: item.prompt_tpl ? 1 : 0.4 }}>
        应用工具
      </button>

      {/* 问题30:能力详情原来没有删除入口。
          数据源详情早就有了(见 UserSourceActions),能力这边缺 ——
          用户装错一个 SKILL 就只能去侧栏点「↻ 恢复初始」,
          而那个是**把自己加的全删掉**,为了删一个赔上全部。
          只对用户自己加的显示:内置的删不得。 */}
      {!item.builtin && <CapDeleteButton item={item} onChanged={onChanged} />}
    </div>
  )
}

/**
 * 「说明」· 自己加的能力可以就地改。
 *
 * 这一栏不只是给人看的 —— **模型靠它判断什么时候该用这个 SKILL**。
 * opencode 把每个 SKILL 的名字 + 说明列给模型,由模型自己按说明匹配;
 * 2026-09-09 用户那个「仙股交易风控官」写的是一句角色描述
 * (「提供你需要评估的股票代码…进行无情审计」),不是"什么时候用我",
 * 于是直接提问时匹配不上,模型就走了默认流程。
 * 所以编辑框里要把这件事说清楚,不能只让用户随便写。
 */
function SkillHintRow({ item, onChanged }: {
  item: CapabilityItem; onChanged?: () => void
}) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(item.hint || '')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  async function save() {
    const v = text.trim()
    if (!v) { setErr('说明不能为空') ; return }
    setBusy(true); setErr('')
    try {
      const h: Record<string, string> = { 'Content-Type': 'application/json' }
      const t = typeof window !== 'undefined' ? localStorage.getItem('hunter_token') || '' : ''
      if (t) h['Authorization'] = `Bearer ${t}`
      const r = await fetch(`/api/chat/skills/${encodeURIComponent(item.key)}`, {
        method: 'PATCH', headers: h, cache: 'no-store',
        // 中文说明写进 description_zh(UI 优先读它);同时覆盖 description,
        // 让 opencode 那边拿到的匹配依据也是这一句
        body: JSON.stringify({ description: v, description_zh: v }),
      })
      if (!r.ok) {
        const d = await r.json().catch(() => ({}))
        throw new Error(d?.detail || `HTTP ${r.status}`)
      }
      setEditing(false)
      onChanged?.()
    } catch (e: any) {
      setErr(e?.message || String(e))
    } finally {
      setBusy(false)
    }
  }

  if (!item.hint && item.builtin) return null

  return (
    <>
      <div style={{
        display: 'flex', alignItems: 'center', gap: 8,
        fontSize: 11, color: HUNTER.INK_F, margin: '8px 0 4px',
      }}>
        <span>说明</span>
        {!item.builtin && !editing && (
          <button
            onClick={() => { setText(item.hint || ''); setErr(''); setEditing(true) }}
            style={{
              padding: '1px 7px', fontSize: 10.5, borderRadius: 5,
              border: `1px solid ${HUNTER.LINE}`, background: 'transparent',
              color: HUNTER.THEME, cursor: 'pointer', fontFamily: 'inherit',
            }}
          >
            编辑
          </button>
        )}
      </div>

      {editing ? (
        <>
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={4}
            autoFocus
            style={{
              ...tplBox, width: '100%', boxSizing: 'border-box',
              fontFamily: 'inherit', resize: 'vertical',
            }}
          />
          <div style={{ fontSize: 10.5, color: HUNTER.INK_F, margin: '4px 0 6px', lineHeight: 1.75 }}>
            ⚠️ 这段不只是给人看的 —— <b>模型靠它判断什么时候该用这个能力</b>。
            写成「<b>什么情况下用我</b>」而不是「我是谁」,直接提问时才匹配得上。<br />
            ✅ 例:<i>评估仙股/低价股能不能碰、值不值得冒险时用。做风控审计,不推荐买入。</i><br />
            ❌ 例:<i>提供你需要评估的股票代码进行无情审计。</i>(这是角色描述,不是触发条件)
          </div>
          <div style={{ display: 'flex', gap: 6 }}>
            <button onClick={save} disabled={busy}
                    style={{ ...useBtnBig, width: 'auto', flex: 1, padding: '6px 0', fontSize: 11.5 }}>
              {busy ? '保存中…' : '保存'}
            </button>
            <button onClick={() => { setEditing(false); setErr('') }} disabled={busy}
                    style={{ ...useBtnBig, width: 'auto', flex: 1, padding: '6px 0', fontSize: 11.5,
                             background: 'transparent', color: HUNTER.INK_S,
                             border: `1px solid ${HUNTER.LINE}` }}>
              取消
            </button>
          </div>
        </>
      ) : (
        item.hint
          ? <div style={{ ...tplBox, background: 'transparent', border: 'none', padding: 0 }}>{item.hint}</div>
          : <div style={{ fontSize: 11.5, color: HUNTER.INK_F }}>（还没写说明）</div>
      )}
      {err && <div style={{ marginTop: 6, fontSize: 11, color: '#9B3A22' }}>保存失败 · {err}</div>}
    </>
  )
}

/**
 * 「点它会问」· 自己加的能力可以就地改。
 *
 * 2026-09-09 用户报「自己建的 skill,这栏改不了」。原来这里只是一个只读的
 * `<div>`,而**唯一的写入口是新建** —— 想改一个字只能删了重建。
 *
 * 编辑按钮**常驻可见**,不藏 hover(仓内铁律:新功能藏起来等于没做)。
 * 内置能力不给编辑:它随代码走,改了下次 `git pull` 就被覆盖,
 * 让用户以为改好了才是更糟的体验。
 */
function PromptTplRow({ item, onChanged }: {
  item: CapabilityItem; onChanged?: () => void
}) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(item.prompt_tpl || '')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  async function save() {
    const tpl = text.trim()
    if (!tpl) { setErr('模板不能为空'); return }
    setBusy(true); setErr('')
    try {
      const h: Record<string, string> = { 'Content-Type': 'application/json' }
      const t = typeof window !== 'undefined' ? localStorage.getItem('hunter_token') || '' : ''
      if (t) h['Authorization'] = `Bearer ${t}`
      const r = await fetch(`/api/chat/skills/${encodeURIComponent(item.key)}`, {
        method: 'PATCH', headers: h, cache: 'no-store',
        body: JSON.stringify({ prompt_tpl: tpl }),
      })
      if (!r.ok) {
        const d = await r.json().catch(() => ({}))
        throw new Error(d?.detail || `HTTP ${r.status}`)
      }
      setEditing(false)
      onChanged?.()
    } catch (e: any) {
      setErr(e?.message || String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div style={{
        display: 'flex', alignItems: 'center', gap: 8,
        fontSize: 11, color: HUNTER.INK_F, margin: '8px 0 4px',
      }}>
        <span>点它会问</span>
        {!item.builtin && !editing && (
          <button
            onClick={() => { setText(item.prompt_tpl || ''); setErr(''); setEditing(true) }}
            style={{
              padding: '1px 7px', fontSize: 10.5, borderRadius: 5,
              border: `1px solid ${HUNTER.LINE}`, background: 'transparent',
              color: HUNTER.THEME, cursor: 'pointer', fontFamily: 'inherit',
            }}
          >
            编辑
          </button>
        )}
      </div>

      {editing ? (
        <>
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={3}
            autoFocus
            style={{
              ...tplBox, width: '100%', boxSizing: 'border-box',
              fontFamily: 'inherit', resize: 'vertical',
            }}
          />
          <div style={{ fontSize: 10.5, color: HUNTER.INK_F, margin: '4px 0 6px', lineHeight: 1.7 }}>
            用 <code>{'{股票}'}</code> 这样的花括号留占位符 · 点「用它」时会填进输入框并选中它
          </div>
          <div style={{ display: 'flex', gap: 6 }}>
            <button onClick={save} disabled={busy}
                    style={{ ...useBtnBig, width: 'auto', flex: 1, padding: '6px 0', fontSize: 11.5 }}>
              {busy ? '保存中…' : '保存'}
            </button>
            <button onClick={() => { setEditing(false); setErr('') }} disabled={busy}
                    style={{ ...useBtnBig, width: 'auto', flex: 1, padding: '6px 0', fontSize: 11.5,
                             background: 'transparent', color: HUNTER.INK_S,
                             border: `1px solid ${HUNTER.LINE}` }}>
              取消
            </button>
          </div>
        </>
      ) : (
        <div style={tplBox}>{item.prompt_tpl || '（没有模板）'}</div>
      )}
      {err && <div style={{ marginTop: 6, fontSize: 11, color: '#9B3A22' }}>保存失败 · {err}</div>}
    </>
  )
}

function CapDeleteButton({ item, onChanged }: {
  item: CapabilityItem; onChanged?: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  async function remove() {
    if (!window.confirm(
      `删除能力「${item.name}」?

` +
      `它是你自己加的,删掉后对话里就调不到了。` +
      `从 GitHub 装来的可以再装一次;自己写的内容会丢。`
    )) return
    setBusy(true); setErr('')
    try {
      const h: Record<string, string> = {}
      const t = typeof window !== 'undefined' ? localStorage.getItem('hunter_token') || '' : ''
      if (t) h['Authorization'] = `Bearer ${t}`
      const r = await fetch(`/api/chat/skills/${encodeURIComponent(item.key)}`,
                            { method: 'DELETE', headers: h, cache: 'no-store' })
      if (!r.ok) {
        const d = await r.json().catch(() => ({}))
        throw new Error(d?.detail || `HTTP ${r.status}`)
      }
      onChanged?.()
    } catch (e: any) {
      setErr(e?.message || String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <button onClick={remove} disabled={busy}
              style={{ ...useBtnBig, marginTop: 8, background: 'transparent',
                       color: '#9B3A22', border: `1px solid ${HUNTER.LINE}` }}>
        {busy ? '删除中…' : '删除这个能力'}
      </button>
      {err && (
        <div style={{ marginTop: 6, fontSize: 11, color: '#9B3A22' }}>删除失败 · {err}</div>
      )}
    </>
  )
}

const tplBox: React.CSSProperties = {
  padding: '7px 9px', borderRadius: 6, fontSize: 12, lineHeight: 1.6,
  background: HUNTER.PAPER3, color: HUNTER.INK, border: `1px solid ${HUNTER.LINE}`,
}
const useBtnBig: React.CSSProperties = {
  width: '100%', padding: '8px 0', fontSize: 12, fontWeight: 600,
  borderRadius: 7, border: 'none', background: HUNTER.THEME, color: '#fff',
  cursor: 'pointer', fontFamily: 'inherit',
}

function ToolDetail({ item }: { item: ToolItem }) {
  const dot = statusDot(item.status)
  return (
    <div style={{ fontSize: 12, color: HUNTER.INK_S }}>
      <Row label="名称" value={item.name} />
      <Row label="来源" value={item.origin_label || item.origin} />
      <Row label="服务" value={item.server_label || item.server} />
      <Row label="状态" value={<span><span style={{ color: dot.color }}>●</span> {dot.label}</span>} />
      <Divider />
      {item.summary && <Row label="说明" value={item.summary} />}
      {item.slow && <Row label="耗时" value="⏱ 慢速(可能 30s+)" />}
      {item.markets?.length > 0 && <Row label="覆盖市场" value={item.markets.join(' · ')} />}
      {item.needs_data?.length > 0 && (
        <Row label="依赖数据源" value={<span style={{ fontSize: 11 }}>{item.needs_data.join(', ')}</span>} />
      )}
      {item.blocked_by?.length > 0 && (
        <Row label="被阻塞于" value={<span style={{ color: HUNTER.UP }}>{item.blocked_by.join(', ')}</span>} />
      )}
      {item.need_key_for?.length > 0 && (
        <Row label="需 key" value={<span style={{ color: HUNTER.THEME }}>{item.need_key_for.join(', ')}</span>} />
      )}
      {item.note && <Row label="备注" value={item.note} />}
      <Divider />
      <div style={{ fontSize: 11, color: HUNTER.SOFT }}>操作(Phase 2 上线): 试运行(样例参数) · 查看 schema</div>
      {item.prompt_tpl && (
        <div style={{ marginTop: 12 }}>
          <button
            onClick={() => {
              window.location.href = `/chat?new=1&q=${encodeURIComponent(item.prompt_tpl)}`
            }}
            title="用这个工具开一个新对话"
            style={useBtnBig}
            onMouseEnter={(e) => { (e.currentTarget as HTMLButtonElement).style.background = HUNTER.COPPER3 }}
            onMouseLeave={(e) => { (e.currentTarget as HTMLButtonElement).style.background = HUNTER.THEME }}
          >
            应用工具
          </button>
          <div style={{ fontSize: 11, color: HUNTER.SOFT, marginTop: 8, lineHeight: 1.65 }}>
            会新开一个对话，并把这句话填进输入框；把 {'{股票}'} 换成你要的标的再发送
          </div>
        </div>
      )}
    </div>
  )
}

function SkillDetail({ item, onPickToChat }: { item: CatalogSkillItem; onPickToChat?: (i: CatalogSkillItem) => void }) {
  const dot = statusDot(item.status)
  return (
    <div style={{ fontSize: 12, color: HUNTER.INK_S }}>
      <Row label="名称" value={<span>{item.icon} {item.name}</span>} />
      <Row label="分类" value={item.category} />
      <Row label="品牌" value={item.brand || '—'} />
      <Row label="状态" value={<span><span style={{ color: dot.color }}>●</span> {dot.label}</span>} />
      <Row label="来源" value={item.builtin ? '内置' : (item.source_url ? '从 GitHub 装' : '自建')} />
      <Divider />
      <div style={{ fontSize: 11, color: HUNTER.INK_F, marginBottom: 4 }}>提问模板</div>
      <pre style={promptStyle}>{item.prompt_tpl}</pre>
      {item.hint && (
        <>
          <div style={{ fontSize: 11, color: HUNTER.INK_F, marginBottom: 4, marginTop: 10 }}>提示</div>
          <div style={{ fontSize: 12 }}>{item.hint}</div>
        </>
      )}
      {item.needs_tools?.length > 0 && (
        <>
          <Divider />
          <Row label="依赖工具" value={<span style={{ fontSize: 11 }}>{item.needs_tools.join(', ')}</span>} />
        </>
      )}
      {item.missing_tools?.length > 0 && (
        <Row label="缺失" value={<span style={{ color: HUNTER.UP }}>{item.missing_tools.join(', ')}</span>} />
      )}
      {item.blocked_tools?.length > 0 && (
        <Row label="被阻塞" value={<span style={{ color: HUNTER.THEME }}>{item.blocked_tools.join(', ')}</span>} />
      )}
      {item.source_url && (
        <Row label="源码" value={<a href={item.source_url} target="_blank" rel="noreferrer" style={{ color: HUNTER.THEME }}>{item.source_url}</a>} />
      )}
      <Divider />
      {onPickToChat && (
        <button
          onClick={() => onPickToChat(item)}
          title="把这段提问模板填入 Hunter chat 输入框"
          style={pickBtnStyle}
          onMouseEnter={(e) => { (e.currentTarget as HTMLButtonElement).style.background = HUNTER.COPPER3 }}
          onMouseLeave={(e) => { (e.currentTarget as HTMLButtonElement).style.background = HUNTER.THEME }}
        >
          填入 Hunter chat →
        </button>
      )}
      {!item.builtin && (
        <div style={{ fontSize: 11, color: HUNTER.SOFT, marginTop: 8 }}>
          操作(Phase 2 上线): 编辑 · 删除
        </div>
      )}
    </div>
  )
}
function Row({ label, value, small }: { label: string; value: React.ReactNode; small?: boolean }) {
  return (
    <div style={{ display: 'flex', gap: 10, padding: small ? '2px 0' : '4px 0', alignItems: 'flex-start' }}>
      <span style={{ width: 70, color: HUNTER.INK_F, fontSize: small ? 11 : 12, flexShrink: 0 }}>{label}</span>
      <span style={{ flex: 1, fontSize: small ? 11 : 12, wordBreak: 'break-word' }}>{value}</span>
    </div>
  )
}

function Divider() {
  return <div style={{ height: 1, background: HUNTER.LINE, margin: '10px 0' }} />
}

const paneStyle: React.CSSProperties = {
  width: 320,
  minWidth: 320,
  height: '100%',
  background: '#fff',
  borderLeft: `1px solid ${HUNTER.LINE}`,
  display: 'flex',
  flexDirection: 'column',
}

const headStyle: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  padding: '10px 14px',
  borderBottom: `1px solid ${HUNTER.LINE}`,
}

const closeBtnStyle: React.CSSProperties = {
  width: 24,
  height: 24,
  borderRadius: '50%',
  border: 'none',
  background: HUNTER.PANEL_2,
  color: HUNTER.INK_F,
  fontSize: 16,
  cursor: 'pointer',
  padding: 0,
  lineHeight: 1,
}

const codeStyle: React.CSSProperties = {
  display: 'block',
  padding: 6,
  background: HUNTER.PANEL_2,
  borderRadius: 4,
  fontSize: 11,
  color: HUNTER.INK_S,
  fontFamily: 'ui-monospace, monospace',
  wordBreak: 'break-all',
}

const pickBtnStyle: React.CSSProperties = {
  width: '100%',
  padding: '10px 12px',
  background: HUNTER.THEME,
  color: '#fff',
  border: 'none',
  borderRadius: HUNTER.R_MD,
  fontSize: 13,
  fontWeight: 600,
  cursor: 'pointer',
  transition: 'background 0.15s',
}

const promptStyle: React.CSSProperties = {
  padding: 8,
  background: HUNTER.PANEL_2,
  borderRadius: 4,
  fontSize: 11,
  color: HUNTER.INK_S,
  fontFamily: 'ui-monospace, monospace',
  whiteSpace: 'pre-wrap',
  wordBreak: 'break-word',
  margin: 0,
}
