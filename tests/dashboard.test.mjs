import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { detected, fromReport, series, summarize } from "../docs/engine.mjs";

const read = (path) => JSON.parse(readFileSync(new URL(path, import.meta.url)));
test("the browser independently reproduces all eight Python comparisons", () => {
  const data = read("../docs/replay.json");
  const expected = read("../benchmarks/results.json").datasets;
  for (const [key, result] of Object.entries(expected)) {
    const cycles = data[key];
    assert.equal(cycles.length, result.evaluation_cycles);
    for (const [strategy, metrics] of Object.entries(result.strategies)) {
      const summary = summarize(cycles, strategy);
      assert.equal(summary.count, result.failing_cycles);
      assert.equal(+summary.time.toFixed(6), metrics.mean_normalized_ttf);
      assert.equal(+summary.recall.toFixed(6), metrics.mean_recall_at_20pct);
    }
    for (const { tests, orders } of cycles) {
      for (const order of Object.values(orders)) {
        assert.deepEqual(
          order.slice().sort((a, b) => a - b),
          tests.map((_, i) => i),
        );
      }
    }
  }
});

test("local reports restore collection order and drop incomplete rows", () => {
  const item = {
    name: "case",
    risk: 0.2,
    score: 1,
    runs: 2,
    failures: 1,
    seconds: 1,
    last_failed: true,
  };
  const data = {
    version: 1,
    mode: "reorder",
    predictions: [
      { ...item, position: 2, actual: { seconds: 1, outcome: "failed" } },
      { ...item, position: 1, actual: { seconds: null, outcome: "not_run" } },
      { ...item, position: 0, score: 0, actual: { seconds: 4, outcome: "passed" } },
    ],
  };
  const run = fromReport(data);
  assert.equal(run.omitted, 1);
  assert.equal(series(run, "recorded").first, 5);
  assert.equal(detected(series(run, "redfirst"), 0.2), 1);
  assert.equal(detected(series(run, "redfirst"), 0.199), 0);
  data.predictions[0].position = 0;
  assert.throws(() => fromReport(data));
  assert.throws(() => fromReport(null));
});
