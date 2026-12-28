from types import SimpleNamespace

from benchmarks import replay


def test_snapshot_keeps_first_attempt_in_csv_order(tmp_path):
    raw = (
        b"Id;Name;Duration;LastRun;LastResults;Verdict;Cycle\n"
        b"1;B;3000;unused;unused;0;2\n"
        b"2;A;500;unused;unused;1;1\n"
        b"3;B;8000;unused;unused;1;2\n"
        b"4;A;2000;unused;unused;1;2\n"
    )
    snapshot = replay.compact_csv(raw)
    assert snapshot == replay.compact_csv(raw)
    path = tmp_path / "test.csv.gz"
    path.write_bytes(snapshot)
    assert replay.read_cycles(path) == [
        (1, [("A", 500, True)]),
        (2, [("B", 3000, False), ("A", 2000, True)]),
    ]


def test_replay_learns_after_planning_and_counts_only_completed_failures(monkeypatch):
    events = []
    latest = {}

    class SpyModel:
        def learn(self, rows):
            events.append(("learn", rows))
            latest.update((name, failed) for name, _, failed in rows)

        def plan(self, names):
            events.append(("plan", names))
            return [
                SimpleNamespace(
                    name=name,
                    risk=0.5,
                    seconds=4 if name == "B" else 1,
                    score=1 if name == "A" else 2,
                    runs=int(name in latest),
                    failures=int(latest.get(name, False)),
                    last_failed=latest.get(name, False),
                )
                for name in names
            ]

    monkeypatch.setattr(replay, "Model", SpyModel)
    summary, timeline = replay.replay(
        [
            (1, [("A", 1000, False), ("B", 1000, True)]),
            (2, [("A", 1000, False)]),
            (3, [("A", 7000, False), ("B", 2000, True), ("C", 1000, False)]),
            (4, [("B", 3000, False)]),
        ]
    )
    assert events == [
        ("learn", [("A", 1.0, False), ("B", 1.0, True)]),
        ("learn", [("A", 1.0, False)]),
        ("plan", ["A", "B", "C"]),
        ("learn", [("A", 7.0, False), ("B", 2.0, True), ("C", 1.0, False)]),
        ("plan", ["B"]),
        ("learn", [("B", 3.0, False)]),
    ]
    assert [cycle["cycle"] for cycle in timeline] == [3, 4]
    assert timeline[0]["tests"][1] == ["B", 2.0, 1, 0.5, 4, 1, 1, 1, 2]
    assert timeline[0]["orders"] == {"fastest": [0, 2, 1], "last": [1, 0, 2], "redfirst": [1, 2, 0]}
    assert summary["evaluation_cycles"] == 2
    assert summary["failing_cycles"] == summary["clean_cycles"] == summary["singleton_cycles"] == 1
    assert summary["strategies"]["recorded"]["mean_normalized_ttf"] == 0.9
    assert summary["strategies"]["recorded"]["mean_recall_at_20pct"] == 0
    assert summary["strategies"]["redfirst"]["mean_normalized_ttf"] == 0.2
    assert summary["strategies"]["redfirst"]["mean_recall_at_20pct"] == 1
    assert summary["strategies"]["redfirst"]["win_tie_loss_vs_recorded"] == {
        "wins": 1,
        "ties": 0,
        "losses": 0,
    }
    assert summary["strategies"]["redfirst"]["ttf_improvement_ci95"] == [0.7, 0.7]
    assert summary["strategies"]["redfirst"]["win_tie_loss_vs_last"] == {
        "wins": 0,
        "ties": 1,
        "losses": 0,
    }
    assert summary["strategies"]["redfirst"]["mean_ttf_improvement_vs_last"] == 0
    assert summary["strategies"]["redfirst"]["ttf_improvement_vs_last_ci95"] == [0, 0]
