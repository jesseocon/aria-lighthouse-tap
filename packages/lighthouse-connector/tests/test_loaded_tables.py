"""The run's loaded_tables: bronze loads with rows, then the silver and gold models dbt built."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from aria_connector_sdk.sdk import CommandFailed, RunContext

from lighthouse_connector import loaded_tables

# Meltano lines in the untagged shape of a real run (STR, 2026-12-04): counts go to the stream that is
# syncing; the target's own counts are ignored.
EXTRACT_LINES = [
    "2026-12-04T04:18:38.242954Z [info     ] tap-lighthouse Beginning sync of 'rates-v2' in incremental mode",
    "2026-12-04T04:19:27.472346Z [info     ] tap-lighthouse METRIC                         metric_name=record_count metric_value=6",
    "2026-12-04T04:19:27.472563Z [info     ] tap-lighthouse Beginning sync of 'parity-list-v2' in incremental mode",
    "2026-12-04T04:19:38.585571Z [info     ] tap-lighthouse METRIC                         metric_name=record_count metric_value=900",
    "2026-12-04T04:19:38.585820Z [info     ] tap-lighthouse Beginning sync of 'strategy-snapshot-v2' in incremental mode",
    "2026-12-04T04:20:38.792828Z [info     ] tap-lighthouse METRIC                         metric_name=record_count metric_value=57364",
    "2026-12-04T04:20:38.793430Z [info     ] target-bigquery METRIC                         metric_name=record_count metric_value=57364",
    "2026-12-04T04:21:45.495068Z [info     ] tap-lighthouse METRIC                         metric_name=record_count metric_value=105800",
]
# A real tap-lighthouse line (singer-sdk's JSON metric names its stream).
TAGGED_LINE = (
    '13:46:37,190 | INFO     | singer_sdk.metrics             | METRIC: {"type":"counter","metric":"record_count",'
    '"value":998,"tags":{"stream":"parity-list-v2","pid":30543,"context":{}}}'
)


def _ctx(tmp_path: Path, **config: object) -> RunContext:
    return RunContext(
        run_id="r1",
        org_id="org",
        connection_id="c1",
        connector_key="lighthouse",
        config={"org_id": "42", "hotel_id": "202158", "development_property_id": "p1", **config},
        params={},
        state={},
        work_dir=tmp_path,
        session_path=None,
        logger=logging.getLogger("test"),
        secret_env={"TAP_LIGHTHOUSE_USERNAME": "u", "TAP_LIGHTHOUSE_PASSWORD": "p"},
        auth_option=None,
    )


def run_results(target: Path, *models: tuple[str, str, int | None, str], manifest: bool = True) -> None:
    """dbt's run_results.json (and manifest.json) for models (relation, status, rows, tag)."""
    target.mkdir(parents=True, exist_ok=True)
    results, nodes = [], {}
    for relation, status, rows, tag in models:
        project, dataset, table = relation.split(".")
        uid = f"model.aria_lighthouse.{table}"
        response = {"_message": "CREATE TABLE", "code": "CREATE TABLE"}
        if rows is not None:
            response["rows_affected"] = rows
        results.append(
            {
                "unique_id": uid,
                "status": status,
                "adapter_response": response,
                "relation_name": f"`{project}`.`{dataset}`.`{table}`",
            }
        )
        nodes[uid] = {"database": project, "schema": dataset, "alias": table, "name": table, "tags": [tag]}
    results.append({"unique_id": "test.aria_lighthouse.not_null", "status": "pass", "adapter_response": {}})
    (target / "run_results.json").write_text(json.dumps({"results": results}))
    if manifest:
        (target / "manifest.json").write_text(json.dumps({"nodes": nodes}))


def test_kind_is_the_dataset_layer() -> None:
    assert loaded_tables.kind_of("bronze_42") == "bronze"
    assert loaded_tables.kind_of("silver_42") == "silver"
    assert loaded_tables.kind_of("gold_42") == "gold"
    assert loaded_tables.kind_of("reports_42") == "raw"
    assert loaded_tables.kind_of(None, "silver") == "silver"


def test_record_refuses_an_unknown_kind(tmp_path) -> None:
    ctx = _ctx(tmp_path)
    with pytest.raises(ValueError, match="kind must be one of"):
        loaded_tables.record(ctx, "t", project="p", dataset="d", kind="platinum")


def test_stream_rows_sum_the_taps_counts_per_stream() -> None:
    rows = loaded_tables.StreamRows()
    for line in EXTRACT_LINES:
        rows(line)
    assert rows.rows == {"rates-v2": 6, "parity-list-v2": 900, "strategy-snapshot-v2": 163164}
    assert rows.rows_for("strategy-snapshot-v2") == 163164
    assert rows.rows_for("never_synced") is None


def test_a_stream_with_no_records_loaded_zero_rows() -> None:
    rows = loaded_tables.StreamRows()
    rows("2026-12-04T04:18:38Z [info     ] tap-lighthouse Beginning sync of 'events' in incremental mode")
    assert rows.rows_for("events") == 0


