import json
import os
import subprocess
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "src"
CACHE = Path(".pytest_cache/v/redfirst/model-v1")


def run_pytest(directory, *options):
    env = os.environ.copy()
    env.update(
        PYTHONPATH=str(SOURCE),
        PYTEST_ADDOPTS="",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTEST_PLUGINS="",
        PYTHONDONTWRITEBYTECODE="1",
    )
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "redfirst.plugin", "--color=no", "-q", *options],
        cwd=directory,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )


def read_report(directory, name):
    return json.loads((directory / name).read_text(encoding="utf-8"))


def test_opt_in_observe_and_reorder_across_processes(tmp_path):
    (tmp_path / "conftest.py").write_text(
        """\
import pytest

@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport():
    report = yield
    report.duration = 0.01
    return report
""",
        encoding="utf-8",
    )
    (tmp_path / "test_sample.py").write_text(
        'def test_first(): pass\ndef test_failure(): assert False, "private failure text"\ndef test_last(): pass\n',
        encoding="utf-8",
    )
    first, failure, last = [f"test_sample.py::test_{name}" for name in ("first", "failure", "last")]
    normal = run_pytest(tmp_path)
    assert normal.returncode == 1, normal.stderr
    assert "RedFirst" not in normal.stdout
    assert not (tmp_path / CACHE).exists()

    cold = run_pytest(tmp_path, "--redfirst", "--redfirst-report=cold.json")
    assert cold.returncode == 1, cold.stderr
    assert "3 planned, 3 learned, 1 failed" in cold.stdout
    report = read_report(tmp_path, "cold.json")
    assert report["version"] == 1
    assert report["mode"] == "reorder"
    assert [item["name"] for item in report["predictions"]] == [first, failure, last]
    assert [item["position"] for item in report["predictions"]] == [0, 1, 2]
    assert all(item["runs"] == 0 for item in report["predictions"])
    assert "private failure text" not in (tmp_path / "cold.json").read_text(encoding="utf-8")

    observed = run_pytest(tmp_path, "--redfirst-observe", "--redfirst-report=observe.json")
    assert observed.returncode == 1, observed.stderr
    report = read_report(tmp_path, "observe.json")
    assert report["mode"] == "observe"
    assert [item["name"] for item in report["predictions"]] == [first, failure, last]
    assert [item["runs"] for item in report["predictions"]] == [1, 1, 1]

    ordered = run_pytest(tmp_path, "--redfirst", "--redfirst-report=warm.json", "-x")
    assert ordered.returncode == 1, ordered.stderr
    predictions = read_report(tmp_path, "warm.json")["predictions"]
    assert predictions[0]["name"] == failure
    assert predictions[0]["position"] == 1
    assert predictions[0]["runs"] == 2
    assert predictions[0]["last_failed"] is True
    assert predictions[0]["actual"]["outcome"] == "failed"
    assert {item["name"] for item in predictions[1:]} == {first, last}
    assert all(
        item["actual"] == {"outcome": "not_run", "seconds": None} for item in predictions[1:]
    )

    cache = (tmp_path / CACHE).read_bytes()
    normal = run_pytest(tmp_path, "-x", "-vv")
    assert normal.returncode == 1, normal.stderr
    assert normal.stdout.index(f"{first} PASSED") < normal.stdout.index(f"{failure} FAILED")
    assert (tmp_path / CACHE).read_bytes() == cache


