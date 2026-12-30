"use strict";
const labels = {
  answer_exact_match: "Exact match",
  retrieval_recall: "Retrieval recall",
  retrieval_precision: "Retrieval precision",
  chunk_hit_rate: "Chunk hit rate",
  citation_grounding: "Citation grounding",
};
const state = { catalog: null, cache: new Map(), epoch: 0 };
const view = document.querySelector("#view");
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith("on") && typeof value === "function")
      node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (value !== null && value !== undefined)
      node.setAttribute(key, String(value));
  }
  for (const child of children.flat(Infinity))
    if (child !== null && child !== undefined)
      node.append(
        child instanceof Node ? child : document.createTextNode(String(child)),
      );
  return node;
}
const pct = (value) =>
  typeof value === "number"
    ? `${(value * 100).toFixed(value === 0 || value === 1 ? 0 : 2)}%`
    : "—";
const date = (value) =>
  new Date(value).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
const badge = (passed, text) =>
  el(
    "span",
    { class: `status ${passed ? "pass" : "fail"}` },
    text || (passed ? "Passed" : "Failed"),
  );
const empty = (title, note, command) =>
  el(
    "div",
    { class: "empty" },
    el("strong", {}, title),
    note,
    command ? el("div", {}, el("code", {}, command)) : null,
  );
