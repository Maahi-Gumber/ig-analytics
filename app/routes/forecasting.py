"""Time-series forecasting endpoints.

Models:   Naive Seasonal, ARIMA, SARIMA (statsmodels), Prophet (optional)
PDF:      reportlab + matplotlib (server-side charts)
LLM:      plug in your API inside _call_llm() – ships with a stub fallback
"""
from __future__ import annotations

import json
import math
import tempfile
import uuid
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any

import matplotlib
matplotlib.use("Agg")                           # non-interactive – must be before pyplot
from matplotlib.figure import Figure            # thread-safe OO API

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.handle_storage import _table_exists_any, transformed_table_name

# ── Optional heavy deps ────────────────────────────────────────────────────────

try:
    from statsmodels.tsa.arima.model import ARIMA
    from statsmodels.tsa.statespace.sarimax import SARIMAX
    STATSMODELS_AVAILABLE = True
except ImportError:
    STATSMODELS_AVAILABLE = False

try:
    from prophet import Prophet          # pip install prophet
    PROPHET_AVAILABLE = True
except ImportError:
    PROPHET_AVAILABLE = False

try:
    from reportlab.lib import colors as rl_colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (
        HRFlowable, Image as RLImage, Paragraph,
        SimpleDocTemplate, Spacer,
        Table as RLTable, TableStyle,
    )
    REPORTLAB_AVAILABLE = True
except ImportError:
    REPORTLAB_AVAILABLE = False

router = APIRouter(prefix="/forecasting", tags=["forecasting"])

# ── In-memory report cache (reset on server restart – acceptable for dev) ──────
_REPORTS: dict[str, Path] = {}

# ── Colour palette (matches dashboard) ────────────────────────────────────────
_BLUE   = "#1e5bb8"
_YELLOW = "#f5c518"
_ORANGE = "#e6a800"
_DARK   = "#0d2b5e"
_RED    = "#dc2626"

# ══════════════════════════════════════════════════════════════════════════════
# LLM helpers  ← plug in your API here
# ══════════════════════════════════════════════════════════════════════════════

def _call_llm(prompt: str) -> str:
    """
    Replace this body with your actual LLM API call.

    OpenAI example
    --------------
        from openai import OpenAI
        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=600,
        )
        return resp.choices[0].message.content.strip()

    Anthropic example
    -----------------
        import anthropic
        client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
        msg = client.messages.create(
            model="claude-3-haiku-20240307", max_tokens=600,
            messages=[{"role": "user", "content": prompt}],
        )
        return msg.content[0].text.strip()
    """
    return "__llm_stub__"


def recommend_models_with_llm(ts_summary: dict) -> list[dict]:
    """Ask the LLM to suggest 3 models; rule-based fallback when stub is active."""

    n    = ts_summary.get("length", 0)
    freq = ts_summary.get("freq", "W")

    def _rule_based() -> list[dict]:
        recs: list[dict] = []
        recs.append({
            "id": "naive",
            "name": "Seasonal Naive Baseline",
            "short_reason": (
                "Hard-to-beat reference that propagates the most recent seasonal value. "
                "Always run this first — a complex model that can't beat it signals low forecastability."
            ),
            "notes": "Works even on very short series. Zero tuning required.",
        })
        if STATSMODELS_AVAILABLE and n >= 15:
            recs.append({
                "id": "arima",
                "name": "ARIMA (1,1,1)",
                "short_reason": (
                    "Captures autocorrelation and non-stationarity in the engagement trend. "
                    "Good default for non-seasonal univariate series."
                ),
                "notes": "Order (1,1,1) is a robust default; tune using AIC/BIC if residuals show patterns.",
            })
        if PROPHET_AVAILABLE and n >= 25:
            recs.append({
                "id": "prophet",
                "name": "Prophet",
                "short_reason": (
                    "Handles multiple seasonalities, missing dates, and trend shifts automatically. "
                    "Robust to outliers common in social media data."
                ),
                "notes": "Needs ≥20–30 points. Works best on daily data.",
            })
        elif STATSMODELS_AVAILABLE and n >= 25:
            recs.append({
                "id": "sarima",
                "name": f"SARIMA (1,1,1)×(1,0,1)[{'7' if freq == 'D' else '4'}]",
                "short_reason": (
                    "Extends ARIMA with an explicit seasonal component – useful when "
                    "the engagement data shows repeated weekly patterns."
                ),
                "notes": f"Seasonal period s={'7 (daily → weekly)' if freq == 'D' else '4 (weekly → monthly)'}.",
            })
        # Pad to 3 if needed
        if len(recs) < 3 and STATSMODELS_AVAILABLE and n >= 10 and "sarima" not in [r["id"] for r in recs]:
            recs.append({
                "id": "sarima",
                "name": f"SARIMA (1,1,1)×(1,0,1)[{'7' if freq == 'D' else '4'}]",
                "short_reason": "Seasonal ARIMA variant that can capture periodic posting patterns.",
                "notes": "Requires more data than plain ARIMA for stable seasonal estimates.",
            })
        return recs[:3]

    prompt = (
        "You are an expert time-series analyst. Given the summary below of an Instagram "
        "engagement time series, suggest exactly 3 forecasting models.\n\n"
        f"Series summary:\n"
        f"  length={n}, freq={'Daily' if freq == 'D' else 'Weekly'}, "
        f"  mean={ts_summary.get('mean', 0):.1f}, std={ts_summary.get('std', 0):.1f}, "
        f"  missing={ts_summary.get('missing_pct', 0):.1f}%\n\n"
        "Respond in valid JSON only (no markdown fences), exactly:\n"
        '[{"id":"naive|arima|sarima|prophet","name":"...","short_reason":"...","notes":"..."},'
        '{"id":"...","name":"...","short_reason":"...","notes":"..."},'
        '{"id":"...","name":"...","short_reason":"...","notes":"..."}]'
    )

    raw = _call_llm(prompt)
    if raw == "__llm_stub__":
        return _rule_based()
    try:
        clean = raw.strip().lstrip("```json").lstrip("```").rstrip("```").strip()
        parsed = json.loads(clean)
        if isinstance(parsed, list) and len(parsed) >= 1:
            return parsed[:3]
    except Exception:
        pass
    return _rule_based()


