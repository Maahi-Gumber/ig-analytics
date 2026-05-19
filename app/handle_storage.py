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
_TRANSFORMED_TABLE_RE = re.compile(r"^transformed_[a-z0-9_]+$")

# All columns that can be selected / operated on.
ALL_COLUMNS: tuple[str, ...] = (
    "posted_at",
    "content_type",
    "caption",
    "likes_count",
    "comments_count",
    "views_count",
    "saves_count",
    "permalink",
)

# Columns where "fill average" makes sense.
_NUMERIC_COLUMNS: frozenset[str] = frozenset(
    {"likes_count", "comments_count", "views_count", "saves_count"}
)

# Valid actions per column class.
_ACTIONS_ALL = ("keep", "fill_zero", "delete_rows")
_ACTIONS_NUMERIC = ("keep", "fill_zero", "delete_rows", "fill_average")
_ACTIONS_TEMPORAL = ("keep", "fill_zero", "delete_rows", "interpolate")

COLUMN_ACTIONS: dict[str, tuple[str, ...]] = {
    col: (
        _ACTIONS_NUMERIC
        if col in _NUMERIC_COLUMNS
        else (_ACTIONS_TEMPORAL if col == "posted_at" else _ACTIONS_ALL)
    )
    for col in ALL_COLUMNS
}

# Columns tracked for null stats and in-place cleaning.
_NULLABLE_COLUMNS = ALL_COLUMNS

_DEFAULT_COLUMNS: list[str] = list(ALL_COLUMNS)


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


def _scope_clause(
    target_date: date | None,
    run_id: int | None,
    params: dict[str, Any],
) -> str:
    parts: list[str] = []
    if run_id is not None:
        parts.append("run_id = :run_id")
        params["run_id"] = run_id
    if target_date is not None:
        parts.append("(posted_at AT TIME ZONE 'UTC')::date = :target_date")
        params["target_date"] = target_date
    return f" WHERE {' AND '.join(parts)}" if parts else ""


def count_nulls_by_column(
    db: Session,
    handle: str,
    target_date: date | None = None,
    run_id: int | None = None,
) -> tuple[int, dict[str, int]]:
    """Return (total_rows, null_count per column)."""
    table = table_name_for_handle(handle)
    if not _table_exists(db, table):
        return 0, {col: 0 for col in _NULLABLE_COLUMNS}

    params: dict[str, Any] = {}
    scope = _scope_clause(target_date, run_id, params)
    null_exprs = ", ".join(
        f"COUNT(*) FILTER (WHERE {col} IS NULL) AS {col}" for col in _NULLABLE_COLUMNS
    )
    row = db.execute(
        text(f"SELECT COUNT(*) AS total, {null_exprs} FROM {table}{scope}"),
        params,
    ).mappings().one()

    total = int(row["total"] or 0)
    counts = {col: int(row[col] or 0) for col in _NULLABLE_COLUMNS}
    return total, counts


def apply_column_null_action(
    db: Session,
    handle: str,
    column: str,
    action: str,
) -> int:
    """Apply a single null-handling action for one column.

    Returns rows_affected.

    Actions
    -------
    fill_zero    : set NULL → 0 (counts) or '' (text)
    delete_rows  : DELETE rows where column IS NULL
    fill_average : set NULL → ROUND(AVG(column)) — numeric only
    interpolate  : set NULL → midpoint of nearest non-null timestamps — posted_at only
    """
    if column not in ALL_COLUMNS:
        raise ValueError(f"Unknown column: {column!r}")
    if action not in COLUMN_ACTIONS[column]:
        raise ValueError(f"Action {action!r} is not valid for column {column!r}")

    table = table_name_for_handle(handle)
    if not _table_exists(db, table):
        return 0

    if action == "keep":
        return 0

    if action == "delete_rows":
        result = db.execute(
            text(f"DELETE FROM {table} WHERE {column} IS NULL")
        )
        return int(result.rowcount or 0)

    if action == "fill_zero":
        fill_val = "0" if column in _NUMERIC_COLUMNS else "''"
        result = db.execute(
            text(f"UPDATE {table} SET {column} = {fill_val} WHERE {column} IS NULL")
        )
        return int(result.rowcount or 0)

    if action == "fill_average":
        if column not in _NUMERIC_COLUMNS:
            raise ValueError(f"fill_average is only valid for numeric columns, not {column!r}")
        result = db.execute(
            text(
                f"""
                UPDATE {table}
                SET {column} = (
                    SELECT ROUND(AVG({column}::numeric))::integer
                    FROM {table}
                    WHERE {column} IS NOT NULL
                )
                WHERE {column} IS NULL
                """
            )
        )
        return int(result.rowcount or 0)

    if action == "interpolate":
        if column != "posted_at":
            raise ValueError("interpolate is only valid for posted_at")
        result = db.execute(
            text(
                f"""
                WITH ordered AS (
                    SELECT id, posted_at,
                        LAG(posted_at)  OVER (ORDER BY id) AS prev_ts,
                        LEAD(posted_at) OVER (ORDER BY id) AS next_ts
                    FROM {table}
                ),
                filled AS (
                    SELECT id,
                        CASE
                            WHEN prev_ts IS NOT NULL AND next_ts IS NOT NULL
                                THEN prev_ts + (next_ts - prev_ts) / 2
                            WHEN prev_ts IS NOT NULL THEN prev_ts
                            WHEN next_ts IS NOT NULL THEN next_ts
                            ELSE NULL
                        END AS interp_ts
                    FROM ordered
                    WHERE posted_at IS NULL
                )
                UPDATE {table} t
                SET posted_at = f.interp_ts
                FROM filled f
                WHERE t.id = f.id
                  AND f.interp_ts IS NOT NULL
                """
            )
        )
        return int(result.rowcount or 0)

    return 0


