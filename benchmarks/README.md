# What RedFirst measures

Each simulation starts with only a list of test IDs. A separate model for each project returns a score for every ID. Stable sorting preserves the original order on ties. Only after all four schedules are fixed does the evaluator use this cycle’s actual durations and verdicts to measure their outcomes and advance the model.

## Ranking and learning

The [online logistic model](../src/redfirst/model.py) shares seven weights across tests. For a test with `n` prior runs, `k` failures and `g` complete cycles since it last ran, the feature vector is

```text
[1, last_failed, (k + 0.5) / (n + 5), recent, unseen, 1 / sqrt(1 + n), recent / (1 + g)]
```

The recent-failure estimate starts at zero and moves 35% toward the latest binary verdict at each observation. The duration estimate starts at the first observation and moves 30% toward each new duration. An unseen test receives the median of stored duration estimates, or one second on an empty history.

```text
risk     = sigmoid(dot(weights, features))
priority = risk / max(estimated_seconds, 0.05 × median_seconds, 0.001)
```

The floor limits the influence of very short timings. The ratio follows the pairwise ordering rule for independent outcomes and fixed runtimes. For tests A and B, the expected time spent through the first failure or the end of the pair is `tA + (1 − pA) × tB` for A first. Comparing the reversed order gives `pA / tA ≥ pB / tB`. Real test failures may be correlated. This is a scheduling heuristic.

The initial intercept is −3, the last-failure weight is 1.5, and the others are zero. One batch AdaGrad step per cycle uses the sum of logistic-loss gradients divided by the square root of the batch size, learning rate 0.4 and epsilon 1e−8 inside the square root. All gradients use the same pre-cycle parameters and history. Only completed, labeled tests update their histories. No offline training service is involved. Scores have no separate calibration stage.

## Inputs and provenance

[Helge Spieker’s adaptive test case selection data](https://github.com/yourkevin/atcs-data/tree/85bae8b6dd58ef7d49c4c15690ba628a5187d4f7) provide the two industrial datasets. The [original study](https://arxiv.org/abs/1811.04122) describes the testing context. The [upstream MIT notice](data/LICENSE) covers the compact snapshots. The replay and models here use their own evaluation protocol.

| Input | Original rows | First observations | Warm-up cycles | Evaluated cycles | Evaluated tests |
| --- | ---: | ---: | ---: | ---: | ---: |
| Paint Control | 25,594 | 22,260 | 1–176 | 177–352 | 11,830 |
| IOF/ROL | 32,260 | 27,664 | 1–160 | 161–320 | 14,772 |

Counts come from the pinned files. The IOF/ROL row count differs from the upstream overview. Filtering retains the first CSV row for each `(Cycle, Name)` pair to avoid giving the scheduler knowledge of later repeats. Only `Cycle`, `Name`, `Duration` and `Verdict` survive. A verdict of 1 means failure. The recorded baseline uses source row order, which may differ from actual scheduling on parallel systems.

The [IOF/ROL timing reference](https://doi.org/10.1109/CONFLUENCE.2019.8776936) uses milliseconds. We assume the same units for Paint Control. Treat displayed clock times as approximations. The replay simulates serial execution with no launch or queue overhead.

## Interpreting the estimates

For each failing cycle we measure elapsed runtime **through completion** of the first failure, divided by the sum of all test durations. Every failing cycle has equal weight. A one-test cycle with a failure gets a value of 1 for every strategy. Clean cycles update the model and remain visible in the explorer. They have no time to first failure or failure recall, so they are excluded from those averages.

The table gives the average reduction in normalized time to first failure, in percentage points, with paired 95% moving-block bootstrap intervals. A positive difference favors RedFirst.

| Comparison | Paint Control | IOF/ROL |
| --- | ---: | ---: |
| Recorded order minus RedFirst | 18.91 [12.86, 26.76] | 7.05 [3.45, 10.97] |
| Last failure then shortest minus RedFirst | 0.56 [0.06, 1.21] | 0.74 [−0.23, 1.31] |

The evaluator samples consecutive blocks of seven evaluation cycles with replacement, truncates the final block to the original length, then conditions on failing cycles. It takes the 2.5th and 97.5th percentiles from 2,000 resamples with seed 2027. This describes variation in the observed paired differences. It keeps the original model trajectory fixed and cannot capture uncertainty from retraining or changing projects.

**Inspect a miss.** In [Paint cycle 194](https://alman002.github.io/RedFirst/?suite=paintcontrol&cycle=194), the recorded order finishes a failure at 39.05 seconds. RedFirst takes 49.06 seconds. Set the baseline to *Fastest first* or *Last failed first* to see which part of the scheduling decision helped on that cycle.

The [results file](results.json) records input hashes, medians, means, paired intervals, and wins, ties and losses. [Browser tests](../tests/dashboard.test.mjs) recompute all eight strategy and dataset combinations from the published schedules.
