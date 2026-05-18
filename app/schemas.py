from datetime import date, datetime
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


class CleanNullsRequest(BaseModel):
    date: date
    run_id: int | None = None


class CleanNullsResult(BaseModel):
    handle: str
    date: date
    run_id: int | None
    rows_removed: int
    rows_remaining: int