def summarize_forecast_with_llm(payload: dict) -> str:
    """150-250 word summary; template fallback when LLM stub is active."""

    def _template() -> str:
        model   = payload.get("model_name", "the selected model")
        metric  = payload.get("metric", "engagement").replace("_", " ")
        mae     = payload.get("mae")
        rmse    = payload.get("rmse")
        mape    = payload.get("mape")
        trend   = payload.get("trend", "stable")
        n       = payload.get("n_points", "?")
        freq    = payload.get("freq", "W")
        horizon = payload.get("horizon", 8)
        period  = "days" if freq == "D" else "weeks"

        parts = []
        if mae  is not None: parts.append(f"MAE {mae:.2f}")
        if rmse is not None: parts.append(f"RMSE {rmse:.2f}")
        if mape is not None: parts.append(f"MAPE {mape:.1f}%")
        metrics_str = ", ".join(parts) if parts else "metrics unavailable"

        return (
            f"Model used: {model}\n\n"
            f"The forecast was generated from a {'daily' if freq == 'D' else 'weekly'}-aggregated "
            f"{metric} series of {n} observations. {model} was selected based on series characteristics "
            f"including length, variance, and available seasonality.\n\n"
            f"Fit quality: {metrics_str}. "
            f"{'Lower MAPE values (< 20%) generally indicate reliable short-horizon forecasts.' if mape is not None else ''}\n\n"
            f"Outlook ({horizon} {period}): The model projects a {trend} {metric} trajectory. "
            f"Confidence intervals widen with the horizon, reflecting growing uncertainty.\n\n"
            f"Limitations: With {n} data points this series is "
            f"{'quite short — treat results as directional only' if int(n) < 30 else 'of moderate length — reasonable for short-term forecasting'}. "
            f"Instagram engagement can shift abruptly due to algorithm updates, new content formats, "
            f"or viral events that no statistical model can anticipate."
        )

    prompt = (
        "You are a data analyst summarising an Instagram engagement forecast. "
        "Write a concise summary (150–250 words) covering: model used and why, "
        "fit quality based on metrics, what the forecast suggests, and key limitations.\n\n"
        f"Data: {json.dumps(payload, default=str)}"
    )

    raw = _call_llm(prompt)
    if raw == "__llm_stub__":
        return _template()
    return raw


# ══════════════════════════════════════════════════════════════════════════════
# Data preparation
# ══════════════════════════════════════════════════════════════════════════════

