"use strict";
// The page only draws. Lineage, checks and suspects all come from Python, live or recorded.

const $ = (id) => document.getElementById(id);
const IS_REPLAY = document.querySelector("meta[name=page-mode]").content === "replay";
const PHONE = matchMedia("(max-width: 760px)");
const LAYERS = ["Sources", "Cleaned", "Joined", "By customer and day", "By country"];
let shop, recording, latest = 0;
const view = { mode: "trace", column: null, filters: false, fault: null, alert: 0, query: "", wide: new Set() };

// Small helpers

function make(tag, options = {}, ...children) {
  const { data = {}, ...rest } = options;
  const node = Object.assign(document.createElement(tag), rest);
  Object.assign(node.dataset, data);
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const percent = (share) => `${Math.round(share * 100)}%`;

async function ask(name, params = {}) {
  const query = new URLSearchParams(params).toString();
  const path = `api/${name}${query ? "?" + query : ""}`;
  if (IS_REPLAY) {
    if (!(path in recording.responses)) throw new Error("This answer was not recorded. Run the app locally to try it.");
    return recording.responses[path];
  }
  const response = await fetch(path);
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "The server could not answer.");
  return body;
}

/** Show one answer at a time. An older answer that arrives late is dropped. */
async function show(work) {
  const mine = ++latest;
  document.body.dataset.state = "busy";
  $("problem").hidden = true;
  try {
    const draw = await work();
    if (mine === latest) draw();
  } catch (error) {
    if (mine !== latest) return;
    $("problem").textContent = `${error.message} Choose something else, or reload the page.`;
    $("problem").hidden = false;
  }
  if (mine === latest) document.body.dataset.state = "ready";
}

// The map

function drawMap() {
  const layers = LAYERS.map((title, depth) => make("div", { className: "layer" }, make("h2", { textContent: title }),
    ...shop.tables.filter((table) => table.depth === depth).map(drawTable)));
  const lines = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  lines.id = "lines";
  lines.setAttribute("aria-hidden", "true");
  $("map").replaceChildren(lines, ...layers);
}

function drawTable(table) {
  const head = make("h3", { data: { node: `${table.name}.*` } }, make("span", { textContent: table.name }), make("span", { className: "tag" }));
  const columns = table.columns.map((column) => make("button", {
    className: "col", type: "button", data: { node: `${table.name}.${column}` },
    onclick: () => { stopGuide(); view.column = `${table.name}.${column}`; setMode("trace"); },
  }, make("span", { className: "name", textContent: column }), make("span", { className: "tag" })));
  return make("article", { className: "table", data: { table: table.name } }, head, ...columns);
}

/** states: node -> [class, words shown beside the name] */
function paint(states, links) {
  const used = new Set(Object.keys(states).map((node) => node.split(".")[0]));
  $("map").classList.toggle("busy-path", used.size > 0);
  for (const table of $("map").querySelectorAll(".table")) table.classList.toggle("off", !used.has(table.dataset.table));
  for (const node of $("map").querySelectorAll("[data-node]")) {
    const [state, words] = states[node.dataset.node] || ["", ""];
    node.className = (node.tagName === "BUTTON" ? "col " : "") + state;
    node.querySelector(".tag").textContent = words;
  }
  view.links = links;
  drawLines();
}

function drawLines() {
  const lines = $("lines");
  if (!lines) return;
  lines.replaceChildren();
  if (PHONE.matches) return;
  const map = $("map").getBoundingClientRect();
  for (const link of [...(view.links || [])].sort((a, b) => (a.kind < b.kind ? -1 : 1))) {
    const from = document.querySelector(`[data-node="${link.from}"]`).getBoundingClientRect();
    const to = document.querySelector(`[data-node="${link.to}"]`).getBoundingClientRect();
    const [x1, y1, x2, y2] = [from.right - map.left, from.top + from.height / 2 - map.top, to.left - map.left, to.top + to.height / 2 - map.top];
    const bend = Math.min(60, (x2 - x1) / 2);
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("class", link.kind);
    path.setAttribute("d", `M${x1},${y1} C${x1 + bend},${y1} ${x2 - bend},${y2} ${x2},${y2}`);
    lines.append(path);
  }
}

// SQL with the responsible pieces marked