def test_stream_rows_read_singer_sdk_json_metrics() -> None:
    rows = loaded_tables.StreamRows()
    rows(TAGGED_LINE)
    rows(TAGGED_LINE)
    assert rows.rows_for("parity-list-v2") == 1996


def test_dbt_results_are_the_built_models_with_rows(tmp_path) -> None:
    run_results(
        tmp_path,
        ("hospitalityops-dev.silver_42.mlt_lighthouse_ota__rates_p1", "success", 248800, "silver"),
        ("hospitalityops-dev.gold_42.mlt_mart__x_p1", "success", 698, "gold"),
        ("hospitalityops-dev.silver_42.a_view", "success", None, "silver"),
        ("hospitalityops-dev.gold_42.mlt_mart__y_p1", "error", None, "gold"),
    )
    assert loaded_tables.dbt_results(tmp_path) == [
        {"project": "hospitalityops-dev", "dataset": "silver_42", "table": "mlt_lighthouse_ota__rates_p1", "rows": 248800, "kind": "silver"},
        {"project": "hospitalityops-dev", "dataset": "gold_42", "table": "mlt_mart__x_p1", "rows": 698, "kind": "gold"},
        {"project": "hospitalityops-dev", "dataset": "silver_42", "table": "a_view", "rows": None, "kind": "silver"},
    ]


def test_dbt_results_fall_back_to_the_manifest_and_tags(tmp_path) -> None:
    run_results(tmp_path, ("proj.reports_42.t1", "success", 5, "gold"))
    data = json.loads((tmp_path / "run_results.json").read_text())
    for result in data["results"]:
        result.pop("relation_name", None)
    (tmp_path / "run_results.json").write_text(json.dumps(data))
    assert loaded_tables.dbt_results(tmp_path) == [
        {"project": "proj", "dataset": "reports_42", "table": "t1", "rows": 5, "kind": "gold"}
    ]


def test_no_run_results_reports_nothing(tmp_path) -> None:
    assert loaded_tables.dbt_results(tmp_path) == []


def test_a_failed_dbt_run_still_reports_what_it_built(tmp_path) -> None:
    ctx = _ctx(tmp_path)
    target = tmp_path / "target"
    run_results(target, ("old.silver_1.stale", "success", 1, "silver"))

    def failing(_argv, **_kw):
        # dbt wrote one model, then failed on the next.
        run_results(
            target,
            ("p.silver_42.built", "success", 3, "silver"),
            ("p.gold_42.broken", "error", None, "gold"),
        )
        raise CommandFailed(["dbt"], 1, [])

    ctx.run_command = failing  # type: ignore[method-assign]
    with pytest.raises(CommandFailed):
        loaded_tables.run_dbt(ctx, ["dbt", "run"], target_dir=target)
    assert loaded_tables.tables(ctx) == [
        {"project": "p", "dataset": "silver_42", "table": "built", "rows": 3, "kind": "silver"}
    ]


def test_a_dbt_run_that_writes_no_results_never_reports_the_last_ones(tmp_path) -> None:
    ctx = _ctx(tmp_path)
    run_results(tmp_path, ("old.silver_1.stale", "success", 1, "silver"))
    ctx.run_command = lambda _argv, **_kw: 0  # type: ignore[method-assign]
    assert loaded_tables.run_dbt(ctx, ["dbt", "run"], target_dir=tmp_path) == []
    assert loaded_tables.tables(ctx) == []


BRONZE = "mlt_lighthouse_ota__{}_hotel_202158"


def _fake_meltano(*, fail_at: str | None = None):
    """run_command that prints what each Meltano step would and writes dbt's run_results."""

    def run_command(argv, **kw):
        step, on_line = kw.get("step"), kw.get("on_line")
        if "bronze_tables_present" in argv:
            on_line(f"[info     ] meltano      21:17:46  BRONZE_PRESENT: {json.dumps(json.loads(argv[-1])['tables'])}")
        elif step == "extract":
            lines = EXTRACT_LINES[:4] if fail_at == "extract" else EXTRACT_LINES
            for line in lines:
                on_line(line)
            if fail_at == "extract":
                raise CommandFailed(list(argv), 1, [])
        elif step == "copy":
            spec = json.loads(argv[-1])
            for i, table in enumerate(spec["tables"][:2]):
                on_line(
                    f"2026-12-04T04:29:00Z [info     ] meltano      04:29:00  copied bronze "
                    f"{spec['source_project']}.{spec['dataset']}.{table} -> {spec['dest_project']} rows={10 + i}"
                )
        elif step == "transform" and "dbt-bigquery:run" in argv:
            env = kw["env"]
            project = env["DBT_BIGQUERY_PROJECT"]
            prop = json.loads(argv[argv.index("--vars") + 1])["property_id"]
            target = Path(env["DBT_TARGET_PATH"])
            if fail_at == "transform":
                run_results(target, (f"{project}.silver_42.mlt_lighthouse_ota__rates_{prop}", "success", 7, "silver"))
                raise CommandFailed(list(argv), 1, [])
            run_results(
                target,
                (f"{project}.silver_42.mlt_lighthouse_ota__rates_{prop}", "success", 248800, "silver"),
                (f"{project}.gold_42.mlt_mart__rate_shop_{prop}", "success", 698, "gold"),
            )
        return 0

    return run_command


