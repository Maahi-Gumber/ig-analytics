from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.apify_client import (
    ApifyError,
    InvalidInstagramProfileError,
    fetch_apify_dataset,
    map_post,
    poll_apify_run,
    profile_scrape_error,
    start_apify_run,
)
from app.db import SessionLocal, get_db
from app.handle_storage import (
    count_posts,
    ensure_handle_posts_table,
    fetch_posts_page,
    insert_scraped_post,
)
from app.models import Account, Run
from app.schemas import (
    PostRead,
    PostsPage,
    RecentDataset,
    RunCreate,
    RunDetail,
    RunSummary,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/runs", tags=["runs"])

_HANDLE_RE = re.compile(r"^[a-z0-9._]{1,30}$")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _normalize_handle(handle: str) -> str:
    return handle.lstrip("@").strip().lower()


def _validate_handle_format(handle: str) -> None:
    if not _HANDLE_RE.fullmatch(handle):
        raise HTTPException(
            400,
            "Invalid Instagram username. Use 1–30 characters: letters, numbers, "
            "periods, and underscores only.",
        )


def _get_or_create_account(db: Session, platform: str, handle: str) -> Account:
    handle = _normalize_handle(handle)
    acc = db.scalar(
        select(Account).where(Account.platform == platform, Account.handle == handle)
    )
    if acc is None:
        acc = Account(platform=platform, handle=handle)
        db.add(acc)
        db.flush()
    return acc


# ---------------------------------------------------------------------------
# Background scrape job
# ---------------------------------------------------------------------------

def _execute_scrape(
    run_id: int, handle: str, max_posts: int, extra: dict[str, Any] | None
) -> None:
    """Kick off Apify, poll, persist posts, finalize Run state.

    Runs in FastAPI's BackgroundTasks pool. Uses its own DB session because
    the request-scoped session has already been closed by the time this fires.

    TODO: when scrapes get heavy, move this to a real worker (RQ / Celery /
    arq) so an `uvicorn` restart doesn't drop in-flight jobs.
    """
    db = SessionLocal()
    try:
        run = db.get(Run, run_id)
        if run is None:
            log.error("Run %s vanished before scrape started", run_id)
            return
        try:
            run.status = "scraping"
            db.commit()

            started = start_apify_run(handle, max_posts, extra)
            run.apify_run_id = started["id"]
            db.commit()

            finished = poll_apify_run(started["id"])
            dataset_id = (
                finished.get("defaultDatasetId") or started.get("defaultDatasetId")
            )
            if not dataset_id:
                raise ApifyError("Apify run finished but no defaultDatasetId was returned")

            items = fetch_apify_dataset(dataset_id)
            log.info("Apify run %s returned %d items", started["id"], len(items))

            if err := profile_scrape_error(handle, items):
                raise InvalidInstagramProfileError(err)

            ensure_handle_posts_table(db, handle)

            seen: set[str] = set()
            saved = 0
            for item in items:
                mapped = map_post(item)
                ext_id = mapped["external_post_id"]
                if not ext_id or ext_id in seen:
                    continue
                seen.add(ext_id)
                insert_scraped_post(db, handle, run.id, mapped)
                saved += 1
            db.commit()

            if saved == 0:
                raise InvalidInstagramProfileError(
                    f"Instagram account '@{handle}' was not found, is private, "
                    "or has no public posts to scrape."
                )

            run.status = "complete"
            run.completed_at = datetime.now(timezone.utc)
            db.commit()
        except Exception as exc:  # noqa: BLE001 — we want to record any failure
            log.exception("Scrape for run %s failed", run_id)
            db.rollback()
            # Re-fetch in case the rollback evicted our reference.
            failed = db.get(Run, run_id)
            if failed is not None:
                failed.status = "failed"
                failed.error_message = str(exc)[:2000]
                failed.completed_at = datetime.now(timezone.utc)
                db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.post("", response_model=RunSummary, status_code=201)
def create_run(
    payload: RunCreate,
    background_tasks: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
) -> Run:
    if payload.platform != "instagram":
        raise HTTPException(400, "Only platform='instagram' is supported in this draft")

    handle = _normalize_handle(payload.handle)
    _validate_handle_format(handle)

    account = _get_or_create_account(db, payload.platform, handle)
    run = Run(
        account_id=account.id,
        status="pending",
        params={
            "handle": account.handle,
            "max_posts": payload.max_posts,
            "extra": payload.extra_params or {},
        },
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    background_tasks.add_task(
        _execute_scrape,
        run.id,
        account.handle,
        payload.max_posts,
        payload.extra_params,
    )
    return run


@router.get("/recent", response_model=list[RecentDataset])
def list_recent_datasets(
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(3, ge=1, le=10),
) -> list[RecentDataset]:
    """Most recently completed scrapes (for dashboard stat cards)."""
    runs = db.scalars(
        select(Run)
        .options(joinedload(Run.account))
        .join(Account, Run.account_id == Account.id)
        .where(Run.status == "complete")
        .order_by(Run.completed_at.desc().nullslast(), Run.id.desc())
        .limit(limit)
    ).unique().all()
    result: list[RecentDataset] = []
    for run in runs:
        handle = run.params.get("handle") or run.account.handle
        result.append(
            RecentDataset(
                run_id=run.id,
                handle=handle,
                status=run.status,
                posts_count=count_posts(db, handle, run.id),
                completed_at=run.completed_at,
                requested_at=run.requested_at,
            )
        )
    return result


@router.get("/{run_id}", response_model=RunDetail)
def get_run(run_id: int, db: Annotated[Session, Depends(get_db)]) -> RunDetail:
    run = db.scalar(
        select(Run).options(joinedload(Run.account)).where(Run.id == run_id)
    )
    if run is None:
        raise HTTPException(404, "Run not found")
    handle = run.params.get("handle") or run.account.handle
    posts_count = count_posts(db, handle, run.id)
    return RunDetail(
        id=run.id,
        account_id=run.account_id,
        status=run.status,
        apify_run_id=run.apify_run_id,
        requested_at=run.requested_at,
        completed_at=run.completed_at,
        error_message=run.error_message,
        params=run.params,
        posts_count=posts_count,
    )


@router.get("/{run_id}/posts", response_model=PostsPage)
def list_run_posts(
    run_id: int,
    db: Annotated[Session, Depends(get_db)],
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
) -> PostsPage:
    run = db.scalar(
        select(Run).options(joinedload(Run.account)).where(Run.id == run_id)
    )
    if run is None:
        raise HTTPException(404, "Run not found")

    handle = run.params.get("handle") or run.account.handle
    total, items = fetch_posts_page(db, handle, run.id, page, page_size)
    return PostsPage(
        run_id=run.id,
        page=page,
        page_size=page_size,
        total=total,
        items=[PostRead.model_validate(r) for r in items],
    )


# TODO: GET /accounts/{handle}/timeseries — daily/weekly aggregates from posts.
# TODO: POST /accounts/{handle}/chat — chatbot endpoint backed by stored runs.
