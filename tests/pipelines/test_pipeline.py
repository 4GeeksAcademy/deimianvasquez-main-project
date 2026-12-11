"""Unit tests for monthly supply KPI transformation, with in-memory events."""

from decimal import Decimal

import pytest

from data.pipelines.pipeline import transform_monthly_clinic_metrics


def make_event(event_type: str, **tags):
    return {"event_type": event_type, "tags": tags}


def test_supply_cost_sums_receipt_total_cost():
    events = [
        make_event(
            "inbound_order_created",
            clinic_id=1,
            country="US",
            total_cost=125.50,
        ),
        make_event(
            "inbound_order_created",
            clinic_id=1,
            country="US",
            total_cost=74.50,
        ),
    ]

    result = transform_monthly_clinic_metrics.fn(events, "2026-11-01")
    clinic = next(row for row in result["clinic_rows"] if row["clinic_id"] == "1")

    assert Decimal(clinic["total_supply_cost"]) == Decimal("200.00")
    assert clinic["currency"] == "USD"


def test_consumption_counts_events_by_department_not_units():
    events = [
        make_event(
            "outbound_order_created",
            clinic_id=1,
            country="US",
            department="general_consultation",
            quantity=30,
        ),
        make_event(
            "outbound_order_created",
            clinic_id=1,
            country="US",
            department="general_consultation",
            quantity=5,
        ),
        make_event(
            "outbound_order_created",
            clinic_id=1,
            country="US",
            department="diagnostics",
            quantity=12,
        ),
    ]

    result = transform_monthly_clinic_metrics.fn(events, "2026-11-01")
    clinic = next(row for row in result["clinic_rows"] if row["clinic_id"] == "1")
    by_department = {
        row["department"]: row["supply_consumption_count"]
        for row in result["department_rows"]
    }

    assert clinic["supply_consumption_count"] == 3
    assert by_department == {"diagnostics": 1, "general_consultation": 2}
    assert sum(by_department.values()) == clinic["supply_consumption_count"]


def test_stockout_count_and_unique_expiry_lot_count():
    events = [
        make_event("stock_threshold_triggered", clinic_id=10, country="UK"),
        make_event("stock_threshold_triggered", clinic_id=10, country="UK"),
        make_event(
            "supply_expiry_flagged",
            clinic_id=10,
            country="UK",
            product_id=5,
            batch_info="LOT-5-A",
        ),
        make_event(
            "supply_expiry_flagged",
            clinic_id=10,
            country="UK",
            product_id=5,
            batch_info="LOT-5-A",
        ),
        make_event(
            "supply_expiry_flagged",
            clinic_id=10,
            country="UK",
            product_id=5,
            batch_info="LOT-5-B",
        ),
    ]

    result = transform_monthly_clinic_metrics.fn(events, "2026-11-01")
    clinic = next(row for row in result["clinic_rows"] if row["clinic_id"] == "10")

    assert clinic["critical_stockout_count"] == 2
    assert clinic["expiry_risk_count"] == 2
    assert clinic["currency"] == "GBP"


def test_invalid_clinic_country_and_missing_batch_are_rejected():
    with pytest.raises(ValueError, match="country does not match"):
        transform_monthly_clinic_metrics.fn(
            [make_event("stock_threshold_triggered", clinic_id=1, country="UK")],
            "2026-11-01",
        )

    with pytest.raises(ValueError, match="stable batch_info"):
        transform_monthly_clinic_metrics.fn(
            [make_event("supply_expiry_flagged", clinic_id=10, country="UK", product_id=5)],
            "2026-11-01",
        )