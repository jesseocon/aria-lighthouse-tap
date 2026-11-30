"""Lighthouse Forecast page (Business Intelligence): REST requests and record mapping for forecast-v2.

Captured from the page in workshop run 20261130-214407-c4adff0c (hotel 361466, 2026-11-30):

- ``/hotel/{hotel_id}/forecast`` redirects to the hotel's Business Intelligence subscription
  (``unifiedhotelviews[].bi_redirect_id`` in ``/api/v3/hotels/``; 361466 -> 367471) and its main
  forecast entry (``?entryId=``, from ``budgetforecast/forecast/entries/``).
- Each month the page sends three calls on that subscription: ``budgetforecast/hierarchy/`` (the
  category and segment tree), ``budgetforecast/capacity/`` (rooms per day) and
  ``budgetforecast/budget-forecast/`` (one row per data type x segment x day, with rooms, ADR and
  revenue). The page allows at most 31 days per request; it asks for one calendar month.
- Data types are the grid's column groups: ``forecast`` (User forecast), ``otb``, ``group_block``,
  ``budget``, ``bi_forecast`` and ``rms_forecast``. A data type with no row for a segment shows
  "--" on the page and is null here; zeros are real zeros.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from tap_lighthouse.api_client import ApiRequest
from tap_lighthouse.lighthouse_api import _rest, _url

BUDGET_FORECAST_FEATURE = "app.business_intelligence.budget_and_forecast"
ROOT = "root"
HOTEL_ROW_KEY = "total"

# API data_type -> column prefix, in the page's column order.
COLUMN_GROUPS: dict[str, str] = {
    "forecast": "user_forecast",
    "otb": "otb",
    "group_block": "group_block",
    "budget": "budget",
    "bi_forecast": "bi_forecast",
    "rms_forecast": "rms_forecast",
}
COLUMN_GROUP_TITLES: dict[str, str] = {
    "user_forecast": "User forecast (the hotel's own forecast entered in Lighthouse)",
    "otb": "On the books (OTB): reservations held now",
    "group_block": "Group block: rooms blocked for groups",
    "budget": "Budget",
    "bi_forecast": "BI forecast: Lighthouse Business Intelligence forecast (actuals for past dates)",
    "rms_forecast": "RMS forecast: the revenue management system's forecast",
}
MEASURES: dict[str, str] = {"rooms": "room nights", "adr": "average daily rate", "revenue": "room revenue"}
CAPACITY_FIELDS = ("physical_rooms", "out_of_order_rooms", "available_rooms")


def _subscription_params(subscription_id: str) -> list[tuple[str, Any]]:
    return [("subscription_id", subscription_id)]


def forecast_entries_request(base_url: str, subscription_id: str) -> ApiRequest:
    return _rest(
        _url(base_url, "/apigateway/v1/app/budgetforecast/forecast/entries/", _subscription_params(subscription_id)),
        "forecast-entries",
    )


def forecast_hierarchy_request(base_url: str, subscription_id: str, entry_id: str) -> ApiRequest:
    params = [*_subscription_params(subscription_id), ("entry_id", entry_id)]
    return _rest(_url(base_url, "/apigateway/v1/app/budgetforecast/hierarchy/", params), "forecast-hierarchy")


def forecast_capacity_request(base_url: str, subscription_id: str, *, start_date: str, end_date: str) -> ApiRequest:
    params = [
        *_subscription_params(subscription_id),
        ("date_aggregation", "day"),
        ("start_date", start_date),
        ("end_date", end_date),
    ]
    return _rest(_url(base_url, "/apigateway/v1/app/budgetforecast/capacity/", params), "forecast-capacity")


def budget_forecast_request(
    base_url: str, subscription_id: str, entry_id: str, *, start_date: str, end_date: str
) -> ApiRequest:
    params = [
        *_subscription_params(subscription_id),
        ("date_aggregation", "day"),
        ("start_date", start_date),
        ("end_date", end_date),
        ("forecast_entry_id", entry_id),
    ]
    return _rest(_url(base_url, "/apigateway/v1/app/budgetforecast/budget-forecast/", params), "budget-forecast")


def forecast_subscription_id(hotels_payload: dict[str, Any], hotel_id: str) -> str:
    """The Business Intelligence subscription the Forecast page redirects to (the hotel itself when none)."""
    for view in hotels_payload.get("unifiedhotelviews") or []:
        if str(view.get("subscription_id")) == str(hotel_id) and view.get("bi_redirect_id"):
            return str(view["bi_redirect_id"])
    return str(hotel_id)


def main_forecast_entry(entries_payload: dict[str, Any]) -> dict[str, Any] | None:
    """The entry the page opens: the main forecast, else the first one not archived."""
    entries = [
        e
        for e in entries_payload.get("entries") or []
        if not e.get("is_archived") and e.get("data_type", "forecast") == "forecast"
    ]
    for entry in entries:
        if entry.get("is_main"):
            return entry
    return entries[0] if entries else None


@dataclass(frozen=True)
class Node:
    id: str
    name: str
    parent_id: str | None
    visible: bool
    order: int


def parse_hierarchy(payload: dict[str, Any]) -> dict[str, Node]:
    return {
        str(n["id"]): Node(
            id=str(n["id"]),
            name=str(n.get("name") or ""),
            parent_id=str(n["parent_id"]) if n.get("parent_id") else None,
            visible=bool(n.get("visible", True)),
            order=index,
        )
        for index, n in enumerate(payload.get("data") or [])
    }


def _level(node: Node | None, nodes: dict[str, Node]) -> int:
    depth = 0
    while node is not None:
        depth += 1
        node = nodes.get(node.parent_id) if node.parent_id else None
    return depth


def _category(node: Node | None, nodes: dict[str, Node]) -> Node | None:
    while node is not None and node.parent_id and node.parent_id in nodes:
        node = nodes[node.parent_id]
    return node


def build_forecast_v2_records(
    payload: dict[str, Any],
    hierarchy: dict[str, Any],
    capacity: dict[str, Any],
    *,
    hotel_id: str,
    subscription_id: str,
    entry_id: str,
    month: str,
    as_of_date: str,
    extracted_at: str,
) -> list[dict[str, Any]]:
    """One record per stay date and grid row (hotel total, category, segment), every column group wide."""
    nodes = parse_hierarchy(hierarchy)
    rooms_by_day = {str(r.get("date")): r for r in capacity.get("data") or []}
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for item in payload.get("data") or []:
        if item.get("date_aggregation", "day") != "day":
            continue
        stay_date = str(item["date"])
        segment_id = str(item["segment_id"]) if item.get("segment_id") else ROOT
        record = rows.get((stay_date, segment_id))
        if record is None:
            record = rows[(stay_date, segment_id)] = _base_record(
                nodes,
                segment_id,
                stay_date=stay_date,
                hotel_id=hotel_id,
                subscription_id=subscription_id,
                entry_id=entry_id,
                month=month,
                as_of_date=as_of_date,
                extracted_at=extracted_at,
                capacity=rooms_by_day.get(stay_date) if segment_id == ROOT else None,
            )
        data_type = str(item.get("data_type") or "")
        prefix = COLUMN_GROUPS.get(data_type)
        if prefix is None:
            extra = json.loads(record["extra_metrics"]) if record["extra_metrics"] else {}
            extra[data_type] = {m: item.get(m) for m in MEASURES}
            record["extra_metrics"] = json.dumps(extra, sort_keys=True)
            continue
        for measure in MEASURES:
            record[f"{prefix}_{measure}"] = item.get(measure)
    return sorted(rows.values(), key=lambda r: (r["stay_date"], r["sort_order"]))


def _base_record(
    nodes: dict[str, Node],
    segment_id: str,
    *,
    stay_date: str,
    hotel_id: str,
    subscription_id: str,
    entry_id: str,
    month: str,
    as_of_date: str,
    extracted_at: str,
    capacity: dict[str, Any] | None,
) -> dict[str, Any]:
    node = nodes.get(segment_id)
    level = 0 if segment_id == ROOT else _level(node, nodes)
    category = _category(node, nodes) if node else None
    row_key = HOTEL_ROW_KEY if segment_id == ROOT else segment_id
    parent_key = None
    if segment_id != ROOT:
        parent_key = node.parent_id if node and node.parent_id else HOTEL_ROW_KEY
    record: dict[str, Any] = {
        "hotel_id": hotel_id,
        "forecast_subscription_id": subscription_id,
        "forecast_entry_id": entry_id,
        "as_of_date": as_of_date,
        "month": month,
        "stay_date": stay_date,
        "row_key": row_key,
        "parent_row_key": parent_key,
        "row_level": level,
        "row_type": {0: "hotel", 1: "category"}.get(level, "segment"),
        "row_label": "Total" if segment_id == ROOT else (node.name if node else segment_id),
        "category_id": category.id if category else None,
        "category_name": category.name if category else None,
        "segment_id": segment_id if level >= 2 else None,
        "segment_name": node.name if node and level >= 2 else None,
        "is_visible": node.visible if node else True,
        "sort_order": -1 if segment_id == ROOT else (node.order if node else len(nodes)),
    }
    for prefix in COLUMN_GROUPS.values():
        for measure in MEASURES:
            record[f"{prefix}_{measure}"] = None
    for name in CAPACITY_FIELDS:
        record[name] = capacity.get(name) if capacity else None
    record["extra_metrics"] = None
    record["extracted_at"] = extracted_at
    return record
