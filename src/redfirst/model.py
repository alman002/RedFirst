"""A prequential, per-suite online ranker. No third-party numerical runtime."""

from dataclasses import asdict, dataclass
from math import exp, isfinite, sqrt
from statistics import median


@dataclass(frozen=True)
class Prediction:
    name: str
    risk: float
    seconds: float
    score: float
    runs: int
    failures: int
    last_failed: bool


@dataclass(frozen=True)
class History:
    runs: int = 0
    failures: int = 0
    last_failed: bool = False
    recent: float = 0.0
    seconds: float = 0.0
    seen: int = 0

    def features(self, cycle: int) -> tuple[float, ...]:
        return (
            1.0,
            float(self.last_failed),
            (self.failures + 0.5) / (self.runs + 5),
            self.recent,
            float(self.runs == 0),
            1 / sqrt(1 + self.runs),
            self.recent / (1 + cycle - self.seen),
        )

    def update(self, seconds: float, failed: bool, cycle: int) -> "History":
        return History(
            self.runs + 1,
            self.failures + failed,
            failed,
            0.65 * self.recent + 0.35 * failed,
            0.7 * self.seconds + 0.3 * seconds if self.runs else seconds,
            cycle,
        )


# A weak last-failure prior is useful before a project has produced training pairs.
INITIAL = (-3.0, 1.5, 0.0, 0.0, 0.0, 0.0, 0.0)


def _number(value: object, low: float, high: float) -> bool:
    return type(value) in (int, float) and low <= value <= high and isfinite(value)


class Model:
    def __init__(self) -> None:
        self.cycle = 0
        self.history: dict[str, History] = {}
        self.weights = list(INITIAL)
        self.squares = [0.0] * len(INITIAL)

    def _risk(self, features: tuple[float, ...]) -> float:
        logit = sum(w * x for w, x in zip(self.weights, features))
        return 1 / (1 + exp(-max(-35, min(35, logit))))

    def plan(self, names: list[str]) -> list[Prediction]:
        """Score in collection order without reading any outcome from this run."""
        typical = median(h.seconds for h in self.history.values()) if self.history else 1.0
        predictions = []
        for name in names:
            h = self.history.get(name, History())
            risk = self._risk(h.features(self.cycle))
            seconds = h.seconds if h.runs else typical
            # Keep timer noise in tiny tests from dominating failure evidence.
            score = risk / max(seconds, typical * 0.05, 0.001)
            predictions.append(
                Prediction(name, risk, seconds, score, h.runs, h.failures, h.last_failed)
            )
        return predictions

    def learn(self, rows: list[tuple[str, float, bool]]) -> None:
        """Apply one batch AdaGrad step and advance history only after scoring."""
        if not rows:
            return
        gradient = [0.0] * len(self.weights)
        updates = {}
        for name, seconds, failed in rows:
            if (
                not isinstance(name, str)
                or not name
                or name in updates
                or not _number(seconds, 0, 1e12)
                or type(failed) is not bool
            ):
                raise ValueError("Expected unique test IDs, nonnegative durations and bool labels")
            h = self.history.get(name, History())
            features = h.features(self.cycle)
            error = self._risk(features) - failed
            for j, x in enumerate(features):
                gradient[j] += error * x
            updates[name] = h.update(seconds, failed, self.cycle + 1)

        for j, total in enumerate(gradient):
            g = total / sqrt(len(rows))
            self.squares[j] += g * g
            self.weights[j] -= 0.4 * g / sqrt(self.squares[j] + 1e-8)
        self.history.update(updates)
        self.cycle += 1

    def to_dict(self) -> dict:
        return {
            "version": 1,
            "cycle": self.cycle,
            "weights": self.weights.copy(),
            "squares": self.squares.copy(),
            "history": {name: asdict(h) for name, h in self.history.items()},
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Model":
        """Validate cache data before it can affect ordering or arithmetic."""
        model = cls()
        try:
            n = data["cycle"]
            if (
                data["version"] != 1
                or type(n) is not int
                or not 0 <= n <= 10**12
                or not isinstance(data["history"], dict)
            ):
                raise ValueError("Invalid model schema")
            for key, lower in (("weights", -1e6), ("squares", 0)):
                values = data[key]
                if (
                    not isinstance(values, list)
                    or len(values) != len(INITIAL)
                    or not all(_number(x, lower, 1e24) for x in values)
                ):
                    raise ValueError("Invalid model parameters")
            model.cycle = n
            model.weights = data["weights"].copy()
            model.squares = data["squares"].copy()
            for name, row in data["history"].items():
                h = History(**row)
                if (
                    not isinstance(name, str)
                    or not name
                    or not all(type(x) is int for x in (h.runs, h.seen, h.failures))
                    or not 1 <= h.runs <= h.seen <= n
                    or not 0 <= h.failures <= h.runs
                    or type(h.last_failed) is not bool
                    or not _number(h.recent, 0, 1)
                    or not _number(h.seconds, 0, 1e12)
                ):
                    raise ValueError("Invalid test history")
                model.history[name] = h
        except (KeyError, TypeError) as exc:
            raise ValueError("Malformed model cache") from exc
        return model
