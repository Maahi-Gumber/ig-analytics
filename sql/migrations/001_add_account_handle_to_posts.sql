-- Run on an existing database:
--   psql -d ig_analytics -f sql/migrations/001_add_account_handle_to_posts.sql

ALTER TABLE posts
    ADD COLUMN IF NOT EXISTS account_handle VARCHAR(255);

UPDATE posts AS p
SET account_handle = a.handle
FROM runs AS r
JOIN accounts AS a ON r.account_id = a.id
WHERE p.run_id = r.id
  AND (p.account_handle IS NULL OR p.account_handle = '');

ALTER TABLE posts
    ALTER COLUMN account_handle SET NOT NULL;

CREATE INDEX IF NOT EXISTS ix_posts_account_handle ON posts (account_handle);
