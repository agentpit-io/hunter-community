-- 0059 · 对话研究内容收藏到「研究项目」· 自动分拣 · 图文研报
--
-- 方案：/home/support/work/research-project-plan.md（2026-12-06）
-- 原则：
--   1. 只新增 schema / 表 / 索引，除末尾给 chat_kpred.reports 追加一列外，不改现有表；
--   2. 全部 IF NOT EXISTS / ADD COLUMN IF NOT EXISTS，可重复执行；
--   3. 所有查询都必须带 owner_user_id，跨用户统一 404（见 routers/research_project.py）。
--
-- 为什么不建外键到 users：与 chat_kpred.reports.user_id、published_artifact.owner_user_id
-- 保持一致（TEXT），避免社区版单用户 / 生产多用户两种部署的表结构不一致。

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE SCHEMA IF NOT EXISTS hunter_research;

-- ── 项目 ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS hunter_research.project (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_user_id    TEXT NOT NULL,
    title            TEXT NOT NULL,
    description      TEXT NOT NULL DEFAULT '',
    cover_asset_id   UUID,
    status           TEXT NOT NULL DEFAULT 'active'
                     CHECK (status IN ('active', 'archived')),
    default_template TEXT NOT NULL DEFAULT 'equity_research_v1',
    -- 研究范围键：symbol:RONOS / topic:ai-compute / market:CN / period:2026-12
    -- 自动分拣只认这一列，模型不参与，保证同一只股票每次都落到同一个键。
    scope_key        TEXT NOT NULL DEFAULT '',
    scope_label      TEXT NOT NULL DEFAULT '',
    auto_created     BOOLEAN NOT NULL DEFAULT FALSE,
    item_count       INT NOT NULL DEFAULT 0,
    last_captured_at TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at       TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS ix_research_project_owner
    ON hunter_research.project (owner_user_id, updated_at DESC)
    WHERE deleted_at IS NULL;

-- 自动分拣时按范围键找候选项目（同一范围允许多个项目，所以不是唯一索引）
CREATE INDEX IF NOT EXISTS ix_research_project_scope
    ON hunter_research.project (owner_user_id, scope_key)
    WHERE deleted_at IS NULL;

-- ── 条目（一次研究分析的完整快照，不可变）────────────────────────────────
CREATE TABLE IF NOT EXISTS hunter_research.item (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id        UUID NOT NULL REFERENCES hunter_research.project(id) ON DELETE CASCADE,
    owner_user_id     TEXT NOT NULL,
    source_kind       TEXT NOT NULL
                      CHECK (source_kind IN ('chat_message','kpred','debate','artifact','upload','manual')),
    source_key        TEXT NOT NULL,                   -- 幂等键
    source_session_id TEXT,
    source_message_id TEXT,
    source_task_id    TEXT,
    source_artifact_short_id TEXT,
    source_file_id    TEXT,
    display_title     TEXT NOT NULL DEFAULT '',
    user_note         TEXT NOT NULL DEFAULT '',
    section_key       TEXT,
    sort_index        INT NOT NULL DEFAULT 0,
    is_included       BOOLEAN NOT NULL DEFAULT TRUE,
    tags              TEXT[] NOT NULL DEFAULT '{}',
    original_title    TEXT NOT NULL,
    artifact_type     TEXT NOT NULL DEFAULT 'markdown'
                      CHECK (artifact_type IN ('markdown','html')),
    content_md        TEXT,
    content_html      TEXT,
    content_json      JSONB NOT NULL DEFAULT '{}'::jsonb,
    facts             JSONB NOT NULL DEFAULT '{}'::jsonb,
    renderer_version  TEXT NOT NULL DEFAULT '',
    symbol            TEXT,
    symbol_name       TEXT,
    market            TEXT,
    data_as_of        TIMESTAMPTZ,
    source_model      TEXT,
    content_hash      TEXT NOT NULL,
    captured_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at        TIMESTAMPTZ
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_research_item_source
    ON hunter_research.item (project_id, source_key)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS ix_research_item_project
    ON hunter_research.item (project_id, sort_index, captured_at)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS ix_research_item_symbol
    ON hunter_research.item (project_id, symbol, captured_at DESC)
    WHERE deleted_at IS NULL;

-- ── 资产（图表截图 / 上传页）────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS hunter_research.item_asset (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    item_id       UUID NOT NULL REFERENCES hunter_research.item(id) ON DELETE CASCADE,
    owner_user_id TEXT NOT NULL,
    role          TEXT NOT NULL
                  CHECK (role IN ('kline','score','factors','prediction_table',
                                  'full_page','uploaded_page','cover','other')),
    storage_key   TEXT NOT NULL,             -- 相对私有根目录，不直接暴露
    mime          TEXT NOT NULL,
    width         INT,
    height        INT,
    bytes         BIGINT,
    sha256        TEXT NOT NULL,
    caption       TEXT NOT NULL DEFAULT '',
    sort_index    INT NOT NULL DEFAULT 0,
    meta          JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_research_asset_item
    ON hunter_research.item_asset (item_id, sort_index);
CREATE INDEX IF NOT EXISTS ix_research_asset_owner
    ON hunter_research.item_asset (owner_user_id, created_at DESC);

-- ── 报告 ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS hunter_research.report (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id       UUID NOT NULL REFERENCES hunter_research.project(id) ON DELETE CASCADE,
    owner_user_id    TEXT NOT NULL,
    title            TEXT NOT NULL,
    template         TEXT NOT NULL DEFAULT 'equity_research_v1',
    status           TEXT NOT NULL DEFAULT 'queued'
                     CHECK (status IN ('queued','generating','ready','failed')),
    outline          JSONB NOT NULL DEFAULT '[]'::jsonb,
    stats            JSONB NOT NULL DEFAULT '{}'::jsonb,
    html_storage_key TEXT,
    pdf_storage_key  TEXT,
    html_bytes       BIGINT,
    pdf_bytes        BIGINT,
    page_count       INT,
    audit_passed     BOOLEAN,
    audit_detail     JSONB NOT NULL DEFAULT '{}'::jsonb,
    share_short_id   TEXT,
    error_code       TEXT,
    error_message    TEXT,
    generated_at     TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_research_report_project
    ON hunter_research.report (project_id, created_at DESC);

-- ── 报告-条目明细（锁定“这一版报告用了哪些条目、排第几号”）──────────────
CREATE TABLE IF NOT EXISTS hunter_research.report_item (
    report_id        UUID NOT NULL REFERENCES hunter_research.report(id) ON DELETE CASCADE,
    item_id          UUID NOT NULL REFERENCES hunter_research.item(id) ON DELETE RESTRICT,
    section_key      TEXT NOT NULL,
    sort_index       INT NOT NULL DEFAULT 0,
    title_override   TEXT,
    summary_override TEXT,
    citation_no      INT NOT NULL,
    PRIMARY KEY (report_id, item_id)
);

-- ── 对现有表的唯一改动：预测报告补结构化数据（纯追加，可空执行）──────────
ALTER TABLE chat_kpred.reports
    ADD COLUMN IF NOT EXISTS payload_json JSONB NOT NULL DEFAULT '{}'::jsonb;
