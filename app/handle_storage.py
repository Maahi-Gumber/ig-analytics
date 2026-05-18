"""Per-Instagram-handle post tables (e.g. posts_lululemon)."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

_TABLE_SUFFIX_RE = re.compile(r"^[a-z0-9_]+$")
_HANDLE_TABLE_RE = re.compile(r"^posts_[a-z0-9_]+$")

_NULLABLE_COLUMNS = (
    "posted_at",
    "content_type",
    "caption",
    "likes_count",
    "comments_count",
    "views_count",
    "saves_count",
    "permalink",
)


def table_name_for_handle(handle: str) -> str:
    """Map an Instagram handle to a safe PostgreSQL table name."""
    suffix = re.sub(r"[^a-z0-9]", "_", handle.lower())
    suffix = re.sub(r"_+", "_", suffix).strip("_")
    if not suffix:
        raise ValueError("Handle produces an empty table name")
    name = f"posts_{suffix}"
    if not _HANDLE_TABLE_RE.fullmatch(name):
        raise ValueError(f"Unsafe table name derived from handle: {name!r}")
    return name


def ensure_handle_posts_table(db: Session, handle: str) -> str:
    """Create the handle-specific posts table if it does not exist."""
    table = table_name_for_handle(handle)
    db.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS {table} (
                id                BIGSERIAL    PRIMARY KEY,
                run_id            BIGINT       NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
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
                CONSTRAINT uq_{table}_run_external_id UNIQUE (run_id, external_post_id)
            )
            """
        )
    )
    db.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_run_id ON {table} (run_id)"))
    db.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_posted_at ON {table} (posted_at)"))
    db.flush()
    return table


def insert_scraped_post(
    db: Session, handle: str, run_id: int, mapped: dict[str, Any]
) -> None:
    table = table_name_for_handle(handle)
    db.execute(
        text(
            f"""
            INSERT INTO {table} (
                run_id, external_post_id, posted_at, content_type, caption,
                likes_count, comments_count, views_count, saves_count,
                permalink, raw_json
            ) VALUES (
                :run_id, :external_post_id, :posted_at, :content_type, :caption,
                :likes_count, :comments_count, :views_count, :saves_count,
                :permalink, CAST(:raw_json AS jsonb)
            )
            ON CONFLICT (run_id, external_post_id) DO NOTHING
            """
        ),
        {
            "run_id": run_id,
            "external_post_id": mapped["external_post_id"],
            "posted_at": mapped.get("posted_at"),
            "content_type": mapped.get("content_type"),
            "caption": mapped.get("caption"),
            "likes_count": mapped.get("likes_count"),
            "comments_count": mapped.get("comments_count"),
            "views_count": mapped.get("views_count"),
            "saves_count": mapped.get("saves_count"),
            "permalink": mapped.get("permalink"),
            "raw_json": json.dumps(mapped["raw_json"]),
        },
    )


def count_posts(db: Session, handle: str, run_id: int | None = None) -> int:
    table = table_name_for_handle(handle)
    if not _table_exists(db, table):
        return 0
    sql = f"SELECT COUNT(*) FROM {table}"
    params: dict[str, Any] = {}
    if run_id is not None:
        sql += " WHERE run_id = :run_id"
        params["run_id"] = run_id
    return int(db.execute(text(sql), params).scalar() or 0)


def fetch_posts_page(
    db: Session,
    handle: str,
    run_id: int,
    page: int,
    page_size: int,
) -> tuple[int, list[dict[str, Any]]]:
    table = table_name_for_handle(handle)
    if not _table_exists(db, table):
        return 0, []

    total = int(
        db.execute(
            text(f"SELECT COUNT(*) FROM {table} WHERE run_id = :run_id"),
            {"run_id": run_id},
        ).scalar()
        or 0
    )
    offset = (page - 1) * page_size
    rows = db.execute(
        text(
            f"""
            SELECT id, external_post_id, posted_at, content_type, caption,
                   likes_count, comments_count, views_count, saves_count, permalink
            FROM {table}
            WHERE run_id = :run_id
            ORDER BY posted_at DESC NULLS LAST, id DESC
            LIMIT :limit OFFSET :offset
            """
        ),
        {"run_id": run_id, "limit": page_size, "offset": offset},
    ).mappings().all()
    items = [
        {
            "id": r["id"],
            "account_handle": handle,
            "external_post_id": r["external_post_id"],
            "posted_at": r["posted_at"],
            "content_type": r["content_type"],
            "caption": r["caption"],
            "likes_count": r["likes_count"],
            "comments_count": r["comments_count"],
            "views_count": r["views_count"],
            "saves_count": r["saves_count"],
            "permalink": r["permalink"],
        }
        for r in rows
    ]
    return total, items


def handle_table_exists(db: Session, handle: str) -> bool:
    return _table_exists(db, table_name_for_handle(handle))


def list_posted_dates(
    db: Session, handle: str, run_id: int | None = None
) -> list[date]:
    table = table_name_for_handle(handle)
    if not _table_exists(db, table):
        return []
    sql = f"""
        SELECT DISTINCT (posted_at AT TIME ZONE 'UTC')::date AS d
        FROM {table}
        WHERE posted_at IS NOT NULL
    """
    params: dict[str, Any] = {}
    if run_id is not None:
        sql += " AND run_id = :run_id"
        params["run_id"] = run_id
    sql += " ORDER BY d DESC"
    rows = db.execute(text(sql), params).scalars().all()
    return [r for r in rows if isinstance(r, date)]


def remove_rows_with_nulls_for_date(
    db: Session,
    handle: str,
    target_date: date,
    run_id: int | None = None,
) -> tuple[int, int]:
    """Delete rows on *target_date* that have any null in nullable columns.

    Returns (rows_removed, rows_remaining for that date).
    """
    table = table_name_for_handle(handle)
    if not _table_exists(db, table):
        return 0, 0

    null_checks = " OR ".join(f"{col} IS NULL" for col in _NULLABLE_COLUMNS)
    params: dict[str, Any] = {"target_date": target_date}
    run_filter = ""
    if run_id is not None:
        run_filter = " AND run_id = :run_id"
        params["run_id"] = run_id

    removed = int(
        db.execute(
            text(
                f"""
                WITH doomed AS (
                    SELECT id FROM {table}
                    WHERE (posted_at AT TIME ZONE 'UTC')::date = :target_date
                      {run_filter}
                      AND ({null_checks})
                )
                DELETE FROM {table} t
                USING doomed d
                WHERE t.id = d.id
                """
            ),
            params,
        ).rowcount
        or 0
    )

    remaining = int(
        db.execute(
            text(
                f"""
                SELECT COUNT(*) FROM {table}
                WHERE (posted_at AT TIME ZONE 'UTC')::date = :target_date
                {run_filter}
                """
            ),
            params,
        ).scalar()
        or 0
    )
    return removed, remaining


def _table_exists(db: Session, table: str) -> bool:
    if not _HANDLE_TABLE_RE.fullmatch(table):
        return False
    found = db.execute(
        text(
            """
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = :table
            """
        ),
        {"table": table},
    ).scalar()
    return found is not None
