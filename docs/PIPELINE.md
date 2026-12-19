# Data pipeline

`python scripts/update_benchmarks.py` updates `data/models.json` in place. It writes only when at least one metric changes or a validated new model is added. A no-op run preserves the file bytes and `last_updated` value.

## Sources

- **Artificial Analysis:** `GET https://artificialanalysis.ai/api/v2/language/models`, authenticated with the `x-api-key` header from `ARTIFICIAL_ANALYSIS_API_KEY`. The script follows the documented pagination fields. The full evaluation set requires a Pro or Commercial key. Without a key, all Artificial Analysis fields stay unchanged.
- **OpenRouter:** `GET https://openrouter.ai/api/v1/models`. No key is required for the public catalogue. Prompt and completion prices are converted from dollars per token to dollars per million tokens. Exact IDs are matched; fuzzy name matching is not used.
- **Ollama:** configured model pages under `https://ollama.com/library/`. BeautifulSoup extracts the text, and a bounded parser reads only the `Cost /1M tokens` section. Both an input and output price must be present. Pages without that section, including non-cloud pages, produce no update. When a page lists peak (standard list) and off-peak pairs, the parser returns them separately: the list pair becomes the canonical `input_price` and `output_price`, and the off-peak pair goes to the separate `off_peak` block. Off-peak prices never replace list prices.

Set `ARTIFICIAL_ANALYSIS_BASE_URL` or `OPENROUTER_URL` in a test environment to override the documented endpoints. `HTTP_TIMEOUT_SECONDS` controls the request timeout and defaults to 20 seconds.

## New-model discovery

The updater discovers newer versions only inside the existing Claude Fable, Claude Opus, Claude Sonnet, GPT Astra, Kimi Pro, and DeepSeek Flash families. It does not infer a new product family from a display name.

A candidate must pass all of these gates:

1. Its exact OpenRouter ID matches a family's versioned pattern.
2. Its numeric version is newer than every cached model in that family.
3. OpenRouter supplies finite, non-negative input and output prices.
4. The exact normalized slug exists in the Artificial Analysis response and supplies at least one valid benchmark.
5. It is the newest valid candidate for that family in the current run.

A new row contains every dashboard metric, using `null` for unknown values. `discovery` metadata records the family, version, exact source IDs, and discovery timestamp. Later runs use those exact IDs for ordinary updates. A second run with the same upstream data adds nothing and leaves the file byte-stable.

Without an Artificial Analysis key, existing models still update but no new model is added. Discovery never deletes or replaces an existing model. Free variants, aliases, unrelated families, older versions, malformed prices, and unmatched benchmark slugs are ignored.

## Artificial Analysis field map

| Dashboard metric | Upstream field | Conversion |
| --- | --- | --- |
| `input_price` | `pricing.price_1m_input_tokens` | none |
| `output_price` | `pricing.price_1m_output_tokens` | none |
| `cost_per_task` | `artificial_analysis_intelligence_index_cost.cost_per_task.total_cost` | none |
| `intelligence_index` | `evaluations.artificial_analysis_intelligence_index` | none |
| `terminal_bench` | `evaluations.terminalbench_v4_1` | multiply by 100 |
| `frontier_code` | `evaluations.frontiercode_v2_0` | multiply by 100 |
| `gpqa_diamond` | `evaluations.gpqa_diamond` | multiply by 100 |
| `critpt_v2` | `evaluations.critpt_v2` | multiply by 100 |
| `hle_diamond` | `evaluations.hle_diamond` | multiply by 100 |
| `tb_science` | `evaluations.terminalbench_science` | multiply by 100 |
| `aa_healthcare` | `evaluations.artificial_analysis_healthcare_and_medical_index` | none |
| `healthbench_prof` | `evaluations.healthbench_professional` | multiply by 100 |
| `healthbench_adj` | `evaluations.healthbench` | multiply by 100 |

Both HealthBench API fields are documented as length-adjusted scores. The `gpqa_diamond` field exists in the Artificial Analysis OpenAPI schema; SWE-bench Verified, LiveCodeBench, and AIME have no verified field in that API and are not added until one exists.

## Safety rules

- Explicit source mappings prevent accidental matches between similarly named models.
- Null, missing, malformed, non-finite, negative-price, and out-of-range percentage values never replace cached data.
- Source failures are warnings, not data-deletion events.
- Prices are merged by source precedence: `seed` < `ollama` < `openrouter` < `artificial_analysis`. For each metric, the highest-priority source that supplies a valid value wins. Sources are coalesced per metric, so one source filling one metric never replaces another metric from a different source.
- Every non-null metric value stores a `provenance` entry with `source`, `basis`, and `fetched_at`. Prices use the `list` basis (provider standard list price); other metrics use `published`. Seed values carry their fixture provenance and never overwrite a fetched value.
- Ollama off-peak prices are stored separately under the model's `off_peak` block and shown in the tooltip, not as the canonical price. Price basis is always standard list price (or provider-published per-token price); no basis overwrites another.
- The dashboard renders a coverage row under each metric: published count over the visible columns, with source counts. A missing value renders the label `Not published` and stays neutral in normalization.
- The complete cached and updated document is schema-validated before an atomic `os.replace` write.
- The update timestamp changes only when a value or model changes.

The seed values are the supplied project fixture. The updater does not claim to have verified every seed value against a live source. Source attribution is required when using Artificial Analysis data; review its current usage and redistribution terms before public deployment.
