# Data pipeline

`python scripts/update_benchmarks.py` updates `data/models.json` in place. It writes only when at least one metric changes. A no-op run preserves the file bytes and `last_updated` value.

## Sources

- **Artificial Analysis:** `GET https://artificialanalysis.ai/api/v2/language/models`, authenticated with the `x-api-key` header from `ARTIFICIAL_ANALYSIS_API_KEY`. The script follows the documented pagination fields. The full evaluation set requires a Pro or Commercial key. Without a key, all Artificial Analysis fields stay unchanged.
- **OpenRouter:** `GET https://openrouter.ai/api/v1/models`. No key is required for the public catalogue. Prompt and completion prices are converted from dollars per token to dollars per million tokens. Exact IDs are matched; fuzzy name matching is not used.
- **Ollama:** configured model pages under `https://ollama.com/library/`. BeautifulSoup extracts the text, and a bounded parser reads only the `Cost /1M tokens` section. Both an input and output price must be present. Pages without that section, including non-cloud pages, produce no update.

Set `ARTIFICIAL_ANALYSIS_BASE_URL` or `OPENROUTER_URL` in a test environment to override the documented endpoints. `HTTP_TIMEOUT_SECONDS` controls the request timeout and defaults to 20 seconds.

## Artificial Analysis field map

| Dashboard metric | Upstream field | Conversion |
| --- | --- | --- |
| `input_price` | `pricing.price_1m_input_tokens` | none |
| `output_price` | `pricing.price_1m_output_tokens` | none |
| `cost_per_task` | `artificial_analysis_intelligence_index_cost.cost_per_task.total_cost` | none |
| `intelligence_index` | `evaluations.artificial_analysis_intelligence_index` | none |
| `terminal_bench` | `evaluations.terminalbench_v4_1` | multiply by 100 |
| `frontier_code` | `evaluations.frontiercode_v2_0` | multiply by 100 |
| `critpt_v2` | `evaluations.critpt_v2` | multiply by 100 |
| `hle_diamond` | `evaluations.hle_diamond` | multiply by 100 |
| `tb_science` | `evaluations.terminalbench_science` | multiply by 100 |
| `aa_healthcare` | `evaluations.artificial_analysis_healthcare_and_medical_index` | none |
| `healthbench_prof` | `evaluations.healthbench_professional` | multiply by 100 |
| `healthbench_adj` | `evaluations.healthbench` | multiply by 100 |

Both HealthBench API fields are documented as length-adjusted scores.

## Safety rules

- Explicit source mappings prevent accidental matches between similarly named models.
- Null, missing, malformed, non-finite, negative-price, and out-of-range percentage values never replace cached data.
- Source failures are warnings, not data-deletion events.
- Prices are merged in this order: Artificial Analysis, OpenRouter, then Ollama. The last valid source wins. This lets Ollama report its own cloud price for a model it hosts.
- The complete cached and updated document is schema-validated before an atomic `os.replace` write.
- The update timestamp changes only when a value changes.

The seed values are the supplied project fixture. The updater does not claim to have verified every seed value against a live source. Source attribution is required when using Artificial Analysis data; review its current usage and redistribution terms before public deployment.
