from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.handle_storage import (
    ALL_COLUMNS,
    COLUMN_ACTIONS,
    apply_column_null_action,
    count_duplicates,
    count_nulls_by_column,
    count_posts,
    drop_handle_dataset,
    enforce_floor_values,
    fetch_preview_page,
    get_dataset_config,
    handle_table_exists,
    remove_duplicates,
    save_dataset_config,
    save_transformed_table,
    table_name_for_handle,
)
from app.models import Account, Run
from app.schemas import (
    ColumnNullActionRequest,
    ColumnNullActionResult,
    DatasetConfig,
    DatasetConfigRequest,
    DatasetSummary,
    DeleteDatasetResult,
    DedupeResult,
    DuplicateCountResult,
    EnforceFloorsResult,
    NullCountsResult,
    PreviewPage,
    SaveTransformedRequest,
    SaveTransformedResult,
)

router = APIRouter(prefix="/datasets", tags=["transform"])


@router.get("", response_model=list[DatasetSummary])
def list_datasets(db: Annotated[Session, Depends(get_db)]) -> list[DatasetSummary]:
    handles = db.scalars(
        select(Account.handle)
        .join(Run, Run.account_id == Account.id)
        .where(Run.status == "complete")
        .distinct()
        .order_by(Account.handle)
    ).all()

    datasets: list[DatasetSummary] = []
    for handle in handles:
        if not handle_table_exists(db, handle):
            continue
        latest = db.scalar(
            select(Run)
            .join(Account, Run.account_id == Account.id)
            .where(Account.handle == handle, Run.status == "complete")
            .order_by(Run.completed_at.desc().nullslast(), Run.id.desc())
            .limit(1)
        )
        datasets.append(
            DatasetSummary(
                handle=handle,
                table_name=table_name_for_handle(handle),
                latest_run_id=latest.id if latest else None,
                posts_count=count_posts(db, handle),
                completed_at=latest.completed_at if latest else None,
            )
        )
    return datasets


@router.get("/{handle}/null-counts", response_model=NullCountsResult)
def get_null_counts(
    handle: str,
    db: Annotated[Session, Depends(get_db)],
    run_id: int | None = Query(None),
) -> NullCountsResult:
    handle = handle.lstrip("@").strip().lower()
    if not handle_table_exists(db, handle):
        raise HTTPException(404, f"No dataset table for @{handle}")
    total, columns = count_nulls_by_column(db, handle, run_id=run_id)
    return NullCountsResult(handle=handle, total_rows=total, columns=columns)


@router.post("/{handle}/apply-null-action", response_model=ColumnNullActionResult)
def apply_null_action(
    handle: str,
    payload: ColumnNullActionRequest,
    db: Annotated[Session, Depends(get_db)],
) -> ColumnNullActionResult:
    """Apply one null-handling action to one column."""
    handle = handle.lstrip("@").strip().lower()
    if not handle_table_exists(db, handle):
        raise HTTPException(404, f"No dataset table for @{handle}")
    if payload.column not in ALL_COLUMNS:
        raise HTTPException(400, f"Unknown column: {payload.column!r}")
    if payload.action not in COLUMN_ACTIONS[payload.column]:
        raise HTTPException(
            400,
            f"Action {payload.action!r} is not valid for column {payload.column!r}. "
            f"Valid actions: {list(COLUMN_ACTIONS[payload.column])}",
        )
    try:
        rows_affected = apply_column_null_action(
            db, handle, payload.column, payload.action
        )
        db.commit()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return ColumnNullActionResult(
        handle=handle,
        column=payload.column,
        action=payload.action,
        rows_affected=rows_affected,
    )


@router.get("/{handle}/config", response_model=DatasetConfig)
def get_config(
    handle: str,
    db: Annotated[Session, Depends(get_db)],
) -> DatasetConfig:
    handle = handle.lstrip("@").strip().lower()
    cols = get_dataset_config(db, handle)
    return DatasetConfig(handle=handle, selected_columns=cols)


@router.post("/{handle}/config", response_model=DatasetConfig)
def save_config(
    handle: str,
    payload: DatasetConfigRequest,
    db: Annotated[Session, Depends(get_db)],
) -> DatasetConfig:
    handle = handle.lstrip("@").strip().lower()
    invalid = [c for c in payload.selected_columns if c not in ALL_COLUMNS]
    if invalid:
        raise HTTPException(400, f"Unknown column(s): {invalid}")
    if not payload.selected_columns:
        raise HTTPException(400, "At least one column must be selected")
    save_dataset_config(db, handle, payload.selected_columns)
    return DatasetConfig(handle=handle, selected_columns=payload.selected_columns)


