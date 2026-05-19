from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.handle_storage import (
    drop_transformed_table,
    get_transformed_chart_data,
    get_transformed_numeric_cols,
    get_transformed_preview,
    list_transformed_tables,
    transformed_table_name,
    _table_exists_any,
)
from app.schemas import (
    DropTransformedResult,
    TransformedChartData,
    TransformedPreviewRow,
    TransformedTableSummary,
)

router = APIRouter(prefix="/transformed-tables", tags=["visualise"])


@router.get("", response_model=list[TransformedTableSummary])
def list_tables(
    db: Annotated[Session, Depends(get_db)],
) -> list[TransformedTableSummary]:
    return [TransformedTableSummary(**t) for t in list_transformed_tables(db)]


@router.get("/{name}/chart-data", response_model=TransformedChartData)
def chart_data(
    name: str,
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(10_000, ge=1, le=100_000),
) -> TransformedChartData:
    try:
        table = transformed_table_name(name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not _table_exists_any(db, table):
        raise HTTPException(404, f"Transformed table '{table}' not found")
    numeric_cols = get_transformed_numeric_cols(db, name)
    data = get_transformed_chart_data(db, name, limit)
    total = sum(len(v) for v in data.values()) // max(len(data), 1) if data else 0
    return TransformedChartData(
        table_name=table,
        numeric_columns=numeric_cols,
        row_count=total,
        data=data,
    )


@router.get("/{name}/preview", response_model=TransformedPreviewRow)
def preview(
    name: str,
    db: Annotated[Session, Depends(get_db)],
    page_size: int = Query(5, ge=1, le=100),
) -> TransformedPreviewRow:
    try:
        table = transformed_table_name(name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not _table_exists_any(db, table):
        raise HTTPException(404, f"Transformed table '{table}' not found")
    rows = get_transformed_preview(db, name, page_size)
    cols = list(rows[0].keys()) if rows else []
    return TransformedPreviewRow(rows=rows, columns=cols)


@router.delete("/{name}", response_model=DropTransformedResult)
def drop_table(
    name: str,
    db: Annotated[Session, Depends(get_db)],
) -> DropTransformedResult:
    try:
        table = transformed_table_name(name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    dropped_name = drop_transformed_table(db, name)
    return DropTransformedResult(table_name=dropped_name, dropped=True)
