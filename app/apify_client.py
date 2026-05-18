"""
Thin wrapper around the Apify REST API for the Instagram post scraper.

Actor: https://console.apify.com/actors/nH2AHrwxeTRJoN5hX

----------------------------------------------------------------------------
ADJUST ME: input shape
----------------------------------------------------------------------------
`apify/instagram-post-scraper` expects `username` (array of handles) and
`resultsLimit`. Open the actor's "Input" tab in the Apify console if you
switch actors and align field names in `build_actor_input`.

ADJUST ME: output mapping
----------------------------------------------------------------------------
Each Apify Instagram scraper returns slightly different field names. The
`map_post` function below assumes the common shape — rename keys there if
your actor returns e.g. `videoPlayCount` instead of `videoViewCount`.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

APIFY_BASE = "https://api.apify.com/v2"
TERMINAL_STATES = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}


class ApifyError(RuntimeError):
    pass


class InvalidInstagramProfileError(ApifyError):
    """Raised when the handle is missing, private, or has no scrapeable public posts."""


INVALID_PROFILE_MESSAGE = (
    "Instagram account '@{handle}' was not found, is private, or has no public posts to scrape."
)


# ---------------------------------------------------------------------------
# Actor input
# ---------------------------------------------------------------------------

def build_actor_input(
    handle: str, max_posts: int, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Build the JSON body passed to the actor when starting a run.

    ADJUST ME if the actor's input schema differs.
    """
    normalized = handle.lstrip("@").strip()
    payload: dict[str, Any] = {
        "username": [normalized],
        "resultsLimit": max_posts,
    }
    if extra:
        payload.update(extra)
    return payload


# ---------------------------------------------------------------------------
# REST calls
# ---------------------------------------------------------------------------

def start_apify_run(
    handle: str, max_posts: int, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Trigger an actor run. Returns Apify's run object (incl. `id`)."""
    settings = get_settings()
    url = f"{APIFY_BASE}/acts/{settings.apify_actor_id}/runs"
    body = build_actor_input(handle, max_posts, extra)
    try:
        with httpx.Client(timeout=30) as client:
            resp = client.post(url, params={"token": settings.apify_token}, json=body)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        detail = ""
        response = getattr(exc, "response", None)
        if response is not None:
            detail = response.text[:500]
        raise ApifyError(f"Failed to start Apify run: {exc}. {detail}") from exc

    data = (resp.json() or {}).get("data") or {}
    if "id" not in data:
        raise ApifyError(f"Apify start response missing run id: {resp.text[:500]}")
    log.info("Started Apify run %s for handle=%s", data["id"], handle)
    return data


def get_apify_run(run_id: str) -> dict[str, Any]:
    settings = get_settings()
    url = f"{APIFY_BASE}/actor-runs/{run_id}"
    try:
        with httpx.Client(timeout=30) as client:
            resp = client.get(url, params={"token": settings.apify_token})
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise ApifyError(f"Failed to fetch Apify run {run_id}: {exc}") from exc
    return (resp.json() or {}).get("data") or {}


def poll_apify_run(run_id: str) -> dict[str, Any]:
    """Block until the run reaches a terminal state, then return its final object.

    Raises ApifyError on non-success terminal states or timeout.
    """
    settings = get_settings()
    deadline = time.monotonic() + settings.apify_run_timeout
    while True:
        run = get_apify_run(run_id)
        status = run.get("status")
        log.info("apify run %s status=%s", run_id, status)
        if status in TERMINAL_STATES:
            if status != "SUCCEEDED":
                raise ApifyError(f"Apify run {run_id} ended with status {status}")
            return run
        if time.monotonic() > deadline:
            raise ApifyError(
                f"Apify run {run_id} did not finish within {settings.apify_run_timeout}s"
            )
        time.sleep(settings.apify_poll_interval)


def fetch_apify_dataset(dataset_id: str) -> list[dict[str, Any]]:
    """Download all items from an Apify dataset as a list of dicts."""
    settings = get_settings()
    url = f"{APIFY_BASE}/datasets/{dataset_id}/items"
    try:
        with httpx.Client(timeout=120) as client:
            resp = client.get(
                url,
                params={"token": settings.apify_token, "format": "json", "clean": "true"},
            )
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise ApifyError(f"Failed to fetch dataset {dataset_id}: {exc}") from exc
    data = resp.json()
    if not isinstance(data, list):
        raise ApifyError(f"Unexpected dataset payload for {dataset_id}: {type(data).__name__}")
    return data


# ---------------------------------------------------------------------------
# Output -> Post model mapping
# ---------------------------------------------------------------------------

def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _content_type(item: dict[str, Any]) -> str | None:
    """Best-effort classification into image / video / reel / carousel."""
    product_type = (item.get("productType") or "").lower()
    raw_type = (item.get("type") or item.get("__typename") or "").lower()

    if product_type == "clips" or "reel" in raw_type:
        return "reel"
    if "sidecar" in raw_type or "carousel" in raw_type:
        return "carousel"
    if "video" in raw_type:
        return "video"
    if "image" in raw_type or "graphimage" in raw_type:
        return "image"
    return raw_type or None


def profile_scrape_error(handle: str, items: list[dict[str, Any]]) -> str | None:
    """Return a user-facing error if Apify found no usable public profile/posts."""
    handle = handle.lstrip("@").strip().lower()

    for item in items:
        if not isinstance(item, dict):
            continue
        for key in ("error", "errorMessage", "errorDescription", "message"):
            raw = item.get(key)
            if isinstance(raw, str) and raw.strip():
                lowered = raw.lower()
                if any(
                    token in lowered
                    for token in (
                        "not found",
                        "doesn't exist",
                        "does not exist",
                        "private",
                        "no user",
                        "unavailable",
                    )
                ):
                    return INVALID_PROFILE_MESSAGE.format(handle=handle)
        if item.get("notFound") or item.get("noResults"):
            return INVALID_PROFILE_MESSAGE.format(handle=handle)
        if item.get("isPrivate") is True and not (
            item.get("id") or item.get("shortCode") or item.get("shortcode")
        ):
            return INVALID_PROFILE_MESSAGE.format(handle=handle)

    if count_mappable_posts(items) == 0:
        return INVALID_PROFILE_MESSAGE.format(handle=handle)
    return None


def count_mappable_posts(items: list[dict[str, Any]]) -> int:
    seen: set[str] = set()
    total = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        ext_id = map_post(item)["external_post_id"]
        if ext_id and ext_id not in seen:
            seen.add(ext_id)
            total += 1
    return total


def map_post(item: dict[str, Any]) -> dict[str, Any]:
    """Map one Apify item to the kwargs we pass into the Post model.

    ADJUST ME if your actor uses different field names.
    """
    external_id = (
        item.get("id")
        or item.get("shortCode")
        or item.get("shortcode")
        or item.get("code")
    )
    return {
        "external_post_id": str(external_id) if external_id is not None else "",
        "posted_at": _parse_dt(item.get("timestamp") or item.get("taken_at_timestamp")),
        "content_type": _content_type(item),
        "caption": item.get("caption"),
        "likes_count": item.get("likesCount") or item.get("likes"),
        "comments_count": item.get("commentsCount") or item.get("comments"),
        "views_count": (
            item.get("videoViewCount")
            or item.get("videoPlayCount")
            or item.get("views")
        ),
        "saves_count": item.get("savesCount") or item.get("saves"),
        "permalink": item.get("url") or item.get("permalink"),
        "raw_json": item,
    }
