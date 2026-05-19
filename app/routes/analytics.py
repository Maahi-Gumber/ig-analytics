"""Analytics endpoints – content performance, posting strategy, trend views.

All computation is done in Python/Pandas; Plotly figures are serialised as JSON
and rendered client-side by Plotly.js.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from typing import Annotated, Any

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.handle_storage import _table_exists_any, transformed_table_name

router = APIRouter(prefix="/analytics", tags=["analytics"])

# ── Consistent Plotly theme ────────────────────────────────────────────────────

_COLORS = ["#1e5bb8", "#f5c518", "#3d7dd9", "#e6a800", "#0d2b5e", "#16a34a", "#dc2626"]

_LAYOUT_BASE: dict[str, Any] = dict(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(232,240,252,0.3)",
    font=dict(family="DM Sans,system-ui,sans-serif", size=12, color="#1a2d4a"),
    colorway=_COLORS,
    margin=dict(t=46, r=16, b=52, l=68),
    legend=dict(orientation="h", y=-0.22, x=0),
)


def _apply_layout(fig: go.Figure, title: str = "") -> go.Figure:
    fig.update_layout(**_LAYOUT_BASE)
    if title:
        fig.update_layout(title=dict(text=title, font=dict(size=14)))
    fig.update_xaxes(gridcolor="rgba(0,0,0,0.05)", linecolor="rgba(0,0,0,0.1)")
    fig.update_yaxes(gridcolor="rgba(0,0,0,0.05)", linecolor="rgba(0,0,0,0.1)")
    return fig


def _fig_json(fig: go.Figure) -> str:
    return fig.to_json()


# ── LLM helper ────────────────────────────────────────────────────────────────

def _call_claude(prompt: str) -> str:
    """
    Plug in your LLM API here. Returns "__stub__" until you do.

    Anthropic example:
        import anthropic, os
        client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
        msg = client.messages.create(
            model="claude-3-haiku-20240307", max_tokens=150,
            messages=[{"role": "user", "content": prompt}],
        )
        return msg.content[0].text.strip()

    OpenAI example:
        from openai import OpenAI
        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
        resp = client.chat.completions.create(
            model="gpt-4o-mini", max_tokens=150,
            messages=[{"role": "user", "content": prompt}],
        )
        return resp.choices[0].message.content.strip()
    """
    return "__stub__"


def _build_explain_prompt(chart_id: str, ctx: dict[str, Any]) -> str:
    """Return a concise prompt that asks Claude for a 2-3 sentence chart explanation."""
    base = (
        "You are an Instagram analytics assistant. "
        "Explain the following chart in exactly 2-3 plain-English sentences. "
        "Be specific using the numbers provided. Do NOT use markdown. "
        "Focus on what the visual shows and what it implies for the account owner.\n\n"
    )
    snippets: dict[str, str] = {
        "format_comparison": (
            f"Chart: bar chart of median {ctx['metric_label']} by content type.\n"
            f"Data: best type={ctx['best_type']} (median {ctx['best_median']}), "
            f"worst type={ctx['worst_type']} (median {ctx['worst_median']}), "
            f"{ctx['n_types']} types total."
        ),
        "hit_rate": (
            f"Chart: bar chart of '% posts above 75th-percentile threshold' by content type.\n"
            f"Data: threshold={ctx['threshold']}, best type={ctx['best_type']} "
            f"({ctx['best_rate']}% of its posts are hits), metric={ctx['metric_label']}."
        ),
        "cadence": (
            f"Chart: dual-axis chart — bars=posts per week (left axis), "
            f"line=mean {ctx['metric_label']} per week (right axis).\n"
            f"Data: avg {ctx['mean_posts_per_week']} posts/week, "
            f"consistency index σ={ctx['consistency_index']}, "
            f"engagement trend={ctx['trend']} "
            f"({ctx['first_eng']} at start → {ctx['last_eng']} recently)."
        ),
        "heatmap": (
            f"Chart: heatmap of avg {ctx['metric_label']} by day-of-week × hour-of-day (UTC).\n"
            f"Data: hottest cell={ctx['best_day']} at {ctx['best_hour']:02d}:00 UTC "
            f"(avg {ctx['best_val']})."
        ),
        "by_day": (
            f"Chart: bar chart of avg {ctx['metric_label']} by day of week.\n"
            f"Data: best day={ctx['best_day']} (avg {ctx['best_val']}), "
            f"worst day={ctx['worst_day']} (avg {ctx['worst_val']})."
        ),
        "by_hour": (
            f"Chart: bar chart of avg {ctx['metric_label']} by hour of day (UTC).\n"
            f"Data: peak hour={ctx['peak_hour']:02d}:00 UTC (avg {ctx['peak_val']})."
        ),
        "engagement_trend": (
            f"Chart: line chart of {ctx['period_label']}-avg {ctx['metric_label']} "
            f"(dotted) with {ctx['roll_window']}-{ctx['period_label']} rolling average (solid).\n"
            f"Data: trend={ctx['trend_dir']}, "
            f"overall change={ctx['pct_change']:+.1f}% "
            f"({ctx['first_eng']} → {ctx['last_eng']})."
        ),
        "posts_trend": (
            f"Chart: bar chart of posts per {ctx['period_label']}.\n"
            f"Data: avg {ctx['avg_posts']} posts/{ctx['period_label']}, "
            f"recent avg={ctx['recent_posts']}, early avg={ctx['early_posts']}."
        ),
    }
    return base + snippets.get(chart_id, f"Chart id: {chart_id}. Context: {ctx}")


def _stub_explanation(chart_id: str, ctx: dict[str, Any]) -> str:
    """Deterministic fallback when no LLM is configured."""
    if chart_id == "format_comparison":
        return (
            f"Each bar shows the median {ctx['metric_label']} for a content type. "
            f"{ctx['best_type']} leads with a median of {ctx['best_median']}, "
            f"while {ctx['worst_type']} scores lowest at {ctx['worst_median']}. "
            f"Focus on producing more {ctx['best_type']} content to maximise engagement."
        )
    if chart_id == "hit_rate":
        return (
            f"A 'hit' is any post that beats the overall 75th-percentile threshold "
            f"({ctx['threshold']}). Each bar shows what percentage of that content type's "
            f"posts qualify as hits. {ctx['best_type']} has the highest hit rate "
            f"({ctx['best_rate']}%) — it is the most reliably high-performing format."
        )
    if chart_id == "cadence":
        trend_str = {
            "upward":   "Engagement is improving over time — more posts seem to be driving higher reach.",
            "downward": "Engagement is declining — consider refreshing content strategy or posting at better times.",
            "stable":   "Engagement is relatively stable week-on-week.",
        }.get(ctx["trend"], "")
        return (
            f"Blue bars (left axis) show how many posts were published each week; "
            f"the yellow line (right axis) tracks mean {ctx['metric_label']} over the same period. "
            f"Average posting rate is {ctx['mean_posts_per_week']} posts/week "
            f"(consistency σ={ctx['consistency_index']}). {trend_str}"
        )
    if chart_id == "heatmap":
        return (
            f"Colour intensity maps average {ctx['metric_label']} by day of week and hour of day (UTC). "
            f"Darker blue = higher engagement. "
            f"The hottest slot is {ctx['best_day']} at {ctx['best_hour']:02d}:00 UTC "
            f"(avg {ctx['best_val']}). Schedule priority content around this window."
        )
    if chart_id == "by_day":
        ratio = round(ctx["best_val"] / ctx["worst_val"], 1) if ctx["worst_val"] else "N/A"
        return (
            f"Bar height = average {ctx['metric_label']} for posts published on that day of the week. "
            f"{ctx['best_day']} is the strongest day (avg {ctx['best_val']}), "
            f"while {ctx['worst_day']} is the weakest (avg {ctx['worst_val']}). "
            f"Posting on {ctx['best_day']} yields ~{ratio}× more engagement than {ctx['worst_day']}."
        )
    if chart_id == "by_hour":
        return (
            f"Each bar = average {ctx['metric_label']} for posts published in that UTC hour. "
            f"The peak is at {ctx['peak_hour']:02d}:00 UTC (avg {ctx['peak_val']}). "
            f"Publishing during peak hours can meaningfully lift per-post engagement."
        )
    if chart_id == "engagement_trend":
        direction = "risen" if ctx["pct_change"] >= 0 else "fallen"
        return (
            f"The dotted line shows {ctx['period_label']}-average {ctx['metric_label']}; "
            f"the solid yellow line is the {ctx['roll_window']}-{ctx['period_label']} "
            f"rolling average that smooths out noise. "
            f"Engagement has {direction} {abs(ctx['pct_change'])}% from the start of the period "
            f"({ctx['first_eng']} → {ctx['last_eng']}). "
            f"Where the yellow line rises consistently, engagement is genuinely improving."
        )
    if chart_id == "posts_trend":
        if ctx["recent_posts"] > ctx["early_posts"] * 1.2:
            cadence = f"Posting frequency has increased recently ({ctx['recent_posts']} vs {ctx['early_posts']} earlier)."
        elif ctx["recent_posts"] < ctx["early_posts"] * 0.8:
            cadence = f"Posting frequency has decreased recently ({ctx['recent_posts']} vs {ctx['early_posts']} earlier)."
        else:
            cadence = f"Posting frequency is relatively consistent ({ctx['recent_posts']} recent vs {ctx['early_posts']} earlier)."
        return (
            f"Each bar = number of posts published per {ctx['period_label']}. "
            f"Average posting rate is {ctx['avg_posts']} posts/{ctx['period_label']}. "
            f"{cadence}"
        )
    return "No explanation available for this chart."


def _explain_chart(chart_id: str, ctx: dict[str, Any]) -> str:
    prompt = _build_explain_prompt(chart_id, ctx)
    raw    = _call_claude(prompt)
    if raw == "__stub__":
        return _stub_explanation(chart_id, ctx)
    return raw


def _batch_explain(chart_contexts: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Run all chart explanations in parallel threads to minimise latency."""
    if not chart_contexts:
        return {}
    results: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=max(1, min(len(chart_contexts), 8))) as ex:
        futures = {
            ex.submit(_explain_chart, cid, ctx): cid
            for cid, ctx in chart_contexts.items()
        }
        for fut in as_completed(futures):
            cid = futures[fut]
            try:
                results[cid] = fut.result()
            except Exception as exc:
                results[cid] = f"Explanation unavailable ({exc})."
    return results


