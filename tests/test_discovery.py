from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import discovery  # noqa: E402
import update_benchmarks as updater  # noqa: E402

NOW = datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc)


def seed_data() -> dict:
    return json.loads((ROOT / "data" / "models.json").read_text(encoding="utf-8"))


def prices(input_price=0.2, output_price=0.8) -> dict:
    return {"input_price": input_price, "output_price": output_price}


def benchmarks() -> dict:
    return {"terminal_bench": 55.5}


def discover(data, openrouter, artificial_analysis) -> list[dict]:
    return discovery.discover_new_models(
        data,
        openrouter,
        artificial_analysis,
        updater.MODEL_SOURCES,
        NOW,
    )


class DiscoveryTests(unittest.TestCase):
    def test_new_deepseek_release_has_exact_sources_and_null_placeholders(self):
        data = seed_data()
        additions = discover(
            data,
            {"deepseek/deepseek-v4.2-flash": prices()},
            {"deepseek-v4-2-flash": benchmarks()},
        )
        self.assertEqual(len(additions), 1)
        model = additions[0]
        self.assertEqual(model["id"], "deepseek-v4.2-flash")
        self.assertEqual(model["name"], "DS V4.2 Flash")
        self.assertEqual(model["provider"], "DeepSeek")
        self.assertEqual(model["hosting"], ["API"])
        self.assertEqual(model["discovery"]["family"], "deepseek-flash")
        self.assertEqual(
            model["discovery"]["openrouter"], "deepseek/deepseek-v4.2-flash"
        )
        self.assertEqual(
            model["discovery"]["artificial_analysis"], "deepseek-v4-2-flash"
        )
        self.assertEqual(set(model["values"]), {item["id"] for item in data["metrics"]})
        self.assertIsNone(model["values"]["healthbench_prof"])
        self.assertEqual(model["provenance"], {})
        self.assertIn("gpqa_diamond", model["values"])
        updater.validate_dataset({**data, "models": [*data["models"], model]})

    def test_gpqa_diamond_alone_is_valid_benchmark_evidence(self):
        additions = discover(
            seed_data(),
            {"deepseek/deepseek-v4.2-flash": prices()},
            {"deepseek-v4-2-flash": {"gpqa_diamond": 71.2}},
        )
        self.assertEqual([item["id"] for item in additions], ["deepseek-v4.2-flash"])

    def test_missing_benchmark_evidence_blocks_discovery(self):
        before = seed_data()
        additions = discover(
            before,
            {"deepseek/deepseek-v4.2-flash": prices()},
            {},
        )
        self.assertEqual(additions, [])

    def test_benchmark_slug_must_match_exactly(self):
        additions = discover(
            seed_data(),
            {"deepseek/deepseek-v4.2-flash": prices()},
            {"some-other-model": benchmarks()},
        )
        self.assertEqual(additions, [])

    def test_invalid_or_missing_prices_block_discovery(self):
        for bad in (
            {"input_price": -0.1, "output_price": 0.8},
            {"input_price": None, "output_price": 0.8},
            {"input_price": 0.2, "output_price": float("nan")},
            {"input_price": 0.2},
        ):
            with self.subTest(bad=bad):
                additions = discover(
                    seed_data(),
                    {"deepseek/deepseek-v4.2-flash": bad},
                    {"deepseek-v4-2-flash": benchmarks()},
                )
                self.assertEqual(additions, [])

    def test_older_same_and_unsupported_variants_are_ignored(self):
        ids = [
            "deepseek/deepseek-v4.1-flash-1016",
            "deepseek/deepseek-v4.1-flash-1017",
            "deepseek/deepseek-v5.0",
            "deepseek/deepseek-v5.0-flash:free",
            "openai/gpt-9.9",
        ]
        openrouter = {model_id: prices() for model_id in ids}
        artificial_analysis = {
            discovery.source_slug(model_id): benchmarks() for model_id in ids
        }
        self.assertEqual(discover(seed_data(), openrouter, artificial_analysis), [])

    def test_only_newest_candidate_per_family_is_added(self):
        ids = [
            "deepseek/deepseek-v4.2-flash",
            "deepseek/deepseek-v4.3-flash",
        ]
        additions = discover(
            seed_data(),
            {model_id: prices() for model_id in ids},
            {discovery.source_slug(model_id): benchmarks() for model_id in ids},
        )
        self.assertEqual([model["id"] for model in additions], ["deepseek-v4.3-flash"])

    def test_invalid_discovery_metadata_fails_schema_validation(self):
        data = seed_data()
        model = discover(
            data,
            {"deepseek/deepseek-v4.2-flash": prices()},
            {"deepseek-v4-2-flash": benchmarks()},
        )[0]
        del model["discovery"]["openrouter"]
        data["models"].append(model)
        with self.assertRaisesRegex(ValueError, "discovery.openrouter"):
            updater.validate_dataset(data)

    def test_scratch_run_adds_model_then_second_run_is_byte_stable(self):
        with tempfile.TemporaryDirectory() as tempdir:
            path = Path(tempdir) / "models.json"
            path.write_text(json.dumps(seed_data(), indent=2) + "\n", encoding="utf-8")
            openrouter = {"deepseek/deepseek-v4.2-flash": prices()}
            artificial_analysis = {"deepseek-v4-2-flash": benchmarks()}
            with (
                patch.object(updater, "fetch_openrouter", return_value=openrouter),
                patch.object(
                    updater, "fetch_artificial_analysis", return_value=artificial_analysis
                ),
                patch.object(updater, "fetch_ollama", return_value={}),
            ):
                changed = updater.run(
                    path,
                    environ={"ARTIFICIAL_ANALYSIS_API_KEY": "test-key"},
                    now=NOW,
                )
                self.assertTrue(changed)
                written = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(len(written["models"]), 8)
                added = written["models"][-1]
                self.assertEqual(added["id"], "deepseek-v4.2-flash")
                self.assertEqual(added["values"]["input_price"], 0.2)
                self.assertEqual(added["values"]["output_price"], 0.8)
                self.assertEqual(added["values"]["terminal_bench"], 55.5)
                self.assertEqual(
                    added["provenance"]["input_price"]["source"], "openrouter"
                )
                self.assertEqual(
                    added["provenance"]["terminal_bench"]["source"],
                    "artificial_analysis",
                )
                self.assertEqual(written["last_updated"], "2026-12-15T08:00:00Z")
                updater.validate_dataset(written)
                before = path.read_bytes()
                changed_again = updater.run(
                    path,
                    environ={"ARTIFICIAL_ANALYSIS_API_KEY": "test-key"},
                    now=NOW,
                )
                self.assertFalse(changed_again)
                self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
