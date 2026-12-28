import json
from math import isfinite

import pytest

from redfirst.model import Model


def test_cold_start_and_lookahead():
    model = Model()
    first = model.plan(["a", "b"])
    assert first[0].score == first[1].score
    assert model.cycle == 0
    model.learn([("a", 1.0, True), ("b", 1.0, False)])
    a, b = model.plan(["a", "b"])
    assert a.risk > b.risk
    assert a.score > b.score
    assert a.last_failed and not b.last_failed
    assert (a.runs, a.failures) == (1, 1)
    assert first[0].runs == 0
    assert model.plan(["b", "a"]) == [b, a]
    assert model.cycle == 1


def test_same_history_different_cost_and_unknown_duration():
    model = Model()
    model.learn([("slow", 8.0, False), ("fast", 0.0, False)])
    slow, fast, fresh = model.plan(["slow", "fast", "fresh"])
    assert slow.risk == fast.risk
    assert fast.score > slow.score
    assert isfinite(fast.score)
    assert fresh.seconds == 4.0 and fresh.runs == 0


def test_order_independent_batch_and_resume():
    model = Model()
    model.learn([("one", 0.2, True), ("two", 0.5, False)])
    other = Model.from_dict(json.loads(json.dumps(model.to_dict())))
    batch = [("two", 0.2, True), ("new", 0.4, False)]
    model.learn(batch)
    other.learn(batch[::-1])
    assert model.to_dict() == other.to_dict()
    one, two = other.plan(["one", "two"])
    assert one.runs == 1 and two.runs == 2
    assert two.seconds == pytest.approx(0.41)


def test_coefficients_learn_from_previous_cycles():
    model = Model()
    for _ in range(50):
        model.learn([("green", 1, False), ("red", 1, True)])
    green, red = model.plan(["green", "red"])
    assert red.risk > 0.9 and green.risk < 0.1
    for _ in range(20):
        model.learn([("green", 1, True), ("red", 1, False)])
    green, red = model.plan(["green", "red"])
    assert green.risk > red.risk


@pytest.mark.parametrize("bad", [(-1, False), (float("nan"), True), (2, "no"), (True, False)])
def test_invalid_batch_is_atomic(bad):
    model = Model()
    before = model.to_dict()
    with pytest.raises(ValueError):
        model.learn([("valid", 1.0, False), ("other", *bad)])
    with pytest.raises(ValueError):
        model.learn([("x", 0.0, True), ("x", 1.0, False)])
    model.learn([])
    assert model.to_dict() == before


@pytest.mark.parametrize(
    "patch",
    [
        {"version": 0},
        {"weights": [0]},
        {"squares": [-1] * 7},
        {"weights": [float("nan")] * 7},
        {"history": {"test": {"seen": 33, "runs": 1}}},
        {"cycle": "1"},
        {"history": []},
    ],
)
def test_invalid_cache_never_drives_ranking(patch):
    with pytest.raises(ValueError):
        Model.from_dict({**Model().to_dict(), **patch})
