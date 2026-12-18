from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import update_benchmarks as updater  # noqa: E402


def sample_data() -> dict:
    return {
        "last_updated": "2026-12-12T08:00:00Z",
        "sources": ["https://artificialanalysis.ai"],
        "metrics": [
            {
                "id": "input_price",
                "label": "Input / 1M",
                "category": "Pricing & Efficiency",
                "unit": "$",
                "higher_is_better": False,
                "weight_group": "cost",
            },
            {
                "id": "output_price",
                "label": "Output / 1M",
                "category": "Pricing & Efficiency",
                "unit": "$",
                "higher_is_better": False,
                "weight_group": "cost",
            },
            {
                "id": "terminal_bench",
                "label": "Terminal-Bench 4.1",
                "category": "Coding & Reasoning",
                "unit": "%",
                "higher_is_better": True,
                "weight_group": "coding",
            },
        ],
        "models": [
            {
                "id": "kimi-k3.1-pro",
                "name": "Kimi K3.1 Pro",
                "provider": "Moonshot",
                "hosting": ["Ollama Cloud", "API"],
                "effort": "max",
                "values": {
                    "input_price": 2.0,
                    "output_price": 10.0,
                    "terminal_bench": 68.2,
                },
            }
        ],
    }


class FakeResponse:
    def __init__(self, payload=None, text=""):
        self._payload = payload
        self.text = text

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.headers = {}
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


class UpdatePipelineTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.path = Path(self.tempdir.name) / "models.json"
        self.write(sample_data())
        self.env = {"ARTIFICIAL_ANALYSIS_API_KEY": "test-key"}

    def tearDown(self):
        self.tempdir.cleanup()

    def write(self, data):
        self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def read(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def execute(self, aa=None, openrouter=None, ollama=None, errors=None):
        errors = errors or {}
        with (
            patch.object(updater, "fetch_artificial_analysis") as aa_fetch,
            patch.object(updater, "fetch_openrouter") as or_fetch,
            patch.object(updater, "fetch_ollama") as ollama_fetch,
        ):
            for mock, values, key in (
                (aa_fetch, aa, "aa"),
                (or_fetch, openrouter, "openrouter"),
                (ollama_fetch, ollama, "ollama"),
            ):
                if key in errors:
                    mock.side_effect = errors[key]
                else:
                    mock.return_value = values or {}
            return updater.run(
                self.path,
                environ=self.env,
                now=datetime(2026, 12, 13, 8, 0, tzinfo=timezone.utc),
            )

    def test_seed_dataset_has_seven_models_and_valid_schema(self):
        data = json.loads((ROOT / "data" / "models.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["models"]), 7)
        self.assertEqual(len(data["metrics"]), 12)
        updater.validate_dataset(data)

    def test_deepseek_1214_has_exact_sources_and_verified_seed_values(self):
        data = json.loads((ROOT / "data" / "models.json").read_text(encoding="utf-8"))
        model = next(item for item in data["models"] if item["id"] == "ds-v4.1-flash-1214")
        source = updater.MODEL_SOURCES[model["id"]]
        self.assertEqual(source["openrouter"], "deepseek/deepseek-v4.1-flash-1214")
        self.assertEqual(source["aa"], "deepseek-v4-1-flash")
        self.assertEqual(source["ollama"], "deepseek-v4.1-flash:1214-cloud")
        self.assertEqual(model["values"]["input_price"], 0.15)
        self.assertEqual(model["values"]["output_price"], 0.6)
        self.assertEqual(model["values"]["cost_per_task"], 0.97)
        self.assertEqual(model["values"]["intelligence_index"], 38)

    def test_upstream_failures_preserve_every_cached_value_and_file_bytes(self):
        before = self.path.read_bytes()
        changed = self.execute(
            errors={
                "aa": requests.Timeout("AA timeout"),
                "openrouter": requests.Timeout("OpenRouter timeout"),
                "ollama": requests.Timeout("Ollama timeout"),
            }
        )
        self.assertFalse(changed)
        self.assertEqual(self.path.read_bytes(), before)

    def test_null_upstream_values_never_erase_non_null_values(self):
        before = self.path.read_bytes()
        changed = self.execute(
            aa={
                "kimi-k3-1-pro": {
                    "input_price": None,
                    "output_price": None,
                    "terminal_bench": None,
                }
            }
        )
        self.assertFalse(changed)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.read()["models"][0]["values"]["terminal_bench"], 68.2)

    def test_numeric_range_violations_are_rejected_without_a_write(self):
        before = self.path.read_bytes()
        changed = self.execute(
            aa={"kimi-k3-1-pro": {"terminal_bench": 100.1}},
            openrouter={
                "moonshotai/kimi-k3.1-pro": {
                    "input_price": -1,
                    "output_price": float("inf"),
                }
            },
        )
        self.assertFalse(changed)
        self.assertEqual(self.path.read_bytes(), before)

    def test_noop_preserves_timestamp_and_file_bytes(self):
        before = self.path.read_bytes()
        changed = self.execute(
            openrouter={
                "moonshotai/kimi-k3.1-pro": {
                    "input_price": 2.0,
                    "output_price": 10.0,
                }
            },
            ollama={"input_price": 2.0, "output_price": 10.0},
        )
        self.assertFalse(changed)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.read()["last_updated"], "2026-12-12T08:00:00Z")

    def test_changed_value_updates_timestamp_and_writes_valid_json_atomically(self):
        changed = self.execute(
            aa={"kimi-k3-1-pro": {"terminal_bench": 70.1}},
        )
        self.assertTrue(changed)
        data = self.read()
        updater.validate_dataset(data)
        self.assertEqual(data["models"][0]["values"]["terminal_bench"], 70.1)
        self.assertEqual(data["last_updated"], "2026-12-13T08:00:00Z")
        self.assertEqual([item.name for item in self.path.parent.iterdir()], ["models.json"])

    def test_later_valid_price_source_wins(self):
        changed = self.execute(
            aa={"kimi-k3-1-pro": {"input_price": 9.0}},
            openrouter={"moonshotai/kimi-k3.1-pro": {"input_price": 8.0}},
            ollama={"input_price": 2.5},
        )
        self.assertTrue(changed)
        self.assertEqual(self.read()["models"][0]["values"]["input_price"], 2.5)

    def test_intermediate_change_that_returns_to_cached_value_is_a_noop(self):
        before = self.path.read_bytes()
        changed = self.execute(
            aa={"kimi-k3-1-pro": {"input_price": 9.0}},
            openrouter={"moonshotai/kimi-k3.1-pro": {"input_price": 2.0}},
        )
        self.assertFalse(changed)
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_cached_document_is_not_rewritten(self):
        data = sample_data()
        data["models"][0]["values"]["terminal_bench"] = 101
        self.write(data)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "between 0 and 100"):
            updater.run(self.path, environ=self.env)
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_aa_key_skips_fetch(self):
        self.env = {}
        with (
            patch.object(updater, "fetch_artificial_analysis") as aa_fetch,
            patch.object(updater, "fetch_openrouter", return_value={}),
            patch.object(updater, "fetch_ollama", return_value={}),
        ):
            self.assertFalse(updater.run(self.path, environ=self.env))
        aa_fetch.assert_not_called()

    def test_artificial_analysis_parser_and_pagination(self):
        row = {
            "slug": "kimi-k3-1-pro",
            "pricing": {"price_1m_input_tokens": 2, "price_1m_output_tokens": 10},
            "artificial_analysis_intelligence_index_cost": {
                "cost_per_task": {"total_cost": 3.68}
            },
            "evaluations": {
                "artificial_analysis_intelligence_index": 47,
                "terminalbench_v4_1": 0.682,
                "frontiercode_v2_0": 0.255,
                "critpt_v2": 0.495,
                "hle_diamond": 0.373,
                "terminalbench_science": 0.343,
                "artificial_analysis_healthcare_and_medical_index": None,
                "healthbench_professional": 0.576,
                "healthbench": None,
            },
        }
        first = FakeResponse(
            {"data": [row], "pagination": {"has_more": True}}
        )
        second = FakeResponse({"data": [], "pagination": {"has_more": False}})

        class PagedSession(FakeSession):
            def get(self, url, **kwargs):
                self.calls.append((url, kwargs))
                return first if kwargs["params"]["page"] == 1 else second

        session = PagedSession(first)
        result = updater.fetch_artificial_analysis(session, "test-key")
        values = result["kimi-k3-1-pro"]
        self.assertEqual(values["terminal_bench"], 68.2)
        self.assertEqual(values["healthbench_prof"], 57.6)
        self.assertNotIn("healthbench_adj", values)
        self.assertNotIn("aa_healthcare", values)
        self.assertEqual(len(session.calls), 2)

    def test_openrouter_price_conversion_and_sentinel_rejection(self):
        session = FakeSession(
            FakeResponse(
                {
                    "data": [
                        {
                            "id": "moonshotai/kimi-k3.1-pro",
                            "pricing": {"prompt": "0.000002", "completion": "0.00001"},
                        },
                        {
                            "id": "openrouter/auto",
                            "pricing": {"prompt": "-1", "completion": "-1"},
                        },
                    ]
                }
            )
        )
        result = updater.fetch_openrouter(session)
        self.assertEqual(
            result["moonshotai/kimi-k3.1-pro"],
            {"input_price": 2.0, "output_price": 10.0},
        )
        self.assertEqual(result["openrouter/auto"]["input_price"], -1_000_000)

    def test_ollama_parser_uses_off_peak_prices_when_available(self):
        html = """
        <main>Cloud Cost /1M tokens Peak Off-Peak
        $0.30 $0.15 input $0.006 $0.003 cached $1.20 $0.60 output Context 1M tokens</main>
        """
        result = updater.fetch_ollama(FakeSession(FakeResponse(text=html)), "test")
        self.assertEqual(result, {"input_price": 0.15, "output_price": 0.6})

    def test_ollama_page_without_cost_block_returns_no_prices(self):
        result = updater.fetch_ollama(
            FakeSession(FakeResponse(text="<main>Local model Context 1M</main>")),
            "test",
        )
        self.assertEqual(result, {})


if __name__ == "__main__":
    unittest.main()