def _run(tmp_path: Path, monkeypatch, *, fail_at: str | None = None, **config: object) -> RunContext:
    from lighthouse_connector.runtime import LighthouseConnector

    root = Path(__file__).resolve().parents[3]
    monkeypatch.setenv("MELTANO_PROJECT_ROOT", str(root))
    ctx = _ctx(tmp_path, **config)
    ctx.capture_output = lambda *_a, **_kw: ""  # type: ignore[method-assign]
    ctx.run_command = _fake_meltano(fail_at=fail_at)  # type: ignore[method-assign]
    # dbt's target is the project's; point it at tmp_path so tests leave no files behind.
    monkeypatch.setattr("lighthouse_connector.sync.dbt_target", lambda _root: tmp_path / "target")
    if fail_at:
        with pytest.raises(CommandFailed):
            LighthouseConnector().run(ctx)
    else:
        LighthouseConnector().run(ctx)
    return ctx


def test_lighthouse_run_reports_bronze_then_silver_and_gold(tmp_path, monkeypatch) -> None:
    ctx = _run(tmp_path, monkeypatch, environments=["development"])
    assert loaded_tables.tables(ctx) == [
        {"project": "hospitalityops-dev", "dataset": "bronze_42", "table": BRONZE.format("rates_v2"), "rows": 6, "kind": "bronze"},
        {"project": "hospitalityops-dev", "dataset": "bronze_42", "table": BRONZE.format("parity_list_v2"), "rows": 900, "kind": "bronze"},
        {"project": "hospitalityops-dev", "dataset": "bronze_42", "table": BRONZE.format("snapshot_daily_v2"), "rows": 163164, "kind": "bronze"},
        {"project": "hospitalityops-dev", "dataset": "silver_42", "table": "mlt_lighthouse_ota__rates_p1", "rows": 248800, "kind": "silver"},
        {"project": "hospitalityops-dev", "dataset": "gold_42", "table": "mlt_mart__rate_shop_p1", "rows": 698, "kind": "gold"},
    ]


def test_lighthouse_run_into_both_warehouses_reports_each_projects_tables(tmp_path, monkeypatch) -> None:
    ctx = _run(tmp_path, monkeypatch, environments=["development", "production"], production_property_id="p2")
    got = {(t["project"], t["dataset"], t["table"]): (t["rows"], t["kind"]) for t in loaded_tables.tables(ctx)}
    assert got == {
        ("hospitalityops-dev", "bronze_42", BRONZE.format("rates_v2")): (6, "bronze"),
        ("hospitalityops-dev", "bronze_42", BRONZE.format("parity_list_v2")): (900, "bronze"),
        ("hospitalityops-dev", "bronze_42", BRONZE.format("snapshot_daily_v2")): (163164, "bronze"),
        # copy_bronze_tables' rows=N lines (the first two tables of the copy spec).
        ("hospitalityops", "bronze_42", BRONZE.format("snapshot_daily_v2")): (10, "bronze"),
        ("hospitalityops", "bronze_42", BRONZE.format("market_segments")): (11, "bronze"),
        ("hospitalityops-dev", "silver_42", "mlt_lighthouse_ota__rates_p1"): (248800, "silver"),
        ("hospitalityops-dev", "gold_42", "mlt_mart__rate_shop_p1"): (698, "gold"),
        ("hospitalityops", "silver_42", "mlt_lighthouse_ota__rates_p2"): (248800, "silver"),
        ("hospitalityops", "gold_42", "mlt_mart__rate_shop_p2"): (698, "gold"),
    }
    assert len(loaded_tables.tables(ctx)) == len(got)


def test_a_failed_extract_lists_the_streams_it_started(tmp_path, monkeypatch) -> None:
    ctx = _run(tmp_path, monkeypatch, fail_at="extract", environments=["development"])
    assert [(t["table"], t["rows"]) for t in loaded_tables.tables(ctx)] == [
        (BRONZE.format("rates_v2"), 6),
        (BRONZE.format("parity_list_v2"), 900),
    ]


def test_a_failed_dbt_run_lists_bronze_and_the_models_it_built(tmp_path, monkeypatch) -> None:
    ctx = _run(tmp_path, monkeypatch, fail_at="transform", environments=["development"])
    assert [(t["dataset"], t["rows"]) for t in loaded_tables.tables(ctx)] == [
        ("bronze_42", 6),
        ("bronze_42", 900),
        ("bronze_42", 163164),
        ("silver_42", 7),
    ]