function drawSql(sql, marks, whole) {
  const styles = new Array(sql.length).fill("");
  for (const mark of marks) styles.fill(mark.kind === "value" ? "v" : "f", mark.start, mark.end);
  for (const mark of marks) for (const name of mark.names) styles.fill((name.kind === "value" ? "v" : "f") + " n", name.start, name.end);
  const box = make("pre", { className: "sql", tabIndex: 0 });
  let position = 0, hidden = 0;
  const closeGap = () => { if (hidden) box.append(make("span", { className: "gap", textContent: `⋯ ${plural(hidden, "line")}` })); hidden = 0; };
  for (const line of sql.split("\n")) {
    const end = position + line.length;
    if (whole || styles.slice(position, end).some(Boolean)) {
      closeGap();
      for (let at = position; at < end;) {
        let stop = at;
        while (stop < end && styles[stop] === styles[at]) stop++;
        const text = sql.slice(at, stop);
        box.append(styles[at] ? make("span", { className: styles[at], textContent: text }) : text);
        at = stop;
      }
      box.append("\n");
    } else hidden++;
    position = end + 1;
  }
  closeGap();
  return box;
}

function drawStep(step) {
  const whole = view.wide.has(step.model);
  const marks = step.marks.filter((mark) => view.filters || mark.kind === "value")
    .map((mark) => ({ ...mark, names: mark.names.filter((name) => view.filters || name.kind === "value") }));
  return make("article", { className: "step" },
    make("h3", {}, make("span", { textContent: step.model }), make("button", {
      className: "link", type: "button", textContent: whole ? "Only the lines that matter" : "Whole query",
      onclick: () => { whole ? view.wide.delete(step.model) : view.wide.add(step.model); refresh(); },
    })),
    drawSql(shop.sql[step.model], marks, whole));
}

// Mode 1: trace

async function traceView() {
  if (!view.column) {
    return () => {
      paint({}, []);
      $("panel").replaceChildren(make("h2", { textContent: "Pick any column on the map" }),
        make("p", { className: "soft", textContent: "Reports are on the right, sources on the left. You will see every column it comes from and the SQL in between." }));
    };
  }
  const [table, column] = view.column.split(".");
  const found = await ask("trace", { table, column });
  return () => {
    const wanted = (kind) => view.filters || kind === "value";
    const states = { [found.start]: ["start", "traced"] };
    for (const [node, kind] of Object.entries(found.reached)) if (wanted(kind) && !node.endsWith("*")) states[node] = [kind, kind];
    const kinds = { ...found.reached, [found.start]: "value" };
    const links = found.links.filter((link) => !link.from.endsWith("*") && !link.to.endsWith("*"))
      .map((link) => ({ ...link, kind: link.kind === "value" && kinds[link.to] === "value" ? "value" : "filter" })).filter((link) => wanted(link.kind));
    paint(states, links);
    const sources = Object.entries(found.reached).filter(([node]) => node.startsWith("raw_") && !node.endsWith("*"));
    const count = (kind) => sources.filter(([, found]) => found === kind).length;
    const steps = found.steps.filter((step) => step.marks.some((mark) => wanted(mark.kind)));
    const toggle = make("input", { type: "checkbox", checked: view.filters, id: "filters", onchange: (event) => { view.filters = event.target.checked; refresh(); } });
    $("panel").replaceChildren(...(table.startsWith("raw_") ? [make("h2", { textContent: found.start }), make("p", { textContent: "This is a source column, so nothing is upstream of it. Break it to see what depends on it." })] : [
      make("h2", { textContent: found.start }),
      make("p", { id: "summary", textContent: `${plural(count("value"), "source column")} ${count("value") === 1 ? "supplies" : "supply"} its value. ${count("filter")} more only decide which rows count.` }),
      make("div", { className: "switch" }, make("label", {}, toggle, "Also show columns that only filter or join")),
      make("div", { className: "legend" }, make("span", { textContent: "supplies the value" }), make("span", { className: "f", textContent: "only chooses rows" })),
      ...steps.map(drawStep),
      steps.length ? null : make("p", { className: "found", textContent: "No column supplies this value. It counts or ranks rows, so only filters matter. Tick the box above to see them." }),
    ].filter(Boolean)));
  };
}

// Mode 2: break a source

const faultName = (fault) => `${fault.table}${fault.column ? "." + fault.column : ""}: ${fault.text}`;

