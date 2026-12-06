"""Execute a SyncPlan with Meltano subprocesses. No shell, no sourced env files."""

from __future__ import annotations

import json
import logging
import os
import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from lighthouse_connector import loaded_tables
from lighthouse_connector.plan import Command, SyncPlan, meltano, merge_env

log = logging.getLogger(__name__)

METRIC_PATTERN = re.compile(r"METRIC: (\{.*\})")
BRONZE_PATTERN = re.compile(r"BRONZE_PRESENT: (\[.*?\])")
# copy_bronze_tables' line for each table it copied into production (rows from the copy's metadata).
COPIED_PATTERN = re.compile(
    r"copied bronze [\w-]+\.(?P<dataset>\w+)\.(?P<table>\w+) -> (?P<project>[\w-]+) rows=(?P<rows>\d+)"
)


def dbt_target(root: Path) -> Path:
    """Where dbt writes run_results.json: Meltano's dbt-bigquery target_path (its default, set
    explicitly on every command as DBT_TARGET_PATH)."""
    return root / ".meltano" / "transformers" / "dbt" / "target"


class CopiedTables:
    """on_line for the bronze copy: {table: (project, dataset, rows)} for each table copied."""

    def __init__(self) -> None:
        self.copied: dict[str, tuple[str, str, int]] = {}

    def __call__(self, text: str) -> None:
        match = COPIED_PATTERN.search(text)
        if match:
            self.copied[match["table"]] = (match["project"], match["dataset"], int(match["rows"]))


class Runner(Protocol):
    def run(
        self,
        argv: Sequence[str],
        *,
        env: Mapping[str, str],
        cwd: Path,
        on_line: Callable[[str], None] | None = None,
        step: str | None = None,
    ) -> None: ...

    def output(self, argv: Sequence[str], *, env: Mapping[str, str], cwd: Path) -> str: ...


@dataclass
class RecordCounter:
    """Sum Singer SDK record_count metrics per stream from tap log lines."""

    records: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def observe(self, line: str) -> None:
        match = METRIC_PATTERN.search(line)
        if not match:
            return
        try:
            metric = json.loads(match.group(1))
        except json.JSONDecodeError:
            return
        if metric.get("metric") != "record_count":
            return
        tags = metric.get("tags") or {}
        stream = str(tags.get("stream") or "unknown")
        self.records[stream] += int(metric.get("value") or 0)


def bigquery_auth_env(environ: Mapping[str, str]) -> dict[str, str]:
    """Key file when one is configured; otherwise Application Default Credentials."""
    env: dict[str, str] = {}
    keyfile = environ.get("DBT_BIGQUERY_KEYFILE") or environ.get("TARGET_BIGQUERY_CREDENTIALS_PATH")
    if keyfile:
        if not Path(keyfile).is_file():
            raise FileNotFoundError(f"GCP credentials file not found: {keyfile}")
        env["DBT_BIGQUERY_KEYFILE"] = keyfile
        env["DBT_BIGQUERY_AUTH_METHOD"] = environ.get("DBT_BIGQUERY_AUTH_METHOD", "service-account")
    else:
        env["DBT_BIGQUERY_AUTH_METHOD"] = environ.get("DBT_BIGQUERY_AUTH_METHOD", "oauth")
    return env