def prepare_engagement_series(
    df: pd.DataFrame,
    metric: str,
    freq: str,
) -> dict[str, Any]:
    if "posted_at" not in df.columns or metric not in df.columns:
        raise ValueError(f"Columns 'posted_at' and '{metric}' are required.")

    df = df.copy()
    df["posted_at"] = pd.to_datetime(df["posted_at"], utc=True)
    df[metric] = pd.to_numeric(df[metric], errors="coerce")
    df = df.dropna(subset=["posted_at", metric])

    local = df["posted_at"].dt.tz_localize(None).dt.normalize()

    # Auto-detect: pick daily when data spans ≤ 90 days, weekly otherwise
    if freq == "auto" or freq not in ("D", "W"):
        span_days = int((local.max() - local.min()).days) if len(local) >= 2 else 0
        freq = "D" if span_days <= 90 else "W"

    n_raw = len(df)
    if freq == "D":
        df["_period"] = local
    else:
        # Use Monday-anchored weeks so the period dates align with pd.date_range("W-MON")
        df["_period"] = local - pd.to_timedelta(local.dt.dayofweek, unit="d")

    ts = df.groupby("_period")[metric].mean().sort_index()

    # Fill gaps — use "W-MON" for weekly so the generated dates match Monday-anchored periods
    date_range_freq = freq if freq == "D" else "W-MON"
    if len(ts) >= 2:
        full_idx = pd.date_range(ts.index[0], ts.index[-1], freq=date_range_freq)
        missing_pct = float((~ts.index.isin(full_idx)).mean() * 100)
        ts = ts.reindex(full_idx)
        ts = ts.interpolate(method="time", limit=2)
    else:
        missing_pct = 0.0

    n    = len(ts)
    vals = ts.dropna().values
    cv   = float(np.std(vals) / np.mean(vals)) if len(vals) and np.mean(vals) != 0 else 1.0

    warning = ""
    if n < 15:
        warning = f"Only {n} data points — forecasts will be highly uncertain."
    elif n < 30:
        warning = f"{n} data points — prefer simpler models (Naive or ARIMA)."

    summary = {
        "length":      n,
        "n_raw":       n_raw,
        "freq":        freq,
        "start":       str(ts.index[0].date()),
        "end":         str(ts.index[-1].date()),
        "mean":        round(float(np.nanmean(ts.values)), 2),
        "std":         round(float(np.nanstd(ts.values)), 2),
        "min":         round(float(np.nanmin(ts.values)), 2),
        "max":         round(float(np.nanmax(ts.values)), 2),
        "missing_pct": round(missing_pct, 1),
        "cv":          round(cv, 2),
        "warning":     warning,
    }
    # Keep raw post-level data for the historical chart
    raw_df = df.sort_values("posted_at")[["posted_at", metric]].copy()
    raw_df["posted_at"] = raw_df["posted_at"].dt.strftime("%Y-%m-%d %H:%M")

    return {"ts": ts, "ts_summary": summary, "raw_df": raw_df}


# ══════════════════════════════════════════════════════════════════════════════
# Metrics
# ══════════════════════════════════════════════════════════════════════════════

def _compute_metrics(actual: np.ndarray, pred: np.ndarray) -> dict[str, Any]:
    mask = ~(np.isnan(actual) | np.isnan(pred))
    a, p = actual[mask], pred[mask]
    if len(a) == 0:
        return {"mae": None, "rmse": None, "mape": None}
    mae  = float(np.mean(np.abs(a - p)))
    rmse = float(np.sqrt(np.mean((a - p) ** 2)))
    with np.errstate(divide="ignore", invalid="ignore"):
        mape_arr = np.abs((a - p) / a)
        mape = float(np.mean(mape_arr[np.isfinite(mape_arr)])) * 100
    return {"mae": round(mae, 2), "rmse": round(rmse, 2), "mape": round(mape, 1)}


# ══════════════════════════════════════════════════════════════════════════════
# Model utilities
# ══════════════════════════════════════════════════════════════════════════════

def _split(ts: pd.Series) -> tuple[pd.Series, pd.Series]:
    n = len(ts)
    if n < 4:
        raise ValueError(
            f"Series has only {n} point(s) — need at least 4 to run any model. "
            "Try daily aggregation or scrape more posts."
        )
    # Keep at least 3 points for training; test gets the rest (min 1, max 20%)
    max_test  = n - 3
    test_size = max(1, min(int(n * 0.2), max_test))
    return ts.iloc[:-test_size], ts.iloc[-test_size:]


def _future_index(ts: pd.Series, horizon: int, freq: str) -> pd.DatetimeIndex:
    step = pd.Timedelta(days=1) if freq == "D" else pd.Timedelta(weeks=1)
    return pd.date_range(ts.index[-1] + step, periods=horizon, freq=freq)


# ══════════════════════════════════════════════════════════════════════════════
# Models
# ══════════════════════════════════════════════════════════════════════════════