function faultForm() {
  const tables = make("select", { id: "fault-table" }, ...shop.tables.filter((table) => table.kind === "source").map((table) => make("option", { textContent: table.name, value: table.name })));
  tables.value = view.fault ? view.fault.table : "raw_orders";
  const faults = make("select", { id: "fault-kind" });
  const fill = () => {
    faults.replaceChildren(make("option", { textContent: "Choose what goes wrong", value: "" }), ...shop.faults.map((fault, index) => [fault, index]).filter(([fault]) => fault.table === tables.value)
      .map(([fault, index]) => make("option", { value: index, textContent: fault.column ? `${fault.column}: ${fault.text}` : fault.text })));
  };
  fill();
  if (view.fault) faults.value = shop.faults.indexOf(view.fault);
  tables.onchange = fill;
  faults.onchange = () => { if (faults.value !== "") { stopGuide(); view.fault = shop.faults[faults.value]; view.alert = 0; refresh(); } };
  return make("form", { onsubmit: (event) => event.preventDefault() }, make("label", {}, "Source", tables), make("label", {}, "What goes wrong", faults));
}

async function breakView() {
  if (!view.fault) {
    return () => {
      paint({}, []);
      $("panel").replaceChildren(make("h2", { textContent: "Break one source" }), faultForm(),
        make("p", { className: "soft", textContent: `The shop is then rebuilt and ${shop.checks} checks run on it.` }));
    };
  }
  const { table, kind, column } = view.fault;
  const result = await ask("break", { table, kind, column: column || "" });
  return () => {
    const states = {};
    for (const node of Object.keys(result.reached)) states[node] = ["reached", node.endsWith("*") ? "" : "at risk"];
    for (const failure of result.failed) states[failure.node] = ["failed", "✕ failed"];
    states[result.node] = ["broken", "broken"];
    paint(states, result.links.filter((link) => states[link.to][0] === "failed" && states[link.from][0] !== "reached"));
    const alert = result.alerts[view.alert];
    const failedNodes = new Set(result.failed.map((failure) => failure.node));
    $("panel").replaceChildren(faultForm(),
      make("div", { className: "numbers" },
        make("div", {}, make("b", { textContent: Object.keys(result.reached).length }), "columns and tables at risk"),
        make("div", {}, make("b", { textContent: failedNodes.size }), "have a failed check"),
        make("div", {}, make("b", { textContent: result.outside.length }), "failures the lineage did not predict")),
      ...(alert ? alertView(result, alert) : [make("p", { className: "found no", id: "silent" }, make("b", { textContent: "No report raised an alert. " }),
        `${plural(result.failed.length, "check")} failed, all further up. ${result.reports_that_differ.length ? `Compared with a healthy build, these reports are wrong all the same: ${result.reports_that_differ.join(", ")}. A passed check is not proof.` : "Compared with a healthy build, no report changed, so none was missed."}`)]),
      make("details", {}, make("summary", { textContent: `All ${plural(result.failed.length, "failed check")}` }),
        make("ul", { className: "checks" }, ...result.failed.map((failure) => make("li", {}, make("code", { textContent: failure.node.replace(".*", "") }), ` ${failure.check}: ${failure.detail}`)))));
  };
}

function alertView(result, alert) {
  const choose = make("select", { id: "alert", onchange: (event) => { view.alert = Number(event.target.value); refresh(); } },
    ...result.alerts.map((one, index) => make("option", { value: index, textContent: one.node.replace(".*", " (rows)"), selected: index === view.alert })));
  const [first] = alert.suspects;
  const nearest = alert.nearest.join(", ");
  return [
    make("label", {}, "Alert on a report", choose),
    make("p", { className: "soft", textContent: `${alert.check}: ${alert.detail}` }),
    make("h2", { textContent: "Where did it start?" }),
    make("ol", { className: "suspects", id: "suspects" }, ...alert.suspects.map((suspect) => make("li", {}, make("b", { textContent: suspect.table }),
      suspect.is_origin ? " fails, and nothing that matters fails above it. " : " ",
      `Explains ${suspect.explained} of ${suspect.explained + suspect.unexplained} failed checks${suspect.node.endsWith("*") ? "." : `, most likely through ${suspect.node.split(".")[1]}.`}`))),
    make("p", { className: `found ${first.table === result.fault.table ? "yes" : "no"}`, id: "verdict", textContent:
      `${first.table === result.fault.table ? "Right" : "Wrong"}: we broke ${result.fault.table}. Blaming the nearest failing table would say ${nearest}${nearest === result.fault.table ? ", also right" : ", which is wrong"}.` }),
  ];
}

// Mode 3: test a query

