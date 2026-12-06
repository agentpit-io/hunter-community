# 2026-12-06 · MACD 卡片支持完整报告预览 / 导出 MD / PDF / 发布公开链接

> 对应技能：`hunter_index_macd_divergence_alert`
> 线上：https://hunter.agentpit.io/chat
> 目标：回答只有一百多字、`isReportWorthy()` 不触发时，卡片自身也能打开完整报告、下载 Markdown、打印 PDF、发布公开链接。

## 一、改了什么

> 本仓为开源仓，前端路径是 `apps/web/...`；生产部署与真浏览器读数在 hunter 仓完成，两份文档内容一致。

本次**只改前端**，未改后端、接口、MCP payload 或技能。

### 1. 新增报告生成器 `apps/web/app/chat/lib/macdReport.ts`

纯函数、零 import，两仓内容一致（sha256 `80ed60f8…`）：

| 函数 | 输出 |
|---|---|
| `buildMacdReportMarkdown(data, turnText?)` | 完整 Markdown（标题/生成时间/信号灯/一句话结论/有效期 → 三项结论表 → 6×6 矩阵 → 聚焦指数 P1/P2 + 0.382/0.5/0.618 + 失效位 + 升级条件 → 各指数摘要 → 模型结论 → 说明/免责） |
| `buildMacdReportHtml(data, chart, turnText?)` | 单文件 HTML（内联 Hunter 色系 CSS；CDN ECharts；K线+MA/ DIF·DEA·柱/ 成交量三段式；P1/P2 与黄金分割/失效位横线；四维雷达；齿轮链；`@media print` A4） |

数据口径：

- 所有数字只来自 scan JSON 与同源 chart 接口；`null`/缺失一律写 `—`，**不补 0、不编造**。
- 矩阵短标签固定五种：`🟢确认 / 🟡孕育 / 🔴顶背离 / ⚪正常 / —`，按 `periods[*].status` 映射。
- 齿轮链与雷达沿用卡片既有派生规则（`gear_detail` 优先，缺失时按周期状态派生；雷达四维缺数据写 `—`）。
- 聚焦指数默认取 `render_hints.focus_code/focus_period`，与卡片当前点选无关。
- `chart` 不可用（`ok!==true`、无 bars、MACD 三数组长度不齐）时画灰色占位「图表数据暂未返回 —」，**不画假线**。
- HTML 所有插入文本过 `esc()`；注入脚本的 JSON 过 `JSON.stringify(...).replace(/</g,'<')`，防止 `</script>` 注入。
- HTML 末尾按 Kpred 模板同款方式上报 `hunter-artifact-height`（load / resize / 多档延时），父面板可精确调高 iframe；`@media print` 设 A4、隐藏 `.no-print`、图表与表格不跨页。

### 2. 卡片入口 `apps/web/app/chat/components/tool_cards/IndexMacdDivergenceCard.tsx`

- props 新增 `messageId?`、`turnText?`、`onOpenReport?(text, sourceMessageId, artifactType?, overrideTitle?, markdownContent?)`。
- 「展开诊断」下方、免责上方新增：
  - `ReportPreviewButton artifactType="html"` —— 文案与截图红框一致：`📈 打开完整报告预览 · 侧栏收起 · 支持导出 HTML/PDF/发布公开链接`；
  - 次级按钮 `⬇ 下载 Markdown` → `downloadReport(md, { sessionTitle: '大盘背离诊断' })`。
- `openFullReport()`：先用 `loadChart(focus_code, focus_period)` 取图（失败不阻断），再生成 MD/HTML，最后 `onOpenReport(html, messageId, 'html', '大盘背离诊断 · <scan_time>', md)`。
- 生成期间按钮显示 loading 态；失败在卡片内显示文字提示，可重试或先下载 MD。

### 3. markdown 透传到面板

