-- 20261208 · 研究项目研报：补图状态 / Markdown / PDF / 分享链接
-- 原则：只加列、只建索引，可重复执行；不改旧列、不删数据。

ALTER TABLE hunter_research.report
    ADD COLUMN IF NOT EXISTS md_storage_key TEXT,
    ADD COLUMN IF NOT EXISTS md_bytes BIGINT,
    ADD COLUMN IF NOT EXISTS pdf_generated_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS share_published_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS share_revoked_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS share_expires_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS share_view_count BIGINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS share_last_viewed_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS share_allow_download BOOLEAN NOT NULL DEFAULT TRUE;

ALTER TABLE hunter_research.item
    ADD COLUMN IF NOT EXISTS asset_capture_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS asset_capture_error TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS ux_research_report_share_short
    ON hunter_research.report (share_short_id)
    WHERE share_short_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_research_report_share_active
    ON hunter_research.report (share_short_id, share_expires_at)
    WHERE share_short_id IS NOT NULL AND share_revoked_at IS NULL;
