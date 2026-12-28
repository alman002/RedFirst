# RedFirst

A pytest plugin that learns which tests to run first. All tests remain in the queue.

[Interactive replay](https://alman002.github.io/RedFirst/) · [Benchmark](benchmarks/results.json)

## How the replay works

Each prediction uses only earlier cycles. See [the original ABB test histories](https://github.com/yourkevin/atcs-data) by Helge Spieker and the [data license](benchmarks/data/LICENSE).
