# LLM Benchmark Atlas

A static, transposed heatmap for LLM pricing, coding, reasoning, and medical benchmarks. GitHub Actions refreshes `data/models.json` every day at 08:00 UTC. GitHub Pages serves the committed page without a database or server runtime.

![LLM Benchmark Atlas showing tracked models across 13 pricing, coding, reasoning, and medical metrics](assets/dashboard-preview.png)

## Run locally

Serve the project root with any static HTTP server, then open `index.html`. Dynamic data loading requires HTTP. A generated embedded copy supports local file previews; it is not used when the HTTP dataset request fails.

```sh
python -m http.server 8000
```

Open `http://localhost:8000`.

## Dashboard controls

- Filter by hosting provider or model provider.
- Use **Columns** to show individual models.
- Change Cost, Coding, Reasoning, and Medical priorities to calculate Weighted Fit Score.
- Select **Rank columns by weighted fit** to order visible models.
- Select a model name to save a local override.
- Use **Add model** to save a hypothetical model in `localStorage`.
- Export the visible, ordered view as CSV or JSON.
- Use **Reset local changes** to remove all local overrides and added models.

The heatmap uses visible non-null values only. Lower prices score better. Equal values use the midpoint. Missing values remain neutral in normalization and show the label `Not published`.

Each metric row carries a coverage row: published count over the visible columns, with source counts (for example, `Coverage · 3/4 published · Seed 2, OpenRouter 1`). Hover a value to see its source, basis, and fetch date. Prices use the provider standard list price; Ollama off-peak prices appear in the tooltip and never replace the list price.

## Update data

```sh
python -m pip install -r requirements.txt
python scripts/update_benchmarks.py
```

`ARTIFICIAL_ANALYSIS_API_KEY` is optional. Without it, the updater retains cached benchmark values. See `docs/PIPELINE.md` for source mappings and limitations.

The updater validates values and schema, preserves cached values when upstream data is missing, and writes atomically. `last_updated` changes only when model data changes. It keeps three separate kinds of information:

- **13 metrics** across pricing and efficiency, coding and reasoning, reasoning and intelligence, and healthcare and medical. `gpqa_diamond` is supplied by Artificial Analysis. Other high-value benchmarks (SWE-bench Verified, LiveCodeBench, AIME) are not published in the verified Artificial Analysis API field list and stay `null` until a verified field exists.
- **Per-value provenance** (`source`, `basis`, `fetched_at`) on every non-null value.
- **Per-metric coalescing** across sources in precedence order `seed` < `ollama` < `openrouter` < `artificial_analysis`: the highest-priority source that supplies a valid value for that metric wins. Ollama off-peak prices live in a separate `off_peak` block and are never the canonical price.

It also discovers newer versions within the existing model families. A new model requires an exact OpenRouter ID, valid input/output prices, and an exact Artificial Analysis benchmark record. Only the newest valid candidate per family is added. Existing models are never deleted. Without an Artificial Analysis key, ordinary updates continue but new-model discovery stays closed.

## Rebuild the HTML

`index.html` is generated and committed so GitHub Pages needs no build step. After editing `assets/app.js`, `assets/dashboard.css`, or the page shell, rebuild it:

```sh
python scripts/build_dashboard.py
```

The renderer imports the shared design kit. Set `DESIGN_KIT_PATH` if the kit is not at `/run/media/achagani/SharedData/Projects/_design/kit`. Do not paste kit CSS into source files.

## Tests

```sh
python -m unittest discover -s tests -p 'test_*.py'
node --test tests/test_dashboard.cjs
```

## Deploy to GitHub Pages

1. Create a repository and push this project to its `main` branch.
2. In **Settings → Pages → Build and deployment**, select **GitHub Actions** as the source.
3. Add `ARTIFICIAL_ANALYSIS_API_KEY` under **Settings → Secrets and variables → Actions** if an Artificial Analysis key is available.
4. Run **Deploy GitHub Pages** manually, or push a change to the page or data.
5. Run **Daily benchmark update** manually to test ingestion before the first scheduled run.

The daily workflow commits only a changed `data/models.json`. The deployment workflow publishes the repository root. No hosting account or repository is created by the local build.

## Files

- `index.html` — generated static page.
- `assets/app.js` — rendering, scoring, local edits, filters, and exports.
- `assets/dashboard.css` — project layout using shared design tokens.
- `data/models.json` — versioned dataset.
- `scripts/update_benchmarks.py` — conservative ingestion and validation.
- `scripts/discovery.py` — exact-ID, same-family new-version discovery.
- `scripts/build_dashboard.py` — shared-kit HTML renderer.
- `.github/workflows/daily-update.yml` — scheduled data update.
- `.github/workflows/deploy-pages.yml` — GitHub Pages deployment.
