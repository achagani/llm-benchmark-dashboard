#!/usr/bin/env python3
"""Synchronize the generated page's offline fallback with data/models.json."""

from __future__ import annotations

import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "index.html"
DATA = ROOT / "data" / "models.json"
PATTERN = re.compile(
    r'(<script id="embedded-data" type="application/json">).*?(</script>)',
    re.DOTALL,
)


def main() -> None:
    html = INDEX.read_text(encoding="utf-8")
    data = json.loads(DATA.read_text(encoding="utf-8"))
    embedded = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    updated, count = PATTERN.subn(
        lambda match: match.group(1) + embedded + match.group(2), html, count=1
    )
    if count != 1:
        raise SystemExit("embedded-data script block not found exactly once")
    if updated == html:
        print("Embedded data already current")
        return
    INDEX.write_text(updated, encoding="utf-8")
    print("Embedded data synchronized")


if __name__ == "__main__":
    main()
