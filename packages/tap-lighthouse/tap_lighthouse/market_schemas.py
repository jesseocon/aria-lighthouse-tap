"""Singer schemas for the market-context streams (events, demand, rankings, rate strategy)."""

from __future__ import annotations

from typing import Any

from singer_sdk import typing as th

from tap_lighthouse.market_api import SMART_INSIGHT_KPIS

_DATES = th.ArrayType(th.StringType)


def _hotel_properties() -> list[th.Property]:
    return [
        th.Property("hotelinfo_id", th.IntegerType, required=True),
        th.Property("hotel_name", th.StringType),
        th.Property("is_subject_hotel", th.BooleanType),
    ]


def build_events_schema() -> dict[str, Any]:
    return th.PropertiesList(
        th.Property("hotel_id", th.StringType, required=True),
        th.Property("event_id", th.StringType, required=True),
        th.Property("event_hotel", th.IntegerType),
        th.Property("name", th.StringType),
        th.Property("category", th.StringType),
        th.Property("location", th.StringType),
        th.Property("description", th.StringType),
        th.Property("url", th.StringType),
        th.Property("start_date", th.DateType),
        th.Property("end_date", th.DateType),
        th.Property("days", _DATES),
        th.Property("periods", th.ArrayType(th.StringType)),
        th.Property("labels", th.ArrayType(th.StringType)),
        th.Property("visitors", th.IntegerType),
        th.Property("exhibitors", th.IntegerType),
        th.Property("importance", th.IntegerType),
        th.Property("influence_radius", th.NumberType),
        th.Property("lat", th.NumberType),
        th.Property("lon", th.NumberType),
        th.Property("are_exact_coordinates", th.BooleanType),
        th.Property("status", th.StringType),
        th.Property("is_cancelled", th.BooleanType),
        th.Property("is_private", th.BooleanType),
        th.Property("is_unconfirmed", th.BooleanType),
        th.Property("is_new_event", th.BooleanType),
        th.Property("created_timestamp", th.DateTimeType),
        th.Property("last_update_timestamp", th.DateTimeType),
        th.Property("max_distance", th.IntegerType),
        th.Property("extracted_at", th.DateTimeType),
    ).to_dict()


def build_holidays_schema() -> dict[str, Any]:
    return th.PropertiesList(
        th.Property("hotel_id", th.StringType, required=True),
        th.Property("holiday_id", th.StringType, required=True),
        th.Property("name", th.StringType),
        th.Property("start_date", th.DateType),
        th.Property("end_date", th.DateType),
        th.Property("days", _DATES),
        th.Property("countries", th.ArrayType(th.StringType)),
        th.Property("subscriptions", th.ArrayType(th.IntegerType)),
        th.Property("created_timestamp", th.DateTimeType),
        th.Property("last_update_timestamp", th.DateTimeType),
        th.Property("extracted_at", th.DateTimeType),
    ).to_dict()


def build_demand_schema() -> dict[str, Any]:
    return th.PropertiesList(
        th.Property("hotel_id", th.StringType, required=True),
        th.Property("as_of_date", th.DateType, required=True),
        th.Property("stay_date", th.DateType, required=True),
        th.Property("demand_index", th.NumberType),
        th.Property("message", th.StringType),
        th.Property("extracted_at", th.DateTimeType),
    ).to_dict()


def build_smart_insights_schema() -> dict[str, Any]:
    return th.PropertiesList(
        th.Property("hotel_id", th.StringType, required=True),
        th.Property("as_of_date", th.DateType, required=True),
        th.Property("stay_date", th.DateType, required=True),
        th.Property("insight_id", th.StringType),
        th.Property("stay_date_relevance", th.NumberType),
        th.Property("stay_date_priority", th.StringType),
        th.Property("connected_dates", _DATES),
        th.Property("rate_type", th.StringType),
        th.Property("ota", th.StringType),
        *(th.Property(name, th.NumberType) for name in SMART_INSIGHT_KPIS),
        th.Property("kpi_message", th.StringType),
        th.Property("kpis_extra", th.StringType, description="JSON: kpis keys not listed as columns"),
        th.Property("insight_entries", th.StringType, description="JSON: non-empty insight entries"),
        th.Property("recommendation_entries", th.StringType, description="JSON: non-empty recommendations"),
        th.Property("extracted_at", th.DateTimeType),
    ).to_dict()


