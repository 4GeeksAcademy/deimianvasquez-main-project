"""Focused tests for monthly supply aggregation and reporting routes."""

import sys
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from prefect import flow
from fastapi.testclient import TestClient

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
API_ROOT = REPOSITORY_ROOT / "services" / "api"
for path in (str(REPOSITORY_ROOT), str(API_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from app.auth.deps import get_current_user
from app.db.supa_conn import get_session
from app.main import app
from app.users.schemas import UserInDB, UserRole
from data.pipelines.pipeline import (
    extract_monthly_telemetry,
    load_monthly_clinic_metrics,
    normalize_month_start,
    previous_month_start,
    transform_monthly_clinic_metrics,
    write_eval_snapshot,
)
from services.reporting import router as reporting_router


def event(event_type: str, **tags):
    return {"event_type": event_type, "tags": tags}


def supply_fixture_events():
    return [
        event("inbound_order_created", clinic_id=1, country="US", total_cost=250.00),
        event(
            "outbound_order_created",
            clinic_id=1,
            country="US",
            department="general_consultation",
        ),
        event(
            "outbound_order_created",
            clinic_id=1,
            country="US",
            department="diagnostics",
        ),
        event("stock_threshold_triggered", clinic_id=1, country="US"),
        event(
            "supply_expiry_flagged",
            clinic_id=1,
            country="US",
            product_id=7,
            batch_info="LOT-7",
        ),
        event(
            "supply_expiry_flagged",
            clinic_id=1,
            country="US",
            product_id=7,
            batch_info="LOT-7",
        ),
    ]


def test_transform_counts_events_and_distinct_expiry_lots():
    result = transform_monthly_clinic_metrics.fn(
        supply_fixture_events(), "2026-11-01"
    )
    clinics = {row["clinic_id"]: row for row in result["clinic_rows"]}

    assert len(clinics) == 12
    assert clinics["1"]["total_supply_cost"] == "250.0"
    assert clinics["1"]["supply_consumption_count"] == 2
    assert clinics["1"]["critical_stockout_count"] == 1
    assert clinics["1"]["expiry_risk_count"] == 1
    assert sum(row["supply_consumption_count"] for row in result["department_rows"]) == 2
    assert clinics["10"]["currency"] == "GBP"
    assert clinics["10"]["supply_consumption_count"] == 0


def test_transform_rejects_mismatched_clinic_country_and_missing_batch():
    with pytest.raises(ValueError, match="country does not match"):
        transform_monthly_clinic_metrics.fn(
            [event("stock_threshold_triggered", clinic_id=1, country="UK")],
            "2026-11-01",
        )

    with pytest.raises(ValueError, match="stable batch_info"):
        transform_monthly_clinic_metrics.fn(
            [event("supply_expiry_flagged", clinic_id=1, country="US", product_id=7)],
            "2026-11-01",
        )


def test_month_resolution_and_task_resilience_configuration():
    assert previous_month_start(date(2026, 1, 15)) == date(2025, 12, 1)
    assert normalize_month_start("2026-11-01") == date(2026, 11, 1)
    with pytest.raises(ValueError, match="first day"):
        normalize_month_start("2026-11-02")

    assert extract_monthly_telemetry.retries == 3
    assert load_monthly_clinic_metrics.retries == 3
    assert transform_monthly_clinic_metrics.cache_key_fn is not None
    assert transform_monthly_clinic_metrics.cache_expiration.total_seconds() == 3600


def test_optional_eval_failure_returns_state_and_flow_continues(
    monkeypatch, tmp_path
):
    from data.pipelines import pipeline

    root = tmp_path / "repo"
    (root / "data").mkdir(parents=True)
    (root / "data" / "eval").write_text("not a directory", encoding="utf-8")
    monkeypatch.setattr(pipeline, "REPOSITORY_ROOT", root)

    @flow
    def flow_with_optional_snapshot():
        state = write_eval_snapshot(
            {"month_start": "2026-11-01", "source_event_count": 0,
             "clinic_rows": [], "department_rows": []},
            return_state=True,
        )
        assert state.is_failed()
        return "continued"

    assert flow_with_optional_snapshot() == "continued"


@pytest.fixture
def authenticated_client():
    admin = UserInDB(
        id=1,
        email="admin@example.test",
        role=UserRole.ADMIN,
        is_active=True,
        created_at="2026-01-01T00:00:00Z",
        hashed_password="not-returned",
    )
    app.dependency_overrides[get_current_user] = lambda: admin
    app.dependency_overrides[reporting_router.get_current_user] = lambda: admin
    app.dependency_overrides[get_session] = lambda: object()
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


def test_reporting_endpoints_return_expected_contract(
    authenticated_client, monkeypatch
):
    run_id = uuid4()
    run = {
        "run_id": run_id,
        "flow_name": "monthly_clinic_supply_performance_flow",
        "trigger_source": "manual",
        "requested_month": date(2026, 11, 1),
        "status": "Completed",
        "started_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
        "finished_at": datetime(2026, 12, 1, 0, 1, tzinfo=timezone.utc),
        "source_event_count": 6,
        "output_row_count": 14,
        "checkpoint_phase": "eval_snapshot",
        "heartbeat_at": datetime(2026, 12, 1, 0, 1, tzinfo=timezone.utc),
        "error_code": None,
    }
    clinic_rows = [
        {
            "clinic_id": str(clinic_id),
            "country": "US" if clinic_id <= 9 else "UK",
            "month_start": date(2026, 11, 1),
            "total_supply_cost": 0,
            "supply_consumption_count": 0,
            "critical_stockout_count": 0,
            "expiry_risk_count": 0,
            "currency": "USD" if clinic_id <= 9 else "GBP",
        }
        for clinic_id in range(1, 13)
    ]
    department_rows = [
        {
            "clinic_id": "1",
            "department": "general_consultation",
            "supply_consumption_count": 2,
        }
    ]
    monkeypatch.setattr(reporting_router, "get_latest_pipeline_run", lambda _: run)
    monkeypatch.setattr(
        reporting_router,
        "query_monthly_performance",
        lambda *_: (date(2026, 11, 1), clinic_rows, department_rows),
    )

    latest = authenticated_client.get("/reporting/pipeline-runs/latest")
    report = authenticated_client.get("/reporting/monthly-clinic-supply-performance")

    assert latest.status_code == 200
    assert latest.json()["run_id"] == str(run_id)
    assert report.status_code == 200
    assert report.json()["month_start"] == "2026-11-01"
    assert len(report.json()["clinics"]) == 12
    assert report.json()["clinics"][0]["department_consumption"][0] == {
        "department": "general_consultation",
        "supply_consumption_count": 2,
    }


def test_manual_trigger_requires_admin_and_schedules_flow(
    authenticated_client, monkeypatch
):
    run_id = uuid4()
    scheduled = []
    monkeypatch.setattr(
        reporting_router,
        "create_or_get_active_run",
        lambda *_: (run_id, True),
    )
    monkeypatch.setattr(
        reporting_router,
        "monthly_clinic_supply_performance_flow",
        lambda *args: scheduled.append(args),
    )
    manager = UserInDB(
        id=2,
        email="manager@example.test",
        role=UserRole.MANAGER,
        is_active=True,
        created_at="2026-01-01T00:00:00Z",
        hashed_password="not-returned",
    )
    app.dependency_overrides[reporting_router.get_current_user] = lambda: manager
    forbidden = authenticated_client.post(
        "/reporting/pipeline-runs",
        json={"month_start": "2026-11-01"},
    )
    assert forbidden.status_code == 403
    assert scheduled == []

    admin = UserInDB(
        id=1,
        email="admin@example.test",
        role=UserRole.ADMIN,
        is_active=True,
        created_at="2026-01-01T00:00:00Z",
        hashed_password="not-returned",
    )
    app.dependency_overrides[reporting_router.get_current_user] = lambda: admin

    response = authenticated_client.post(
        "/reporting/pipeline-runs",
        json={"month_start": "2026-11-01"},
    )

    assert response.status_code == 202
    assert response.json() == {
        "run_id": str(run_id),
        "month_start": "2026-11-01",
        "status": "Running",
    }
    assert scheduled == [("2026-11-01", str(run_id), "manual")]