def run_naive_model(ts: pd.Series, horizon: int, freq: str) -> dict[str, Any]:
    train, test = _split(ts)
    seasonal_k  = 7 if freq == "D" else 4
    last_season = train.dropna().values[-seasonal_k:] if len(train) >= seasonal_k else train.dropna().values

    def _tile(length: int) -> np.ndarray:
        src = last_season if len(last_season) > 0 else np.array([float(train.dropna().mean() or 0)])
        t   = np.tile(src, math.ceil(length / len(src)))
        return t[:length]

    test_pred   = pd.Series(_tile(len(test)), index=test.index)
    fut_idx     = _future_index(ts, horizon, freq)
    future_pred = pd.Series(_tile(horizon), index=fut_idx)
    std         = float(train.dropna().std(ddof=1)) if len(train.dropna()) > 1 else float(train.dropna().mean()) * 0.15
    return {
        "model_id": "naive", "model_name": "Seasonal Naive Baseline",
        "train": train, "test": test, "test_pred": test_pred,
        "future_pred": future_pred,
        "future_lower": future_pred - 1.96 * std,
        "future_upper": future_pred + 1.96 * std,
        "metrics": _compute_metrics(test.values, test_pred.values),
    }


def run_arima_model(ts: pd.Series, horizon: int, freq: str) -> dict[str, Any]:
    if not STATSMODELS_AVAILABLE:
        raise RuntimeError("statsmodels not installed. Run: pip install statsmodels")
    clean = ts.dropna()
    if len(clean) < 6:
        raise ValueError(f"ARIMA needs at least 6 non-null observations; got {len(clean)}.")
    train, test = _split(clean)
    fit   = ARIMA(train, order=(1, 1, 1)).fit()
    total = len(test) + horizon
    fc    = fit.get_forecast(steps=total)
    mean  = fc.predicted_mean.values
    ci    = fc.conf_int(alpha=0.05).values
    fut_idx = _future_index(ts, horizon, freq)
    return {
        "model_id": "arima", "model_name": "ARIMA (1,1,1)",
        "train": train, "test": test,
        "test_pred":    pd.Series(mean[:len(test)],                  index=test.index),
        "future_pred":  pd.Series(mean[len(test):len(test)+horizon], index=fut_idx),
        "future_lower": pd.Series(ci[len(test):len(test)+horizon, 0], index=fut_idx),
        "future_upper": pd.Series(ci[len(test):len(test)+horizon, 1], index=fut_idx),
        "metrics": _compute_metrics(test.values, mean[:len(test)]),
    }


def run_sarima_model(ts: pd.Series, horizon: int, freq: str) -> dict[str, Any]:
    if not STATSMODELS_AVAILABLE:
        raise RuntimeError("statsmodels not installed.")
    clean = ts.dropna()
    s     = 7 if freq == "D" else 4
    if len(clean) < s + 4:
        raise ValueError(
            f"SARIMA with s={s} needs at least {s + 4} observations; got {len(clean)}."
        )
    train, test = _split(clean)
    fit   = SARIMAX(
        train, order=(1, 1, 1), seasonal_order=(1, 0, 1, s),
        enforce_stationarity=False, enforce_invertibility=False,
    ).fit(disp=False)
    total = len(test) + horizon
    fc    = fit.get_forecast(steps=total)
    mean  = fc.predicted_mean.values
    ci    = fc.conf_int(alpha=0.05).values
    fut_idx = _future_index(ts, horizon, freq)
    return {
        "model_id": "sarima", "model_name": f"SARIMA (1,1,1)×(1,0,1)[{s}]",
        "train": train, "test": test,
        "test_pred":    pd.Series(mean[:len(test)],                   index=test.index),
        "future_pred":  pd.Series(mean[len(test):len(test)+horizon],  index=fut_idx),
        "future_lower": pd.Series(ci[len(test):len(test)+horizon, 0], index=fut_idx),
        "future_upper": pd.Series(ci[len(test):len(test)+horizon, 1], index=fut_idx),
        "metrics": _compute_metrics(test.values, mean[:len(test)]),
    }


def run_prophet_model(ts: pd.Series, horizon: int, freq: str) -> dict[str, Any]:
    if not PROPHET_AVAILABLE:
        raise RuntimeError("prophet not installed. Run: pip install prophet")
    train, test = _split(ts.dropna())
    df_train    = pd.DataFrame({"ds": train.index, "y": train.values})
    m = Prophet(weekly_seasonality=True, daily_seasonality=(freq == "D"), interval_width=0.95)
    m.fit(df_train)
    future  = m.make_future_dataframe(periods=len(test) + horizon, freq=freq)
    fc      = m.predict(future).set_index("ds")
    fut_idx = _future_index(ts, horizon, freq)

    def _align(idx: pd.DatetimeIndex, col: str) -> pd.Series:
        vals = [fc.at[d, col] if d in fc.index else np.nan for d in idx]
        return pd.Series(vals, index=idx)

    return {
        "model_id": "prophet", "model_name": "Prophet",
        "train": train, "test": test,
        "test_pred":    _align(test.index, "yhat"),
        "future_pred":  _align(fut_idx, "yhat"),
        "future_lower": _align(fut_idx, "yhat_lower"),
        "future_upper": _align(fut_idx, "yhat_upper"),
        "metrics": _compute_metrics(test.values, _align(test.index, "yhat").values),
    }