def build_ranking_summary_schema() -> dict[str, Any]:
    return th.PropertiesList(
        th.Property("hotel_id", th.StringType, required=True),
        th.Property("compset_id", th.IntegerType, required=True),
        *_hotel_properties(),
        th.Property("ota", th.StringType, required=True),
        th.Property("granularity", th.StringType, required=True),
        th.Property("period", th.StringType, required=True),
        th.Property("period_start", th.DateType),
        th.Property("ranking", th.IntegerType),
        th.Property("available_hotels", th.IntegerType),
        th.Property("review_score", th.NumberType),
        th.Property("reviews", th.IntegerType),
        th.Property("message", th.StringType),
        th.Property("summary_id", th.StringType),
        th.Property("extracted_at", th.DateTimeType),
    ).to_dict()


def build_ranking_daily_schema() -> dict[str, Any]:
    return th.PropertiesList(
        th.Property("hotel_id", th.StringType, required=True),
        th.Property("compset_id", th.IntegerType, required=True),
        th.Property("as_of_date", th.DateType, required=True),
        th.Property("stay_date", th.DateType, required=True),
        th.Property("leadtime", th.IntegerType),
        th.Property("los", th.IntegerType),
        th.Property("ota", th.StringType, required=True),
        *_hotel_properties(),
        th.Property("ranking", th.IntegerType),
        th.Property("available_hotels", th.IntegerType),
        th.Property("review_score", th.NumberType),
        th.Property("reviews", th.IntegerType),
        th.Property("price_value", th.NumberType),
        th.Property("currency", th.StringType),
        th.Property("message", th.StringType),
        th.Property("shopped_at", th.DateTimeType),
        th.Property("cell_id", th.StringType),
        th.Property("extracted_at", th.DateTimeType),
    ).to_dict()


def _rate_strategy_common() -> list[th.Property]:
    return [
        th.Property("hotel_id", th.StringType, required=True),
        th.Property("compset_id", th.IntegerType, required=True),
        th.Property("snapshot_week", th.DateType, required=True),
        *_hotel_properties(),
    ]


def _labels() -> list[th.Property]:
    return [
        th.Property("rs_type", th.StringType),
        th.Property("rs_subtype", th.StringType),
        th.Property("rs_subtype_label", th.StringType),
    ]


def build_rate_strategy_schema(kind: str) -> dict[str, Any]:
    tail = [
        th.Property("base_rate_ref", th.StringType),
        th.Property("message", th.StringType),
        th.Property("extracted_at", th.DateTimeType),
    ]
    if kind == "base_rates":
        props = [
            th.Property("base_rate_id", th.StringType, required=True),
            th.Property("room_type", th.StringType),
            th.Property("room_name", th.StringType),
            th.Property("pos", th.StringType),
            th.Property("meal_type", th.IntegerType),
            th.Property("is_cancellable", th.BooleanType),
            th.Property("is_base", th.BooleanType),
            th.Property("is_bar", th.BooleanType),
            th.Property("rate", th.NumberType),
            th.Property("currency", th.StringType),
            th.Property("message", th.StringType),
            th.Property("extracted_at", th.DateTimeType),
        ]
    elif kind == "discounts":
        props = [
            th.Property("strategy_id", th.StringType, required=True),
            *_labels(),
            th.Property(
                "value", th.NumberType, description="Fraction of the base rate (-0.02 = -2%), or an amount when is_absolute"
            ),
            th.Property("is_absolute", th.BooleanType),
            th.Property("frequency_weekday", th.IntegerType),
            th.Property("frequency_weekend", th.IntegerType),
            th.Property("discounted_price", th.NumberType),
            *tail,
        ]
    elif kind == "patterns":
        props = [th.Property("pattern_id", th.StringType, required=True), *_labels(), th.Property("rate", th.NumberType), *tail]
    elif kind == "cancellation":
        props = [
            th.Property("policy_id", th.StringType, required=True),
            th.Property("rs_subtype", th.StringType),
            th.Property("days_before_arrival", th.IntegerType),
            th.Property("cutoff_time", th.StringType),
            th.Property("frequency_weekday", th.IntegerType),
            th.Property("frequency_weekend", th.IntegerType),
            *tail,
        ]
    else:
        msg = f"Unknown rate strategy kind: {kind}"
        raise ValueError(msg)
    return th.PropertiesList(*_rate_strategy_common(), *props).to_dict()