# ---------------------------------------------------------------------------
# Dataset config (column selection)
# ---------------------------------------------------------------------------

def _ensure_config_table(db: Session) -> None:
    db.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS dataset_configs (
                id           BIGSERIAL    PRIMARY KEY,
                handle       VARCHAR(255) NOT NULL UNIQUE,
                selected_columns JSONB    NOT NULL DEFAULT '[]'::jsonb,
                updated_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW()
            )
            """
        )
    )
    db.flush()


def get_dataset_config(db: Session, handle: str) -> list[str]:
    """Return selected columns for a handle (default = all columns)."""
    _ensure_config_table(db)
    row = db.execute(
        text("SELECT selected_columns FROM dataset_configs WHERE handle = :h"),
        {"h": handle},
    ).scalar()
    if row is None:
        return _DEFAULT_COLUMNS[:]
    cols = json.loads(row) if isinstance(row, str) else row
    # Filter out any stale column names.
    return [c for c in cols if c in ALL_COLUMNS] or _DEFAULT_COLUMNS[:]


def save_dataset_config(db: Session, handle: str, selected_columns: list[str]) -> None:
    _ensure_config_table(db)
    valid = [c for c in selected_columns if c in ALL_COLUMNS]
    db.execute(
        text(
            """
            INSERT INTO dataset_configs (handle, selected_columns, updated_at)
            VALUES (:h, CAST(:cols AS jsonb), NOW())
            ON CONFLICT (handle)
            DO UPDATE SET selected_columns = CAST(:cols AS jsonb), updated_at = NOW()
            """
        ),
        {"h": handle, "cols": json.dumps(valid)},
    )
    db.commit()


def fetch_preview_page(
    db: Session,
    handle: str,
    run_id: int,
    page: int,
    page_size: int,
) -> tuple[int, list[dict[str, Any]], list[str]]:
    """Fetch posts respecting saved column selection, always appending weighted_engagement.

    Returns (total, items, active_columns).
    `active_columns` always ends with 'weighted_engagement'.
    """
    table = table_name_for_handle(handle)
    if not _table_exists(db, table):
        return 0, [], _DEFAULT_COLUMNS[:] + ["weighted_engagement"]

    active_cols = get_dataset_config(db, handle)

    total = int(
        db.execute(
            text(f"SELECT COUNT(*) FROM {table} WHERE run_id = :run_id"),
            {"run_id": run_id},
        ).scalar()
        or 0
    )
    offset = (page - 1) * page_size
    col_expr = ", ".join(active_cols)
    rows = db.execute(
        text(
            f"""
            SELECT id, {col_expr},
                   COALESCE(likes_count, 0) + COALESCE(comments_count, 0) * 2
                   AS weighted_engagement
            FROM {table}
            WHERE run_id = :run_id
            ORDER BY posted_at DESC NULLS LAST, id DESC
            LIMIT :limit OFFSET :offset
            """
        ),
        {"run_id": run_id, "limit": page_size, "offset": offset},
    ).mappings().all()

    displayed_cols = active_cols + ["weighted_engagement"]
    items = [
        {
            "id": r["id"],
            "account_handle": handle,
            **{c: r.get(c) for c in displayed_cols},
        }
        for r in rows
    ]
    return total, items, displayed_cols


# ---------------------------------------------------------------------------
# Floor rules:  likes_count < 1 → 1,  comments_count < 1 → 1
# ---------------------------------------------------------------------------

FLOOR_RULES: dict[str, int] = {
    "likes_count":    1,
    "comments_count": 1,
}


def enforce_floor_values(db: Session, handle: str) -> dict[str, int]:
    """Set likes_count and comments_count to their minimum floor (1) where below it.

    NULL values are left untouched (use null-handling tools separately).
    Returns {column: rows_updated}.
    """
    table = table_name_for_handle(handle)
    if not _table_exists(db, table):
        return {}
    affected: dict[str, int] = {}
    for col, floor in FLOOR_RULES.items():
        result = db.execute(
            text(f"UPDATE {table} SET {col} = {floor} WHERE {col} < {floor}")
        )
        affected[col] = int(result.rowcount or 0)
    return affected


def drop_handle_dataset(db: Session, handle: str) -> dict[str, Any]:
    """Permanently delete all data for a handle.

    Steps:
    1. DROP the per-handle posts table.
    2. Remove the dataset_configs row.
    3. Delete the Account record (cascades to all Run rows, and via the
       legacy FK ON DELETE CASCADE to any rows in the old `posts` table).

    Returns a summary dict with what was removed.
    """
    from sqlalchemy import select as sa_select  # local import to avoid circular

    table = table_name_for_handle(handle)
    dropped_table = False

    if _table_exists(db, table):
        db.execute(text(f"DROP TABLE {table}"))
        dropped_table = True

    # Remove config entry if present.
    _ensure_config_table(db)
    db.execute(
        text("DELETE FROM dataset_configs WHERE handle = :h"),
        {"h": handle},
    )

    # Find and delete the Account (cascades to runs → legacy posts).
    deleted_runs = 0
    account_row = db.execute(
        text(
            "SELECT id FROM accounts WHERE handle = :h AND platform = 'instagram' LIMIT 1"
        ),
        {"h": handle},
    ).scalar()
    if account_row is not None:
        runs_count = db.execute(
            text("SELECT COUNT(*) FROM runs WHERE account_id = :aid"),
            {"aid": account_row},
        ).scalar()
        deleted_runs = int(runs_count or 0)
        db.execute(
            text("DELETE FROM accounts WHERE id = :aid"),
            {"aid": account_row},
        )

    db.commit()
    return {
        "handle": handle,
        "table_dropped": dropped_table,
        "table_name": table,
        "runs_deleted": deleted_runs,
    }


# ---------------------------------------------------------------------------
# Duplicate detection & removal
# ---------------------------------------------------------------------------

def count_duplicates(db: Session, handle: str) -> tuple[int, int]:
    """Return (duplicate_rows, unique_post_ids_with_dupes).

    A "duplicate row" is any row beyond the first for a given external_post_id.
    """
    table = table_name_for_handle(handle)
    if not _table_exists(db, table):
        return 0, 0
    row = db.execute(
        text(
            f"""
            SELECT
                COALESCE(SUM(cnt - 1), 0)  AS extra_rows,
                COUNT(*)  FILTER (WHERE cnt > 1) AS duped_ids
            FROM (
                SELECT external_post_id, COUNT(*) AS cnt
                FROM {table}
                GROUP BY external_post_id
            ) sub
            """
        )
    ).mappings().one()
    return int(row["extra_rows"] or 0), int(row["duped_ids"] or 0)


def remove_duplicates(db: Session, handle: str) -> int:
    """Delete duplicate rows, keeping the earliest id per external_post_id.

    Returns number of rows deleted.
    """
    table = table_name_for_handle(handle)
    if not _table_exists(db, table):
        return 0
    result = db.execute(
        text(
            f"""
            DELETE FROM {table}
            WHERE id NOT IN (
                SELECT MIN(id)
                FROM {table}
                GROUP BY external_post_id
            )
            """
        )
    )
    return int(result.rowcount or 0)


# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Save as transformed table
# ---------------------------------------------------------------------------

def transformed_table_name(name: str) -> str:
    suffix = re.sub(r"[^a-z0-9]", "_", name.lower())
    suffix = re.sub(r"_+", "_", suffix).strip("_")
    if not suffix:
        raise ValueError("Name produces an empty table suffix")
    tname = f"transformed_{suffix}"
    if not _TRANSFORMED_TABLE_RE.fullmatch(tname):
        raise ValueError(f"Unsafe transformed table name: {tname!r}")
    return tname


def transformed_table_exists(db: Session, name: str) -> bool:
    tname = transformed_table_name(name)
    found = db.execute(
        text(
            """
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = :t
            """
        ),
        {"t": tname},
    ).scalar()
    return found is not None


def save_transformed_table(
    db: Session,
    handle: str,
    name: str,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Create (or replace) a transformed_* table from posts_{handle}.

    Columns: active columns from dataset_configs + weighted_engagement.
    Returns summary dict.
    """
    source = table_name_for_handle(handle)
    dest = transformed_table_name(name)

    if not _table_exists(db, source):
        raise ValueError(f"Source table {source!r} does not exist")

    active_cols = get_dataset_config(db, handle)

    if overwrite:
        db.execute(text(f"DROP TABLE IF EXISTS {dest}"))
    elif db.execute(
        text(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema='public' AND table_name=:t"
        ),
        {"t": dest},
    ).scalar():
        raise ValueError(f"Table {dest!r} already exists. Use overwrite=True to replace it.")

    col_expr = ", ".join(active_cols)
    db.execute(
        text(
            f"""
            CREATE TABLE {dest} AS
            SELECT
                {col_expr},
                COALESCE(likes_count, 0) + COALESCE(comments_count, 0) * 2
                    AS weighted_engagement
            FROM {source}
            """
        )
    )

    row_count = int(
        db.execute(text(f"SELECT COUNT(*) FROM {dest}")).scalar() or 0
    )
    db.commit()
    return {
        "source_handle": handle,
        "dest_table": dest,
        "columns": active_cols + ["weighted_engagement"],
        "row_count": row_count,
    }