function panel(title, note, body, action) {
  return el(
    "section",
    { class: "panel" },
    el(
      "div",
      { class: "panel-heading" },
      el("div", {}, el("h2", {}, title), note ? el("p", {}, note) : null),
      action,
    ),
    body,
  );
}
function table(headers, rows, cls = "") {
  return el(
    "div",
    { class: "table-wrap" },
    el(
      "table",
      { class: cls },
      el(
        "thead",
        {},
        el(
          "tr",
          {},
          headers.map((h) => el("th", { scope: "col" }, h)),
        ),
      ),
      el("tbody", {}, rows),
    ),
  );
}
function delta(value) {
  return el(
    "span",
    { class: `delta ${value < 0 ? "negative" : value > 0 ? "positive" : ""}` },
    `${value > 0 ? "+" : ""}${(value * 100).toFixed(2)} pp`,
  );
}
async function api(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok)
    throw new Error(
      response.status === 404
        ? "This saved report is no longer available. Refresh reports to update the workspace."
        : "Could not load local reports. Check that the dashboard server is running.",
    );
  return response.json();
}
async function detail(kind, id) {
  const key = `${kind}/${id}`;
  if (!state.cache.has(key)) state.cache.set(key, await api(`/api/${key}`));
  return state.cache.get(key);
}
function showError(message) {
  const box = document.querySelector("#error");
  box.textContent = message;
  box.hidden = false;
}
function runTable(runs) {
  if (!runs.length)
    return empty(
      "No matching evaluations",
      "Try another search or refresh after running an evaluation.",
    );
  return table(
    [
      "Configuration",
      "Dataset",
      "Questions",
      "Recall",
      "Grounding",
      "Result",
      "",
    ],
    runs.map((run) =>
      el(
        "tr",
        {},
        el(
          "td",
          { class: "name-cell" },
          el("a", { href: `#run/${run.id}` }, run.name),
          el(
            "small",
            {},
            `${run.type === "full" ? "Full evaluation" : "Retrieval only"} · ${date(run.timestamp)}`,
          ),
        ),
        el("td", {}, run.dataset_version),
        el("td", { class: "numeric" }, run.question_count),
        el("td", { class: "numeric" }, pct(run.scores.retrieval_recall)),
        el("td", { class: "numeric" }, pct(run.scores.citation_grounding)),
        el("td", {}, badge(run.passed)),
        el(
          "td",
          {},
          el(
            "a",
            {
              class: "text-link",
              href: `#run/${run.id}`,
              "aria-label": `View ${run.name}`,
            },
            "View →",
          ),
        ),
      ),
    ),
  );
}
function chart(changes, caption = "") {
  const chart = el(
    "div",
    {
      class: "chart",
      role: "group",
      "aria-label": "Baseline and current metric scores",
    },
    el(
      "div",
      { class: "chart-legend" },
      el("span", {}, el("i", { class: "legend-dot baseline" }), "Baseline"),
      el("span", {}, el("i", { class: "legend-dot current" }), "Current"),
      el("span", { class: "legend-sub" }, "0–100%"),
    ),
  );
  for (const [key, value] of Object.entries(changes)) {
    const tracks = el("div", { class: "chart-tracks" });
    for (const side of ["baseline", "current"]) {
      const bar = el("div", { class: `bar ${side}` });
      bar.style.width = `${Math.max(0, Math.min(1, value[side])) * 100}%`;
      tracks.append(
        el(
          "div",
          { class: "track", title: `${side}: ${pct(value[side])}` },
          bar,
        ),
      );
    }
    chart.append(
      el(
        "div",
        {
          class: "chart-row",
          "aria-label": `${labels[key] || key}: baseline ${pct(value.baseline)}, current ${pct(value.current)}`,
        },
        el("span", { class: "chart-label" }, labels[key] || key),
        tracks,
        el(
          "span",
          { class: "chart-value" },
          `${pct(value.baseline)} → ${pct(value.current)}`,
        ),
      ),
    );
  }
  if (caption) chart.append(el("p", { class: "chart-caption" }, caption));
  return chart;
}
function metricStrip(scores, changes = null, thresholds = null) {
  return el(
    "section",
    { class: "metric-strip", "aria-label": "Metric scores" },
    Object.entries(scores).map(([key, value]) =>
      el(
        "div",
        { class: "metric-box" },
        el("span", {}, labels[key] || key),
        el("strong", {}, pct(value)),
        changes
          ? delta(changes[key].delta)
          : el(
              "small",
              {},
              thresholds && thresholds[key]
                ? thresholds[key].minimum === 0
                  ? "Diagnostic · no blocking minimum"
                  : `Minimum ${pct(thresholds[key].minimum)} · ${thresholds[key].passed ? "Met" : "Below minimum"}`
                : key === "answer_exact_match"
                  ? "Lexical match, not meaning"
                  : "Reported aggregate score",
            ),
      ),
    ),
  );
}
async function overview(epoch) {
  view.replaceChildren(
    document.querySelector("#overview-template").content.cloneNode(true),
  );
  const { runs, comparisons } = state.catalog;
  const incidents = comparisons.filter((c) => c.incident_id);
  const latest = runs[0];
  const stats = [
    [
      "Evaluation runs",
      runs.length,
      "Saved reports, including repeated runs",
      "▤",
    ],
    [
      "Passing runs",
      runs.filter((r) => r.passed).length,
      "Met their configured quality thresholds",
      "✓",
    ],
    [
      "Open incidents",
      incidents.length,
      "Saved records · no automatic resolution",
      "◇",
    ],
    [
      "Latest hit rate",
      latest ? pct(latest.scores.chunk_hit_rate) : "—",
      latest ? latest.name : "No evaluations yet",
      "↗",
    ],
  ];
  document
    .querySelector("#stats")
    .append(
      ...stats.map(([title, value, note, symbol], i) =>
        el(
          "div",
          { class: `stat ${i === 0 ? "accent" : ""}` },
          el(
            "div",
            { class: "stat-label" },
            title,
            el("span", { class: "stat-symbol", "aria-hidden": "true" }, symbol),
          ),
          el("div", { class: "stat-value" }, value),
          el("div", { class: "stat-note" }, note),
        ),
      ),
    );
  document.querySelector("#recent-runs").append(runTable(runs.slice(0, 5)));
  const incidentBox = document.querySelector("#recent-incidents");
  if (!incidents.length)
    incidentBox.append(
      empty(
        "No saved incidents",
        "Run the Phase 4 demo to create an investigation.",
        ".\\scripts\\demo_phase4.ps1",
      ),
    );
  else
    incidentBox.append(
      ...incidents
        .slice(0, 3)
        .map((c) =>
          el(
            "a",
            { class: "recent-incident", href: `#incident/${c.id}` },
            el(
              "div",
              { class: "incident-line" },
              badge(false, "Open"),
              el("strong", {}, "Quality incident"),
            ),
            el("p", { class: "incident-desc" }, `${c.baseline} → ${c.current}`),
            el(
              "div",
              { class: "incident-meta" },
              `${c.affected_count} affected questions`,
              date(c.timestamp),
            ),
          ),
        ),
    );
  const selected = incidents[0] || comparisons[0];
  if (!selected) {
    document
      .querySelector("#overview-chart")
      .append(
        empty(
          "No comparisons yet",
          "Compare saved runs in Phase 4 to see score changes here.",
        ),
      );
    return;
  }
  const data = await detail("comparisons", selected.id);
  if (epoch !== state.epoch) return;
  document
    .querySelector("#overview-chart")
    .append(
      chart(
        data.report.metric_changes,
        `${selected.baseline} → ${selected.current}. Exact match is a lexical diagnostic.`,
      ),
    );
}
function runsPage() {
  const content = el("div");
  const search = el("input", {
    type: "search",
    placeholder: "Search configurations or dataset…",
    "aria-label": "Search evaluation runs",
  });
  const filter = el(
    "select",
    { "aria-label": "Filter evaluation status" },
    el("option", { value: "all" }, "All results"),
    el("option", { value: "pass" }, "Passed"),
    el("option", { value: "fail" }, "Failed"),
  );
  const count = el("span", { class: "filter-count" });
  function update() {
    const query = search.value.toLowerCase();
    const rows = state.catalog.runs.filter(
      (r) =>
        `${r.name} ${r.dataset_version} ${r.run_id}`
          .toLowerCase()
          .includes(query) &&
        (filter.value === "all" || (filter.value === "pass") === r.passed),
    );
    count.textContent = `${rows.length} saved reports`;
    content.replaceChildren(runTable(rows));
  }
  search.addEventListener("input", update);
  filter.addEventListener("change", update);
  view.replaceChildren(
    el(
      "section",
      { class: "panel" },
      el("div", { class: "toolbar" }, search, filter, count),
      content,
    ),
  );
  update();
}
async function runPage(id, epoch) {
  const data = await detail("runs", id);
  if (epoch !== state.epoch) return;
  const r = data.report;
  const heading = el(
    "div",
    { class: "detail-heading" },
    el(
      "div",
      {},
      el("h2", {}, r.configuration_name),
      el(
        "p",
        {},
        `${r.dataset_version} · ${r.total_evaluated_questions} questions · ${date(r.timestamp)}`,
      ),
    ),
    el(
      "div",
      {},
      badge(r.passed),
      " ",
      el(
        "a",
        { class: "button small", href: `/api/runs/${id}/download` },
        "Download JSON",
      ),
    ),
  );
  const body = el("div");
  const questionDetail = el("div");
  const search = el("input", {
    type: "search",
    placeholder: "Search question ID or text…",
    "aria-label": "Search run questions",
  });
  function select(q) {
    questionDetail.replaceChildren(
      el(
        "div",
        { class: "question-run-detail" },
        el(
          "h3",
          {},
          `${q.question_id} · ${q.question || "Reference question unavailable"}`,
        ),
        el("p", { class: "comparison-note" }, data.prediction_note),
        el(
          "div",
          { class: "run-answer" },
          el("small", {}, "Expected answer"),
          q.expected_answer || "Unavailable",
        ),
        el(
          "div",
          { class: "run-answer" },
          el("small", {}, "Generated answer"),
          q.prediction
            ? q.prediction.answer
            : "Unavailable — no verified prediction attached.",
        ),
        q.prediction
          ? el(
              "p",
              { class: "comparison-note" },
              `Retrieved: ${q.prediction.retrieved_chunk_ids.join(", ") || "None"}. Cited: ${q.prediction.cited_chunk_ids.join(", ") || "None"}.`,
            )
          : null,
      ),
    );
  }
  function update() {
    const rows = data.questions.filter((q) =>
      `${q.question_id} ${q.question || ""}`
        .toLowerCase()
        .includes(search.value.toLowerCase()),
    );
    body.replaceChildren(
      rows.length
        ? table(
            ["Question", "Recall", "Precision", "Grounding", "Result"],
            rows.map((q) =>
              el(
                "tr",
                {},
                el(
                  "td",
                  { class: "name-cell" },
                  el(
                    "button",
                    { class: "link-button", onclick: () => select(q) },
                    q.question_id,
                  ),
                  el("small", {}, q.question || "Reference text unavailable"),
                ),
                el("td", {}, pct(q.scores.retrieval_recall)),
                el("td", {}, pct(q.scores.retrieval_precision)),
                el("td", {}, pct(q.scores.citation_grounding)),
                el(
                  "td",
                  {},
                  typeof q.passed === "boolean"
                    ? badge(q.passed)
                    : el("span", { class: "status neutral" }, "Not gated"),
                ),
              ),
            ),
          )
        : empty("No matching questions", "Try a different question ID."),
    );
  }
  search.addEventListener("input", update);
  view.replaceChildren(
    el("a", { class: "back-link", href: "#runs" }, "← Evaluation runs"),
    heading,
    metricStrip(r.aggregate_scores, null, r.threshold_results),
    el(
      "p",
      { class: "source-note" },
      `Source: ${data.source} · Run ${r.run_id}`,
    ),
    el(
      "section",
      { class: "panel" },
      el(
        "div",
        { class: "toolbar" },
        search,
        el(
          "span",
          { class: "kicker" },
          "Select a question to inspect its answer",
        ),
      ),
      body,
      questionDetail,
      el(
        "p",
        { class: "section-note" },
        "Pass/fail follows this report's thresholds. It does not prove semantic correctness.",
      ),
    ),
  );
  update();
}
function comparePage() {
  const runs = state.catalog.runs;
  if (!runs.length) {
    view.replaceChildren(
      empty("No evaluations to compare", "Run an evaluation first."),
    );
    return;
  }
  const option = (r) =>
    el(
      "option",
      { value: r.id },
      `${r.name} · ${r.type === "full" ? "Full" : "Retrieval"} · ${date(r.timestamp)} · ${r.passed ? "Pass" : "Fail"}`,
    );
  const baseline = el(
    "select",
    { "aria-label": "Choose baseline run" },
    runs.map(option),
  );
  const current = el(
    "select",
    { "aria-label": "Choose current run" },
    runs.map(option),
  );
  baseline.value = (
    runs.find((r) => r.type === "full" && r.passed) || runs[0]
  ).id;
  current.value = (
    runs.find((r) => r.type === "full" && !r.passed) || runs.at(-1)
  ).id;
  const results = el("div", { class: "comparison-body" });
  let serial = 0;
  async function update() {
    const attempt = ++serial;
    results.replaceChildren(
      el("p", { class: "comparison-note" }, "Loading comparison…"),
    );
    try {
      const [left, right] = await Promise.all([
        detail("runs", baseline.value),
        detail("runs", current.value),
      ]);
      if (attempt !== serial || !results.isConnected) return;
      const a = left.report,
        b = right.report;
      const keys = Object.keys(a.aggregate_scores);
      const compatible =
        a.dataset_version === b.dataset_version &&
        JSON.stringify(keys.sort()) ===
          JSON.stringify(Object.keys(b.aggregate_scores).sort()) &&
        JSON.stringify(
          a.per_question_scores.map((q) => q.question_id).sort(),
        ) ===
          JSON.stringify(
            b.per_question_scores.map((q) => q.question_id).sort(),
          ) &&
        keys.every(
          (k) =>
            a.threshold_results[k].minimum === b.threshold_results[k].minimum,
        );
      if (!compatible) {
        results.replaceChildren(
          empty(
            "These reports are not comparable",
            "Choose the same dataset version, question set, report type, and evaluation thresholds.",
          ),
        );
        return;
      }
      const changes = Object.fromEntries(
        keys.map((k) => [
          k,
          {
            baseline: a.aggregate_scores[k],
            current: b.aggregate_scores[k],
            delta: b.aggregate_scores[k] - a.aggregate_scores[k],
          },
        ]),
      );
      const byID = new Map(
        a.per_question_scores.map((q) => [q.question_id, q]),
      );
      const changed = b.per_question_scores.filter((q) =>
        keys.some(
          (k) =>
            Math.abs(q.scores[k] - byID.get(q.question_id).scores[k]) > 1e-12,
        ),
      );
      results.replaceChildren(
        chart(changes),
        table(
          ["Metric", "Baseline", "Current", "Change"],
          keys.map((k) =>
            el(
              "tr",
              {},
              el("td", {}, labels[k]),
              el("td", {}, pct(changes[k].baseline)),
              el("td", {}, pct(changes[k].current)),
              el("td", {}, delta(changes[k].delta)),
            ),
          ),
        ),
        el(
          "p",
          { class: "comparison-note" },
          `${changed.length} questions have changed scores. This view is read-only; incident decisions come from saved Phase 4 comparisons. Exact match checks wording, not meaning.`,
        ),
      );
      if (changed.length)
        results.append(
          el("h3", { class: "comparison-note" }, "Changed questions"),
          table(
            ["Question", "Recall before → after", "Grounding before → after"],
            changed.map((q) =>
              el(
                "tr",
                {},
                el("td", { class: "name-cell" }, q.question_id),
                el(
                  "td",
                  {},
                  `${pct(byID.get(q.question_id).scores.retrieval_recall)} → ${pct(q.scores.retrieval_recall)}`,
                ),
                el(
                  "td",
                  {},
                  `${pct(byID.get(q.question_id).scores.citation_grounding)} → ${pct(q.scores.citation_grounding)}`,
                ),
              ),
            ),
          ),
        );
    } catch (error) {
      if (attempt === serial)
        results.replaceChildren(empty("Comparison unavailable", error.message));
    }
  }
  baseline.addEventListener("change", update);
  current.addEventListener("change", update);
  view.replaceChildren(
    panel(
      "Compare saved runs",
      "Select a reference and a newer result to see observed changes.",
      el(
        "div",
        {},
        el(
          "div",
          { class: "select-grid" },
          el("label", { class: "field" }, "Baseline / reference", baseline),
          el("label", { class: "field" }, "Current / comparison", current),
        ),
        results,
      ),
    ),
  );
  update();
}
function incidentsPage() {
  const incidents = state.catalog.comparisons.filter((c) => c.incident_id);
  if (!incidents.length) {
    view.replaceChildren(
      panel(
        "Incident inbox",
        "Saved local investigations",
        empty(
          "No incidents saved",
          "Create the demonstration incident, then refresh reports.",
          ".\\scripts\\demo_phase4.ps1",
        ),
      ),
    );
    return;
  }
  const search = el("input", {
    type: "search",
    placeholder: "Search configuration or incident ID…",
    "aria-label": "Search incidents",
  });
  const body = el("div");
  function update() {
    const rows = incidents.filter((c) =>
      `${c.baseline} ${c.current} ${c.incident_id}`
        .toLowerCase()
        .includes(search.value.toLowerCase()),
    );
    body.replaceChildren(
      rows.length
        ? table(
            ["Incident", "Configuration change", "Affected", "Detected", ""],
            rows.map((c) =>
              el(
                "tr",
                {},
                el(
                  "td",
                  { class: "name-cell" },
                  el("a", { href: `#incident/${c.id}` }, "Quality incident"),
                  el("small", {}, c.incident_id.slice(0, 8)),
                ),
                el(
                  "td",
                  { class: "name-cell" },
                  c.current,
                  el("small", {}, `Baseline: ${c.baseline}`),
                ),
                el("td", {}, `${c.affected_count} questions`),
                el("td", {}, date(c.timestamp)),
                el(
                  "td",
                  {},
                  el(
                    "a",
                    { class: "button small", href: `#incident/${c.id}` },
                    "Investigate →",
                  ),
                ),
              ),
            ),
          )
        : empty("No matching incidents", "Try another search."),
    );
  }
  search.addEventListener("input", update);
  view.replaceChildren(
    el(
      "section",
      { class: "panel" },
      el(
        "div",
        { class: "toolbar" },
        search,
        el(
          "span",
          { class: "filter-count" },
          `${incidents.length} open records`,
        ),
      ),
      body,
      el(
        "p",
        { class: "section-note" },
        "Each Phase 4 comparison creates a separate local record. Incidents do not close automatically.",
      ),
    ),
  );
  update();
}
function evidenceCard(evidence) {
  const missing = evidence.expected && evidence.retrieved === false;
  const invalid = evidence.cited === true && evidence.retrieved === false;
  const status = missing
    ? badge(false, "Missing evidence")
    : invalid
      ? badge(false, "Not retrieved")
      : evidence.cited && !evidence.expected
        ? el("span", { class: "status neutral" }, "Outside expected set")
        : null;
  const flag = (value) => (value === null ? "Unknown" : value ? "Yes" : "No");
  return el(
    "details",
    { class: `evidence ${missing || invalid ? "missing" : ""}` },
    el(
      "summary",
      {},
      evidence.chunk_id,
      status,
      el(
        "div",
        { class: "evidence-flags" },
        el("span", {}, `Expected: ${evidence.expected ? "Yes" : "No"}`),
        el("span", {}, `Retrieved: ${flag(evidence.retrieved)}`),
        el("span", {}, `Cited: ${flag(evidence.cited)}`),
      ),
    ),
    el(
      "div",
      { class: "evidence-text" },
      evidence.text === null
        ? "Reference text unavailable for this chunk ID."
        : evidence.text,
    ),
  );
}
function questionPanel(q) {
  const root = el(
    "div",
    { class: "question-detail", tabindex: "-1" },
    el(
      "div",
      { class: "question-meta" },
      el("span", { class: "small-tag" }, q.question_id),
      q.category,
    ),
    el("h3", {}, q.question),
    el(
      "div",
      { class: "reference-answer" },
      el("small", {}, "EXPECTED ANSWER"),
      q.expected_answer,
    ),
  );
  const keys = Object.keys(labels);
  root.append(
    table(
      ["Metric", "Baseline", "Current", "Change"],
      keys.map((k) =>
        el(
          "tr",
          {},
          el("td", {}, labels[k]),
          el("td", {}, pct(q.baseline.scores[k])),
          el("td", {}, pct(q.current.scores[k])),
          el("td", {}, delta(q.current.scores[k] - q.baseline.scores[k])),
        ),
      ),
      "score-table",
    ),
  );
  const answers = el("div", { class: "answer-grid" });
  for (const [side, title] of [
    ["baseline", "Baseline answer"],
    ["current", "Current answer"],
  ]) {
    const snapshot = q[side];
    const card = el(
      "section",
      { class: `answer-card ${side}` },
      el("h4", {}, title),
      el(
        "p",
        {},
        snapshot.answer === null
          ? "Generated answer unavailable — predictions were not attached."
          : snapshot.answer,
      ),
    );
    card.append(
      el(
        "div",
        { class: "evidence-section" },
        el("h4", {}, "Supporting evidence"),
        snapshot.evidence.length
          ? snapshot.evidence.map(evidenceCard)
          : el("p", { class: "comparison-note" }, "No evidence records."),
      ),
    );
    answers.append(card);
  }
  root.append(
    answers,
    el(
      "p",
      { class: "comparison-note" },
      "Expected means part of the labeled evidence set. Alternate valid evidence may exist. These checks do not prove natural-language faithfulness.",
    ),
  );
  return root;
}
async function incidentPage(id, questionID, epoch) {
  const data = await detail("comparisons", id);
  if (epoch !== state.epoch) return;
  const r = data.report,
    incident = r.incident;
  const heading = el(
    "div",
    { class: "detail-heading" },
    el(
      "div",
      {},
      el("h2", {}, incident ? "Quality incident" : "Stable comparison"),
      el(
        "p",
        {},
        `${r.baseline.configuration_name} → ${r.current.configuration_name}`,
      ),
      el(
        "p",
        {},
        `${r.dataset_version} · ${date(r.timestamp)} · ${r.affected_questions.length} affected questions`,
      ),
    ),
    el(
      "div",
      {},
      badge(!incident, incident ? "Open" : "No incident"),
      " ",
      el(
        "a",
        { class: "button small", href: `/api/comparisons/${id}/download` },
        "Download JSON",
      ),
    ),
  );
  view.replaceChildren(
    el("a", { class: "back-link", href: "#incidents" }, "← Incident inbox"),
    heading,
    metricStrip(
      Object.fromEntries(
        Object.entries(r.metric_changes).map(([k, v]) => [k, v.current]),
      ),
      r.metric_changes,
    ),
  );
  const triggers = el("ul", { class: "trigger-list" });
  for (const t of incident?.triggers || [])
    triggers.append(
      el(
        "li",
        {},
        el("strong", {}, labels[t.metric] || t.metric),
        el(
          "span",
          {},
          t.reason === "metric_drop"
            ? `Dropped ${(t.observed * 100).toFixed(2)} pp · allowed ${(t.limit * 100).toFixed(2)} pp`
            : `Score ${pct(t.observed)} · minimum ${pct(t.limit)}`,
        ),
      ),
    );
  view.append(
    el(
      "div",
      { class: "detail-grid" },
      panel(
        "Baseline vs current",
        "Observed metric changes",
        chart(r.metric_changes),
      ),
      panel(
        "Why this was flagged",
        `${incident?.triggers.length || 0} configured triggers`,
        triggers,
      ),
    ),
    panel(
      "Where to investigate",
      "Suggestions identify places to inspect; they do not establish root cause.",
      el(
        "ul",
        { class: "hints" },
        (incident?.investigation_hints || ["No incident trigger was met."]).map(
          (h) => el("li", {}, h),
        ),
      ),
    ),
  );
  if (!r.affected_questions.length) {
    view.append(
      panel(
        "Affected questions",
        "Question-level investigation",
        empty(
          "No affected questions",
          "This comparison did not meet an incident trigger.",
        ),
      ),
    );
    return;
  }
  const list = el("div", { class: "question-list" });
  const search = el("input", {
    type: "search",
    placeholder: "Find q001 or search a question…",
    "aria-label": "Search affected questions",
  });
  const buttons = el("div");
  const content = el("div");
  list.append(search, buttons);
  let selected =
    r.affected_questions.find((q) => q.question_id === questionID) ||
    r.affected_questions[0];
  function choose(q) {
    selected = q;
    content.replaceChildren(questionPanel(q));
    history.replaceState(
      null,
      "",
      `#incident/${id}/${encodeURIComponent(q.question_id)}`,
    );
    updateList();
  }
  function updateList() {
    const filtered = r.affected_questions.filter((q) =>
      `${q.question_id} ${q.question} ${q.category}`
        .toLowerCase()
        .includes(search.value.toLowerCase()),
    );
    buttons.replaceChildren(
      ...filtered.map((q) =>
        el(
          "button",
          {
            class: `question-button ${q === selected ? "active" : ""}`,
            "aria-pressed": q === selected,
            onclick: () => choose(q),
          },
          el("strong", {}, q.question_id),
          q.question,
        ),
      ),
    );
    if (!filtered.length)
      buttons.append(empty("No matches", "Try a question ID."));
  }
  search.addEventListener("input", updateList);
  content.append(questionPanel(selected));
  updateList();
  view.append(
    panel(
      "Affected questions",
      "Select a question to compare its answers and evidence.",
      el("div", { class: "investigation-layout" }, list, content),
    ),
    el(
      "p",
      { class: "source-note" },
      `Source: ${data.source} · Comparison ${r.comparison_id}`,
    ),
  );
}
async function route() {
  if (!state.catalog) return;
  const epoch = ++state.epoch;
  document.querySelector("#error").hidden = true;
  const [page = "overview", id, questionID] = location.hash.slice(1).split("/");
  const section =
    page === "run" ? "runs" : page === "incident" ? "incidents" : page;
  const titles = {
    overview: [
      "Quality overview",
      "A clear view of your evaluations and quality regressions.",
    ],
    runs: [
      "Evaluation runs",
      "Inspect saved scores and the evidence behind each result.",
    ],
    compare: [
      "Run comparison",
      "Understand what changed between two evaluations.",
    ],
    incidents: [
      "Incident inbox",
      "Follow quality regressions from detection to evidence.",
    ],
  };
  const [title, subtitle] = titles[section] || titles.overview;
  document.querySelector("#page-title").textContent = title;
  document.querySelector("#page-subtitle").textContent = subtitle;
  document.querySelector("#breadcrumb").textContent =
    section === "runs"
      ? "Evaluation runs"
      : section === "incidents"
        ? "Incidents"
        : section === "compare"
          ? "Run comparison"
          : "Overview";
  for (const link of document.querySelectorAll("[data-nav]")) {
    const active = link.dataset.nav === section;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  view.replaceChildren(el("div", { class: "empty" }, "Loading saved results…"));
  try {
    if (page === "runs") runsPage();
    else if (page === "compare") comparePage();
    else if (page === "incidents") incidentsPage();
    else if (page === "run" && id) await runPage(id, epoch);
    else if (page === "incident" && id)
      await incidentPage(
        id,
        questionID ? decodeURIComponent(questionID) : null,
        epoch,
      );
    else await overview(epoch);
  } catch (error) {
    if (epoch === state.epoch) {
      showError(error.message);
      view.replaceChildren(
        empty(
          "Report unavailable",
          "Refresh reports or choose another saved result.",
        ),
      );
    }
  }
}
async function refresh() {
  const button = document.querySelector("#refresh");
  button.disabled = true;
  try {
    state.catalog = await api("/api/catalog");
    state.cache.clear();
    document.querySelector("#demo-note").hidden = !state.catalog.showcase;
    document.querySelector("#incident-count").textContent =
      state.catalog.comparisons.filter((c) => c.incident_id).length;
    const notice = document.querySelector("#notice");
    notice.hidden = !state.catalog.issues.length;
    notice.replaceChildren();
    if (state.catalog.issues.length) {
      const details = el(
        "details",
        {},
        el(
          "summary",
          {},
          `${state.catalog.issues.length} report loading issue(s). Other results remain available.`,
        ),
        el(
          "ul",
          {},
          state.catalog.issues.map((i) =>
            el("li", {}, `${i.file}: ${i.message}`),
          ),
        ),
      );
      notice.append(details);
    }
    document.querySelector("#refreshed").textContent =
      `Refreshed ${date(state.catalog.refreshed_at)}`;
    await route();
  } catch (error) {
    showError(error.message);
  } finally {
    button.disabled = false;
  }
}
document.querySelector("#refresh").addEventListener("click", refresh);
window.addEventListener("hashchange", route);
refresh();

// Focus the main region without changing the current application route.
document.querySelector(".skip-link").addEventListener("click", (event) => {
  event.preventDefault();
  document.querySelector("#content").focus();
  window.scrollTo({ top: 0 });
});