def build_forecast_v2_schema() -> dict[str, Any]:
    """forecast-v2: the Forecast page's day-by-day grid, one row per stay date and grid row."""
    from tap_lighthouse.forecast_api import CAPACITY_FIELDS, COLUMN_GROUP_TITLES, COLUMN_GROUPS, MEASURES

    metrics = [
        th.Property(
            f"{prefix}_{measure}",
            th.NumberType,
            description=f"{COLUMN_GROUP_TITLES[prefix]}: {label}. Null where the page shows --",
        )
        for prefix in COLUMN_GROUPS.values()
        for measure, label in MEASURES.items()
    ]
    capacity = {
        "physical_rooms": "Rooms in the hotel that day (hotel row only)",
        "out_of_order_rooms": "Rooms out of order that day (hotel row only)",
        "available_rooms": "Rooms available to sell: physical minus out of order (hotel row only)",
    }
    return th.PropertiesList(
        th.Property("hotel_id", th.StringType, required=True, description="Lighthouse hotel id the connection is set to"),
        th.Property(
            "forecast_subscription_id",
            th.StringType,
            description="Business Intelligence subscription the Forecast page reads (bi_redirect_id of hotel_id)",
        ),
        th.Property("forecast_entry_id", th.StringType, description="Forecast entry shown (the main forecast)"),
        th.Property("as_of_date", th.DateType, required=True, description="Day this snapshot was read"),
        th.Property("month", th.StringType, description="Calendar month requested, YYYY-MM"),
        th.Property("stay_date", th.DateType, required=True, description="Night the numbers are for"),
        th.Property(
            "row_key",
            th.StringType,
            required=True,
            description="Grid row: 'total' for the hotel, else the Lighthouse category or segment id",
        ),
        th.Property("parent_row_key", th.StringType, description="row_key of the row this one rolls up into"),
        th.Property("row_level", th.IntegerType, description="0 hotel total, 1 category, 2 segment"),
        th.Property("row_type", th.StringType, description="hotel, category or segment"),
        th.Property("row_label", th.StringType, description="Row name as on the page (Total for the hotel)"),
        th.Property("category_id", th.StringType, description="Category (Transient, Group, Contracted, Other) id"),
        th.Property("category_name", th.StringType, description="Category name"),
        th.Property("segment_id", th.StringType, description="Market segment id (segment rows only)"),
        th.Property("segment_name", th.StringType, description="Market segment name (segment rows only)"),
        th.Property("is_visible", th.BooleanType, description="Lighthouse shows this row in the hierarchy"),
        th.Property("sort_order", th.IntegerType, description="Row order on the page within a stay date"),
        *metrics,
        *(th.Property(name, th.IntegerType, description=capacity[name]) for name in CAPACITY_FIELDS),
        th.Property(
            "extra_metrics",
            th.StringType,
            description="JSON: column groups Lighthouse returned that have no columns here, by data type",
        ),
        th.Property("extracted_at", th.DateTimeType, description="When the row was read"),
    ).to_dict()
