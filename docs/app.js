import { detected, fromReport, series, summarize } from "./engine.mjs";

const $ = (id) => document.getElementById(id);
const names = {
  recorded: "Recorded order",
  fastest: "Fastest first",
  last: "Last failed first",
  redfirst: "RedFirst",
};
const projects = { paintcontrol: "ABB Paint Control", iofrol: "ABB IOF/ROL" };
const datasets = {};
const pct = (n) => (n * 100).toFixed(1) + "%";
const padding = (n) => String(n).padStart(2, "0");
const duration = (s) => {
  if (s === undefined) return "—";
  if (s < 1) return +(s * 1000).toFixed(2) + "ms";
  if (s < 60) return +s.toFixed(2) + "s";
  const seconds = Math.round(s);
  return Math.floor(seconds / 60) + "m " + padding(seconds % 60) + "s";
};
function clock(s) {
  if (model.total < 1) return duration(s);
  if (model.total < 60) return s.toFixed(2) + "s";
  const value = Math.round(s);
  return padding(Math.floor(value / 60)) + ":" + padding(value % 60);
}
const current = () => datasets[$("dataset").value][Number($("cycle").value)];
let model,
  other,
  page = 0,
  timer,
  scale;
const size = 8;

function setProject(key, cycle) {
  $("dataset").value = key;
  const cycles = datasets[key];
  $("cycle").replaceChildren(
    ...cycles.map((c, i) => new Option(key === "local" ? "Local run" : "Cycle " + c.cycle, i)),
  );
  $("cycle").selectedIndex = Math.max(
    0,
    cycles.findIndex((c) => c.cycle === cycle),
  );
  $("context").textContent =
    key === "local"
      ? "Your report stays in this tab. Only completed passes and failures are compared."
      : "An online model ranks tests by failure risk per second. Compare the two queues.";
  $("cycle").disabled = key === "local";
  renderCycle();
}

function renderCycle() {
  stop();
  const cycle = current();
  const local = $("dataset").value === "local";
  $("prev").disabled = $("cycle").selectedIndex === 0;
  $("next").disabled = $("cycle").selectedIndex === $("cycle").length - 1;
  model = series(cycle, "redfirst");
  $("totals").textContent =
    cycle.tests.length +
    (cycle.tests.length === 1 ? " test" : " tests") +
    "  ·  " +
    model.failures.length +
    (model.failures.length === 1 ? " failure" : " failures");
  $("query").value = "";
  $("onlyFailed").setAttribute("aria-pressed", "false");
  $("note").textContent =
    (local
      ? cycle.omitted + " unscored or unfinished cases omitted. Ranks use the remaining cases. "
      : "This replay uses historical outcomes. ") +
    "Select a row to inspect the evidence available before the run. Risk is a model estimate.";
  $("budget").value = 200;
  page = 0;
  renderComparison();
  renderQueue();
}

function renderComparison() {
  stop();
  const key = $("baseline").value;
  const cycle = current();
  other = series(cycle, key);
  $("compName").textContent = names[key];
  $("rfTime").textContent = duration(model.first);
  $("compTime").textContent = duration(other.first);
  const gap = other.first - model.first;
  const tied = Math.abs(gap) < 1e-9;
  const valid = model.failures.length > 0;
  const difference = valid && !tied ? duration(Math.abs(gap)) : valid ? "Tie" : "Clean run";
  $("advantage").innerHTML = difference.replace(/ms|m|s/g, (unit) => "<small>" + unit + "</small>");
  $("delta").textContent = !valid
    ? "No failures in either order"
    : tied
      ? "Same time to first failure"
      : gap > 0
        ? "Earlier with RedFirst"
        : "Later with RedFirst";
  $("delta").classList.toggle("loss", gap < -1e-9);
  $("duration").textContent = clock(model.total);
  $("outOf").textContent = "of " + model.failures.length;
  draw();
  const url = new URL(location.href);
  url.search = "";
  if ($("dataset").value !== "local") {
    url.searchParams.set("suite", $("dataset").value);
    url.searchParams.set("cycle", cycle.cycle);
    if (key !== "recorded") url.searchParams.set("vs", key);
  }
  if (url.href !== location.href) history.replaceState(null, "", url);
}