@router.get("/{handle}/preview", response_model=PreviewPage)
def preview_dataset(
    handle: str,
    db: Annotated[Session, Depends(get_db)],
    run_id: int | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=500),
) -> PreviewPage:
    handle = handle.lstrip("@").strip().lower()
    if not handle_table_exists(db, handle):
        raise HTTPException(404, f"No dataset table for @{handle}")

    effective_run_id = run_id
    if effective_run_id is None:
        row = db.scalar(
            select(Run)
            .join(Account, Run.account_id == Account.id)
            .where(Account.handle == handle, Run.status == "complete")
            .order_by(Run.completed_at.desc().nullslast(), Run.id.desc())
            .limit(1)
        )
        if row is None:
            raise HTTPException(404, "No completed run found for this handle")
        effective_run_id = row.id

    total, items, active_cols = fetch_preview_page(
        db, handle, effective_run_id, page, page_size
    )
    return PreviewPage(
        handle=handle,
        run_id=effective_run_id,
        page=page,
        page_size=page_size,
        total=total,
        active_columns=active_cols,
        items=items,
    )


@router.delete("/{handle}", response_model=DeleteDatasetResult)
def delete_dataset(
    handle: str,
    db: Annotated[Session, Depends(get_db)],
) -> DeleteDatasetResult:
    """Permanently drop the dataset table and all associated records."""
    handle = handle.lstrip("@").strip().lower()
    if not handle_table_exists(db, handle):
        raise HTTPException(404, f"No dataset table for @{handle}")
    result = drop_handle_dataset(db, handle)
    return DeleteDatasetResult(**result)


@router.get("/{handle}/duplicates", response_model=DuplicateCountResult)
def get_duplicates(
    handle: str,
    db: Annotated[Session, Depends(get_db)],
) -> DuplicateCountResult:
    handle = handle.lstrip("@").strip().lower()
    if not handle_table_exists(db, handle):
        raise HTTPException(404, f"No dataset table for @{handle}")
    extra_rows, duped_ids = count_duplicates(db, handle)
    return DuplicateCountResult(
        handle=handle,
        duplicate_rows=extra_rows,
        duplicated_post_ids=duped_ids,
    )


@router.post("/{handle}/dedupe", response_model=DedupeResult)
def dedupe_dataset(
    handle: str,
    db: Annotated[Session, Depends(get_db)],
) -> DedupeResult:
    handle = handle.lstrip("@").strip().lower()
    if not handle_table_exists(db, handle):
        raise HTTPException(404, f"No dataset table for @{handle}")
    deleted = remove_duplicates(db, handle)
    db.commit()
    return DedupeResult(handle=handle, rows_deleted=deleted)


@router.post("/{handle}/save-transformed", response_model=SaveTransformedResult)
def save_as_transformed(
    handle: str,
    payload: SaveTransformedRequest,
    db: Annotated[Session, Depends(get_db)],
) -> SaveTransformedResult:
    """Create a new transformed_* table from the current dataset."""
    handle = handle.lstrip("@").strip().lower()
    if not handle_table_exists(db, handle):
        raise HTTPException(404, f"No dataset table for @{handle}")
    if not payload.name or not payload.name.strip():
        raise HTTPException(400, "name is required")
    try:
        result = save_transformed_table(
            db, handle, payload.name.strip(), overwrite=payload.overwrite
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return SaveTransformedResult(**result)


@router.post("/{handle}/enforce-floors", response_model=EnforceFloorsResult)
def enforce_floors(
    handle: str,
    db: Annotated[Session, Depends(get_db)],
) -> EnforceFloorsResult:
    """Set likes_count and comments_count to 1 wherever they are below 1."""
    handle = handle.lstrip("@").strip().lower()
    if not handle_table_exists(db, handle):
        raise HTTPException(404, f"No dataset table for @{handle}")
    rows_updated = enforce_floor_values(db, handle)
    db.commit()
    return EnforceFloorsResult(handle=handle, rows_updated=rows_updated)


