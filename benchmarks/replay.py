"""Replay the ABB test histories in chronological order."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import random
from pathlib import Path
from statistics import fmean, median
from typing import NamedTuple
from urllib.request import urlopen

from redfirst.model import Model

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "benchmarks" / "data"
SOURCE = (
    "https://raw.githubusercontent.com/yourkevin/atcs-data/85bae8b6dd58ef7d49c4c15690ba628a5187d4f7"
)
CHECKSUMS = {
    "paintcontrol": "cdf4c0c2bca580acaf7981f2608258cdf480ca821c88aa2eca6c2333c5c6b11a",
    "iofrol": "4efd94e87d4d3dca26970db5d4a5d7b0db75e5eb0c0cc1cc2807e5ad93a627b4",
}
COLUMNS = ("Cycle", "Name", "Duration", "Verdict")
STRATEGIES = ("recorded", "fastest", "last", "redfirst")
BLOCK_CYCLES = 7
BOOTSTRAP_SAMPLES = 2000
SEED = 2027

Execution = tuple[str, int, bool]
Cycle = tuple[int, list[Execution]]


class Metrics(NamedTuple):
    first_ms: int
    first_fraction: float
    recall: float


def compact_csv(raw: bytes) -> bytes:
    source = csv.DictReader(io.StringIO(raw.decode("utf-8"), newline=""), delimiter=";")
    compact = io.StringIO(newline="")
    writer = csv.writer(compact, lineterminator="\n")
    writer.writerow(COLUMNS)
    seen = set()
    for row in source:
        key = (int(row["Cycle"]), row["Name"])
        if key not in seen:
            seen.add(key)
            writer.writerow([row[column] for column in COLUMNS])
    compressed = io.BytesIO()
    with gzip.GzipFile(fileobj=compressed, mode="wb", filename="", mtime=0) as stream:
        stream.write(compact.getvalue().encode("utf-8"))
    return compressed.getvalue()


def read_cycles(path: Path) -> list[Cycle]:
    cycles: dict[int, list[Execution]] = {}
    with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            cycle = int(row["Cycle"])
            execution = (row["Name"], int(row["Duration"]), row["Verdict"] == "1")
            cycles.setdefault(cycle, []).append(execution)
    return sorted(cycles.items())


def measure(rows: list[Execution], order: list[int], total_ms: int, failures: int) -> Metrics:
    elapsed_ms = 0
    first_ms = total_ms
    failures_at_budget = 0
    for index in order:
        _, duration_ms, failed = rows[index]
        elapsed_ms += duration_ms
        if failed:
            first_ms = min(first_ms, elapsed_ms)
            failures_at_budget += elapsed_ms * 5 <= total_ms
    return Metrics(first_ms, first_ms / total_ms, failures_at_budget / failures)


def improvement_interval(differences: list[float | None]) -> list[float] | None:
    # Sample consecutive evaluation cycles before conditioning on failures.
    rng = random.Random(SEED)
    count = len(differences)
    block_size = min(BLOCK_CYCLES, count)
    estimates = []
    for _ in range(BOOTSTRAP_SAMPLES):
        sample = []
        for offset in range(0, count, block_size):
            start = rng.randrange(count - block_size + 1)
            take = min(block_size, count - offset)
            sample.extend(value for value in differences[start : start + take] if value is not None)
        if sample:
            estimates.append(fmean(sample))
    if not estimates:
        return None
    estimates.sort()
    last = len(estimates) - 1
    return [round(estimates[int(last * pct)], 6) for pct in (0.025, 0.975)]


def compare(
    cycles: list[dict[str, Metrics]], strategy: str, baseline: str
) -> tuple[dict[str, int], float | None, list[float] | None]:
    pairs = [(cycle[strategy], cycle[baseline]) for cycle in cycles if cycle]
    wins = sum(result.first_ms < reference.first_ms for result, reference in pairs)
    ties = sum(result.first_ms == reference.first_ms for result, reference in pairs)
    counts = {"wins": wins, "ties": ties, "losses": len(pairs) - wins - ties}
    if not pairs:
        return counts, None, None
    differences = [
        cycle[baseline].first_fraction - cycle[strategy].first_fraction if cycle else None
        for cycle in cycles
    ]
    improvement = round(fmean(value for value in differences if value is not None), 6)
    return counts, improvement, improvement_interval(differences)


def summarize(cycles: list[dict[str, Metrics]]) -> dict:
    strategies = {}
    for name in STRATEGIES:
        results = [cycle[name] for cycle in cycles if cycle]
        times = [result.first_fraction for result in results]
        counts, improvement, interval = compare(cycles, name, "recorded")
        strategies[name] = {
            "mean_normalized_ttf": round(fmean(times), 6) if times else None,
            "median_normalized_ttf": round(median(times), 6) if times else None,
            "mean_recall_at_20pct": round(fmean(result.recall for result in results), 6)
            if results
            else None,
            "win_tie_loss_vs_recorded": counts,
            "mean_ttf_improvement_vs_recorded": improvement,
            "ttf_improvement_ci95": interval,
        }
    counts, improvement, interval = compare(cycles, "redfirst", "last")
    strategies["redfirst"].update(
        {
            "win_tie_loss_vs_last": counts,
            "mean_ttf_improvement_vs_last": improvement,
            "ttf_improvement_vs_last_ci95": interval,
        }
    )
    return strategies


def replay(cycles: list[Cycle]) -> tuple[dict, list[dict]]:
    model = Model()
    warmup = len(cycles) // 2
    evaluation = []
    timeline = []
    for index, (cycle, rows) in enumerate(cycles):
        batch = [(name, duration_ms / 1000, failed) for name, duration_ms, failed in rows]
        if index >= warmup:
            predictions = model.plan([name for name, _, _ in batch])
            recorded = list(range(len(rows)))
            orders = {
                "fastest": sorted(recorded, key=lambda i: predictions[i].seconds),
                "last": sorted(
                    recorded, key=lambda i: (not predictions[i].last_failed, predictions[i].seconds)
                ),
                "redfirst": sorted(recorded, key=lambda i: -predictions[i].score),
            }
            tests = [
                [
                    name,
                    seconds,
                    int(failed),
                    round(prediction.risk, 8),
                    round(prediction.seconds, 8),
                    prediction.runs,
                    prediction.failures,
                    int(prediction.last_failed),
                    round(prediction.score, 8),
                ]
                for (name, seconds, failed), prediction in zip(batch, predictions, strict=True)
            ]
            timeline.append({"cycle": cycle, "tests": tests, "orders": orders})
            failures = sum(failed for _, _, failed in rows)
            total_ms = sum(duration_ms for _, duration_ms, _ in rows)
            evaluation.append(
                {
                    key: measure(rows, order, total_ms, failures)
                    for key, order in {"recorded": recorded, **orders}.items()
                }
                if failures
                else {}
            )
        model.learn(batch)
    failing = sum(bool(cycle) for cycle in evaluation)
    return {
        "warmup_cycles": warmup,
        "evaluation_cycles": len(evaluation),
        "failing_cycles": failing,
        "clean_cycles": len(evaluation) - failing,
        "singleton_cycles": sum(len(cycle["tests"]) == 1 for cycle in timeline),
        "strategies": summarize(evaluation),
    }, timeline


def refresh_data() -> None:
    snapshots = {}
    for name, digest in CHECKSUMS.items():
        with urlopen(f"{SOURCE}/{name}.csv", timeout=30) as response:
            raw = response.read()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"SHA-256 mismatch for {name}.csv")
        snapshots[name] = compact_csv(raw)
    for name, snapshot in snapshots.items():
        (DATA / f"{name}.csv.gz").write_bytes(snapshot)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--refresh", action="store_true", help="update snapshots from verified upstream CSVs"
    )
    mode.add_argument("--check", action="store_true", help="check both reports without writing")
    args = parser.parse_args()

    if args.refresh:
        refresh_data()
    datasets = {}
    timeline = {}
    for name, digest in CHECKSUMS.items():
        summary, timeline[name] = replay(read_cycles(DATA / f"{name}.csv.gz"))
        datasets[name] = {"source_url": f"{SOURCE}/{name}.csv", "source_sha256": digest, **summary}
    results = {
        "methodology": {
            "clock": "Interpret ABB Duration as milliseconds. This is documented for IOF/ROL and assumed for Paint Control's shared format. Replay times are in seconds.",
            "clock_reference": "https://doi.org/10.1109/CONFLUENCE.2019.8776936",
            "history": "First CSV row per test per cycle. Warm up on the first half of cycles, then plan each cycle before learning its results.",
            "metrics": "Evaluate failing cycles, including singletons. TTF is the fraction of suite runtime at first failure completion. Recall counts failures completed by 20% of suite runtime.",
            "improvement": "Baseline normalized TTF minus strategy normalized TTF. Positive values favor the strategy.",
            "bootstrap": {
                "type": "paired moving-block percentile interval over evaluation cycles",
                "block_cycles": BLOCK_CYCLES,
                "samples": BOOTSTRAP_SAMPLES,
                "seed": SEED,
            },
        },
        "datasets": datasets,
    }
    reports = {
        "benchmarks/results.json": json.dumps(results, indent=2, allow_nan=False),
        "docs/replay.json": json.dumps(timeline, separators=(",", ":"), allow_nan=False),
    }
    for filename, report in reports.items():
        path = ROOT / filename
        encoded = (report + "\n").encode("utf-8")
        if not args.check:
            path.write_bytes(encoded)
        elif not path.is_file() or path.read_bytes() != encoded:
            parser.exit(1, f"{filename} is stale. Run python -m benchmarks.replay.\n")
    print(
        "Replay reports match."
        if args.check
        else "Wrote benchmarks/results.json and docs/replay.json."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
