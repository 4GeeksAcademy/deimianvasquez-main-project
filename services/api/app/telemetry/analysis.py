"""Pandas pipeline for operational telemetry reporting."""

from datetime import datetime

import pandas as pd
from sqlalchemy import bindparam, text

from app.db.supa_conn import engine


ERROR_EVENT_TYPES = (
    "api_error_recorded",
    "frontend_error_captured",
    "validation_error_occurred",
    "unauthorized_access_attempted",
    "direct_stock_edit_rejected",
    "insufficient_stock_rejected",
    "user_login_failed",
)


def _load_events(start_date: datetime, end_date: datetime, event_types: tuple[str, ...] | None = None) -> pd.DataFrame:
    """Load only the telemetry rows needed for a metric from Supabase."""
    query = """
        SELECT timestamp, event_type, level, value, tags
        FROM telemetry_events
        WHERE timestamp >= :start_date
          AND timestamp < :end_date
    """

    params: dict[str, object] = {
        "start_date": start_date,
        "end_date": end_date,
    }

    statement = text(query)
    if event_types:
        statement = text(query + " AND event_type IN :event_types")
        statement = statement.bindparams(bindparam("event_types", expanding=True))
        params["event_types"] = list(event_types)

    return pd.read_sql_query(statement, engine, params=params)


def events_per_day(start_date: datetime, end_date: datetime) -> list[dict]:
    """Count events by UTC date and event type."""
    df = _load_events(start_date, end_date)
    if df.empty:
        return []

    df = df.dropna(subset=["event_type"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df["date"] = df["timestamp"].dt.date

    result = (
        df.groupby(["date", "event_type"])["event_type"]
        .count()
        .rename("event_count")
        .reset_index()
    )
    result["date"] = result["date"].map(lambda value: value.isoformat())
    return result.to_dict(orient="records")


def error_rate_by_type(start_date: datetime, end_date: datetime) -> list[dict]:
    """Calculate the error event rate per UTC date and event type."""
    df = _load_events(start_date, end_date)
    if df.empty:
        return []

    df = df.dropna(subset=["event_type"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df["date"] = df["timestamp"].dt.date
    df["is_error"] = df["level"].eq("error") | df["event_type"].isin(ERROR_EVENT_TYPES)

    result = (
        df.groupby(["date", "event_type"])
        .agg(total_events=("event_type", "count"), error_events=("is_error", "sum"))
        .reset_index()
    )
    result["error_rate"] = result["error_events"] / result["total_events"]
    result["date"] = result["date"].map(lambda value: value.isoformat())
    return result[["date", "event_type", "total_events", "error_events", "error_rate"]].to_dict(orient="records")


def latency_by_endpoint(start_date: datetime, end_date: datetime) -> list[dict]:
    """Calculate average API latency by UTC date and endpoint."""
    df = _load_events(start_date, end_date, ("api_latency_recorded",))
    if df.empty:
        return []

    df["tags"] = df["tags"].apply(lambda value: value if isinstance(value, dict) else {})
    df["endpoint"] = df["tags"].apply(lambda tags: tags.get("endpoint"))
    df["duration_ms"] = df["tags"].apply(lambda tags: tags.get("duration_ms"))
    df = df.dropna(subset=["endpoint", "duration_ms"])

    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df["date"] = df["timestamp"].dt.date

    result = (
        df.groupby(["date", "endpoint"])["duration_ms"]
        .mean()
        .rename("avg_duration_ms")
        .reset_index()
    )
    result["date"] = result["date"].map(lambda value: value.isoformat())
    return result.to_dict(orient="records")


def auth_failure_rate(start_date: datetime, end_date: datetime) -> list[dict]:
    """Calculate daily login failure rate from login attempts and failures."""
    df = _load_events(
        start_date,
        end_date,
        ("user_login_attempted", "user_login_failed"),
    )
    if df.empty:
        return []

    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df["date"] = df["timestamp"].dt.date

    totals = df.groupby("date").size().rename("login_attempts").reset_index()
    failures = (
        df[df["event_type"].eq("user_login_failed")]
        .groupby("date")
        .size()
        .rename("login_failures")
        .reset_index()
    )

    result = totals.merge(failures, on="date", how="left")
    result["login_failures"] = result["login_failures"].fillna(0).astype(int)
    result["auth_failure_rate"] = result["login_failures"] / result["login_attempts"]
    result["date"] = result["date"].map(lambda value: value.isoformat())
    return result[["date", "login_attempts", "login_failures", "auth_failure_rate"]].to_dict(orient="records")