function queryForm() {
  const box = make("textarea", { id: "sql", value: view.query, spellcheck: false, disabled: IS_REPLAY, maxLength: 5000 });
  return make("form", { onsubmit: (event) => { event.preventDefault(); stopGuide(); view.query = box.value; refresh(); } },
    make("label", {}, "SQL over the shop's tables", box),
    make("div", { className: "examples" }, ...Object.entries(shop.examples).map(([name, sql]) => make("button", { className: "quiet", type: "button", textContent: name, onclick: () => { stopGuide(); view.query = sql; refresh(); } }))),
    make("button", { className: "primary", textContent: "Find the lineage", disabled: IS_REPLAY }),
    IS_REPLAY ? make("p", { className: "soft", textContent: "This is a recording, so only the examples work. Run the app to test your own SQL." }) : null);
}

async function queryView() {
  view.query ||= shop.examples.Supported;
  const answer = await ask("analyse", { sql: view.query });
  return () => {
    if (answer.refused) {
      paint({}, []);
      $("panel").replaceChildren(make("p", { className: "found no", id: "refusal" }, make("b", { textContent: `Refused at line ${answer.line}, column ${answer.column}. ` }), `${answer.reason}.`),
        markPosition(answer), make("p", { className: "soft", textContent: "A partial answer would look complete, so there is none." }), queryForm());
      return;
    }
    const states = {};
    for (const { sources } of answer.columns) for (const [node, kind] of Object.entries(sources)) if (!states[node] || kind === "value") states[node] = [kind, kind];
    paint(states, []);
    $("panel").replaceChildren(queryForm(), make("h2", { textContent: "Where each column comes from" }), make("table", { id: "answer" },
      make("tr", {}, make("th", { textContent: "Column" }), make("th", { textContent: "Value from" }), make("th", { textContent: "Filtered by" })),
      ...answer.columns.map(({ name, sources }) => make("tr", {}, make("td", {}, make("code", { textContent: name })), ...["value", "filter"].map((kind) =>
        make("td", {}, ...(Object.entries(sources).filter(([, found]) => found === kind).flatMap(([node]) => [make("code", { textContent: node.replace(".", ".\u200b") }), make("br")]))))))));
  };
}

function markPosition(answer) {
  const lines = answer.sql.split("\n");
  const start = lines.slice(0, answer.line - 1).reduce((sum, line) => sum + line.length + 1, 0) + answer.column - 1;
  const length = (answer.sql.slice(start).match(/^[\w.]+/) || [" "])[0].length;
  return make("pre", { className: "sql" }, answer.sql.slice(0, start), make("span", { className: "bad", textContent: answer.sql.slice(start, start + length) }), answer.sql.slice(start + length));
}

// Mode 4, reached from the guide: the evidence

async function evidenceView() {
  const found = await ask("evidence");
  const { engine, sqlglot } = found.scores;
  const row = (name, a, b) => make("tr", {}, make("td", { textContent: name }), make("td", { className: "num", textContent: a }), make("td", { className: "num", textContent: b }));
  const suites = Object.values(found.public);
  const sum = (key) => suites.reduce((total, suite) => total + suite[key], 0);
  return () => {
    paint({}, []);
    $("panel").replaceChildren(make("h2", { textContent: "Is it right?" }),
      make("table", { id: "evidence" }, make("tr", {}, make("th", { textContent: `${found.labelled} labelled queries` }), make("th", { className: "num", textContent: "This engine" }), make("th", { className: "num", textContent: "sqlglot" })),
        row("Dependencies found", percent(engine.either.recall), percent(sqlglot.either.recall)),
        row("Reported ones that are real", percent(engine.either.precision), percent(sqlglot.either.precision)),
        row("Values found", percent(engine.value.recall), percent(sqlglot.value.recall))),
      make("p", { className: "soft", textContent: "sqlglot finds every value too. It has no notion of a filter, which is the difference." }),
      make("p", { textContent: `Running checks it without reading SQL: change a source column in DuckDB and see which outputs move. ${found.checked.toLocaleString("en")} generated queries: ${found.missed} with a missed dependency.` }),
      make("p", { textContent: `TPC-H and TPC-DS, which we did not write: ${sum("supported")} of ${sum("queries")} supported, ${sum("missed")} with a missed dependency. The rest are refused.` }),
      make("p", { textContent: `Finding the broken table, ${found.cases} alerts: ${percent(found.cause["one fault"].ranking)} right with one failure, ${percent(found.cause.both.ranking)} with a second failure and 40% of tables unchecked. Blaming the nearest failing table: ${percent(found.cause["one fault"].nearest)} and ${percent(found.cause.both.nearest)}.` }));
  };
}

// Modes and the guided demo

const VIEWS = { trace: traceView, break: breakView, query: queryView, evidence: evidenceView };
const refresh = () => show(VIEWS[view.mode]);