function draw() {
  if (!model) return;
  const w = $("plot").clientWidth,
    h = $("plot").clientHeight;
  const x0 = 27,
    y0 = 26,
    bottom = h - 30,
    width = w - x0 - 22;
  const count = model.failures.length,
    step = Math.max(1, Math.ceil(count / 5));
  const top = Math.max(step * Math.ceil(count / step), 1);
  const x = (fraction) => x0 + fraction * width;
  const y = (n) => bottom - ((bottom - y0) * n) / top;
  scale = { x0, width, x, y };
  const ticks = w < 450 ? 4 : 5;
  let svg =
    '<defs><linearGradient id="fill" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#ff6045" stop-opacity=".19"/><stop offset="1" stop-color="#ff6045" stop-opacity=".01"/></linearGradient></defs>';
  for (let i = 0; i <= top; i += step) {
    svg += `<path class="grid" d="M${x0} ${y(i)}h${width}"/><text x="${x0 - 9}" y="${y(i) + 4}" text-anchor="end">${i}</text>`;
  }
  for (let i = 0; i <= ticks; i++) {
    const at = x(i / ticks);
    svg += `<path class="grid" stroke-dasharray="3 5" d="M${at} ${y0}V${bottom}"/><text x="${at}" y="${bottom + 23}" text-anchor="middle">${clock((model.total * i) / ticks)}</text>`;
  }
  function path(run) {
    let d = "M" + x0 + " " + bottom;
    run.failures.forEach((s, i) => {
      d += "H" + x(s / (run.total || 1)).toFixed(2) + "V" + y(i + 1).toFixed(2);
    });
    return d + "H" + x(1);
  }
  const red = path(model);
  svg += `<path d="${red}V${bottom}Z" fill="url(#fill)"/>
    <path d="${path(other)}" stroke="var(--cold)" stroke-dasharray="6 4" stroke-width="2" fill="none"/>
    <path d="${red}" stroke="var(--hot)" stroke-width="2.6" stroke-linejoin="round" fill="none"/>`;
  $("chart").innerHTML = svg;
  $("chart").setAttribute(
    "aria-label",
    !count
      ? "Both queues finished without failures."
      : `Cumulative failures over ${duration(model.total)}. RedFirst found the first at ${duration(model.first)}. ${names[$("baseline").value]} found it at ${duration(other.first)}.`,
  );
  updateCursor();
}

function updateCursor() {
  const f = $("budget").valueAsNumber / 1000;
  const pos = Math.round(f * 100) + "%";
  const total = model.failures.length;
  const values = [detected(model, f), detected(other, f)];
  $("at").textContent = pos + " of runtime";
  $("clock").textContent = clock(model.total * f);
  $("rfFound").textContent = values[0];
  $("otherFound").textContent = values[1];
  $("budget").style.setProperty("--fraction", pos);
  $("budget").setAttribute(
    "aria-valuetext",
    `${pos}, RedFirst detected ${values[0]}, comparison detected ${values[1]} of ${total}`,
  );
  $("cursor").style.left = scale.x(f) + "px";
  $("cursor").firstElementChild.textContent = pos;
  document
    .querySelectorAll("#cursor i")
    .forEach((el, i) => (el.style.top = scale.y(values[i]) - 26 + "px"));
  document
    .querySelectorAll(".tracks div")
    .forEach((el, i) => el.style.setProperty("--filled", pct(values[i] / (total || 1))));
}

function stop() {
  clearInterval(timer);
  timer = undefined;
  $("playBtn").setAttribute("aria-label", "Play replay");
  $("playBtn").querySelector("use").setAttribute("href", "#play");
}

