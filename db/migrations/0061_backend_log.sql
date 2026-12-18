-- 20261217 · 易海报后台日志巡检去重表
-- 原则：只建表、只建索引，可重复执行；不改旧表、不删数据。

CREATE TABLE IF NOT EXISTS public.backend_log (
    id BIGSERIAL PRIMARY KEY,
    fingerprint CHAR(64) NOT NULL,
    category VARCHAR(64) NOT NULL,
    severity VARCHAR(16) NOT NULL,
    is_fatal BOOLEAN NOT NULL DEFAULT FALSE,
    title VARCHAR(255) NOT NULL,
    host VARCHAR(64) NOT NULL,
    tomcat VARCHAR(64) NOT NULL,
    log_file VARCHAR(128) NOT NULL DEFAULT '',
    signature TEXT NOT NULL DEFAULT '',
    log_text TEXT NOT NULL,
    first_log_time TIMESTAMPTZ,
    last_log_time TIMESTAMPTZ,
    first_seen_at TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL,
    occurrence_count BIGINT NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_backend_log_fingerprint
    ON public.backend_log (fingerprint);

CREATE INDEX IF NOT EXISTS ix_backend_log_last_seen_at
    ON public.backend_log (last_seen_at DESC);

CREATE INDEX IF NOT EXISTS ix_backend_log_category
    ON public.backend_log (category);

COMMENT ON TABLE public.backend_log IS
    '后台日志巡检汇总：相同异常按 fingerprint 去重，记录首末时间、次数与日志样本';