function setMode(mode) {
  view.mode = mode;
  for (const button of document.querySelectorAll("[data-mode]")) button.setAttribute("aria-pressed", button.dataset.mode === mode);
  return refresh();
}

const findFault = (table, kind, column) => shop.faults.find((fault) => fault.table === table && fault.kind === kind && fault.column === column);
const STEPS = [
  { title: "Where does the daily margin come from?", text: "The path runs back through three layers of SQL to four source columns. The marked SQL is what connects them.",
    mode: "trace", set: () => ({ column: "daily_sales.margin", filters: false }) },
  { title: "Other columns decide which orders count", text: "Dashed columns never appear in the margin, but they filter or join. Order status is one: cancelled orders are left out.",
    mode: "trace", set: () => ({ column: "daily_sales.margin", filters: true }) },
  { title: "Break one of those filters", text: "The order system starts to write CANCELLED in capitals. The filter no longer matches, so cancelled orders count as sales. No query fails.",
    mode: "break", set: () => ({ fault: findFault("raw_orders", "renamed_values", "status"), alert: 0 }) },
  { title: "From the alert back to the cause", text: "Daily sales raises an alert. Its nearest failing table, order_totals, only passes the problem on. The failures begin at raw_orders.",
    mode: "break", set: () => ({ fault: findFault("raw_orders", "renamed_values", "status"), alert: "daily_sales" }) },
  { title: "A failure that no report notices", text: "Half of the refunds are lost, so sales look a little too high. Every report stays inside its limits, and nobody is told.",
    mode: "break", set: () => ({ fault: findFault("raw_refunds", "lost_rows", null), alert: 0 }) },
  { title: "SQL it cannot handle is refused", text: "ROLLUP is not supported. You get the position and the reason, not half an answer.",
    mode: "query", set: () => ({ query: shop.examples["Not supported"] }) },
  { title: "How we know", text: "Labels, a check that only runs queries, and public queries we did not write. The numbers come from saved results.",
    mode: "evidence", set: () => ({}) },
];
let step = -1;

async function goTo(number) {
  step = number;
  const { title, text, mode, set } = STEPS[number];
  $("guide").hidden = false;
  document.body.classList.add("guided");
  $("guide-count").textContent = `Step ${number + 1} of ${STEPS.length}${IS_REPLAY ? " · Recorded replay" : ""}`;
  $("guide-title").textContent = title;
  $("guide-text").textContent = text;
  $("guide-next").textContent = number === STEPS.length - 1 ? "Finish" : "Next";
  $("guide-next").disabled = true;
  Object.assign(view, set());
  if (view.alert === "daily_sales") {
    const { table, kind, column } = view.fault;
    const { alerts } = await ask("break", { table, kind, column: column || "" });
    view.alert = alerts.findIndex((alert) => alert.node.startsWith("daily_sales"));
  }
  await setMode(mode);
  $("guide-next").disabled = false;
  document.documentElement.style.setProperty("--guide", PHONE.matches ? "0px" : `${$("guide").offsetHeight}px`);
  if (matchMedia("(max-width: 1100px)").matches) $("panel").scrollIntoView({ block: "start" });
}

function stopGuide() {
  step = -1;
  $("guide").hidden = true;
  document.body.classList.remove("guided");
}

async function open() {
  if (IS_REPLAY) {
    recording = await (await fetch("replay.json")).json();
    $("replay-notice").textContent = `Recorded replay, ${recording.recorded_at.slice(0, 10)}. The answers were saved from a real run; nothing is computed now.`;
    $("footer").textContent = `Recorded at commit ${recording.commit}. ${$("footer").textContent}`;
    document.documentElement.style.setProperty("--notice", `${$("replay-notice").offsetHeight}px`);
  }
  shop = await ask("warehouse");
  drawMap();
  for (const button of document.querySelectorAll("[data-mode]")) button.onclick = () => { stopGuide(); setMode(button.dataset.mode); };
  $("guide-start").onclick = () => goTo(0);
  $("guide-next").onclick = () => (step === STEPS.length - 1 ? (stopGuide(), setMode("trace")) : goTo(step + 1));
  $("guide-close").onclick = () => { stopGuide(); if (view.mode === "evidence") setMode("trace"); };
  new ResizeObserver(drawLines).observe($("map"));
  view.column = "daily_sales.margin";
  await setMode("trace");
  $("guide-start").disabled = false;
}

open().catch((error) => {
  document.body.dataset.state = "failed";
  $("map").replaceChildren();
  $("problem").textContent = `The shop could not be loaded: ${error.message}. Reload the page.`;
  $("problem").hidden = false;
});