_MODEL_FNS: dict[str, Any] = {
    "naive":   run_naive_model,
    "arima":   run_arima_model,
    "sarima":  run_sarima_model,
    "prophet": run_prophet_model,
}


def run_model(model_id: str, ts: pd.Series, horizon: int, freq: str) -> dict[str, Any]:
    fn = _MODEL_FNS.get(model_id)
    if fn is None:
        raise ValueError(f"Unknown model id: {model_id!r}")
    return fn(ts, horizon, freq)


# ══════════════════════════════════════════════════════════════════════════════
# Plotly charts (frontend rendering)
# ══════════════════════════════════════════════════════════════════════════════

_PLY_LAYOUT: dict[str, Any] = dict(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(232,240,252,0.3)",
    font=dict(family="DM Sans,system-ui,sans-serif", size=12, color="#1a2d4a"),
    margin=dict(t=46, r=16, b=52, l=68),
    legend=dict(orientation="h", y=-0.22, x=0),
)


def _result_to_plotly(result: dict, metric_label: str) -> str:
    train = result["train"]
    test  = result["test"]
    tp    = result["test_pred"]
    fp    = result["future_pred"]
    fl    = result.get("future_lower")
    fu    = result.get("future_upper")

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=train.index.astype(str).tolist(), y=train.round(2).tolist(),
        name="Train", mode="lines", line=dict(color=_BLUE, width=1.5),
    ))
    fig.add_trace(go.Scatter(
        x=test.index.astype(str).tolist(), y=test.round(2).tolist(),
        name="Test (actual)", mode="lines+markers",
        line=dict(color=_BLUE, width=1.5, dash="dot"), marker=dict(size=5),
    ))
    fig.add_trace(go.Scatter(
        x=tp.index.astype(str).tolist(), y=tp.round(2).tolist(),
        name="Test (predicted)", mode="lines",
        line=dict(color=_ORANGE, width=1.5, dash="dash"),
    ))
    if fl is not None and fu is not None:
        x_band = fp.index.astype(str).tolist()
        fig.add_trace(go.Scatter(
            x=x_band + x_band[::-1],
            y=fu.round(2).tolist() + fl.round(2).tolist()[::-1],
            fill="toself", fillcolor="rgba(245,197,24,0.13)",
            line=dict(color="rgba(0,0,0,0)"), name="95% CI",
        ))
    fig.add_trace(go.Scatter(
        x=fp.index.astype(str).tolist(), y=fp.round(2).tolist(),
        name="Forecast", mode="lines", line=dict(color=_YELLOW, width=2.5),
    ))
    if len(test):
        fig.add_vline(
            x=str(test.index[0].date()), line_color=_RED,
            line_dash="dot", line_width=1.5,
            annotation_text="split", annotation_position="top right",
            annotation_font_size=9,
        )
    fig.update_layout(
        **_PLY_LAYOUT,
        title=dict(text=f"{result['model_name']} — {metric_label} Forecast", font=dict(size=13)),
        xaxis=dict(title="Date", gridcolor="rgba(0,0,0,0.05)", linecolor="rgba(0,0,0,0.1)"),
        yaxis=dict(title=metric_label, gridcolor="rgba(0,0,0,0.05)", linecolor="rgba(0,0,0,0.1)"),
    )
    return fig.to_json()


def _posts_to_plotly(raw_df: pd.DataFrame, ts: pd.Series, metric: str, metric_label: str) -> str:
    """
    Historical chart showing every individual post as a scatter dot PLUS
    the aggregated (daily/weekly) line overlaid. This always shows all raw posts.
    """
    fig = go.Figure()

    # Aggregated line (what the model actually trains on)
    ts_clean = ts.dropna()
    if not ts_clean.empty:
        fig.add_trace(go.Scatter(
            x=ts_clean.index.astype(str).tolist(),
            y=ts_clean.round(2).tolist(),
            mode="lines",
            name="Aggregated mean",
            line=dict(color=_BLUE, width=2, dash="dot"),
            opacity=0.7,
        ))

    # Individual posts as scatter dots
    fig.add_trace(go.Scatter(
        x=raw_df["posted_at"].tolist(),
        y=raw_df[metric].round(2).tolist(),
        mode="markers",
        name="Individual posts",
        marker=dict(size=7, color=_YELLOW, line=dict(width=1, color=_DARK)),
        hovertemplate="%{x}<br>" + metric_label + ": %{y}<extra></extra>",
    ))

    fig.update_layout(
        **_PLY_LAYOUT,
        title=dict(
            text=f"Historical {metric_label} — {len(raw_df)} posts ({ts_clean.shape[0]} unique periods)",
            font=dict(size=13),
        ),
        xaxis=dict(title="Date/Time", gridcolor="rgba(0,0,0,0.05)"),
        yaxis=dict(title=metric_label, gridcolor="rgba(0,0,0,0.05)"),
    )
    return fig.to_json()


