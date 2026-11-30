"""forecast-v2: request shapes match the Forecast page's calls; responses map to one row per stay date and grid row.

Fixtures are trimmed from workshop run 20261130-214407-c4adff0c (hotel 361466, whose Forecast page
reads Business Intelligence subscription 367471, entry 30433), stay dates 2026-11-12 and 2026-11-13.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import jsonschema
import pytest

from tap_lighthouse import streams_market
from tap_lighthouse.api_client import Pacer
from tap_lighthouse.forecast_api import (
    budget_forecast_request,
    build_forecast_v2_records,
    forecast_capacity_request,
    forecast_entries_request,
    forecast_hierarchy_request,
    forecast_subscription_id,
    main_forecast_entry,
)
from tap_lighthouse.market_schemas import build_forecast_v2_schema

FIXTURES = Path(__file__).parent / "fixtures" / "api"
BASE = "https://app.mylighthouse.com"
HOTEL = "361466"
BI = "367471"
ENTRY = "30433"
NOW = "2026-11-30T16:00:00-05:00"


def fixture(name: str) -> Any:  # noqa: ANN401
    return json.loads((FIXTURES / name).read_text())


def query(url: str) -> list[tuple[str, str]]:
    return parse_qsl(urlsplit(url).query)


def records() -> list[dict[str, Any]]:
    return build_forecast_v2_records(
        fixture("forecast_budget_forecast.json"),
        fixture("forecast_hierarchy.json"),
        fixture("forecast_capacity.json"),
        hotel_id=HOTEL,
        subscription_id=BI,
        entry_id=ENTRY,
        month="2026-11",
        as_of_date="2026-11-30",
        extracted_at=NOW,
    )


def test_requests_match_the_page() -> None:
    assert forecast_entries_request(BASE, BI).url == (
        f"{BASE}/apigateway/v1/app/budgetforecast/forecast/entries/?subscription_id={BI}"
    )
    hierarchy = forecast_hierarchy_request(BASE, BI, ENTRY)
    assert urlsplit(hierarchy.url).path == "/apigateway/v1/app/budgetforecast/hierarchy/"
    assert query(hierarchy.url) == [("subscription_id", BI), ("entry_id", ENTRY)]
    capacity = forecast_capacity_request(BASE, BI, start_date="2026-11-01", end_date="2026-11-30")
    assert query(capacity.url) == [
        ("subscription_id", BI),
        ("date_aggregation", "day"),
        ("start_date", "2026-11-01"),
        ("end_date", "2026-11-30"),
    ]
    grid = budget_forecast_request(BASE, BI, ENTRY, start_date="2026-12-01", end_date="2026-12-31")
    assert urlsplit(grid.url).path == "/apigateway/v1/app/budgetforecast/budget-forecast/"
    assert query(grid.url) == [
        ("subscription_id", BI),
        ("date_aggregation", "day"),
        ("start_date", "2026-12-01"),
        ("end_date", "2026-12-31"),
        ("forecast_entry_id", ENTRY),
    ]
    assert grid.headers["x-requested-with"] == "XMLHttpRequest"


def test_forecast_reads_the_bi_subscription_the_page_redirects_to() -> None:
    assert forecast_subscription_id(fixture("forecast_hotels.json"), HOTEL) == BI
    assert forecast_subscription_id({"hotels": [{"id": 202158}]}, "202158") == "202158"


def test_main_entry_is_the_one_the_page_opens() -> None:
    assert main_forecast_entry(fixture("forecast_entries.json"))["id"] == int(ENTRY)
    entries = {
        "entries": [
            {"id": 1, "data_type": "forecast", "is_main": False, "is_archived": True},
            {"id": 2, "data_type": "forecast", "is_main": False, "is_archived": False},
        ]
    }
    assert main_forecast_entry(entries)["id"] == 2
    assert main_forecast_entry({"entries": []}) is None


def test_one_row_per_stay_date_and_grid_row() -> None:
    rows = records()
    jsonschema.validate(rows, {"type": "array", "items": build_forecast_v2_schema()})
    # hotel total + 4 categories + 25 segments, for two stay dates
    assert len(rows) == 60
    assert len({(r["stay_date"], r["row_key"]) for r in rows}) == 60
    assert [r["row_level"] for r in rows[:3]] == [0, 1, 2]


def test_hotel_row_matches_the_page() -> None:
    """Thu 11/12/2026 on the page: OTB 29 / 119 / 3,464, group block 5 / 140 / 700, BI 29 / 123 / 3,565."""
    total = next(r for r in records() if r["stay_date"] == "2026-11-12" and r["row_key"] == "total")
    assert total["row_type"] == "hotel" and total["row_label"] == "Total" and total["parent_row_key"] is None
    assert (total["otb_rooms"], round(total["otb_adr"]), round(total["otb_revenue"])) == (29, 119, 3464)
    assert (total["group_block_rooms"], total["group_block_adr"], total["group_block_revenue"]) == (5, 140, 700)
    assert (total["bi_forecast_rooms"], round(total["bi_forecast_adr"]), round(total["bi_forecast_revenue"])) == (
        29,
        123,
        3565,
    )
    assert total["user_forecast_rooms"] == 0 and total["budget_revenue"] == 0 and total["rms_forecast_adr"] == 0
    assert (total["physical_rooms"], total["out_of_order_rooms"], total["available_rooms"]) == (50, 1, 49)
    assert total["extra_metrics"] is None


def test_missing_column_groups_are_null_like_the_pages_dashes() -> None:
    rows = {(r["stay_date"], r["row_label"]): r for r in records()}
    transient = rows[("2026-11-12", "Transient")]
    assert transient["row_type"] == "category" and transient["parent_row_key"] == "total"
    assert transient["otb_rooms"] == 24
    assert transient["group_block_rooms"] is None  # group block is only on the hotel row
    assert transient["physical_rooms"] is None  # capacity is only on the hotel row
    contracted = rows[("2026-11-12", "Contracted")]
    assert contracted["otb_rooms"] is None and contracted["user_forecast_rooms"] == 0


def test_segment_rows_carry_their_category() -> None:
    rows = {(r["stay_date"], r["row_label"]): r for r in records()}
    smerf = rows[("2026-11-12", "GROUP SMERF")]
    group = rows[("2026-11-12", "Group")]
    assert smerf["row_type"] == "segment" and smerf["row_level"] == 2
    assert smerf["segment_name"] == "GROUP SMERF" and smerf["segment_id"] == smerf["row_key"]
    assert smerf["category_name"] == "Group" and smerf["category_id"] == group["row_key"]
    assert smerf["parent_row_key"] == group["row_key"]
    assert (smerf["otb_rooms"], smerf["otb_revenue"]) == (5, 700)


def test_unknown_column_groups_are_kept() -> None:
    payload = fixture("forecast_budget_forecast.json")
    payload["data"].append(
        {
            "id": "ly_finals,root,2026-11-12,latest",
            "data_type": "ly_finals",
            "segment_id": None,
            "date": "2026-11-12",
            "date_aggregation": "day",
            "rooms": 30.0,
            "adr": 110.0,
            "revenue": 3300.0,
        }
    )
    rows = build_forecast_v2_records(
        payload,
        fixture("forecast_hierarchy.json"),
        {},
        hotel_id=HOTEL,
        subscription_id=BI,
        entry_id=ENTRY,
        month="2026-11",
        as_of_date="2026-11-30",
        extracted_at=NOW,
    )
    total = next(r for r in rows if r["stay_date"] == "2026-11-12" and r["row_key"] == "total")
    assert json.loads(total["extra_metrics"]) == {"ly_finals": {"adr": 110.0, "revenue": 3300.0, "rooms": 30.0}}


# --- stream behaviour (fake browser) ---


class FakeTarget:
    def __init__(self, batches: list[list[dict[str, Any]]]) -> None:
        self.batches = batches
        self.calls: list[list[dict[str, Any]]] = []

    def evaluate(self, _script: str, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.calls.append(requests)
        return self.batches.pop(0)


def ok(payload: Any) -> dict[str, Any]:  # noqa: ANN401
    return {"status": 200, "url": f"{BASE}/x", "contentType": "application/json", "text": json.dumps(payload)}


def stream_stub(target: FakeTarget) -> SimpleNamespace:
    from tap_lighthouse.api_client import ApiClient

    cls = streams_market.ForecastV2Stream
    stub = SimpleNamespace(
        name="forecast-v2",
        base_url=BASE,
        hotel_id=HOTEL,
        logger=logging.getLogger("test"),
        lighthouse_tap=SimpleNamespace(config={"forecast_forward_months": 1}),
        notices=[],
        synced=[],
        opened=[],
    )
    stub.notice = lambda message, **kw: stub.notices.append((message, kw))
    stub.api_pacer = lambda: Pacer(0, 0, sleep=lambda _s: None)
    stub.api_client = lambda _page: ApiClient(target, logger=stub.logger, sleep=lambda _s: None)  # type: ignore[arg-type]
    stub.open_page = lambda page: stub.opened.append(page)
    stub.mark_as_of_synced = lambda as_of, _ctx: stub.synced.append(as_of)
    stub.fetch_optional = lambda c, r: streams_market.MarketApiStream.fetch_optional(stub, c, r)
    stub.forecast_target = lambda c: cls.forecast_target(stub, c)
    return stub


@pytest.fixture
def fixed_dates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(streams_market, "today_iso", lambda: "2026-11-30")
    monkeypatch.setattr(
        streams_market, "resolve_budget_months", lambda **_kw: ["2026-11", "2026-12"]
    )


def test_stream_reads_each_month_like_the_page(fixed_dates: None) -> None:
    grid = ok(fixture("forecast_budget_forecast.json"))
    month = [ok(fixture("forecast_hierarchy.json")), ok(fixture("forecast_capacity.json")), grid]
    target = FakeTarget(
        [
            [ok(fixture("forecast_hotels.json"))],
            [ok(fixture("forecast_featurescontexts.json"))],
            [ok(fixture("forecast_entries.json"))],
            month,
            list(month),
        ]
    )
    stub = stream_stub(target)
    rows = list(streams_market.ForecastV2Stream.extract_lighthouse_records(stub, "page", None))  # type: ignore[arg-type]
    assert stub.opened == ["page"] and not stub.notices and not stub.synced
    assert len(rows) == 120
    assert {r["month"] for r in rows} == {"2026-11", "2026-12"}
    assert {(r["forecast_subscription_id"], r["forecast_entry_id"], r["as_of_date"]) for r in rows} == {
        (BI, ENTRY, "2026-11-30")
    }
    december = [request["url"] for request in target.calls[4]]
    assert "budgetforecast/hierarchy/" in december[0]
    assert "start_date=2026-12-01&end_date=2026-12-31" in december[1]
    assert "start_date=2026-12-01&end_date=2026-12-31&forecast_entry_id=30433" in december[2]
    assert f"subscription_id={BI}" in december[2]


def test_hotel_without_budget_and_forecast_is_a_notice(fixed_dates: None) -> None:
    features = {"featurescontexts": [{"subscription": int(BI), "available_features": ["app.business_intelligence"]}]}
    target = FakeTarget([[ok(fixture("forecast_hotels.json"))], [ok(features)]])
    stub = stream_stub(target)
    rows = list(streams_market.ForecastV2Stream.extract_lighthouse_records(stub, "page", None))  # type: ignore[arg-type]
    assert rows == []
    assert stub.notices[0][1]["code"] == "not_in_subscription"
    assert stub.synced == ["2026-11-30"]
