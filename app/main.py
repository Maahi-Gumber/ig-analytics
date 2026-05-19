"""
FastAPI entrypoint.

Quick start
-----------
  cp .env.example .env             # then fill in DATABASE_URL + APIFY_TOKEN
  pip install -r requirements.txt
  createdb ig_analytics             # or any Postgres bootstrap you prefer
  psql -d ig_analytics -f sql/schema.sql
  # existing DB: psql -d ig_analytics -f sql/migrations/001_add_account_handle_to_posts.sql
  uvicorn app.main:app --reload

Dashboard
-----------
  Open http://localhost:8000/ in your browser.

Try it
------
  curl -X POST localhost:8000/runs \\
       -H 'content-type: application/json' \\
       -d '{"platform":"instagram","handle":"lululemon","max_posts":50}'
  curl localhost:8000/runs/1
  curl 'localhost:8000/runs/1/posts?page=1&page_size=20'
"""
from __future__ import annotations

import logging

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError

from app.routes import analysis, analytics, forecasting, transform, visualise

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

app = FastAPI(title="IG Analytics", version="0.1.0")
app.include_router(analysis.router)
app.include_router(analytics.router)
app.include_router(forecasting.router)
app.include_router(transform.router)
app.include_router(visualise.router)

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.exception_handler(OperationalError)
async def database_unavailable(_request: Request, exc: OperationalError) -> JSONResponse:
    err = str(exc.orig) if exc.orig else str(exc)
    return JSONResponse(
        status_code=503,
        content={
            "detail": (
                "Database connection failed. Check DATABASE_URL in .env "
                "(on macOS the user is often your Mac username, not 'postgres') "
                "and ensure Postgres is running with schema applied."
            ),
            "error": err,
        },
    )


@app.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    return {"status": "ok"}
