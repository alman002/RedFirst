"""Opt-in pytest collection ordering and history capture."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

import pytest

from .model import Model, Prediction

CACHE_KEY = "redfirst/model-v1"


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("redfirst")
    group.addoption(
        "--redfirst",
        action="store_true",
        help="Order tests by RedFirst priority and record outcomes.",
    )
    group.addoption(
        "--redfirst-observe",
        action="store_true",
        help="Record outcomes without changing the test order.",
    )
    group.addoption("--redfirst-report", metavar="PATH", help="Write a JSON report to a new file.")


@pytest.hookimpl(trylast=True)
def pytest_configure(config: pytest.Config) -> None:
    reorder = config.getoption("redfirst")
    observe = config.getoption("redfirst_observe")
    report_path = config.getoption("redfirst_report")
    if not (reorder or observe):
        if report_path is not None:
            raise pytest.UsageError("--redfirst-report requires --redfirst or --redfirst-observe")
        return
    if reorder and observe:
        raise pytest.UsageError("Use either --redfirst or --redfirst-observe")
    if (
        hasattr(config, "workerinput")
        or config.getoption("numprocesses", 0)
        or config.getoption("dist", "no") != "no"
    ):
        raise pytest.UsageError(
            "RedFirst requires serial pytest execution. Disable xdist workers and distribution."
        )
    if getattr(config, "cache", None) is None:
        raise pytest.UsageError("RedFirst requires pytest's cacheprovider plugin")

    path = None
    if report_path is not None:
        if not report_path:
            raise pytest.UsageError("--redfirst-report requires a file path")
        path = config.invocation_params.dir / report_path
        if path.exists() or path.is_symlink():
            raise pytest.UsageError(f"RedFirst report path already exists: {path}")
        if not path.parent.is_dir():
            raise pytest.UsageError(f"RedFirst report directory does not exist: {path.parent}")

    config.pluginmanager.register(
        RedFirst(config, "reorder" if reorder else "observe", path), "redfirst-run"
    )


class RedFirst:
    def __init__(self, config: pytest.Config, mode: str, report_path: Path | None) -> None:
        self.cache = config.cache
        self.model = Model()
        cached = self.cache.get(CACHE_KEY, None)
        if cached is not None:
            try:
                self.model = Model.from_dict(cached)
            except ValueError:
                config.issue_config_time_warning(
                    pytest.PytestConfigWarning("RedFirst ignored invalid cached history"), 2
                )
        self.mode = mode
        self.report_path = report_path
        self.plan: list[tuple[pytest.Item, int, Prediction]] = []
        self.actual: dict[pytest.Item, tuple[str, float]] = {}
        self.phases: dict[str, tuple[str, float]] = {}
        self.learned = 0
        self.failures = 0

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, items: list[pytest.Item]):
        result = yield
        predictions = self.model.plan([item.nodeid for item in items])
        self.plan = [
            (item, position, prediction)
            for position, (item, prediction) in enumerate(zip(items, predictions, strict=True))
        ]
        if self.mode == "reorder" and any(prediction.runs for prediction in predictions):
            self.plan.sort(key=lambda entry: entry[2].score, reverse=True)
            items[:] = [item for item, _, _ in self.plan]
        return result

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item: pytest.Item):
        self.phases.clear()
        try:
            return (yield)
        finally:
            self.actual[item] = self._outcome()

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.when == "setup":
            self.phases.clear()
        outcome = report.outcome
        if hasattr(report, "wasxfail"):
            outcome = "xfailed" if report.skipped else "xpassed"
        # Pytest 9 emits subtest calls before the parent call with its inclusive duration.
        if report.when == "call" and self.phases.get("call", (None,))[0] == "failed":
            outcome = "failed"
        self.phases[report.when] = (outcome, report.duration)

    def _outcome(self) -> tuple[str, float]:
        seconds = sum(duration for _, duration in self.phases.values())
        if "setup" not in self.phases or "teardown" not in self.phases:
            return "incomplete", seconds
        if self.phases["setup"][0] == "passed" and "call" not in self.phases:
            return "incomplete", seconds
        outcomes = {outcome for outcome, _ in self.phases.values()}
        for outcome in ("failed", "xfailed", "xpassed", "skipped"):
            if outcome in outcomes:
                return outcome, seconds
        return ("passed" if outcomes == {"passed"} else "incomplete"), seconds

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        first_execution: dict[str, tuple[str, float]] = {}
        for item, outcome in self.actual.items():
            first_execution.setdefault(item.nodeid, outcome)
        rows = [
            (name, seconds, outcome == "failed")
            for name, (outcome, seconds) in first_execution.items()
            if outcome in {"passed", "failed"}
        ]
        if rows:
            self.model.learn(rows)
            self.cache.set(CACHE_KEY, self.model.to_dict())
        self.learned = len(rows)
        self.failures = sum(failed for _, _, failed in rows)

        if self.report_path is not None:
            try:
                self._write_report(self.report_path)
            except OSError as error:
                print(f"RedFirst could not write report: {error}", file=sys.stderr)
                if session.exitstatus == pytest.ExitCode.OK:
                    session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def _write_report(self, path: Path) -> None:
        predictions = []
        for item, position, prediction in self.plan:
            outcome, seconds = self.actual.get(item, ("not_run", None))
            predictions.append(
                {
                    "position": position,
                    "name": prediction.name,
                    "risk": prediction.risk,
                    "seconds": prediction.seconds,
                    "score": prediction.score,
                    "runs": prediction.runs,
                    "last_failed": prediction.last_failed,
                    "failures": prediction.failures,
                    "actual": {"outcome": outcome, "seconds": seconds},
                }
            )
        temporary = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, delete=False
            ) as report:
                temporary = Path(report.name)
                json.dump(
                    {"version": 1, "mode": self.mode, "predictions": predictions}, report, indent=2
                )
                report.write("\n")
            # Publish the complete report without overwriting a concurrently created file.
            os.link(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink()

    def pytest_terminal_summary(self, terminalreporter) -> None:
        terminalreporter.write_line(
            f"RedFirst ({self.mode}): {len(self.plan)} planned, {self.learned} learned, {self.failures} failed"
        )