def test_phase_durations_and_outcomes(tmp_path):
    (tmp_path / "conftest.py").write_text(
        """\
import pytest

@pytest.fixture
def failing_setup():
    raise RuntimeError("setup failed")

@pytest.fixture
def failing_teardown():
    yield
    raise RuntimeError("teardown failed")

@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport():
    report = yield
    report.duration = {"setup": 0.25, "call": 0.5, "teardown": 1.0}[report.when]
    return report
""",
        encoding="utf-8",
    )
    (tmp_path / "test_sample.py").write_text(
        """\
import pytest

def test_pass(): pass
def test_setup(failing_setup): pass
def test_teardown(failing_teardown): pass

@pytest.mark.skip
def test_skip(): pass

@pytest.mark.xfail
def test_expected_fail(): assert False

@pytest.mark.xfail
def test_unexpected_pass(): pass

@pytest.mark.xfail(run=False)
def test_expected_fail_without_call(): pass
""",
        encoding="utf-8",
    )
    result = run_pytest(tmp_path, "--redfirst-observe", "--redfirst-report=report.json")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "7 planned, 3 learned, 2 failed" in result.stdout
    predictions = read_report(tmp_path, "report.json")["predictions"]
    assert [(item["actual"]["outcome"], item["actual"]["seconds"]) for item in predictions] == [
        ("passed", 1.75),
        ("failed", 1.25),
        ("failed", 1.75),
        ("skipped", 1.25),
        ("xfailed", 1.75),
        ("xpassed", 1.75),
        ("xfailed", 1.25),
    ]
    result = run_pytest(
        tmp_path, "--redfirst-observe", "--redfirst-report=history.json", "--collect-only"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert [item["runs"] for item in read_report(tmp_path, "history.json")["predictions"]] == [
        1,
        1,
        1,
        0,
        0,
        0,
        0,
    ]


def test_collect_only_and_incomplete_tests_do_not_train(tmp_path):
    (tmp_path / "test_sample.py").write_text("def test_example(): pass\n", encoding="utf-8")
    for option, outcome in (("--collect-only", "not_run"), ("--setup-only", "incomplete")):
        name = f"{outcome}.json"
        result = run_pytest(tmp_path, "--redfirst", option, f"--redfirst-report={name}")
        assert result.returncode == 0, result.stdout + result.stderr
        assert not (tmp_path / CACHE).exists()
        assert read_report(tmp_path, name)["predictions"][0]["actual"]["outcome"] == outcome


def test_duplicate_nodeids_are_reported_but_learned_once(tmp_path):
    (tmp_path / "test_sample.py").write_text(
        """\
count = 0

def test_example():
    global count
    count += 1
    assert count == 1
""",
        encoding="utf-8",
    )
    result = run_pytest(
        tmp_path,
        "--redfirst",
        "--redfirst-report=duplicate.json",
        "--keep-duplicates",
        "test_sample.py",
        "test_sample.py",
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "2 planned, 1 learned, 0 failed" in result.stdout
    predictions = read_report(tmp_path, "duplicate.json")["predictions"]
    assert [item["position"] for item in predictions] == [0, 1]
    assert [item["actual"]["outcome"] for item in predictions] == ["passed", "failed"]


def test_report_never_overwrites_a_file(tmp_path):
    report = tmp_path / "report.json"
    report.write_text("existing report", encoding="utf-8")
    result = run_pytest(tmp_path, "--redfirst", "--redfirst-report=report.json")
    assert result.returncode == 4, result.stdout + result.stderr
    assert "report path already exists" in result.stderr
    assert report.read_text(encoding="utf-8") == "existing report"

    report.unlink()
    (tmp_path / "test_sample.py").write_text(
        'from pathlib import Path\ndef test_example(): Path("report.json").write_text("created during pytest")\n',
        encoding="utf-8",
    )
    result = run_pytest(tmp_path, "--redfirst", "--redfirst-report=report.json")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "RedFirst could not write report" in result.stderr
    assert report.read_text(encoding="utf-8") == "created during pytest"


def test_flags_require_a_supported_configuration(tmp_path):
    (tmp_path / "conftest.py").write_text(
        'def pytest_addoption(parser): parser.addoption("--numprocesses", type=int, default=0)\n',
        encoding="utf-8",
    )
    for options, message in (
        (("--redfirst", "--redfirst-observe"), "Use either"),
        (("--redfirst-report=report.json",), "requires --redfirst"),
        (("--redfirst", "-p", "no:cacheprovider"), "requires pytest's cacheprovider"),
        (("--redfirst", "--numprocesses=2"), "requires serial pytest execution"),
    ):
        result = run_pytest(tmp_path, *options)
        assert result.returncode == 4, result.stdout + result.stderr
        assert message in result.stderr


def test_failed_subtest_survives_parent_call(tmp_path):
    import pytest

    if pytest.version_tuple[0] < 9:
        pytest.skip("Built-in subtests require pytest 9")
    (tmp_path / "test_example.py").write_text(
        """def test_nested(subtests):
    for i in (0, 1):
        with subtests.test(i=i):
            assert i == 1
""",
        encoding="utf-8",
    )
    result = run_pytest(tmp_path, "--redfirst", "--redfirst-report=nested.json")
    assert result.returncode == 1
    assert "1 planned, 1 learned, 1 failed" in result.stdout
    assert read_report(tmp_path, "nested.json")["predictions"][0]["actual"]["outcome"] == "failed"
