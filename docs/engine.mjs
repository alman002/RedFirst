// Compact replay rows: node ID, actual seconds, failure, risk, estimated seconds,
// previous runs, previous failures, last failure flag, priority.
export function fromReport(report) {
  const fail = () => {
    throw new Error("Choose a complete RedFirst v1 JSON report.");
  };
  const finite = (n) => Number.isFinite(n) && n >= 0 && n <= 1e12;
  const count = (n) => Number.isSafeInteger(n) && n >= 0;
  if (
    report?.version !== 1 ||
    !["observe", "reorder"].includes(report.mode) ||
    !Array.isArray(report.predictions)
  )
    fail();
  const positions = new Set();
  const tests = [];
  const outcomes = ["passed", "failed", "xpassed", "xfailed", "skipped", "incomplete", "not_run"];
  for (const p of report.predictions) {
    if (
      !p ||
      typeof p.name !== "string" ||
      !p.name ||
      !count(p.position) ||
      positions.has(p.position) ||
      p.position >= report.predictions.length ||
      !finite(p.risk) ||
      p.risk > 1 ||
      !finite(p.seconds) ||
      !finite(p.score) ||
      !count(p.runs) ||
      !count(p.failures) ||
      p.failures > p.runs ||
      typeof p.last_failed !== "boolean" ||
      !outcomes.includes(p.actual?.outcome)
    )
      fail();
    positions.add(p.position);
    if (!["passed", "failed"].includes(p.actual.outcome)) continue;
    if (!finite(p.actual.seconds)) fail();
    tests.push(p);
  }
  if (!tests.length) throw new Error("No completed passes or failures in this report.");
  tests.sort((a, b) => a.position - b.position);
  const indexes = tests.map((_, i) => i);
  const byTime = (a, b) => tests[a].seconds - tests[b].seconds;
  return {
    cycle: "Local",
    omitted: positions.size - tests.length,
    tests: tests.map((p) => [
      p.name,
      p.actual.seconds,
      Number(p.actual.outcome === "failed"),
      p.risk,
      p.seconds,
      p.runs,
      p.failures,
      Number(p.last_failed),
      p.score,
    ]),
    orders: {
      fastest: [...indexes].sort(byTime),
      last: [...indexes].sort((a, b) => tests[b].last_failed - tests[a].last_failed || byTime(a, b)),
      redfirst: [...indexes].sort((a, b) => tests[b].score - tests[a].score),
    },
  };
}

export function series(cycle, strategy) {
  const order = cycle.orders[strategy] ?? cycle.tests.map((_, i) => i);
  let elapsed = 0;
  const failures = [];
  for (const i of order) {
    const [, seconds, failed] = cycle.tests[i];
    elapsed += seconds;
    if (failed) failures.push(elapsed);
  }
  return { total: elapsed, failures, first: failures[0] };
}

// Only completed failures count. Tolerance covers summation noise at exact boundaries.
export function detected(run, fraction) {
  const cutoff = run.total * (fraction + 1e-12);
  let n = 0;
  while (n < run.failures.length && run.failures[n] <= cutoff) n++;
  return n;
}

export function summarize(cycles, strategy) {
  let time = 0,
    recall = 0,
    count = 0;
  for (const cycle of cycles) {
    const run = series(cycle, strategy);
    if (run.failures.length && run.total) {
      time += run.first / run.total;
      recall += detected(run, 0.2) / run.failures.length;
      count++;
    }
  }
  return { count, time: time / count, recall: recall / count };
}
