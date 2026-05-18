-- Bootstrap the schema without bothering with Alembic:
--   psql -d ig_analytics -f sql/schema.sql
--
-- Keep this in sync with app/models.py until you switch to Alembic-managed
-- migrations (`alembic revision --autogenerate -m "initial"`).

CREATE TABLE IF NOT EXISTS accounts (
    id          BIGSERIAL    PRIMARY KEY,
    platform    VARCHAR(32)  NOT NULL DEFAULT 'instagram',
    handle      VARCHAR(255) NOT NULL,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_account_platform_handle UNIQUE (platform, handle)
);

CREATE TABLE IF NOT EXISTS runs (
    id             BIGSERIAL    PRIMARY KEY,
    account_id     BIGINT       NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    status         VARCHAR(32)  NOT NULL DEFAULT 'pending',
    requested_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    completed_at   TIMESTAMPTZ,
    apify_run_id   VARCHAR(64),
    params         JSONB        NOT NULL DEFAULT '{}'::jsonb,
    error_message  TEXT
);
CREATE INDEX IF NOT EXISTS ix_runs_account_id   ON runs (account_id);
CREATE INDEX IF NOT EXISTS ix_runs_status       ON runs (status);
CREATE INDEX IF NOT EXISTS ix_runs_apify_run_id ON runs (apify_run_id);

-- New scrapes store posts in per-handle tables (e.g. posts_lululemon).
-- See app/handle_storage.py. This legacy table is kept for compatibility.

CREATE TABLE IF NOT EXISTS posts (
    id                BIGSERIAL    PRIMARY KEY,
    run_id            BIGINT       NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    account_handle    VARCHAR(255) NOT NULL,
    external_post_id  VARCHAR(128) NOT NULL,
    posted_at         TIMESTAMPTZ,
    content_type      VARCHAR(32),
    caption           TEXT,
    likes_count       INTEGER,
    comments_count    INTEGER,
    views_count       INTEGER,
    saves_count       INTEGER,
    permalink         TEXT,
    raw_json          JSONB        NOT NULL,
    CONSTRAINT uq_post_run_external_id UNIQUE (run_id, external_post_id)
);
CREATE INDEX IF NOT EXISTS ix_posts_run_id           ON posts (run_id);
CREATE INDEX IF NOT EXISTS ix_posts_account_handle   ON posts (account_handle);
CREATE INDEX IF NOT EXISTS ix_posts_external_post_id ON posts (external_post_id);
CREATE INDEX IF NOT EXISTS ix_posts_posted_at        ON posts (posted_at);