$("playBtn").onclick = () => {
  if (timer) return stop();
  if ($("budget").valueAsNumber === 1000) $("budget").value = 0;
  $("playBtn").setAttribute("aria-label", "Pause replay");
  $("playBtn").querySelector("use").setAttribute("href", "#pause");
  timer = setInterval(() => {
    $("budget").valueAsNumber += 4;
    updateCursor();
    if ($("budget").valueAsNumber >= 1000) stop();
  }, 40);
};
$("budget").oninput = () => {
  stop();
  updateCursor();
};
function seek(e) {
  stop();
  const left = $("plot").getBoundingClientRect().left;
  $("budget").value = Math.round(((e.clientX - left - scale.x0) / scale.width) * 1000);
  updateCursor();
}
$("plot").onpointerdown = (e) => {
  $("plot").setPointerCapture(e.pointerId);
  seek(e);
};
$("plot").onpointermove = (e) => {
  if ($("plot").hasPointerCapture(e.pointerId)) seek(e);
};
new ResizeObserver(draw).observe($("plot"));

function renderQueue() {
  const { tests, orders } = current();
  const query = $("query").value.toLowerCase().trim();
  const only = $("onlyFailed").getAttribute("aria-pressed") === "true";
  const matches = orders.redfirst
    .map((index, rank) => ({ index, rank }))
    .filter(({ index }) => (!only || tests[index][2]) && tests[index][0].toLowerCase().includes(query));
  const start = page * size;
  $("back").disabled = !page;
  $("forward").disabled = start + size >= matches.length;
  $("count").textContent = matches.length
    ? `${start + 1}–${Math.min(start + size, matches.length)} of ${matches.length} tests`
    : "No matching tests";
  $("rows").replaceChildren();
  matches.slice(start, start + size).forEach(({ index, rank }) => {
    const [name, elapsed, failed, risk, cost, runs, failures, last, score] = tests[index];
    const row = $("rows").insertRow();
    row.className = "data";
    row.innerHTML = `<td>${padding(rank + 1)}</td><td><button class="name" aria-expanded="false"></button></td>
      <td class="optional">#${index + 1}</td><td><i class="risk" style="--risk:${pct(risk)}"></i>${pct(risk)}</td>
      <td class="optional">${duration(cost)}</td><td class="optional">${duration(elapsed)}</td>
      <td><span class="outcome ${failed ? "failed" : ""}">${failed ? "Failed" : "Passed"}</span></td><td><svg><use href="#down"/></svg></td>`;
    const button = row.querySelector("button");
    button.textContent = name;
    row.onclick = () => {
      if (button.getAttribute("aria-expanded") === "true") {
        button.setAttribute("aria-expanded", "false");
        row.nextElementSibling.remove();
        return;
      }
      button.setAttribute("aria-expanded", "true");
      const cell = $("rows")
        .insertRow(row.sectionRowIndex + 1)
        .insertCell();
      cell.colSpan = 8;
      cell.innerHTML = `<div class="details"><b></b><span>${failures} failures in ${runs} prior runs</span>
        <span>Last result · ${runs ? (last ? "fail" : "pass") : "unseen"}</span>
        <span>Priority · ${score.toPrecision(4)}</span><span>Estimate · ${duration(cost)}</span>
        <span>Actual · ${duration(elapsed)}</span><span>Original rank · #${index + 1}</span></div>`;
      cell.querySelector("b").textContent = name;
    };
  });
}