# ---------------------------------------------------------------------------
# Transformed-table utilities (listing, stats, chart data)
# ---------------------------------------------------------------------------

def list_transformed_tables(db: Session) -> list[dict[str, Any]]:
    """Return metadata for every transformed_* table in the public schema."""
    rows = db.execute(
        text(
            """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name LIKE 'transformed\\_%%'
            ORDER BY table_name
            """
        )
    ).scalars().all()

    result = []
    for table in rows:
        if not _TRANSFORMED_TABLE_RE.fullmatch(table):
            continue
        row_count = int(
            db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar() or 0
        )
        cols = db.execute(
            text(
                """
                SELECT column_name FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = :t
                ORDER BY ordinal_position
                """
            ),
            {"t": table},
        ).scalars().all()
        name = table[len("transformed_"):]
        result.append(
            {
                "name": name,
                "table_name": table,
                "row_count": row_count,
                "columns": list(cols),
            }
        )
    return result


def get_transformed_numeric_cols(db: Session, name: str) -> list[str]:
    table = transformed_table_name(name)
    return list(
        db.execute(
            text(
                """
                SELECT column_name FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = :t
                  AND data_type IN (
                      'integer','bigint','smallint','numeric',
                      'real','double precision','decimal'
                  )
                ORDER BY ordinal_position
                """
            ),
            {"t": table},
        ).scalars().all()
    )