# ══════════════════════════════════════════════════════════════════════════════
# Matplotlib helpers for PDF (thread-safe OO API)
# ══════════════════════════════════════════════════════════════════════════════

def _fig_to_bytes(fig: Figure) -> bytes:
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    buf.seek(0)
    return buf.read()


def _ts_to_mpl(ts: pd.Series, metric_label: str) -> bytes:
    fig = Figure(figsize=(7, 2.5))
    ax  = fig.add_subplot(111)
    ax.plot(ts.index, ts.values, color=_BLUE, lw=1.4)
    ax.set_xlabel("Date", fontsize=7); ax.set_ylabel(metric_label, fontsize=7)
    ax.set_title(f"Historical {metric_label}", fontsize=9, pad=4)
    ax.tick_params(labelsize=6); ax.grid(True, alpha=0.2)
    fig.autofmt_xdate(rotation=25, ha="right")
    fig.tight_layout()
    return _fig_to_bytes(fig)


def _result_to_mpl(result: dict, metric_label: str) -> bytes:
    fig = Figure(figsize=(7, 2.8))
    ax  = fig.add_subplot(111)
    train = result["train"]; test = result["test"]
    tp = result["test_pred"]; fp = result["future_pred"]
    fl = result.get("future_lower"); fu = result.get("future_upper")

    ax.plot(train.index, train.values, color=_BLUE,   lw=1.4, label="Train")
    ax.plot(test.index,  test.values,  color=_BLUE,   lw=1.4, ls="--", label="Test actual")
    ax.plot(tp.index,    tp.values,    color=_ORANGE,  lw=1.3, ls=":",  label="Test pred")
    ax.plot(fp.index,    fp.values,    color=_YELLOW,  lw=2.0, label="Forecast")
    if fl is not None and fu is not None:
        ax.fill_between(fp.index, fl.values, fu.values, color=_YELLOW, alpha=0.18, label="95% CI")
    if len(test):
        ax.axvline(test.index[0], color=_RED, lw=1, ls=":", label="Split")
    ax.set_xlabel("Date", fontsize=7); ax.set_ylabel(metric_label, fontsize=7)
    ax.set_title(result["model_name"], fontsize=9, pad=4)
    ax.legend(fontsize=6, ncol=3); ax.tick_params(labelsize=6); ax.grid(True, alpha=0.18)
    fig.autofmt_xdate(rotation=25, ha="right")
    fig.tight_layout()
    return _fig_to_bytes(fig)


# ══════════════════════════════════════════════════════════════════════════════
# PDF generation
# ══════════════════════════════════════════════════════════════════════════════