- `apps/web/app/chat/components/MessageList.tsx`（本仓按轮分组）给 `ToolCallCard` 传 `messageId`、`turnText`、`onOpenReport`；community 用 `part → 所属 msg.id` 映射，保证发布用的是真实消息 id。
- `apps/web/app/chat/components/ToolCallCard.tsx` 透传给 `IndexMacdDivergenceCard`。
- `ChatWorkspace.tsx` / `app/chat/page.tsx` 的 `handleOpenReport` 增加第 5 个可选参数 `markdownContent`；`ReportContent` 增加 `markdown?: string`。
- `apps/web/app/chat/components/ArtifactPanel.tsx`：HTML 模式下若 `report.markdown` 存在，下载菜单多一行 **Download as MD**，调用 `downloadReport(report.markdown, {...})`；现有 Download HTML / Print as PDF / Publish 不变。公开发布仍只存 `content_html`。

### 4. 顺带修复：下载 Markdown 的 frontmatter 与正文粘连

`reportDetect.downloadReport()` 的 frontmatter 数组末尾空行被 `filter(Boolean)` 过滤，拼出的文件是 `---# 标题`，frontmatter 无法闭合。补一个空行（`frontmatter + '\n\n' + text`）。首次生产验收发现了这个问题，修复后重新构建并复验（见 3.5）。

## 二、测试读数

### 2.1 两仓类型检查与构建

```text
hunter web:             ./node_modules/.bin/tsc --noEmit   EXIT=0
hunter web:             npm run build                      EXIT=0
hunter-community web:   ./node_modules/.bin/tsc --noEmit   EXIT=0
hunter-community web:   npm run build                      EXIT=0
```

### 2.2 纯函数校验（生产 compact fixture 15,177 bytes）

临时脚本（不入库）逐条断言，全部 PASS：

```text
MD: 6 个指数 / 6 个周期 / 🟢确认·🟡孕育·🔴顶背离·⚪正常·— 全部出现
MD: P1/P2 时间·点位·DIF、0.382/0.5/0.618、失效价/DIF/条件、升级条件、免责声明 全部出现
MD: 真实读数 4413.13 / 4767.73 / DIF 走低 均来自 fixture
HTML: 空 chart → 出现「图表数据暂未返回」，不注入 candlestick
HTML: 有 chart → 注入 candlestick、P1 3860.20、0.382 4413.13
HTML: @media print / hunter-artifact-height / ECharts CDN / 齿轮链 / 矩阵 / 免责 均在
注入: </script><script>alert(1)</script>、<img onerror>、turnText 注入 → 全部转义，无原始标签
空数据: 指标写 —，无 0.00 补值
```

### 2.3 本地 Chromium 渲染

同一份 HTML 用 Chromium 打开（file://，1280 / 375）：

```text
1280: canvas=2（K线 + 雷达）· console error=0 · scrollWidth=1280
 375: canvas=2 · console error=0 · scrollWidth=375
空 chart: canvas=1（仅雷达）· 页面出现「图表数据暂未返回」· 无假 K 线
补充: 同一份 HTML 经 Chromium 打印管线落盘 PDF = 1,165,601 bytes（A4）
```

### 2.4 生产部署（hunter.agentpit.io）

```text
仓库: /opt/hermes-repo  d6ac3eb -> 1f67006 -> e5ddada（ff-only）
构建 1（功能）: 12:41:46 → 13:06:28 CST = 1476s（24m36s）  BUILD_ID u3X8Kmoavd7c18hwGLnrO
构建 2（frontmatter 修复）: 13:13:49 → 13:37:50 CST = 1436s（23m56s） BUILD_ID 6b9Q068JyLLLuH-af1oWS
流程: pm2 stop hermes-web → 备份 .next → rm -rf .next → NODE_OPTIONS=--max-old-space-size=1536 npm run build → pm2 start
构建前: df 可用 45GB（>2GB）；free available 2.2GB
构建后: hermes-web pid 616243 online · hermes-api online · chat 200 · /api/health 200
产物 chunk static/chunks/2906-35b89308380555e7.js 含「打开完整报告预览」「图表数据暂未返回」
```

### 2.5 生产真浏览器验收（Playwright · 真实 JWT · 真实 MACD 会话）