def get_transformed_chart_data(
    db: Session,
    name: str,
    limit: int = 10_000,
) -> dict[str, list[float]]:
    """Return raw numeric column values (up to *limit* rows) for client-side charts."""
    table = transformed_table_name(name)
    if not _table_exists_any(db, table):
        return {}
    numeric_cols = get_transformed_numeric_cols(db, name)
    if not numeric_cols:
        return {}
    col_expr = ", ".join(numeric_cols)
    rows = db.execute(
        text(f"SELECT {col_expr} FROM {table} LIMIT :lim"),
        {"lim": limit},
    ).mappings().all()
    data: dict[str, list[float]] = {c: [] for c in numeric_cols}
    for row in rows:
        for col in numeric_cols:
            v = row.get(col)
            if v is not None:
                data[col].append(float(v))
    return data


def get_transformed_preview(
    db: Session,
    name: str,
    page_size: int = 5,
) -> list[dict[str, Any]]:
    table = transformed_table_name(name)
    if not _table_exists_any(db, table):
        return []
    cols = db.execute(
        text(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = :t
            ORDER BY ordinal_position
            """
        ),
        {"t": table},
    ).scalars().all()
    col_expr = ", ".join(cols)
    rows = db.execute(
        text(f"SELECT {col_expr} FROM {table} LIMIT :lim"),
        {"lim": page_size},
    ).mappings().all()
    return [dict(r) for r in rows]


def drop_transformed_table(db: Session, name: str) -> str:
    """Drop a transformed_* table and return its full name."""
    table = transformed_table_name(name)
    db.execute(text(f"DROP TABLE IF EXISTS {table}"))
    db.commit()
    return table


def _table_exists_any(db: Session, table: str) -> bool:
    """Check existence without enforcing a naming-pattern constraint."""
    found = db.execute(
        text(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = :t"
        ),
        {"t": table},
    ).scalar()
    return found is not None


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
