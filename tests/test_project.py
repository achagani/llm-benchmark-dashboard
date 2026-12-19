import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ProjectTests(unittest.TestCase):
    def test_seed_schema_and_seven_models(self):
        data = json.loads((ROOT / "data/models.json").read_text())
        self.assertEqual(7, len(data["models"]))
        self.assertEqual(13, len(data["metrics"]))
        metric_ids = {metric["id"] for metric in data["metrics"]}
        for model in data["models"]:
            self.assertEqual(metric_ids, set(model["values"]))
            self.assertTrue(model["hosting"])

    def test_authored_css_has_no_raw_hex_colours(self):
        css = (ROOT / "assets/dashboard.css").read_text()
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", css))

    def test_generated_page_uses_shared_kit_and_light_theme(self):
        html = (ROOT / "index.html").read_text()
        self.assertIn('<html lang="en" class="light">', html)
        self.assertIn("--heatmap-best-bg:", html)
        self.assertIn('id="embedded-data"', html)
        self.assertIn('id="benchmark-table"', html)

    def test_embedded_data_matches_public_dataset(self):
        html = (ROOT / "index.html").read_text()
        match = re.search(
            r'<script id="embedded-data" type="application/json">(.*?)</script>',
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        embedded = json.loads(match.group(1))
        public = json.loads((ROOT / "data/models.json").read_text())
        self.assertEqual(public, embedded)

    def test_daily_and_pages_workflows_exist(self):
        daily = (ROOT / ".github/workflows/daily-update.yml").read_text()
        pages = (ROOT / ".github/workflows/deploy-pages.yml").read_text()
        self.assertIn("0 8 * * *", daily)
        self.assertIn("workflow_dispatch", daily)
        self.assertIn("actions/deploy-pages", pages)


if __name__ == "__main__":
    unittest.main()