class MeltanoSync:
    def __init__(
        self,
        project_root: Path,
        runner: Runner,
        *,
        base_env: Mapping[str, str] | None = None,
        system_db_uri: str | None = None,
        tables: Any | None = None,
    ) -> None:
        """tables: the run context whose metrics["loaded_tables"] gets each table a step writes
        (None: not reported, e.g. local runs)."""
        self.project_root = project_root
        self.runner = runner
        self.tables = tables
        env = dict(base_env if base_env is not None else os.environ)
        env["MELTANO_PROJECT_ROOT"] = str(project_root)
        env.pop("VIRTUAL_ENV", None)
        if system_db_uri:
            env["MELTANO_DATABASE_URI"] = system_db_uri
        env.update(bigquery_auth_env(env))
        env["DBT_TARGET_PATH"] = str(dbt_target(project_root))
        self.base_env = env

    def _env(self, command: Command) -> dict[str, str]:
        return merge_env(self.base_env, command.env)

    def _run(
        self, command: Command, on_line: Callable[[str], None] | None = None, *, step: str | None = None
    ) -> None:
        log.info("==> %s", command.name)
        self.runner.run(command.argv, env=self._env(command), cwd=self.project_root, on_line=on_line, step=step)

    def limit_to_bronze(self, command: Command) -> Command | None:
        """dbt builds only models whose bronze tables exist (a stream not scraped has none).

        All present: the command as planned. None present: None (skip).
        """
        if command.bronze_check is None:
            return command
        lines: list[str] = []
        self._run(command.bronze_check, lines.append, step="transform")
        found = [match for line in lines for match in BRONZE_PATTERN.findall(line)]
        if not found:
            raise RuntimeError(f"{command.bronze_check.name}: no BRONZE_PRESENT line in dbt output")
        present = set(json.loads(found[-1]))
        selectors = [selector for table, selector in command.bronze_selectors.items() if table in present]
        missing = sorted(set(command.bronze_selectors) - present)
        if not missing:
            return command
        if not selectors:
            return None
        log.info("==> %s: no bronze for %s; building models fed by the rest", command.name, ", ".join(missing))
        return Command(name=command.name, argv=[*command.argv, "--select", *selectors], env=command.env)

    def get_state(self, plan: SyncPlan) -> dict[str, Any] | None:
        out = self.runner.output(
            meltano(plan.scrape_env, "state", "get", plan.state_id),
            env=self.base_env,
            cwd=self.project_root,
        ).strip()
        if not out:
            return None
        start = out.find("{")
        return (json.loads(out[start:]) or None) if start >= 0 else None

    def set_state(self, plan: SyncPlan, state: dict[str, Any]) -> None:
        self.runner.run(
            meltano(plan.scrape_env, "state", "set", "--force", plan.state_id, json.dumps(state)),
            env=self.base_env,
            cwd=self.project_root,
        )

    def clear_state(self, plan: SyncPlan) -> None:
        self.runner.run(
            meltano(plan.scrape_env, "state", "clear", "--force", plan.state_id),
            env=self.base_env,
            cwd=self.project_root,
        )

    def execute(
        self,
        plan: SyncPlan,
        *,
        prior_state: dict[str, Any] | None,
        manage_state: bool,
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        """Run the plan. Returns (singer state after the scrape, metrics).

        manage_state=True: the caller owns bookmarks (runner). We seed Meltano's throwaway
        system database before the scrape and read the result back afterwards.
        manage_state=False: Meltano's project database owns bookmarks (local runs).
        """
        metrics: dict[str, Any] = {
            "scrape_environment": plan.scrape_env,
            "target_environments": plan.target_envs,
            "steps": [],
        }
        new_state: dict[str, Any] | None = None

        if plan.scrape is not None:
            if plan.reset_state:
                log.info("==> date-range backfill: starting %s from empty state", plan.slug)
                if not manage_state:
                    self.clear_state(plan)
            elif manage_state and prior_state:
                self.set_state(plan, prior_state)
            counter = RecordCounter()
            loaded = loaded_tables.StreamRows(counter.observe)
            try:
                self._run(plan.scrape, loaded, step="extract")
            finally:
                self._record_bronze(plan, loaded)
            metrics["steps"].append(plan.scrape.name)
            metrics["records"] = dict(counter.records)
            if manage_state:
                new_state = self.get_state(plan)

        if plan.copy_bronze is not None:
            copied = CopiedTables()
            try:
                self._run(plan.copy_bronze, copied, step="copy")
            finally:
                if self.tables is not None:
                    for table, (project, dataset, rows) in copied.copied.items():
                        loaded_tables.record(self.tables, table, project=project, dataset=dataset, rows=rows)
            metrics["steps"].append(plan.copy_bronze.name)

        for command in plan.transforms:
            selected = self.limit_to_bronze(command)
            if selected is None:
                log.info("==> %s skipped: none of this hotel's bronze tables exist", command.name)
                metrics.setdefault("skipped", []).append(command.name)
                continue
            if command.builds_project is not None and self.tables is not None:
                # loaded_tables.run_dbt through this sync's runner: clear dbt's last results, run,
                # then report what it built (also when the run fails part way).
                target = dbt_target(self.project_root)
                loaded_tables.clear_dbt_results(target)
                try:
                    self._run(selected, step="transform")
                finally:
                    loaded_tables.record_dbt(self.tables, target, project=command.builds_project)
            else:
                self._run(selected, step="transform")
            metrics["steps"].append(command.name)

        return new_state, metrics

    def _record_bronze(self, plan: SyncPlan, loaded: loaded_tables.StreamRows) -> None:
        """Each stream the scrape synced, as its bronze table in the scrape project."""
        if self.tables is None or plan.scrape is None or plan.bronze is None:
            return
        for stream in loaded.seen:
            table = plan.bronze.get(stream)
            if table is None:
                log.warning("==> no bronze table known for stream %s; not reported", stream)
                continue
            loaded_tables.record(
                self.tables,
                table,
                project=plan.bronze_project,
                dataset=plan.bronze_dataset,
                rows=loaded.rows_for(stream),
            )
