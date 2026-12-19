#!/usr/bin/env python3
"""Render the static dashboard with the operator's shared design kit."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_KIT = Path("/run/media/achagani/SharedData/Projects/_design/kit")
KIT = Path(os.environ.get("DESIGN_KIT_PATH", DEFAULT_KIT))
sys.path.insert(0, str(KIT))

import kit  # noqa: E402


BODY = r"""
<a class="skip-link" href="#main-content">Skip to comparison</a>
<header class="app-header">
  <div class="title-block">
    <h1>LLM Benchmark Atlas</h1>
    <p>API cost, coding, reasoning, and medical performance in one relative heatmap.</p>
  </div>
  <div class="header-actions">
    <span id="freshness-badge" class="badge freshness">Loading dataset…</span>
    <button id="add-model" class="btn btn-primary" type="button">Add model</button>
  </div>
</header>

<main id="main-content">
  <section class="card control-panel" aria-label="Comparison controls">
    <div class="control-grid">
      <div>
        <div class="control-group">
          <span class="control-label">Hosting and provider</span>
          <div class="filter-pills" role="group" aria-label="Model filters">
            <button class="btn btn-sm" type="button" data-filter="all" aria-pressed="true">All Models</button>
            <button class="btn btn-sm" type="button" data-filter="ollama" aria-pressed="false">Ollama Cloud Only</button>
            <button class="btn btn-sm" type="button" data-filter="anthropic" aria-pressed="false">Anthropic</button>
            <button class="btn btn-sm" type="button" data-filter="openai" aria-pressed="false">OpenAI</button>
          </div>
          <details class="column-picker">
            <summary id="column-summary">Columns · __MODEL_COUNT__/__MODEL_COUNT__</summary>
            <div id="column-options" class="column-options"></div>
          </details>
        </div>
        <div class="control-group">
          <span class="control-label">Current view</span>
          <div class="button-group">
            <button id="export-csv" class="btn btn-sm" type="button">Export CSV</button>
            <button id="export-json" class="btn btn-sm" type="button">Export JSON</button>
            <button id="reset-local" class="btn btn-sm btn-ghost" type="button">Reset local changes</button>
          </div>
        </div>
      </div>
      <div>
        <span class="priority-label">Workload priorities</span>
        <div class="priority-grid">
          <div class="priority-control">
            <label for="weight-cost">Cost <output id="weight-cost-output" for="weight-cost">25</output></label>
            <input id="weight-cost" type="range" min="0" max="100" value="25" step="1">
          </div>
          <div class="priority-control">
            <label for="weight-coding">Coding <output id="weight-coding-output" for="weight-coding">25</output></label>
            <input id="weight-coding" type="range" min="0" max="100" value="25" step="1">
          </div>
          <div class="priority-control">
            <label for="weight-reasoning">Reasoning <output id="weight-reasoning-output" for="weight-reasoning">25</output></label>
            <input id="weight-reasoning" type="range" min="0" max="100" value="25" step="1">
          </div>
          <div class="priority-control">
            <label for="weight-medical">Medical <output id="weight-medical-output" for="weight-medical">25</output></label>
            <input id="weight-medical" type="range" min="0" max="100" value="25" step="1">
          </div>
        </div>
        <label class="sort-label" for="sort-fit">
          <input id="sort-fit" type="checkbox">
          Rank columns by weighted fit
        </label>
      </div>
    </div>
  </section>

  <div id="error-state" class="alert alert-destructive error-state" role="alert" hidden>
    <div>
      <div class="alert-title">The dataset could not be loaded</div>
      <div id="error-message">Check data/models.json, then retry.</div>
      <button id="retry-load" class="btn btn-sm" type="button">Retry</button>
    </div>
  </div>

  <div id="loading-state" class="card loading-state" role="status">Loading the latest committed benchmark data…</div>

  <section id="table-section" class="table-section" aria-labelledby="comparison-title" hidden>
    <div class="table-heading">
      <h2 id="comparison-title">Model comparison</h2>
      <p id="visible-count">__MODEL_COUNT__ models · heatmaps use visible values</p>
    </div>
    <div class="table-shell">
      <div class="table-scroll">
        <table id="benchmark-table" class="table benchmark-table" data-density="compact">
          <caption class="sr-only">Rows are benchmark metrics. Columns are language models. Green is best, yellow is midpoint, and red is worst among visible non-null values.</caption>
        </table>
      </div>
    </div>
    <p class="table-note">▲ best · ▼ worst · Not published = no source value. A coverage row under each metric counts published values by source among visible columns. Hover a value for its source, basis, and fetch date; Ollama off-peak prices appear in the tooltip and never replace list prices. Select a model name to add a local override.</p>
  </section>

  <div id="status-region" class="status-region" role="status" aria-live="polite"></div>
  <noscript><div class="alert alert-warning">Enable JavaScript to load and compare data/models.json.</div></noscript>
