from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.handle_storage import (
    count_posts,
    handle_table_exists,
    list_posted_dates,
    remove_rows_with_nulls_for_date,
    table_name_for_handle,
)
from app.models import Account, Run
from app.schemas import CleanNullsRequest, CleanNullsResult, DatasetSummary

router = APIRouter(prefix="/datasets", tags=["transform"])


@router.get("", response_model=list[DatasetSummary])
def list_datasets(db: Annotated[Session, Depends(get_db)]) -> list[DatasetSummary]:
    """All stored scrape datasets (one table per Instagram handle)."""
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


@router.get("/{handle}/dates", response_model=list[date])
def list_dataset_dates(
    handle: str,
    db: Annotated[Session, Depends(get_db)],
    run_id: int | None = Query(None),
) -> list[date]:
    handle = handle.lstrip("@").strip().lower()
    if not handle_table_exists(db, handle):
        raise HTTPException(404, f"No dataset table for @{handle}")
    return list_posted_dates(db, handle, run_id)


@router.post("/{handle}/clean-nulls", response_model=CleanNullsResult)
def clean_nulls_for_date(
    handle: str,
    payload: CleanNullsRequest,
    db: Annotated[Session, Depends(get_db)],
) -> CleanNullsResult:
    """Remove rows on the selected date that contain any null field."""
    handle = handle.lstrip("@").strip().lower()
    if not handle_table_exists(db, handle):
        raise HTTPException(404, f"No dataset table for @{handle}")

    if payload.run_id is not None:
        run = db.get(Run, payload.run_id)
        if run is None:
            raise HTTPException(404, "Run not found")

    removed, remaining = remove_rows_with_nulls_for_date(
        db, handle, payload.date, payload.run_id
    )
    db.commit()
    return CleanNullsResult(
        handle=handle,
        date=payload.date,
        run_id=payload.run_id,
        rows_removed=removed,
        rows_remaining=remaining,
    )
