(function () {
  "use strict";

  const STORAGE_KEY = "llm-benchmark-dashboard:v1";
  const GROUPS = ["cost", "coding", "reasoning", "medical"];
  const state = {
    data: null,
    visibleIds: new Set(),
    weights: { cost: 25, coding: 25, reasoning: 25, medical: 25 },
    sortByFit: false,
    local: { overrides: {}, custom: [] },
    editingId: null,
  };

  function isFiniteNumber(value) {
    return typeof value === "number" && Number.isFinite(value);
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function normalize(value, values, higherIsBetter = true) {
    const valid = values.filter(isFiniteNumber);
    if (!isFiniteNumber(value) || valid.length === 0) return null;
    const min = Math.min(...valid);
    const max = Math.max(...valid);
    if (min === max) return 0.5;
    const score = (value - min) / (max - min);
    return higherIsBetter ? score : 1 - score;
  }

  function metricValues(models, metricId) {
    return models.map((model) => model.values[metricId]).filter(isFiniteNumber);
  }

  function groupScore(model, models, metrics, group) {
    const groupMetrics = metrics.filter((metric) => metric.weight_group === group);
    const scores = groupMetrics.map((metric) => {
      const value = model.values[metric.id];
      return normalize(value, metricValues(models, metric.id), metric.higher_is_better);
    }).filter(isFiniteNumber);
    if (!scores.length) return null;
    return scores.reduce((sum, score) => sum + score, 0) / scores.length;
  }

  function weightedFit(model, models, metrics, weights) {
    let weightedTotal = 0;
    let availableWeight = 0;
    GROUPS.forEach((group) => {
      const score = groupScore(model, models, metrics, group);
      const weight = Math.max(0, Number(weights[group]) || 0);
      if (score !== null && weight > 0) {
        weightedTotal += score * weight;
        availableWeight += weight;
      }
    });
    return availableWeight ? (weightedTotal / availableWeight) * 100 : null;
  }

  function parseHex(value) {
    const match = value.trim().match(/^#([\da-f]{6})$/i);
    if (!match) throw new Error("Heatmap colour tokens must be six-digit hex values.");
    return [0, 2, 4].map((offset) => parseInt(match[1].slice(offset, offset + 2), 16));
  }

  function mixColour(start, end, amount) {
    return start.map((channel, index) => Math.round(channel + (end[index] - channel) * amount));
  }

  function heatColour(score, palette, foreground = false) {
    const suffix = foreground ? "Fg" : "Bg";
    const worst = palette[`worst${suffix}`];
    const mid = palette[`mid${suffix}`];
    const best = palette[`best${suffix}`];
    const channels = score <= 0.5
      ? mixColour(worst, mid, score * 2)
      : mixColour(mid, best, (score - 0.5) * 2);
    return `rgb(${channels.join(", ")})`;
  }

  function formatValue(metric, value) {
    if (!isFiniteNumber(value)) return "—";
    if (metric.unit === "$") {
      const digits = Math.abs(value) < 1 ? 2 : 2;
      return `$${value.toFixed(digits)}`;
    }
    if (metric.unit === "%") return `${value.toFixed(1)}%`;
    return Number.isInteger(value) ? String(value) : value.toFixed(1);
  }

  function escapeHtml(value) {
    return String(value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function csvCell(value) {
    const text = value === null || value === undefined ? "" : String(value);
    return `"${text.replaceAll('"', '""')}"`;
  }

  const SOURCE_LABELS = {
    seed: "Seed",
    ollama: "Ollama",
    openrouter: "OpenRouter",
    artificial_analysis: "Artificial Analysis",
    local: "Local",
  };

  function sourceLabel(source) {
    if (!source) return "Unknown";
    return SOURCE_LABELS[source] || source.replaceAll("_", " ");
  }

  function coverageSummary(models, metricId) {
    const sources = {};
    let published = 0;
    models.forEach((model) => {
      const value = model.values?.[metricId];
      if (!isFiniteNumber(value)) return;
      published += 1;
      const source = model.provenance?.[metricId]?.source || "local";
      sources[source] = (sources[source] || 0) + 1;
    });
    return { published, total: models.length, missing: models.length - published, sources };
  }

  function coverageText(models, metricId) {
    const summary = coverageSummary(models, metricId);
    const parts = Object.entries(summary.sources)
      .sort((a, b) => b[1] - a[1] || sourceLabel(a[0]).localeCompare(sourceLabel(b[0])))
      .map(([source, count]) => `${sourceLabel(source)} ${count}`);
    const detail = parts.length ? ` · ${parts.join(", ")}` : "";
    return `Coverage · ${summary.published}/${summary.total} published${detail}`;
  }

  function provenanceLabel(provenance) {
    if (!provenance) return "";
    const parts = [sourceLabel(provenance.source)];
    if (provenance.basis) parts.push(provenance.basis);
    if (provenance.fetched_at) parts.push(provenance.fetched_at.slice(0, 10));
    return `Source: ${parts.join(", ")}`;
  }

  function slugify(value) {
    return value.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "custom-model";
  }

  function loadLocal() {
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
      if (saved && typeof saved === "object") {
        state.local.overrides = saved.overrides && typeof saved.overrides === "object" ? saved.overrides : {};
        state.local.custom = Array.isArray(saved.custom) ? saved.custom : [];
      }
    } catch (error) {
      console.warn("Ignoring invalid local dashboard state.", error);
    }
  }

  function saveLocal() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state.local));
      return true;
    } catch (error) {
      console.warn("Persistent local storage is unavailable; using session state only.", error);
      return false;
    }
  }

  function mergedModels() {
    const base = state.data.models.map((model) => {
      const override = state.local.overrides[model.id];
      if (!override) return model;
      const values = { ...model.values, ...override.values };
      const provenance = { ...(model.provenance || {}) };
      const changed = new Set();
      Object.keys(override.values || {}).forEach((key) => {
        if (override.values[key] !== model.values[key]) changed.add(key);
      });
      changed.forEach((key) => delete provenance[key]);
      const result = { ...model, ...override, values, provenance };
      if (changed.has("input_price") || changed.has("output_price")) delete result.off_peak;
      return result;
    });
    return [...base, ...state.local.custom];
  }

  function visibleModels() {
    const models = mergedModels().filter((model) => state.visibleIds.has(model.id));
    if (state.sortByFit) {
      return models.sort((a, b) => {
        const aFit = weightedFit(a, models, state.data.metrics, state.weights);
        const bFit = weightedFit(b, models, state.data.metrics, state.weights);
        return (bFit ?? -1) - (aFit ?? -1) || a.name.localeCompare(b.name);
      });
    }
    return models;
  }

  function announce(message) {
    document.getElementById("status-region").textContent = message;
  }

  function setFilter(filter) {
    const models = mergedModels();
    let ids = models.map((model) => model.id);
    if (filter === "ollama") ids = models.filter((model) => model.hosting.includes("Ollama Cloud")).map((model) => model.id);
    if (filter === "anthropic") ids = models.filter((model) => model.provider === "Anthropic").map((model) => model.id);
    if (filter === "openai") ids = models.filter((model) => model.provider === "OpenAI").map((model) => model.id);
    state.visibleIds = new Set(ids);
    render();
  }

  function updateFilterControls() {
    const allModels = mergedModels();
    const allIds = allModels.map((model) => model.id);
    const isAll = state.visibleIds.size === allIds.length && allIds.every((id) => state.visibleIds.has(id));
    const matches = (predicate) => {
      const expected = allModels.filter(predicate).map((model) => model.id);
      return expected.length === state.visibleIds.size && expected.every((id) => state.visibleIds.has(id));
    };
    const active = isAll ? "all"
      : matches((model) => model.hosting.includes("Ollama Cloud")) ? "ollama"
        : matches((model) => model.provider === "Anthropic") ? "anthropic"
          : matches((model) => model.provider === "OpenAI") ? "openai" : "";
    document.querySelectorAll("[data-filter]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.filter === active));
    });
    const picker = document.getElementById("column-options");
    picker.replaceChildren();
    allModels.forEach((model) => {
      const label = document.createElement("label");
      label.className = "check-label";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.checked = state.visibleIds.has(model.id);
      input.setAttribute("aria-label", `Show ${model.name}`);
      input.addEventListener("change", () => {
        if (input.checked) state.visibleIds.add(model.id);
        else state.visibleIds.delete(model.id);
        render();
      });
      label.append(input, document.createTextNode(model.name));
      picker.append(label);
    });
    document.getElementById("column-summary").textContent = `Columns · ${state.visibleIds.size}/${allModels.length}`;
  }

  function getPalette() {
    const styles = getComputedStyle(document.documentElement);
    const palette = {};
    ["bestBg", "bestFg", "midBg", "midFg", "worstBg", "worstFg"].forEach((key) => {
      const token = `--heatmap-${key.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`)}`;
      palette[key] = parseHex(styles.getPropertyValue(token));
    });
    return palette;
  }

  function makeHeatCell(metric, model, models, palette) {
    const cell = document.createElement("td");
    cell.className = "heat-cell num";
    const value = model.values[metric.id];
    if (!isFiniteNumber(value)) {
      cell.classList.add("empty-cell");
      cell.textContent = "Not published";
      cell.title = `${model.name}: ${metric.label} not published`;
      return cell;
    }
    const values = metricValues(models, metric.id);
    const score = normalize(value, values, metric.higher_is_better);
    cell.style.backgroundColor = heatColour(score, palette);
    cell.style.color = heatColour(score, palette, true);
    cell.textContent = formatValue(metric, value);
    const min = Math.min(...values);
    const max = Math.max(...values);
    if (values.length > 1 && min !== max) {
      if (score === 1) cell.dataset.rank = "best";
      if (score === 0) cell.dataset.rank = "worst";
    }
    const direction = metric.higher_is_better ? "Higher is better" : "Lower is better";
    const notes = [
      `${model.name}: ${formatValue(metric, value)}. ${direction}. Relative score ${(score * 100).toFixed(0)} of 100.`,
    ];
    const provenance = model.provenance?.[metric.id];
    if (provenance) notes.push(`${provenanceLabel(provenance)}.`);
    const offPeak = model.off_peak?.values?.[metric.id];
    if (isFiniteNumber(offPeak)) notes.push(`Ollama off-peak: ${formatValue(metric, offPeak)}.`);
    cell.title = notes.join(" ");
    return cell;
  }

  function renderTable() {
    const models = visibleModels();
    const metrics = state.data.metrics;
    const palette = getPalette();
    const table = document.getElementById("benchmark-table");
    table.replaceChildren();

    const colgroup = document.createElement("colgroup");
    const metricCol = document.createElement("col");
    metricCol.className = "metric-column";
    colgroup.append(metricCol);
    models.forEach(() => colgroup.append(document.createElement("col")));
    table.append(colgroup);

    const thead = document.createElement("thead");
    const headerRow = document.createElement("tr");
    const metricHead = document.createElement("th");
    metricHead.scope = "col";
    metricHead.textContent = "Metric";
    headerRow.append(metricHead);
    models.forEach((model) => {
      const th = document.createElement("th");
      th.scope = "col";
      th.className = "model-heading";
      const edit = document.createElement("button");
      edit.type = "button";
      edit.className = "model-edit";
      edit.textContent = model.name;
      edit.setAttribute("aria-label", `Edit ${model.name}`);
      edit.addEventListener("click", () => openEditor(model.id));
      const meta = document.createElement("span");
      meta.className = "model-meta";
      meta.textContent = model.provider;
      const tags = document.createElement("span");
      tags.className = "model-tags";
      if (model.hosting.includes("Ollama Cloud")) {
        const cloud = document.createElement("span");
        cloud.className = "badge badge-outline";
        cloud.textContent = "Cloud";
        tags.append(cloud);
      }
      if (state.local.overrides[model.id] || model.id.startsWith("custom-")) {
        const local = document.createElement("span");
        local.className = "badge badge-info";
        local.textContent = "Local";
        tags.append(local);
      }
      th.append(edit, meta, tags);
      headerRow.append(th);
    });
    thead.append(headerRow);
    table.append(thead);

    const fitBody = document.createElement("tbody");
    const fitRow = document.createElement("tr");
    fitRow.className = "fit-row";
    const fitLabel = document.createElement("th");
    fitLabel.scope = "row";
    fitLabel.className = "metric-label";
    fitLabel.innerHTML = '<span class="metric-name">Weighted Fit Score</span><span class="metric-unit">0–100 · visible columns</span>';
    fitRow.append(fitLabel);
    models.forEach((model) => {
      const fit = weightedFit(model, models, metrics, state.weights);
      const td = document.createElement("td");
      td.className = "heat-cell num";
      if (fit === null) {
        td.classList.add("empty-cell");
        td.textContent = "—";
      } else {
        const score = fit / 100;
        td.style.backgroundColor = heatColour(score, palette);
        td.style.color = heatColour(score, palette, true);
        td.textContent = fit.toFixed(0);
        td.title = `${model.name}: weighted fit ${fit.toFixed(1)} of 100`;
      }
      fitRow.append(td);
    });
    fitBody.append(fitRow);
    table.append(fitBody);

    if (!models.length) {
      const emptyBody = document.createElement("tbody");
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 2;
      cell.className = "empty";
      cell.innerHTML = '<span class="empty-title">No model columns selected</span><span>Select “All Models” or choose a column above.</span>';
      row.append(cell);
      emptyBody.append(row);
      table.append(emptyBody);
      return;
    }

    const categories = [...new Set(metrics.map((metric) => metric.category))];
    categories.forEach((category) => {
      const body = document.createElement("tbody");
      const sectionRow = document.createElement("tr");
      sectionRow.className = "section-row";
      const sectionHead = document.createElement("th");
      sectionHead.colSpan = models.length + 1;
      sectionHead.scope = "rowgroup";
      sectionHead.textContent = category;
      sectionRow.append(sectionHead);
      body.append(sectionRow);
      metrics.filter((metric) => metric.category === category).forEach((metric) => {
        const row = document.createElement("tr");
        const label = document.createElement("th");
        label.scope = "row";
        label.className = "metric-label";
        const name = document.createElement("span");
        name.className = "metric-name";
        name.textContent = metric.label;
        const unit = document.createElement("span");
        unit.className = "metric-unit";
        unit.textContent = metric.unit === "$" ? "USD per 1M tokens" : metric.unit;
        label.append(name, unit);
        row.append(label);
        models.forEach((model) => row.append(makeHeatCell(metric, model, models, palette)));
        body.append(row);
        const coverageRow = document.createElement("tr");
        coverageRow.className = "coverage-row";
        const coverageCell = document.createElement("td");
        coverageCell.colSpan = models.length + 1;
        coverageCell.textContent = coverageText(models, metric.id);
        coverageRow.append(coverageCell);
        body.append(coverageRow);
      });
      table.append(body);
    });
  }

  function renderFreshness() {
    const badge = document.getElementById("freshness-badge");
    const timestamp = state.data.last_updated;
    const date = new Date(timestamp);
    if (Number.isNaN(date.getTime())) {
      badge.textContent = "Update time unavailable";
      badge.className = "badge badge-warning freshness";
      return;
    }
    const formatted = `${new Intl.DateTimeFormat("en-US", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: "America/New_York",
    }).format(date)} ET`;
    const ageHours = (Date.now() - date.getTime()) / 3600000;
    badge.textContent = `${ageHours > 48 ? "Stale · " : "Updated · "}${formatted}`;
    badge.className = `badge ${ageHours > 48 ? "badge-warning" : "badge-success"} freshness`;
    badge.title = `Dataset timestamp: ${timestamp}`;
  }

  function render() {
    if (!state.data) return;
    updateFilterControls();
    renderTable();
    renderFreshness();
    const count = state.visibleIds.size;
    document.getElementById("visible-count").textContent = `${count} model${count === 1 ? "" : "s"} · heatmaps use visible values`;
  }

  function openEditor(modelId = null) {
    state.editingId = modelId;
    const model = modelId ? mergedModels().find((item) => item.id === modelId) : null;
    const dialog = document.getElementById("model-dialog");
    const form = document.getElementById("model-form");
    form.reset();
    document.getElementById("form-error").textContent = "";
    document.getElementById("dialog-title").textContent = model ? `Edit ${model.name}` : "Add a hypothetical model";
    document.getElementById("model-id").value = model?.id || "";
    document.getElementById("model-name").value = model?.name || "";
    document.getElementById("model-provider").value = model?.provider || "";
    document.getElementById("model-effort").value = model?.effort || "max";
    document.querySelectorAll('input[name="hosting"]').forEach((input) => {
      input.checked = model ? model.hosting.includes(input.value) : input.value === "API";
    });
    state.data.metrics.forEach((metric) => {
      document.getElementById(`input-${metric.id}`).value = model?.values[metric.id] ?? "";
    });
    const deleteButton = document.getElementById("delete-model");
    deleteButton.hidden = !model?.id.startsWith("custom-");
    dialog.showModal();
    document.getElementById("model-name").focus();
  }

  function validateModelForm() {
    const name = document.getElementById("model-name").value.trim();
    const provider = document.getElementById("model-provider").value.trim();
    if (!name) return "Enter a model name.";
    if (!provider) return "Enter a provider.";
    const hosting = [...document.querySelectorAll('input[name="hosting"]:checked')].map((input) => input.value);
    if (!hosting.length) return "Select at least one hosting option.";
    for (const metric of state.data.metrics) {
      const raw = document.getElementById(`input-${metric.id}`).value.trim();
      if (!raw) continue;
      const value = Number(raw);
      if (!Number.isFinite(value) || value < 0) return `${metric.label} must be zero or greater.`;
      if (metric.unit === "%" && value > 100) return `${metric.label} must be between 0 and 100.`;
      if (metric.unit === "score" && value > 100) return `${metric.label} must be between 0 and 100.`;
    }
    return "";
  }

  function saveModel(event) {
    event.preventDefault();
    const error = validateModelForm();
    document.getElementById("form-error").textContent = error;
    if (error) return;
    const existingId = document.getElementById("model-id").value;
    const name = document.getElementById("model-name").value.trim();
    const id = existingId || `custom-${slugify(name)}-${Date.now().toString(36)}`;
    const values = {};
    state.data.metrics.forEach((metric) => {
      const raw = document.getElementById(`input-${metric.id}`).value.trim();
      values[metric.id] = raw ? Number(raw) : null;
    });
    const model = {
      id,
      name,
      provider: document.getElementById("model-provider").value.trim(),
      hosting: [...document.querySelectorAll('input[name="hosting"]:checked')].map((input) => input.value),
      effort: document.getElementById("model-effort").value,
      values,
    };
    if (existingId?.startsWith("custom-")) {
      const index = state.local.custom.findIndex((item) => item.id === existingId);
      if (index >= 0) state.local.custom[index] = model;
    } else if (existingId) {
      state.local.overrides[existingId] = model;
    } else {
      state.local.custom.push(model);
    }
    state.visibleIds.add(id);
    const persisted = saveLocal();
    document.getElementById("model-dialog").close();
    render();
    announce(persisted
      ? `${name} saved locally. Export JSON to keep a copy.`
      : `${name} saved for this session only. Persistent local storage is unavailable; export JSON to keep a copy.`);
  }

  function deleteCustomModel() {
    const id = document.getElementById("model-id").value;
    const model = state.local.custom.find((item) => item.id === id);
    if (!model) return;
    if (!window.confirm(`Delete ${model.name} from this browser?`)) return;
    state.local.custom = state.local.custom.filter((item) => item.id !== id);
    state.visibleIds.delete(id);
    saveLocal();
    document.getElementById("model-dialog").close();
    render();
    announce(`${model.name} deleted.`);
  }

  function resetLocalChanges() {
    if (!Object.keys(state.local.overrides).length && !state.local.custom.length) {
      announce("There are no local changes to reset.");
      return;
    }
    if (!window.confirm("Reset every local model edit and added model?")) return;
    state.local = { overrides: {}, custom: [] };
    saveLocal();
    state.visibleIds = new Set(state.data.models.map((model) => model.id));
    render();
    announce("Local changes reset.");
  }

  function downloadFile(filename, content, type) {
    const blob = new Blob([content], { type });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  function exportJson() {
    const models = visibleModels();
    const exportData = {
      exported_at: new Date().toISOString(),
      source_last_updated: state.data.last_updated,
      weights: state.weights,
      metrics: state.data.metrics,
      models: models.map((model) => ({
        ...model,
        weighted_fit: weightedFit(model, models, state.data.metrics, state.weights),
      })),
    };
    downloadFile("llm-benchmark-view.json", `${JSON.stringify(exportData, null, 2)}\n`, "application/json");
    announce("JSON export downloaded.");
  }

  function exportCsv() {
    const models = visibleModels();
    const rows = [["Metric", "Category", "Unit", ...models.map((model) => model.name)]];
    rows.push(["Weighted Fit Score", "Priority", "0–100", ...models.map((model) => {
      const fit = weightedFit(model, models, state.data.metrics, state.weights);
      return fit === null ? "" : fit.toFixed(1);
    })]);
    state.data.metrics.forEach((metric) => {
      rows.push([metric.label, metric.category, metric.unit, ...models.map((model) => model.values[metric.id])]);
    });
    const csv = `\uFEFF${rows.map((row) => row.map(csvCell).join(",")).join("\r\n")}\r\n`;
    downloadFile("llm-benchmark-view.csv", csv, "text/csv;charset=utf-8");
    announce("CSV export downloaded.");
  }

  function buildMetricInputs() {
    const container = document.getElementById("metric-inputs");
    state.data.metrics.forEach((metric) => {
      const field = document.createElement("div");
      field.className = "field";
      const label = document.createElement("label");
      label.htmlFor = `input-${metric.id}`;
      label.textContent = `${metric.label} (${metric.unit})`;
      const input = document.createElement("input");
      input.id = `input-${metric.id}`;
      input.name = metric.id;
      input.type = "number";
      input.min = "0";
      if (metric.unit === "%" || metric.unit === "score") input.max = "100";
      input.step = metric.unit === "$" ? "0.01" : "0.1";
      input.inputMode = "decimal";
      field.append(label, input);
      container.append(field);
    });
  }

  function bindControls() {
    document.querySelectorAll("[data-filter]").forEach((button) => {
      button.addEventListener("click", () => setFilter(button.dataset.filter));
    });
    GROUPS.forEach((group) => {
      const slider = document.getElementById(`weight-${group}`);
      slider.addEventListener("input", () => {
        state.weights[group] = Number(slider.value);
        document.getElementById(`weight-${group}-output`).textContent = slider.value;
        renderTable();
      });
    });
    document.getElementById("sort-fit").addEventListener("change", (event) => {
      state.sortByFit = event.target.checked;
      render();
    });
    document.getElementById("add-model").addEventListener("click", () => openEditor());
    document.getElementById("model-form").addEventListener("submit", saveModel);
    document.getElementById("close-dialog").addEventListener("click", () => document.getElementById("model-dialog").close());
    document.getElementById("cancel-dialog").addEventListener("click", () => document.getElementById("model-dialog").close());
    document.getElementById("delete-model").addEventListener("click", deleteCustomModel);
    document.getElementById("reset-local").addEventListener("click", resetLocalChanges);
    document.getElementById("export-json").addEventListener("click", exportJson);
    document.getElementById("export-csv").addEventListener("click", exportCsv);
    document.getElementById("retry-load").addEventListener("click", loadData);
  }

  async function loadData() {
    const loading = document.getElementById("loading-state");
    const error = document.getElementById("error-state");
    const tableSection = document.getElementById("table-section");
    loading.hidden = false;
    error.hidden = true;
    tableSection.hidden = true;
    try {
      let data;
      try {
        const response = await fetch("data/models.json", { cache: "no-store" });
        if (!response.ok) throw new Error(`Dataset request returned ${response.status}.`);
        data = await response.json();
      } catch (fetchError) {
        const embedded = document.getElementById("embedded-data");
        if (!embedded || !["file:", "about:"].includes(location.protocol)) throw fetchError;
        data = JSON.parse(embedded.textContent);
      }
      if (!data || !Array.isArray(data.models) || !Array.isArray(data.metrics) || !data.models.length) {
        throw new Error("The dataset does not contain the required models and metrics arrays.");
      }
      state.data = data;
      loadLocal();
      state.visibleIds = new Set(mergedModels().map((model) => model.id));
      buildMetricInputs();
      render();
      loading.hidden = true;
      tableSection.hidden = false;
      announce(`Loaded ${state.data.models.length} published models.`);
    } catch (loadError) {
      loading.hidden = true;
      error.hidden = false;
      document.getElementById("error-message").textContent = `${loadError.message} Check data/models.json, then retry.`;
    }
  }

  function init() {
    bindControls();
    loadData();
  }

  const api = { normalize, weightedFit, groupScore, formatValue, csvCell, heatColour, parseHex, coverageSummary, coverageText, sourceLabel, provenanceLabel };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (typeof document !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
  }
})();
