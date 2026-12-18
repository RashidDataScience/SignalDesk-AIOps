function startSignalDesk() {
  "use strict";
  const $ = id => document.getElementById(id);
  const fmt = new Intl.NumberFormat("en-US");
  const percent = (n, digits = 1) => `${(100 * n).toFixed(digits)}%`;
  const shortNumber = n => n.toLocaleString("en-US", {maximumFractionDigits: 3});
  const escape = value => String(value).replace(/[&<>"']/g, ch =>
    ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[ch]));
  const icon = name => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
  const titles = {overview: "Fleet overview", explorer: "Observation explorer", lab: "Incident lab", results: "Model results"};
  const splitName = {train: "Training", gap: "Time gap", test: "Test"};
  const dateFmt = (iso, options) => new Date(iso).toLocaleString("en-GB", {timeZone: "UTC", ...options});
  const dateOnly = day => dateFmt(day.slice(0, 10) + "T00:00:00Z", {day: "2-digit", month: "short"});
  const timestamp = value => `${dateOnly(value)} · ${value.slice(11, 16)}`;
  let project, features, currentView = "", recordsPage = 1, recordsSeq = 0;
  let record = null, labStarted = false, edited = false, labVersion = 0;
  let hours = [], selectedHour = null;

  async function api(path, options) {
    const response = await fetch(path, options);
    const value = await response.json();
    if (!response.ok) throw new Error(value.error || `Request failed (${response.status}).`);
    return value;
  }

  function options(select, entries, first) {
    select.options.length = 0;
    if (first) select.add(new Option(first, ""));
    for (const [key, name] of entries) select.add(new Option(name, key));
  }

  function metric(label, value, note, shape, amber = false) {
    return `<article class="stat"><div class="stat-top">${escape(label)}<span class="stat-icon ${amber ? "amber" : ""}">${icon(shape)}</span></div>
      <div class="stat-value">${escape(value)}</div><div class="stat-note">${escape(note)}</div></article>`;
  }

  function overview() {
    const data = project.overview;
    const chosen = $("overview-day").value;
    const group = chosen ? data.days[chosen] : data.overall;
    const incidents = group.total - group.counts.normal;
    const dateRange = chosen ? `${dateOnly(chosen)} 2026` : `${dateOnly(data.start)} – ${dateOnly(data.end)} 2026`;
    $("overview-range").innerHTML = `${icon("calendar")} ${dateRange}`;
    $("fleet-metrics").innerHTML = [
      metric("Usable readings", fmt.format(group.total), "Five-minute observations", "data"),
      metric("Incident readings", fmt.format(incidents), "Across eight incident types", "alert", true),
      metric("Incident rate", percent(incidents / group.total, 2), "Share of usable readings", "percent"),
      metric("Tracked servers", fmt.format(group.servers), "Distinct server IDs", "server")
    ].join("");
    const mix = Object.entries(group.counts).filter(([key]) => key !== "normal").sort((a, b) => b[1] - a[1]);
    const max = Math.max(1, ...mix.map(([, n]) => n));
    $("incident-mix").innerHTML = mix.map(([key, n]) =>
      `<div class="mix-row"><span>${escape(project.labels[key])}</span><strong>${fmt.format(n)}</strong>
       <span class="mix-track" aria-hidden="true"><i style="width:${n / max * 100}%"></i></span></div>`).join("");
    const q = data.quality;
    $("data-quality").innerHTML = [[q.raw, "Raw readings"], [q.duplicates, "Exact duplicates removed"],
      [q.invalid_time, "Invalid timestamps removed"], [data.overall.total, "Readings retained"]].map(([n, label]) =>
      `<div class="quality-step"><strong>${fmt.format(n)}</strong><span>${label}</span></div>`).join("");
    hours = chosen ? data.hours.filter(row => row.time.startsWith(chosen)) : data.hours;
    selectedHour = null;
    drawChart();
  }

  const chartLeft = 39, chartRight = 11;
  function drawChart() {
    const holder = $("trend");
    const width = Math.floor(holder.getBoundingClientRect().width);
    if (!hours.length || width < 80 || currentView !== "overview") return;
    const height = 198, top = 12, bottom = 164;
    const plotWidth = width - chartLeft - chartRight;
    const rates = hours.map(row => 100 * row.incidents / row.total);
    const step = Math.max(2, Math.ceil(Math.max(...rates) / 4 / 2) * 2);
    const ceiling = step * 4;
    const x = index => chartLeft + index / Math.max(1, hours.length - 1) * plotWidth;
    const y = rate => bottom - rate / ceiling * (bottom - top);
    const points = rates.map((rate, i) => `${x(i).toFixed(2)},${y(rate).toFixed(2)}`);
    const line = "M" + points.join(" L");
    const area = `${line} L${x(hours.length - 1)},${bottom} L${chartLeft},${bottom} Z`;
    const ticks = [0, 1, 2, 3, 4].map(i =>
      `<line x1="${chartLeft}" x2="${width - chartRight}" y1="${y(step * i)}" y2="${y(step * i)}" stroke="#dce7df" stroke-dasharray="3 4"/>
       <text x="${chartLeft - 7}" y="${y(step * i) + 3.5}" text-anchor="end">${step * i}%</text>`).join("");
    const long = hours.length > 24;
    const tickIndices = hours.map((row, i) => ({i, h: Number(row.time.slice(11, 13))}))
      .filter(({i, h}) => long ? h === 0 && (width >= 500 || Math.floor(i / 24) % 2 === 0) : h % (width < 380 ? 6 : 4) === 0)
      .map(t => t.i);
    const xLabels = tickIndices.map((i, pos) => {
      const label = long ? dateOnly(hours[i].time) : hours[i].time.slice(11, 16);
      const anchor = pos === 0 ? "start" : x(i) > width - 30 ? "end" : "middle";
      return `<text x="${x(i)}" y="${bottom + 24}" text-anchor="${anchor}">${label}</text>`;
    }).join("");
    const selected = selectedHour ?? rates.indexOf(Math.max(...rates));
    const row = hours[selected];
    holder.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Hourly incident rate from ${dateOnly(hours[0].time)} to ${dateOnly(hours[hours.length - 1].time)}. Peak ${Math.max(...rates).toFixed(2)} percent.">
      <defs><linearGradient id="trend-fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#70c3a0" stop-opacity=".40"/><stop offset="1" stop-color="#bde5c9" stop-opacity=".12"/></linearGradient></defs>
      <g fill="#536d61" font-size="10" font-family="Inter, Segoe UI, Arial, sans-serif">${ticks}${xLabels}</g>
      <path d="${area}" fill="url(#trend-fill)"/><path d="${line}" fill="none" stroke="#16775c" stroke-width="2.2" stroke-linejoin="round"/>
      <line x1="${x(selected)}" x2="${x(selected)}" y1="${top}" y2="${bottom}" stroke="#70a794" stroke-dasharray="3 3"/>
      <circle cx="${x(selected)}" cy="${y(rates[selected])}" r="4" fill="#16775c" stroke="white" stroke-width="1.5"/></svg>`;
    $("trend-info").textContent = `${selectedHour === null ? "Peak hour" : "Selected hour"} · ${timestamp(row.time)} UTC · ${fmt.format(row.incidents)} of ${fmt.format(row.total)} readings (${rates[selected].toFixed(2)}%)`;
  }

  function selectChartPoint(event) {
    const box = $("trend").getBoundingClientRect();
    const offset = (event.clientX - box.left - chartLeft) / (box.width - chartLeft - chartRight);
    const index = Math.max(0, Math.min(hours.length - 1, Math.round(offset * (hours.length - 1))));
    if (index !== selectedHour) { selectedHour = index; drawChart(); }
  }

  function setupChart() {
    $("trend").addEventListener("pointermove", selectChartPoint);
    $("trend").addEventListener("pointerleave", () => { selectedHour = null; drawChart(); });
    $("trend").addEventListener("keydown", event => {
      if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      event.preventDefault();
      const start = selectedHour ?? 0;
      selectedHour = Math.max(0, Math.min(hours.length - 1, start + (event.key === "ArrowRight" ? 1 : -1)));
      drawChart();
    });
    new ResizeObserver(drawChart).observe($("trend"));
  }

  async function showRecords(page = 1) {
    const seq = ++recordsSeq;
    const params = new URLSearchParams({page, day: $("filter-day").value, server_id: $("filter-server").value,
      incident_type: $("filter-label").value, partition: $("filter-split").value});
    $("records-summary").textContent = "Loading readings…";
    $("prev-page").disabled = $("next-page").disabled = true;
    try {
      const data = await api(`/api/observations?${params}`);
      if (seq !== recordsSeq) return;
      recordsPage = data.page;
      const start = (data.page - 1) * data.page_size;
      $("records-summary").textContent = data.count ? `${fmt.format(start + 1)}–${fmt.format(start + data.rows.length)} of ${fmt.format(data.count)} readings · newest first` : "No readings match these filters.";
      const reading = n => n === null ? "—" : `${shortNumber(n)}%`;
      $("records-body").innerHTML = data.rows.map(row =>
        `<tr><td class="mono">${timestamp(row.timestamp)}</td><td>${escape(row.server_id)}</td><td>${escape(row.service)}</td>
         <td class="num">${reading(row.cpu_usage_pct)}</td><td class="num">${reading(row.memory_usage_pct)}</td>
         <td><span class="tag ${row.incident_type === "normal" ? "" : "incident"}">${escape(project.labels[row.incident_type])}</span></td>
         <td>${splitName[row.partition]}</td><td><button class="record-link" data-record="${escape(row.record_id)}" aria-label="Inspect ${escape(row.record_id)}">Inspect →</button></td></tr>`).join("");
      $("page-info").textContent = data.count ? `Page ${fmt.format(data.page)} of ${fmt.format(data.pages)}` : "0 readings";
      $("prev-page").disabled = data.page <= 1;
      $("next-page").disabled = data.page >= data.pages;
    } catch (error) {
      if (seq !== recordsSeq) return;
      $("records-body").textContent = "";
      $("page-info").textContent = "";
      $("records-summary").textContent = error.message;
    }
  }

  function setupLab() {
    $("fields").innerHTML = project.features.map(f => `<label for="v-${f.key}">${escape(f.label)}
      <span class="field-control"><input id="v-${f.key}" name="${f.key}" type="number" min="0"
        ${f.max === undefined ? "" : `max="${f.max}"`} step="${f.integer ? "1" : "any"}"
        placeholder="${Number(project.medians[f.key].toPrecision(8))}" aria-label="${escape(f.label)} (${escape(f.unit)})">
        <small>${escape(f.unit)}</small></span></label>`).join("");
    options($("example-select"), Object.entries(project.labels), "Choose a condition");
    $("example-select").addEventListener("change", event => {
      const key = event.target.value;
      if (key) loadRecord(project.overview.examples[key], key);
    });
    $("fields").addEventListener("input", () => {
      edited = true;
      labVersion++;
      $("example-select").value = "";
      $("example-source").textContent = record ? `Edited from ${record.record_id}` : "Custom reading";
      labMessage("Readings changed", "Select Classify reading to evaluate these inputs.");
    });
    $("prediction-form").addEventListener("submit", event => { event.preventDefault(); predict(); });
    $("reset-reading").addEventListener("click", () => {
      if (record) loadRecord(record.record_id, project.overview.examples[record.incident_type] === record.record_id ? record.incident_type : "");
    });
  }

  function labMessage(title, text) {
    $("lab-output").innerHTML = `<div class="eyebrow">Classification</div><h2 class="result-title">${escape(title)}</h2><p class="empty-text">${escape(text)}</p>`;
  }

  async function loadRecord(id, exampleKey = "") {
    labStarted = true;
    const version = ++labVersion;
    $("example-select").value = exampleKey;
    $("example-source").textContent = "Loading observation…";
    $("fields").querySelectorAll("input").forEach(input => input.disabled = true);
    $("prediction-form").querySelector("[type=submit]").disabled = true;
    $("reset-reading").disabled = true;
    labMessage("Loading reading…", "Opening telemetry from the observation table.");
    try {
      const row = await api(`/api/observations/${encodeURIComponent(id)}`);
      if (version !== labVersion) return;
      record = row;
      edited = false;
      for (const f of project.features) $(`v-${f.key}`).value = row[f.key] ?? "";
      $("example-source").textContent = `${row.record_id} · ${row.server_id} · ${timestamp(row.timestamp)} UTC · ${splitName[row.partition]}`;
      $("fields").querySelectorAll("input").forEach(input => input.disabled = false);
      $("prediction-form").querySelector("[type=submit]").disabled = false;
      $("reset-reading").disabled = false;
      await predict();
    } catch (error) {
      if (version !== labVersion) return;
      $("example-source").textContent = "";
      $("fields").querySelectorAll("input").forEach(input => input.disabled = false);
      $("prediction-form").querySelector("[type=submit]").disabled = false;
      $("reset-reading").disabled = !record;
      labMessage("Could not load reading", error.message);
    }
  }

  async function predict() {
    const values = {};
    for (const f of project.features) {
      const input = $(`v-${f.key}`);
      values[f.key] = input.value === "" ? null : input.valueAsNumber;
    }
    const version = ++labVersion;
    try {
      const data = await api("/api/predict", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(values)});
      if (labVersion !== version) return;
      const result = $("lab-output");
      const comparison = !edited && record ? `The recorded condition is ${project.labels[record.incident_type].toLowerCase()}. ${record.incident_type === data.label ? "The prediction matches this record." : "The prediction differs on this record."}` : "Prediction for your edited telemetry.";
      const missing = data.imputed.length ? `<p class="result-note">Training median used for ${data.imputed.map(key => escape(features[key].label.toLowerCase())).join(", ")}.</p>` : "";
      const steps = data.path.map(step => {
        const f = features[step.key], op = step.operator === "<=" ? "≤" : ">";
        // Thresholds are rounded for display; the backend traverses the stored full-precision tree.
        const threshold = Number(step.threshold.toPrecision(7));
        return `<li>${escape(f.label)} · ${escape(String(Number(step.value.toPrecision(8))))} ${op} ${threshold} ${escape(f.unit)}</li>`;
      }).join("");
      result.innerHTML = `<div class="eyebrow">Predicted condition</div><h2 class="result-title">${escape(project.labels[data.label])}</h2>
        <p class="subtext">${escape(comparison)}</p>
        <p class="result-note"><strong>${fmt.format(data.matching)} of ${fmt.format(data.support)}</strong> training readings reaching this leaf had this condition (${percent(data.matching / data.support)}).</p>${missing}
        <details open><summary>Decision path · ${data.path.length} checks</summary><ol class="path-list">${steps}</ol></details>`;
    } catch (error) {
      if (version === labVersion) labMessage("Check the reading", error.message);
    }
  }

  function showResults() {
    const e = project.evaluation;
    $("result-metrics").innerHTML = [
      metric("Model macro F1", percent(e.tree.macro_f1, 2), "Equal weight per class", "results"),
      metric("Model accuracy", percent(e.tree.accuracy, 2), `${fmt.format(e.correct)} correct predictions`, "percent"),
      metric("Test readings", fmt.format(e.test), "06–07 Sep 2026 · UTC", "rows"),
      metric("Baseline macro F1", percent(e.baseline.macro_f1, 2), `Always predicts ${project.labels[e.baseline.label].toLowerCase()}`, "server")
    ].join("");
    $("score-table").innerHTML = Object.entries(e.tree.classes).map(([key, s]) =>
      `<tr><td>${escape(project.labels[key])}</td><td class="num">${percent(s.precision)}</td><td class="num">${percent(s.recall)}</td>
       <td class="num result-f1">${percent(s.f1)}</td><td class="num">${fmt.format(s.support)}</td></tr>`).join("");
    const method = [
      ["Inputs", "Ten current telemetry values. Class labels, record IDs, timestamps and server IDs are excluded from the model."],
      ["Training", `${fmt.format(e.train)} earlier readings. Time-ordered validation selected depth ${e.depth}. Missing values use training medians.`],
      ["Holdout", `${fmt.format(e.gap)} readings in a 30-minute gap separate training and test. Both periods cover the same simulated fleet.`],
      ["Majority baseline", `Always predicting normal scores ${percent(e.baseline.accuracy, 2)} accuracy. Macro F1 also reflects performance on rare incidents.`]
    ];
    $("method").innerHTML = method.map(([h, p]) => `<div class="method-row"><h3>${h}</h3><p>${p}</p></div>`).join("");
    showMatrix();
  }

  function showMatrix() {
    const matrix = project.evaluation.tree.matrix;
    const keys = Object.keys(project.labels);
    const names = {normal: "Normal", high_cpu: "CPU", memory_leak: "Memory", database_bottleneck: "DB",
      disk_overload: "Disk", network_congestion: "Network", traffic_overload: "Traffic", kubernetes_pod_failure: "Pods", application_crash: "App"};
    const byShare = $("matrix-mode").value === "pct";
    $("matrix").innerHTML = `<table class="matrix"><thead><tr><th scope="col">Recorded ↓ / Predicted →</th>${keys.map(k =>
      `<th scope="col" title="${escape(project.labels[k])}">${names[k]}</th>`).join("")}</tr></thead><tbody>` +
      matrix.map((row, i) => {
        const total = row.reduce((sum, x) => sum + x, 0);
        return `<tr><th scope="row">${escape(project.labels[keys[i]])}</th>` + row.map((n, j) => {
          const share = n / total, strength = 0.05 + Math.sqrt(share) * 0.88;
          const label = `${project.labels[keys[i]]} recorded, ${project.labels[keys[j]]} predicted: ${fmt.format(n)} readings (${percent(share)} of row).`;
          return `<td style="--cell:rgba(24,111,83,${strength});--cell-ink:${strength > .65 ? "#fff" : "#214a3b"}">
            <button aria-label="${escape(label)}" title="${escape(label)}" data-detail="${escape(label)}">${byShare ? percent(share) : fmt.format(n)}</button></td>`;
        }).join("") + "</tr>";
      }).join("") + "</tbody></table>";
    $("matrix-detail").textContent = "Select a cell to inspect a recorded and predicted condition pair.";
  }

  function navigate() {
    let view = location.hash.slice(1);
    if (!Object.prototype.hasOwnProperty.call(titles, view)) view = "overview";
    const changed = view !== currentView;
    currentView = view;
    for (const name of Object.keys(titles)) $(name).hidden = name !== view;
    document.querySelectorAll("nav a").forEach(a => {
      if (a.dataset.view === view) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
    document.title = `SignalDesk | ${titles[view]}`;
    if (view === "overview") overview();
    if (view === "explorer") showRecords(recordsPage);
    if (view === "lab" && !labStarted) loadRecord(project.overview.examples.normal, "normal");
    if (view === "results") showResults();
    if (changed) window.scrollTo(0, 0);
  }

  async function init() {
    project = await api("/api/project");
    features = Object.fromEntries(project.features.map(f => [f.key, f]));
    const dates = Object.keys(project.overview.days).map(day => [day, dateOnly(day)]);
    options($("overview-day"), dates, "All dates");
    options($("filter-day"), dates, "All dates");
    options($("filter-server"), project.overview.servers.map(s => [s, s]), "All servers");
    options($("filter-label"), Object.entries(project.labels), "All conditions");
    options($("filter-split"), Object.entries(splitName), "All splits");
    $("overview-day").addEventListener("change", overview);
    $("explorer-filters").addEventListener("change", () => showRecords(1));
    $("prev-page").addEventListener("click", () => showRecords(recordsPage - 1));
    $("next-page").addEventListener("click", () => showRecords(recordsPage + 1));
    $("records-body").addEventListener("click", event => {
      const button = event.target.closest("[data-record]");
      if (!button) return;
      loadRecord(button.dataset.record);
      location.hash = "lab";
    });
    $("matrix-mode").addEventListener("change", showMatrix);
    $("matrix").addEventListener("click", event => {
      const cell = event.target.closest("[data-detail]");
      if (cell) $("matrix-detail").textContent = cell.dataset.detail;
    });
    document.querySelector(".skip").addEventListener("click", event => {
      event.preventDefault();
      $("content").focus();
    });
    setupChart();
    setupLab();
    $("notice").hidden = true;
    window.addEventListener("hashchange", navigate);
    navigate();
  }

  init().catch(error => { $("notice").textContent = `Could not open the project. ${error.message} Refresh this page after starting SignalDesk.`; $("notice").hidden = false; });
}

startSignalDesk();
