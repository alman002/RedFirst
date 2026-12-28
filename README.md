# RedFirst

[![Verify](https://github.com/alman002/RedFirst/actions/workflows/ci.yml/badge.svg)](https://github.com/alman002/RedFirst/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776ab)](pyproject.toml)
[![MIT](https://img.shields.io/badge/license-MIT-555)](LICENSE)

**How soon can a developer see the first failure?** RedFirst learns from previous pytest runs and puts tests with high estimated failure risk per second near the front. It keeps every collected test in the queue. The plugin needs only pytest and the Python standard library.

**[Try the interactive replay](https://alman002.github.io/RedFirst/)** · [Watch it lose](https://alman002.github.io/RedFirst/?suite=paintcontrol&cycle=194) · [Inspect the model](src/redfirst/model.py) · [Get the release](https://github.com/alman002/RedFirst/releases/tag/v0.1.0)

[![Replay of cycle 179. At one fifth of the runtime, RedFirst has found 10 of 15 failures and the recorded order has found one.](https://raw.githubusercontent.com/alman002/RedFirst/main/docs/replay.png)](https://alman002.github.io/RedFirst/?suite=paintcontrol&cycle=179)

Drag the timeline, switch between three baselines, or select a test to inspect its prior outcomes and duration estimate. The chart replays recorded durations in a different order. Finishing the entire suite still takes the same simulated time.

## Try it in a project

Use an environment with Python 3.10+, Git and a serial pytest suite whose tests are independent.

```bash
python -m pip install "redfirst @ git+https://github.com/alman002/RedFirst.git@v0.1.0"
pytest --redfirst-observe
pytest --redfirst --redfirst-report=redfirst-report.json
```

1. **Observe** records outcomes in the existing order. A cold `--redfirst` run also preserves collection order.
2. **Rank** uses the previous history, runs the suite and updates the model once. Pytest still reports failures and controls its exit status.
3. **Inspect** the JSON using *Open report* in the [replay](https://alman002.github.io/RedFirst/). The browser processes the file locally, up to 16 MiB. Each export needs a fresh path. The comparison includes only completed passes and failures.

Plain `pytest` leaves RedFirst inactive. It stores history under `.pytest_cache/v/redfirst/model-v1`. Remove just that file to reset. Keep reports and caches private when test IDs include sensitive parameters.

## Use in GitHub Actions

After checkout, Python setup and installation of your test dependencies, add one step to a job on an Ubuntu runner.

```yaml
- uses: alman002/RedFirst@v0.1.0
```

The [action](action.yml) installs the plugin, restores the job’s latest model, and runs `python -m pytest --redfirst`. Push builds save model history even after test failures. Pull requests can read the cache but the action skips saving on them. It expects pytest's default cache directory at the repository root. Use separate job IDs for distinct suites sharing an OS and Python version. Concurrent jobs can produce divergent histories. Only use shared caches for test IDs safe to expose to repository readers. [See it run in this project](.github/workflows/ci.yml).

## How the replay works

The benchmark processes **49,924 test executions in 672 historical CI cycles** from the [ABB Paint Control and IOF/ROL datasets](https://github.com/yourkevin/atcs-data/tree/85bae8b6dd58ef7d49c4c15690ba628a5187d4f7). We keep the first observed row per test and cycle. Each history starts from a fresh model. The first half warms it up. On every subsequent cycle, the model ranks tests before seeing any of that cycle’s durations or outcomes, then learns from that cycle. All **336 evaluation cycles** are available in the demo.

First failure is the share of a cycle’s total test duration elapsed when its first failed test finishes. Recall at 20% is the share of all its failures found within the first fifth of that time budget. The table averages each metric across **151 failing Paint cycles** and **133 failing IOF/ROL cycles**, including singletons.

| Scheduling policy | Paint first failure ↓ | Paint recall ↑ | IOF/ROL first failure ↓ | IOF/ROL recall ↑ |
| --- | ---: | ---: | ---: | ---: |
| Recorded CSV order | 24.48% | 32.29% | 29.64% | 16.46% |
| Shortest estimated duration | 23.51% | 26.57% | 25.92% | 24.39% |
| Last failure, then shortest | 6.13% | 68.51% | 23.32% | 32.29% |
| **RedFirst** | **5.57%** | **73.17%** | **22.59%** | **40.82%** |

**The simple heuristic is competitive.** On Paint, RedFirst beat last-failure-first on 25 cycles, tied on 73 and lost on 53. A few larger gains improved its average. On IOF/ROL the paired interval for the mean advantage over that heuristic includes zero. Simulated outcomes assume order-independent tests, fixed durations and one worker. These traces do not establish a speedup on another project.

[Data, algorithm and uncertainty](benchmarks/README.md) · [Machine-readable results](benchmarks/results.json) · [Replay implementation](benchmarks/replay.py)

## Limits

- Use serial execution. RedFirst rejects active xdist workers. Reordering can expose dependencies between tests and change shared fixture overhead.
- Pytest filters and stop flags still apply. Skips, expected failures, non-strict unexpected passes and incomplete tests do not train the model. A repeated node ID contributes only its first execution.
- A frequently flaky test can rank highly. The risk score estimates failure propensity and does not distinguish flaky behavior from a regression. New or renamed tests start without per-test history.

## Reproduce from a checkout

```bash
git clone https://github.com/alman002/RedFirst.git
cd RedFirst
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m pytest -q
python -m benchmarks.replay --check
node --test tests/dashboard.test.mjs
python -m http.server 8000 --bind 127.0.0.1 -d docs
```

Open [localhost:8000](http://127.0.0.1:8000). The replay uses the bundled compact inputs. Node 20+ is only needed for the browser-math cross-check. Run `python -m benchmarks.replay` to regenerate both reports or add `--refresh` to fetch and verify the pinned CSV files.

[MIT code](LICENSE) · [Data license](benchmarks/data/LICENSE) · [Geist fonts](docs/fonts/OFL.txt)
