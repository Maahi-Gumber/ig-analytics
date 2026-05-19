from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RunCreate(BaseModel):
    platform: str = "instagram"
    handle: str = Field(..., min_length=1, max_length=255)
    max_posts: int = Field(100, ge=1, le=10_000)
    # Free-form extra parameters merged into the Apify actor input.
    extra_params: dict[str, Any] | None = None


class RunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    status: str
    apify_run_id: str | None
    requested_at: datetime
    completed_at: datetime | None
    error_message: str | None
    params: dict[str, Any]


class RunDetail(RunSummary):
    posts_count: int


class PostRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_handle: str
    external_post_id: str
    posted_at: datetime | None
    content_type: str | None
    caption: str | None
    likes_count: int | None
    comments_count: int | None
    views_count: int | None
    saves_count: int | None
    permalink: str | None


class PostsPage(BaseModel):
    run_id: int
    page: int
    page_size: int
    total: int
    items: list[PostRead]


class RecentDataset(BaseModel):
    run_id: int
    handle: str
    status: str
    posts_count: int
    completed_at: datetime | None
    requested_at: datetime


class DatasetSummary(BaseModel):
    handle: str
    table_name: str
    latest_run_id: int | None
    posts_count: int
    completed_at: datetime | None


class NullCountsResult(BaseModel):
    handle: str
    total_rows: int
    columns: dict[str, int]


class ColumnNullActionRequest(BaseModel):
    column: str
    action: str  # fill_zero | delete_rows | fill_average | interpolate | keep


class ColumnNullActionResult(BaseModel):
    handle: str
    column: str
    action: str
    rows_affected: int


class DatasetConfig(BaseModel):
    handle: str
    selected_columns: list[str]


class DatasetConfigRequest(BaseModel):
    selected_columns: list[str]


class PreviewPage(BaseModel):
    handle: str
    run_id: int
    page: int
    page_size: int
    total: int
    active_columns: list[str]
    items: list[dict[str, Any]]


class DeleteDatasetResult(BaseModel):
    handle: str
    table_dropped: bool
    table_name: str
    runs_deleted: int


class DuplicateCountResult(BaseModel):
    handle: str
    duplicate_rows: int
    duplicated_post_ids: int


class DedupeResult(BaseModel):
    handle: str
    rows_deleted: int


class SaveTransformedRequest(BaseModel):
    name: str
    overwrite: bool = False


class SaveTransformedResult(BaseModel):
    source_handle: str
    dest_table: str
    columns: list[str]
    row_count: int


class EnforceFloorsResult(BaseModel):
    handle: str
    rows_updated: dict[str, int]


class TransformedTableSummary(BaseModel):
    name: str
    table_name: str
    row_count: int
    columns: list[str]


class TransformedChartData(BaseModel):
    table_name: str
    numeric_columns: list[str]
    row_count: int
    data: dict[str, list[float]]


class TransformedPreviewRow(BaseModel):
    rows: list[dict[str, Any]]
    columns: list[str]


class DropTransformedResult(BaseModel):
    table_name: str
    dropped: bool