# ── Data loading helpers ───────────────────────────────────────────────────────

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
    for col in ("likes_count", "comments_count", "views_count", "saves_count", "weighted_engagement"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def _apply_filters(
    df: pd.DataFrame,
    date_from: date | None,
    date_to: date | None,
    content_types: list[str] | None,
) -> pd.DataFrame:
    if df.empty:
        return df
    if "posted_at" in df.columns:
        if date_from:
            df = df[df["posted_at"].dt.date >= date_from]
        if date_to:
            df = df[df["posted_at"].dt.date <= date_to]
    if content_types and "content_type" in df.columns:
        df = df[df["content_type"].isin(content_types)]
    return df.copy()


def _best_metric(df: pd.DataFrame, requested: str) -> str:
    for c in (requested, "weighted_engagement", "likes_count", "comments_count"):
        if c in df.columns:
            return c
    nums = df.select_dtypes("number").columns.tolist()
    return nums[0] if nums else requested


def _safe_val(v: Any) -> Any:
    """Normalise a value for JSON serialisation."""
    if isinstance(v, float):
        return round(v, 2)
    if hasattr(v, "isoformat"):
        return str(v)
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def _df_to_table(df: pd.DataFrame) -> dict[str, Any]:
    return {
        "headers": list(df.columns),
        "rows": [[_safe_val(v) for v in row] for _, row in df.iterrows()],
    }


def _posts_table(df: pd.DataFrame, metric: str) -> dict[str, Any]:
    cols = ["posted_at", "content_type", metric]
    if "caption" in df.columns:
        cols.append("caption")
    sub = df[[c for c in cols if c in df.columns]].copy()
    if "posted_at" in sub.columns:
        sub["posted_at"] = sub["posted_at"].dt.strftime("%Y-%m-%d")
    if "caption" in sub.columns:
        sub["caption"] = sub["caption"].fillna("").str.slice(0, 90)
    if metric in sub.columns:
        sub[metric] = sub[metric].round(2)
    return _df_to_table(sub)


# ── Request schemas ────────────────────────────────────────────────────────────

class AnalyticsRequest(BaseModel):
    metric: str = "weighted_engagement"
    date_from: date | None = None
    date_to: date | None = None
    content_types: list[str] | None = None


class TrendRequest(AnalyticsRequest):
    event_date: date | None = None
    granularity: str = "weekly"


# ── 1. Content Performance Deep-Dive ──────────────────────────────────────────

@router.post("/{name}/content-performance")
def content_performance(
    name: str,
    payload: AnalyticsRequest,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    try:
        df_all = _load_df(db, name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if df_all.empty:
        raise HTTPException(status_code=422, detail="Table is empty")

    df = _apply_filters(df_all, payload.date_from, payload.date_to, payload.content_types)
    if df.empty:
        raise HTTPException(status_code=422, detail="No rows match the current filters")

    metric = _best_metric(df, payload.metric)
    metric_label = metric.replace("_", " ").title()
    df_valid = df.dropna(subset=[metric])

    df_sorted = df_valid.sort_values(metric, ascending=False)
    top10 = _posts_table(df_sorted.head(10), metric)
    bottom10 = _posts_table(df_sorted.tail(10), metric)

    threshold = float(df_valid[metric].quantile(0.75)) if not df_valid.empty else 0.0
    fig_format = go.Figure()
    fig_hits = go.Figure()
    format_table: dict[str, Any] = {"headers": [], "rows": []}
    hit_table: dict[str, Any] = {"headers": [], "rows": []}

    if "content_type" in df.columns and not df_valid.empty:
        grp_agg = df_valid.groupby("content_type")[metric].agg(
            Count="count", Mean="mean", Median="median",
        )
        grp_p75 = df_valid.groupby("content_type")[metric].quantile(0.75).rename("P75")
        grp_p90 = df_valid.groupby("content_type")[metric].quantile(0.90).rename("P90")
        grp = pd.concat([grp_agg, grp_p75, grp_p90], axis=1).reset_index().round(2)
        grp.rename(columns={"content_type": "Type"}, inplace=True)
        format_table = _df_to_table(grp)

        fig_format = px.bar(
            grp, x="Type", y="Median", color="Type",
            color_discrete_sequence=_COLORS,
            labels={"Type": "Content Type", "Median": f"Median {metric_label}"},
        )
        fig_format.update_traces(
            texttemplate="%{y:.0f}",
            textposition="outside",
            hovertemplate="%{x}<br>Median: %{y:.0f}<extra></extra>",
        )
        _apply_layout(fig_format, f"Median {metric_label} by Content Type")
        fig_format.update_layout(showlegend=False, uniformtext=dict(mode="hide", minsize=9))

        hit_series = (
            df_valid.groupby("content_type")[metric]
            .apply(lambda x: round(float((x >= threshold).mean() * 100), 1))
        )
        hit = hit_series.reset_index()
        hit.columns = ["Type", "Hit Rate (%)"]
        hit_table = _df_to_table(hit)

        fig_hits = px.bar(
            hit, x="Type", y="Hit Rate (%)", color="Type",
            color_discrete_sequence=_COLORS,
            labels={"Type": "Content Type"},
        )
        fig_hits.update_traces(
            texttemplate="%{y:.1f}%",
            textposition="outside",
            hovertemplate="%{x}<br>Hit rate: %{y:.1f}%<extra></extra>",
        )
        _apply_layout(fig_hits, "% Posts Above 75th-Percentile Threshold")
        fig_hits.update_layout(showlegend=False, uniformtext=dict(mode="hide", minsize=9))

    # ── Explanations ──────────────────────────────────────────────────────────
    explain_ctx: dict[str, dict[str, Any]] = {}
    if "content_type" in df.columns and not df_valid.empty and not grp.empty:
        best_row  = grp.loc[grp["Median"].idxmax()]
        worst_row = grp.loc[grp["Median"].idxmin()]
        best_hit  = hit.loc[hit["Hit Rate (%)"].idxmax()]
        explain_ctx["format_comparison"] = {
            "metric_label": metric_label,
            "best_type":    str(best_row["Type"]),
            "best_median":  float(best_row["Median"]),
            "worst_type":   str(worst_row["Type"]),
            "worst_median": float(worst_row["Median"]),
            "n_types":      len(grp),
        }
        explain_ctx["hit_rate"] = {
            "threshold":    round(threshold, 2),
            "metric_label": metric_label,
            "best_type":    str(best_hit["Type"]),
            "best_rate":    float(best_hit["Hit Rate (%)"]),
        }
    explanations = _batch_explain(explain_ctx)

    return {
        "metric": metric,
        "charts": {
            "format_comparison": _fig_json(fig_format),
            "hit_rate": _fig_json(fig_hits),
        },
        "tables": {
            "top10": top10,
            "bottom10": bottom10,
            "format_stats": format_table,
            "hit_rate": hit_table,
        },
        "kpis": {
            "total_posts": len(df),
            "threshold_75th": round(threshold, 2),
        },
        "explanations": explanations,
    }


# ── 2. Posting Strategy & Cadence ─────────────────────────────────────────────

@router.post("/{name}/posting-strategy")
def posting_strategy(
    name: str,
    payload: AnalyticsRequest,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    try:
        df_all = _load_df(db, name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if df_all.empty or "posted_at" not in df_all.columns:
        raise HTTPException(status_code=422, detail="Table is empty or missing posted_at")

    df = _apply_filters(df_all, payload.date_from, payload.date_to, payload.content_types)
    df = df.dropna(subset=["posted_at"]).copy()
    if df.empty:
        raise HTTPException(status_code=422, detail="No rows match the current filters")

    metric = _best_metric(df, payload.metric)
    metric_label = metric.replace("_", " ").title()

    local = df["posted_at"].dt.tz_localize(None)
    df["_date"] = local.dt.normalize()
    dow = local.dt.dayofweek
    df["_week"] = df["_date"] - pd.to_timedelta(dow, unit="d")
    df["_dow"] = dow
    df["_day_name"] = local.dt.day_name()
    df["_hour"] = local.dt.hour

    weekly = (
        df.groupby("_week")
        .agg(posts=("posted_at", "count"), mean_eng=(metric, "mean"))
        .reset_index()
        .sort_values("_week")
    )
    weekly["_week_str"] = weekly["_week"].dt.strftime("%Y-%m-%d")
    consistency_index = round(float(weekly["posts"].std(ddof=1)), 2) if len(weekly) > 1 else 0.0

    # Cadence: dual-axis bar + line chart
    fig_cadence = go.Figure()
    fig_cadence.add_trace(go.Bar(
        x=weekly["_week_str"], y=weekly["posts"],
        name="Posts / week", marker_color=_COLORS[0], opacity=0.55, yaxis="y1",
    ))
    fig_cadence.add_trace(go.Scatter(
        x=weekly["_week_str"], y=weekly["mean_eng"].round(2),
        name=f"Mean {metric_label}",
        mode="lines+markers", marker=dict(size=5, color=_COLORS[1]),
        line=dict(color=_COLORS[1], width=2), yaxis="y2",
    ))
    fig_cadence.update_layout(
        yaxis=dict(title="Posts / week"),
        yaxis2=dict(
            title=f"Mean {metric_label}", overlaying="y", side="right", showgrid=False,
        ),
        barmode="overlay",
    )
    _apply_layout(fig_cadence, "Weekly Post Count & Mean Engagement")

    # Heatmap: day × hour
    hm = df.groupby(["_dow", "_hour"])[metric].mean().reset_index()
    hm_pivot = (
        hm.pivot(index="_dow", columns="_hour", values=metric)
        .reindex(range(7))
        .reindex(columns=range(24))
    )
    fig_heatmap = go.Figure(go.Heatmap(
        z=hm_pivot.values.tolist(),
        x=[f"{h:02d}:00" for h in range(24)],
        y=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        colorscale=[[0, "#e8f0fc"], [0.5, "#3d7dd9"], [1, "#0d2b5e"]],
        hoverongaps=False,
        hovertemplate="Day: %{y}<br>Hour: %{x}<br>Avg: %{z:.1f}<extra></extra>",
    ))
    _apply_layout(fig_heatmap, f"Avg {metric_label} — Day × Hour")
    fig_heatmap.update_layout(margin=dict(t=46, r=16, b=64, l=68))

    # Bar: by day of week
    day_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    day_eng = df.groupby("_day_name")[metric].mean().reindex(day_order).dropna().reset_index()
    day_eng.columns = ["Day", metric]
    fig_day = px.bar(
        day_eng, x="Day", y=metric, color="Day",
        color_discrete_sequence=_COLORS,
        labels={"Day": "", metric: f"Avg {metric_label}"},
        height=260,
    )
    fig_day.update_traces(
        texttemplate="%{y:.0f}",
        textposition="outside",
        hovertemplate="%{x}<br>Avg: %{y:.0f}<extra></extra>",
    )
    _apply_layout(fig_day, f"Avg {metric_label} by Day of Week")
    fig_day.update_layout(
        showlegend=False,
        uniformtext=dict(mode="hide", minsize=8),
        margin=dict(t=40, r=12, b=40, l=54),
    )

    # Bar: by hour of day (no bar labels – 24 bars are too dense; hover shows values)
    hour_eng = df.groupby("_hour")[metric].mean().reset_index()
    hour_eng.columns = ["Hour", metric]
    fig_hour = px.bar(
        hour_eng, x="Hour", y=metric,
        color_discrete_sequence=[_COLORS[0]],
        labels={"Hour": "Hour (UTC)", metric: f"Avg {metric_label}"},
        height=260,
    )
    fig_hour.update_traces(hovertemplate="Hour %{x}:00<br>Avg: %{y:.0f}<extra></extra>")
    _apply_layout(fig_hour, f"Avg {metric_label} by Hour of Day")
    fig_hour.update_layout(
        showlegend=False,
        margin=dict(t=40, r=12, b=40, l=54),
        xaxis=dict(dtick=2, tickmode="linear", tickfont=dict(size=10)),
    )

    # ── Explanations ──────────────────────────────────────────────────────────
    first_eng = float(weekly["mean_eng"].iloc[0])  if len(weekly) else 0.0
    last_eng  = float(weekly["mean_eng"].iloc[-1]) if len(weekly) else 0.0
    trend_dir = (
        "upward"   if last_eng > first_eng * 1.1 else
        "downward" if last_eng < first_eng * 0.9 else
        "stable"
    )

    hm_vals  = hm_pivot.values.astype(float)
    valid_mask = ~np.isnan(hm_vals)
    if valid_mask.any():
        best_flat  = int(np.nanargmax(hm_vals))
        best_ri, best_ci = divmod(best_flat, hm_vals.shape[1])
        best_hm_val = round(float(hm_vals[best_ri, best_ci]), 1)
    else:
        best_ri, best_ci, best_hm_val = 0, 0, 0.0
    best_dow_label = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][best_ri]

    explain_ctx: dict[str, dict[str, Any]] = {}
    if not day_eng.empty:
        best_di  = int(day_eng[metric].idxmax())
        worst_di = int(day_eng[metric].idxmin())
        explain_ctx["by_day"] = {
            "metric_label": metric_label,
            "best_day":  str(day_eng.loc[best_di,  "Day"]),
            "best_val":  round(float(day_eng.loc[best_di,  metric]), 1),
            "worst_day": str(day_eng.loc[worst_di, "Day"]),
            "worst_val": round(float(day_eng.loc[worst_di, metric]), 1),
        }
    if not hour_eng.empty:
        peak_row = hour_eng.loc[hour_eng[metric].idxmax()]
        explain_ctx["by_hour"] = {
            "metric_label": metric_label,
            "peak_hour": int(peak_row["Hour"]),
            "peak_val":  round(float(peak_row[metric]), 1),
        }
    explain_ctx["cadence"] = {
        "metric_label":       metric_label,
        "mean_posts_per_week": round(float(weekly["posts"].mean()), 1) if len(weekly) else 0.0,
        "consistency_index":  consistency_index,
        "trend":              trend_dir,
        "first_eng":          round(first_eng, 1),
        "last_eng":           round(last_eng, 1),
    }
    explain_ctx["heatmap"] = {
        "metric_label": metric_label,
        "best_day":  best_dow_label,
        "best_hour": int(best_ci),
        "best_val":  best_hm_val,
    }
    explanations = _batch_explain(explain_ctx)

    return {
        "metric": metric,
        "charts": {
            "cadence": _fig_json(fig_cadence),
            "heatmap": _fig_json(fig_heatmap),
            "by_day": _fig_json(fig_day),
            "by_hour": _fig_json(fig_hour),
        },
        "kpis": {
            "total_posts": len(df),
            "weeks_covered": int(len(weekly)),
            "consistency_index": consistency_index,
        },
        "explanations": explanations,
    }


# ── 3. Campaign / Trend Views ──────────────────────────────────────────────────

@router.post("/{name}/trend-analytics")
def trend_analytics(
    name: str,
    payload: TrendRequest,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    try:
        df_all = _load_df(db, name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if df_all.empty or "posted_at" not in df_all.columns:
        raise HTTPException(status_code=422, detail="Table is empty or missing posted_at")

    df = _apply_filters(df_all, payload.date_from, payload.date_to, payload.content_types)
    df = df.dropna(subset=["posted_at"]).copy()
    if df.empty:
        raise HTTPException(status_code=422, detail="No rows match the current filters")

    metric = _best_metric(df, payload.metric)
    metric_label = metric.replace("_", " ").title()

    local = df["posted_at"].dt.tz_localize(None)
    df["_date"] = local.dt.normalize()
    dow = local.dt.dayofweek
    df["_week"] = df["_date"] - pd.to_timedelta(dow, unit="d")

    n_days = int((df["_date"].max() - df["_date"].min()).days) if len(df) else 0
    use_weekly = payload.granularity == "weekly" or n_days > 90
    period_col = "_week" if use_weekly else "_date"
    roll_window = 4 if use_weekly else 7
    period_label = "Week" if use_weekly else "Date"
    roll_label = f"{roll_window}-wk rolling avg" if use_weekly else "7-day rolling avg"

    agg = (
        df.groupby(period_col)
        .agg(posts=("posted_at", "count"), mean_eng=(metric, "mean"))
        .reset_index()
        .sort_values(period_col)
    )
    agg["_rolling"] = agg["mean_eng"].rolling(roll_window, min_periods=1).mean()
    agg["_period_str"] = agg[period_col].dt.strftime("%Y-%m-%d")

    # Engagement trend with rolling average
    fig_trend = go.Figure()
    fig_trend.add_trace(go.Scatter(
        x=agg["_period_str"], y=agg["mean_eng"].round(2),
        name=f"{'Weekly' if use_weekly else 'Daily'} avg",
        mode="lines", line=dict(color=_COLORS[0], width=1.5, dash="dot"), opacity=0.6,
    ))
    fig_trend.add_trace(go.Scatter(
        x=agg["_period_str"], y=agg["_rolling"].round(2),
        name=roll_label,
        mode="lines", line=dict(color=_COLORS[1], width=2.5),
        fill="tozeroy", fillcolor="rgba(245,197,24,0.07)",
    ))
    _apply_layout(
        fig_trend,
        f"{metric_label} Trend with {roll_window}-{'wk' if use_weekly else 'day'} Rolling Average",
    )

    # Posts per period
    fig_posts = px.bar(
        agg, x="_period_str", y="posts",
        color_discrete_sequence=[_COLORS[0]],
        labels={"_period_str": period_label, "posts": "Posts"},
    )
    _apply_layout(fig_posts, f"Posts per {period_label}")

    # Before / after event comparison
    ba_table: dict[str, Any] = {"headers": [], "rows": []}
    fig_ba = go.Figure()
    event_kpis: dict[str, Any] = {}

    if payload.event_date:
        ev = pd.Timestamp(payload.event_date, tz="UTC")
        window = pd.Timedelta(days=30)
        df_before = df[(df["posted_at"] >= ev - window) & (df["posted_at"] < ev)]
        df_after  = df[(df["posted_at"] >= ev) & (df["posted_at"] < ev + window)]

        def _window_stats(sub: pd.DataFrame, label: str) -> dict[str, Any]:
            if sub.empty:
                return {"Period": label, "Posts": 0, f"Median {metric_label}": None, "Posts/week": None}
            return {
                "Period": label,
                "Posts": len(sub),
                f"Median {metric_label}": round(float(sub[metric].median()), 2),
                "Posts/week": round(len(sub) / 4.3, 1),
            }

        before_s = _window_stats(df_before, "Before")
        after_s  = _window_stats(df_after,  "After")
        ba_table = _df_to_table(pd.DataFrame([before_s, after_s]))

        for k in [f"Median {metric_label}", "Posts/week"]:
            fig_ba.add_trace(go.Bar(
                name=k,
                x=["Before", "After"],
                y=[before_s.get(k), after_s.get(k)],
                text=[str(before_s.get(k)), str(after_s.get(k))],
                textposition="outside",
            ))
        _apply_layout(fig_ba, f"30-day Window: Before vs After {payload.event_date}")
        fig_ba.update_layout(barmode="group")

        event_kpis = {
            "before_posts": len(df_before),
            "after_posts": len(df_after),
        }

    # ── Explanations ──────────────────────────────────────────────────────────
    tr_first = float(agg["mean_eng"].iloc[0])  if len(agg) else 0.0
    tr_last  = float(agg["mean_eng"].iloc[-1]) if len(agg) else 0.0
    tr_pct   = round((tr_last - tr_first) / tr_first * 100, 1) if tr_first else 0.0
    tr_dir   = "upward" if tr_pct > 5 else "downward" if tr_pct < -5 else "stable"
    avg_posts    = round(float(agg["posts"].mean()), 1)         if len(agg) else 0.0
    recent_posts = round(float(agg["posts"].iloc[-3:].mean()), 1) if len(agg) >= 3 else avg_posts
    early_posts  = round(float(agg["posts"].iloc[:3].mean()),  1) if len(agg) >= 3 else avg_posts

    explain_ctx: dict[str, dict[str, Any]] = {
        "engagement_trend": {
            "metric_label":  metric_label,
            "roll_window":   roll_window,
            "period_label":  period_label.lower(),
            "trend_dir":     tr_dir,
            "pct_change":    tr_pct,
            "first_eng":     round(tr_first, 1),
            "last_eng":      round(tr_last, 1),
        },
        "posts_trend": {
            "period_label": period_label.lower(),
            "avg_posts":    avg_posts,
            "recent_posts": recent_posts,
            "early_posts":  early_posts,
        },
    }
    explanations = _batch_explain(explain_ctx)

    return {
        "metric": metric,
        "granularity": "weekly" if use_weekly else "daily",
        "charts": {
            "engagement_trend": _fig_json(fig_trend),
            "posts_trend": _fig_json(fig_posts),
            "before_after": _fig_json(fig_ba),
        },
        "tables": {
            "before_after": ba_table,
        },
        "kpis": {
            "total_posts": len(df),
            **event_kpis,
        },
        "explanations": explanations,
    }