function benchmarks() {
  for (const [key, project] of Object.entries(projects)) {
    const cycles = datasets[key];
    const metrics = Object.entries(names).map(([id, label]) => ({ label, ...summarize(cycles, id) }));
    const loss = cycles.find((c) => series(c, "redfirst").first > series(c, "recorded").first + 1e-9);
    const card = document.createElement("div");
    card.className = "panel";
    card.innerHTML = `<div class="benchmark-head"><div><h3>${project}</h3>
      <p>${metrics[0].count} of ${cycles.length} cycles had failures</p></div>
      <a href="?suite=${key}&cycle=${loss.cycle}#replay">Replay a loss</a></div>
      <table><thead><tr><th>Order</th><th>First failure ↓</th><th>Recall at 20% ↑</th></tr></thead>
      <tbody>${metrics.map((m) => `<tr><td>${m.label}</td><td>${pct(m.time)}</td><td>${pct(m.recall)}</td></tr>`).join("")}</tbody></table>`;
    $("results").append(card);
  }
}
$("query").oninput = () => {
  page = 0;
  renderQueue();
};
$("onlyFailed").onclick = (e) => {
  const b = e.currentTarget;
  b.setAttribute("aria-pressed", String(b.getAttribute("aria-pressed") !== "true"));
  page = 0;
  renderQueue();
};
$("back").onclick = () => {
  page--;
  renderQueue();
};
$("forward").onclick = () => {
  page++;
  renderQueue();
};
$("prev").onclick = () => {
  $("cycle").selectedIndex--;
  renderCycle();
};
$("next").onclick = () => {
  $("cycle").selectedIndex++;
  renderCycle();
};
$("cycle").onchange = renderCycle;
$("baseline").onchange = renderComparison;
$("dataset").onchange = () =>
  setProject($("dataset").value, $("dataset").value === "paintcontrol" ? 179 : 166);

$("open").onclick = () => $("file").click();
$("file").onchange = async () => {
  const file = $("file").files[0];
  if (!file) return;
  $("file").value = "";
  try {
    if (file.size > 16 * 1024 * 1024) throw new Error("Choose a report smaller than 16 MiB.");
    const cycle = fromReport(JSON.parse(await file.text()));
    if (!datasets.local) $("dataset").add(new Option("Local report", "local"));
    datasets.local = [cycle];
    $("alert").hidden = true;
    $("workbench").hidden = false;
    setProject("local");
    window.scrollTo(0, 0);
  } catch (error) {
    $("alert").hidden = false;
    $("alert").textContent =
      error instanceof SyntaxError ? "This file is not valid JSON." : error.message;
    $("alert").scrollIntoView({ block: "center" });
  }
};

$("copyBtn").onclick = async () => {
  const button = $("copyBtn");
  const text = button.lastChild;
  try {
    await navigator.clipboard.writeText($("commands").textContent);
    text.textContent = "Copied";
  } catch {
    const range = document.createRange();
    range.selectNodeContents($("commands"));
    getSelection().removeAllRanges();
    getSelection().addRange(range);
    text.textContent = "Selected";
  }
  setTimeout(() => {
    text.textContent = "Copy";
  }, 1800);
};
function nav() {
  const sections = [...document.querySelectorAll("main section")];
  const visible = sections.filter((section) => section.getBoundingClientRect().top <= 145);
  const bottom = window.scrollY + innerHeight >= document.documentElement.scrollHeight - 2;
  const active = bottom ? "setup" : visible.at(-1)?.id || "replay";
  for (const a of document.querySelectorAll("nav a")) {
    if (a.hash === "#" + active) a.setAttribute("aria-current", "location");
    else a.removeAttribute("aria-current");
  }
}
window.addEventListener("scroll", nav, { passive: true });

try {
  const response = await fetch("./replay.json");
  if (!response.ok) throw new Error("Could not load replay history");
  Object.assign(datasets, await response.json());
  const params = new URLSearchParams(location.search);
  const key = Object.hasOwn(projects, params.get("suite")) ? params.get("suite") : "paintcontrol";
  if (["last", "fastest"].includes(params.get("vs"))) $("baseline").value = params.get("vs");
  $("workbench").hidden = false;
  $("loading").hidden = true;
  setProject(key, Number(params.get("cycle")) || (key === "paintcontrol" ? 179 : 166));
  benchmarks();
  if (["#setup", "#benchmark"].includes(location.hash)) $(location.hash.slice(1)).scrollIntoView();
  nav();
} catch (e) {
  $("loading").textContent =
    "Could not load the benchmark. Serve the docs folder over HTTP or open your own report.";
  console.error(e);
}