</main>

<footer class="foot">
  <div>Daily updates are scheduled for 08:00 UTC. Prices use the provider standard list price. Each value keeps its source, basis, and fetch time, and the highest-priority source supplies each metric. Source failures never erase cached values.</div>
  <nav class="sources" aria-label="Data sources">
    <a href="https://artificialanalysis.ai" target="_blank" rel="noopener noreferrer">Artificial Analysis</a>
    <a href="https://ollama.com" target="_blank" rel="noopener noreferrer">Ollama</a>
    <a href="https://openrouter.ai" target="_blank" rel="noopener noreferrer">OpenRouter</a>
  </nav>
</footer>

<dialog id="model-dialog" aria-labelledby="dialog-title">
  <form id="model-form" class="dialog-form" novalidate>
    <div class="dialog-header">
      <div>
        <h2 id="dialog-title">Add a hypothetical model</h2>
        <p>Saved only in this browser. Leave unknown metrics blank.</p>
      </div>
      <button id="close-dialog" class="btn btn-sm btn-ghost" type="button" aria-label="Close model editor">Close</button>
    </div>
    <input id="model-id" type="hidden">
    <div class="form-grid">
      <div class="field">
        <label for="model-name">Model name</label>
        <input id="model-name" name="model_name" type="text" required autocomplete="off">
      </div>
      <div class="field">
        <label for="model-provider">Provider</label>
        <input id="model-provider" name="provider" type="text" required autocomplete="organization">
      </div>
      <div class="field">
        <label for="model-effort">Effort</label>
        <select id="model-effort" name="effort">
          <option value="max">max</option>
          <option value="high">high</option>
          <option value="medium">medium</option>
          <option value="low">low</option>
        </select>
      </div>
      <div class="field">
        <fieldset>
          <legend>Hosting</legend>
          <div class="hosting-options">
            <label class="hosting-option"><input name="hosting" type="checkbox" value="API" checked> API</label>
            <label class="hosting-option"><input name="hosting" type="checkbox" value="Ollama Cloud"> Ollama Cloud</label>
          </div>
        </fieldset>
      </div>
    </div>
    <fieldset class="metrics-fieldset">
      <legend>Metric values</legend>
      <div id="metric-inputs" class="metric-inputs"></div>
    </fieldset>
    <div id="form-error" class="form-error" role="alert"></div>
    <div class="dialog-actions">
      <button id="delete-model" class="btn delete-action" type="button" hidden>Delete model</button>
      <button id="cancel-dialog" class="btn" type="button">Cancel</button>
      <button class="btn btn-primary" type="submit">Save locally</button>
    </div>
  </form>
</dialog>
"""


def main() -> None:
    data_path = ROOT / "data" / "models.json"
    data = json.loads(data_path.read_text(encoding="utf-8"))
    extra_css = (ROOT / "assets" / "dashboard.css").read_text(encoding="utf-8")
    app_js = (ROOT / "assets" / "app.js").read_text(encoding="utf-8")
    html = kit.page("LLM Benchmark Atlas", BODY, extra_css=extra_css)
    html = html.replace("__MODEL_COUNT__", str(len(data["models"])))
    html = html.replace('<html lang="en" class="dark">', '<html lang="en" class="light">', 1)
    html = html.replace(
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        "<meta name=\"description\" content=\"Daily-updated LLM pricing and benchmark comparison heatmap.\">",
        1,
    )
    embedded = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    scripts = (
        f'<script id="embedded-data" type="application/json">{embedded}</script>\n'
        f"<script>{app_js}</script>"
    )
    html = html.replace("</body>", f"{scripts}\n</body>", 1)
    (ROOT / "index.html").write_text(html, encoding="utf-8")
    print(f"Rendered {ROOT / 'index.html'} with {len(data['models'])} models.")


if __name__ == "__main__":
    main()