| 项目 | 读数 |
|---|---|
| 卡片入口 | 「打开完整报告预览」按钮存在，文案=截图红字；「下载 Markdown」存在 |
| 报告面板 | iframe 内 **canvas=2**；矩阵 / 齿轮链 / 雷达 / K线 / 免责声明 均可见；`@media print` 存在；**console error=0** |
| Download as MD | 捕获下载 `大盘背离诊断_….md`，**4,183 bytes**；含 6×6 矩阵（12 行指数行）、0.382/0.618、失效价、免责；frontmatter 复验 `frontmatterOk=true`（`---\n…\n---\n\n# 标题`） |
| Print as PDF | 点击菜单项成功、无报错；报告 HTML 内 `@media print` 为 true。headless Chromium 不弹系统打印框，**未从按钮落盘 PDF**（见已知限制） |
| Publish artifact | 发布成功，公开链接 `https://hunter.agentpit.io/public/artifacts/70a54614-f8f4`；新无 token 上下文打开：iframe 内 **canvas=2**、矩阵/齿轮链/雷达/免责可见、console error=0；测试后「撤销发布」成功，公开 API 返回 404 |
| 375 宽 | 卡片 `scrollWidth=375 / innerWidth=375`；报告面板 `scrollWidth=375`；iframe 内 canvas=2、console error=0，无横向溢出 |
| 1280 宽 | 卡片与报告均无横向溢出（面板 iframe 767px，内容自适应） |

> 说明：复验脚本自身把 `localStorage.setItem` 注入到所有 frame，触发过一条 sandbox `SecurityError`；主验收脚本对该注入做了 try/catch，且单独用沙箱 iframe 复现为 0 错误。该条不是应用代码报错。

### 2.6 截图

两仓 `docs/开发文档/screenshots/`：

- `2026-12-06-macd-export-1280-card.png` —— 卡片上的「打开完整报告预览 / 下载 Markdown」
- `2026-12-06-macd-export-1280-menu.png` —— 面板下载菜单含 Download as MD
- `2026-12-06-macd-export-1280-panel.png` —— 完整报告（矩阵/聚焦/K线）
- `2026-12-06-macd-export-1280-public.png` —— 公开链接页（无登录）图表正常
- `2026-12-06-macd-export-375-panel.png` —— 375 宽报告面板，无横向溢出

## 三、已知限制

1. **PDF 走浏览器打印**：`Print as PDF` 调用 iframe 的 `window.print()`，由用户在系统打印框里「另存为 PDF」。headless 自动化无法弹框，因此本次没有从按钮直接落盘 PDF；已用同一份 HTML 经 Chromium 打印管线生成 1.16MB A4 PDF，证明打印样式可用。报告 HTML 内有完整 `@media print`（A4 / 隐藏 `.no-print` / 图表不跨页）。
2. **P1/P2 时间为 `—`**：生产 compact payload 为控制 ≤16KB 会丢弃 `p1_time/p2_time`，本次真实报告两格为 `—`；点位与 DIF 是真实值。
3. **雷达缺数据轴**：与卡片一致，缺数据的轴标签写 `—`，多边形该顶点按 0 绘制（不伪造分值）。四维有效维度 <2 时整图不画，显示「四维数据不足」。
4. **齿轮诊断**：摘要表沿用后端 `gear_chain_summary` 原文；后端文案与矩阵 status 可能存在口径差异（历史数据如此），报告不二次改写。
5. **ECharts 走 CDN**：公开页/离线环境需能访问 `cdn.jsdelivr.net`；不可达时图表位置显示「图表库未能加载 —」，其余文字内容仍完整。
6. **社区仓本地不启用发布**：`ArtifactPanel` 的 Publish 在开源仓仍是关闭状态（既有设计，需先跑 `hunter_artifacts` 迁移）；本次只补了 Download as MD，未改发布开关。
7. 面板标题右侧的 `MD` 小徽标在 HTML 模式也显示，属既有文案，本次未改。

## 四、红线核对

- 未 mock、未补 0：所有数字来自 scan/chart；空值 `—`；空 chart 灰块 + 原因。
- 未只做按钮：Markdown 7 段与 HTML 11 段内容齐全，矩阵/聚焦/图/摘要/结论均落内容。
- 未改测试断言；未改后端；未在生产 docker build。
- HTML 插入文本全部转义，脚本 JSON 做 `<` 转义；公开链接只发布 `content_html`。
- JWT / 密钥未写入仓库、提交信息或本文档。