def generate_forecast_report_pdf(
    name: str,
    metric: str,
    freq: str,
    ts_summary: dict,
    ts: pd.Series,
    results: list[dict],
    llm_summary: str,
) -> tuple[str, Path]:
    if not REPORTLAB_AVAILABLE:
        raise RuntimeError("reportlab not installed. Run: pip install reportlab")

    import datetime as _dt

    report_id = uuid.uuid4().hex[:10]
    pdf_path  = Path(tempfile.mkdtemp(prefix="ig_fc_")) / f"forecast_{report_id}.pdf"
    freq_lbl  = "Daily" if freq == "D" else "Weekly"

    styles = getSampleStyleSheet()
    TITLE = ParagraphStyle("fc_title", parent=styles["Title"],   fontSize=16, spaceAfter=4)
    H1    = ParagraphStyle("fc_h1",   parent=styles["Heading1"], fontSize=12, spaceBefore=10, spaceAfter=4)
    H2    = ParagraphStyle("fc_h2",   parent=styles["Heading2"], fontSize=10, spaceBefore=8,  spaceAfter=3)
    BODY  = ParagraphStyle("fc_body", parent=styles["Normal"],   fontSize=9,  leading=13)
    SMALL = ParagraphStyle("fc_sm",   parent=styles["Normal"],   fontSize=8,
                           textColor=rl_colors.HexColor("#5c7291"))

    def _tbl(data: list, col_widths: list) -> RLTable:
        t = RLTable(data, colWidths=col_widths)
        t.setStyle(TableStyle([
            ("BACKGROUND",   (0, 0), (-1, 0), rl_colors.HexColor(_DARK)),
            ("TEXTCOLOR",    (0, 0), (-1, 0), rl_colors.white),
            ("FONTSIZE",     (0, 0), (-1, -1), 8),
            ("GRID",         (0, 0), (-1, -1), 0.4, rl_colors.HexColor("#d4e0f5")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [rl_colors.white, rl_colors.HexColor("#f0f4fc")]),
        ]))
        return t

    doc   = SimpleDocTemplate(
        str(pdf_path), pagesize=A4,
        leftMargin=2*cm, rightMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm,
    )
    story: list = []

    # ── Header ────────────────────────────────────────────────────────────────
    story += [
        Paragraph("Instagram Engagement — Forecast Report", TITLE),
        Paragraph(
            f"Dataset: <b>{name}</b> &nbsp;|&nbsp; Metric: <b>{metric}</b> "
            f"&nbsp;|&nbsp; Aggregation: <b>{freq_lbl}</b> "
            f"&nbsp;|&nbsp; Generated: {_dt.date.today()}", SMALL,
        ),
        HRFlowable(width="100%", thickness=1,
                   color=rl_colors.HexColor("#d4e0f5"), spaceAfter=8),
        Paragraph("1. Overview", H1),
    ]

    ov_rows = [
        ["Parameter", "Value"],
        ["Observations",     str(ts_summary["length"])],
        ["Date range",       f"{ts_summary['start']} → {ts_summary['end']}"],
        ["Mean",             str(ts_summary["mean"])],
        ["Std deviation",    str(ts_summary["std"])],
        ["Missing (filled)", f"{ts_summary['missing_pct']:.1f}%"],
    ]
    story += [_tbl(ov_rows, [5*cm, 9*cm]), Spacer(1, 6)]
    if ts_summary.get("warning"):
        story += [Paragraph(f"⚠ {ts_summary['warning']}", SMALL), Spacer(1, 4)]

    # ── Historical series ─────────────────────────────────────────────────────
    story += [
        Paragraph("2. Historical Series", H1),
        RLImage(BytesIO(_ts_to_mpl(ts, metric)), width=16*cm, height=5*cm),
        Spacer(1, 8),
    ]

    # ── Forecast results ──────────────────────────────────────────────────────
    story.append(Paragraph("3. Forecast Results", H1))
    for i, res in enumerate(results, 1):
        m = res["metrics"]
        story += [
            Paragraph(f"3.{i}  {res['model_name']}", H2),
            _tbl(
                [["MAE", "RMSE", "MAPE"],
                 [str(m.get("mae", "—")), str(m.get("rmse", "—")),
                  f"{m.get('mape', '—')}%" if m.get("mape") is not None else "—"]],
                [3.5*cm, 3.5*cm, 3.5*cm],
            ),
            Spacer(1, 5),
            RLImage(BytesIO(_result_to_mpl(res, metric)), width=16*cm, height=5.5*cm),
            Spacer(1, 10),
        ]

    # ── Comparison table ──────────────────────────────────────────────────────
    if len(results) > 1:
        story.append(Paragraph("4. Model Comparison", H1))
        cmp = [["Model", "MAE", "RMSE", "MAPE"]]
        for res in results:
            m = res["metrics"]
            cmp.append([
                res["model_name"],
                str(m.get("mae", "—")),
                str(m.get("rmse", "—")),
                f"{m.get('mape', '—')}%" if m.get("mape") is not None else "—",
            ])
        story += [_tbl(cmp, [6*cm, 3*cm, 3*cm, 3*cm]), Spacer(1, 8)]

    # ── LLM summary ───────────────────────────────────────────────────────────
    story.append(Paragraph("5. Analysis Summary", H1))
    for para in llm_summary.replace("**", "").split("\n\n"):
        if para.strip():
            story += [Paragraph(para.strip(), BODY), Spacer(1, 4)]

    # ── Limitations ───────────────────────────────────────────────────────────
    story += [
        Paragraph("6. Limitations & Notes", H1),
        Paragraph(
            "• All models rely solely on historical patterns; algorithm changes, "
            "campaigns, or viral events are not modelled.<br/>"
            "• Confidence intervals assume well-specified residuals — verify before "
            "acting on predictions.<br/>"
            "• Series with fewer than 30 observations provide highly unreliable forecasts.<br/>"
            "• Engagement metrics can be structurally non-stationary across "
            "platform updates.", BODY,
        ),
    ]

    doc.build(story)
    _REPORTS[report_id] = pdf_path
    return report_id, pdf_path


# ══════════════════════════════════════════════════════════════════════════════
# DB helper
# ══════════════════════════════════════════════════════════════════════════════

def _load_df(db: Session, name: str) -> pd.DataFrame:
    table = transformed_table_name(name)
    if not _table_exists_any(db, table):
        raise ValueError(f"Table '{table}' not found")
    rows = db.execute(text(f'SELECT * FROM "{table}"')).mappings().all()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])
    if "posted_at" in df.columns:
        df["posted_at"] = pd.to_datetime(df["posted_at"], utc=True)
    return df


# ══════════════════════════════════════════════════════════════════════════════
# Request schemas
# ══════════════════════════════════════════════════════════════════════════════

class PrepareRequest(BaseModel):
    metric: str = "weighted_engagement"
    freq:   str = "auto"

class RecommendRequest(BaseModel):
    metric: str = "weighted_engagement"
    freq:   str = "auto"

class RunRequest(BaseModel):
    metric:    str       = "weighted_engagement"
    freq:      str       = "auto"
    model_ids: list[str] = ["naive"]
    horizon:   int       = 8


# ══════════════════════════════════════════════════════════════════════════════
# Endpoints
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/{name}/prepare")
def prepare(
    name: str, payload: PrepareRequest,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    try:
        df = _load_df(db, name)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    if df.empty:
        raise HTTPException(422, "Table is empty")
    try:
        prep = prepare_engagement_series(df, payload.metric, payload.freq)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    ts      = prep["ts"]
    raw_df  = prep["raw_df"]
    metric_label = payload.metric.replace("_", " ").title()
    return {
        "ts_summary":    prep["ts_summary"],
        "resolved_freq": prep["ts_summary"]["freq"],
        "chart": _posts_to_plotly(raw_df, ts, payload.metric, metric_label),
    }


@router.post("/{name}/recommend")
def recommend(
    name: str, payload: RecommendRequest,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    try:
        df = _load_df(db, name)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    if df.empty:
        raise HTTPException(422, "Table is empty")
    try:
        prep = prepare_engagement_series(df, payload.metric, payload.freq)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {
        "recommendations": recommend_models_with_llm(prep["ts_summary"]),
        "ts_summary":      prep["ts_summary"],
    }


@router.post("/{name}/run")
def run_forecast(
    name: str, payload: RunRequest,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    try:
        df = _load_df(db, name)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    if df.empty:
        raise HTTPException(422, "Table is empty")
    try:
        prep = prepare_engagement_series(df, payload.metric, payload.freq)
    except ValueError as exc:
        raise HTTPException(422, str(exc))

    ts          = prep["ts"]
    ts_summary  = prep["ts_summary"]
    resolved_freq = ts_summary["freq"]          # always "D" or "W", never "auto"
    metric_lbl  = payload.metric.replace("_", " ").title()
    results: list[dict] = []
    errors:  list[dict] = []

    for mid in payload.model_ids:
        try:
            results.append(run_model(mid, ts, payload.horizon, resolved_freq))
        except Exception as exc:
            errors.append({"model_id": mid, "error": str(exc)})

    if not results:
        raise HTTPException(422, "All selected models failed: " + "; ".join(e["error"] for e in errors))

    # LLM summary using best-RMSE model
    best  = min(results, key=lambda r: r["metrics"].get("rmse") or float("inf"))
    trend = "upward" if float(best["future_pred"].mean()) > float(best["train"].mean()) else "downward"
    llm_summary = summarize_forecast_with_llm({
        "model_name": best["model_name"],
        "metric":     payload.metric,
        "freq":       resolved_freq,
        "n_points":   ts_summary["length"],
        "horizon":    payload.horizon,
        "trend":      trend,
        **best["metrics"],
    })

    # Serialise results
    out: list[dict] = []
    for res in results:
        out.append({
            "model_id":   res["model_id"],
            "model_name": res["model_name"],
            "metrics":    res["metrics"],
            "chart":      _result_to_plotly(res, metric_lbl),
        })

    # PDF (non-fatal if it fails)
    report_id = None
    try:
        report_id, _ = generate_forecast_report_pdf(
            name=name, metric=payload.metric, freq=resolved_freq,
            ts_summary=ts_summary, ts=ts,
            results=results, llm_summary=llm_summary,
        )
    except Exception:
        pass

    return {
        "results":      out,
        "summary_text": llm_summary,
        "report_id":    report_id,
        "ts_summary":   ts_summary,
        "errors":       errors,
    }


@router.get("/report/{report_id}")
def download_report(report_id: str) -> FileResponse:
    path = _REPORTS.get(report_id)
    if not path or not path.exists():
        raise HTTPException(404, "Report not found — the server may have restarted.")
    return FileResponse(
        path=str(path),
        media_type="application/pdf",
        filename=f"ig_forecast_{report_id}.pdf",
    )
