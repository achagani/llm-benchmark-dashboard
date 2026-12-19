#!/usr/bin/env python3
"""Conservatively refresh the static LLM benchmark dataset."""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Mapping

from bs4 import BeautifulSoup
import requests

from discovery import discover_new_models

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "models.json"
AA_BASE_URL = "https://artificialanalysis.ai/api/v2"
OPENROUTER_URL = "https://openrouter.ai/api/v1/models"

# Exact upstream identifiers are deliberate. Never infer a match from a display name.
MODEL_SOURCES = {
    "claude-fable-5.2": {
        "aa": "claude-fable-5-2",
        "openrouter": "anthropic/claude-fable-5.2",
        "ollama": None,
    },
    "gpt-6.3-astra": {
        "aa": "gpt-6-3-astra",
        "openrouter": "openai/gpt-6.3-astra",
        "ollama": None,
    },
    "claude-opus-5.5": {
        "aa": "claude-opus-5-5",
        "openrouter": "anthropic/claude-opus-5.5",
        "ollama": None,
    },
    "claude-sonnet-5.5": {
        "aa": "claude-sonnet-5-5",
        "openrouter": "anthropic/claude-sonnet-5.5",
        "ollama": None,
    },
    "kimi-k3.1-pro": {
        "aa": "kimi-k3-1-pro",
        "openrouter": "moonshotai/kimi-k3.1-pro",
        "ollama": "kimi-k3.1-pro",
    },
    "ds-v4.1-flash-1017": {
        "aa": "deepseek-v4-1-flash-1017",
        "openrouter": "deepseek/deepseek-v4.1-flash-1017",
        "ollama": "deepseek-v4.1-flash:1017-cloud",
    },
    "ds-v4.1-flash-1214": {
        "aa": "deepseek-v4-1-flash",
        "openrouter": "deepseek/deepseek-v4.1-flash-1214",
        "ollama": "deepseek-v4.1-flash:1214-cloud",
    },
}

# Metric ids priced per 1M tokens. Their canonical basis is a provider list price.
PRICE_METRICS = ("input_price", "output_price")

# Higher rank wins when two sources supply the same metric.
SOURCE_PRECEDENCE = {
    "seed": 0,
    "ollama": 1,
    "openrouter": 2,
    "artificial_analysis": 3,
}

# (path inside an Artificial Analysis model row, multiplier)
AA_FIELDS = {
    "input_price": (("pricing", "price_1m_input_tokens"), 1),
    "output_price": (("pricing", "price_1m_output_tokens"), 1),
    "cost_per_task": (
        (
            "artificial_analysis_intelligence_index_cost",
            "cost_per_task",
            "total_cost",
        ),
        1,
    ),
    "intelligence_index": (
        ("evaluations", "artificial_analysis_intelligence_index"),
        1,
    ),
    "gpqa_diamond": (("evaluations", "gpqa_diamond"), 100),
    "terminal_bench": (("evaluations", "terminalbench_v4_1"), 100),
    "frontier_code": (("evaluations", "frontiercode_v2_0"), 100),
    "critpt_v2": (("evaluations", "critpt_v2"), 100),
    "hle_diamond": (("evaluations", "hle_diamond"), 100),
    "tb_science": (("evaluations", "terminalbench_science"), 100),
    "aa_healthcare": (
        ("evaluations", "artificial_analysis_healthcare_and_medical_index"),
        1,
    ),
    "healthbench_prof": (("evaluations", "healthbench_professional"), 100),
    "healthbench_adj": (("evaluations", "healthbench"), 100),
}


def basis_for(metric_id: str) -> str:
    """Return the only basis permitted for a metric value."""
    return "list" if metric_id in PRICE_METRICS else "published"


def nested(row: Mapping[str, Any], path: tuple[str, ...]) -> Any:
    value: Any = row
    for key in path:
        if not isinstance(value, Mapping):
            return None
        value = value.get(key)
    return value


def metric_value(metric: Mapping[str, Any], value: Any) -> float | int:
    """Return a finite, in-range value or raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{metric['id']} must be numeric")
    if not math.isfinite(value):
        raise ValueError(f"{metric['id']} must be finite")
    unit = metric["unit"]
    if unit == "$" and value < 0:
        raise ValueError(f"{metric['id']} cannot be negative")
    if unit in ("%", "score") and not 0 <= value <= 100:
        raise ValueError(f"{metric['id']} must be between 0 and 100")
    if isinstance(value, int):
        return value
    return round(value, 6)


def validate_dataset(data: Any) -> None:
    """Validate the complete persisted shape, including null placeholders."""
    if not isinstance(data, dict):
        raise ValueError("dataset root must be an object")
    for key in ("last_updated", "sources", "metrics", "models"):
        if key not in data:
            raise ValueError(f"missing dataset field: {key}")
    if not isinstance(data["last_updated"], str):
        raise ValueError("last_updated must be an ISO timestamp string")
    try:
        datetime.fromisoformat(data["last_updated"].replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("last_updated must be an ISO timestamp") from exc
    if not isinstance(data["sources"], list) or not all(
        isinstance(item, str) and item.startswith("https://")
        for item in data["sources"]
    ):
        raise ValueError("sources must be a list of HTTPS URLs")
    if not isinstance(data["metrics"], list) or not data["metrics"]:
        raise ValueError("metrics must be a non-empty list")
    if not isinstance(data["models"], list) or not data["models"]:
        raise ValueError("models must be a non-empty list")

    metrics: dict[str, Mapping[str, Any]] = {}
    for item in data["metrics"]:
        if not isinstance(item, dict):
            raise ValueError("each metric must be an object")
        for key in (
            "id",
            "label",
            "category",
            "unit",
            "higher_is_better",
            "weight_group",
        ):
            if key not in item:
                raise ValueError(f"metric is missing {key}")
        if not all(
            isinstance(item[key], str) and item[key]
            for key in ("id", "label", "category", "unit", "weight_group")
        ):
            raise ValueError("metric text fields must be non-empty strings")
        if not isinstance(item["higher_is_better"], bool):
            raise ValueError("higher_is_better must be boolean")
        if item["unit"] not in ("$", "%", "score"):
            raise ValueError(f"unsupported metric unit: {item['unit']}")
        if item["id"] in metrics:
            raise ValueError(f"duplicate metric id: {item['id']}")
        metrics[item["id"]] = item

    model_ids: set[str] = set()
    for model in data["models"]:
        if not isinstance(model, dict):
            raise ValueError("each model must be an object")
        for key in ("id", "name", "provider", "hosting", "effort", "values"):
            if key not in model:
                raise ValueError(f"model is missing {key}")
        if not all(
            isinstance(model[key], str) and model[key]
            for key in ("id", "name", "provider", "effort")
        ):
            raise ValueError("model identity fields must be non-empty strings")
        if model["id"] in model_ids:
            raise ValueError(f"duplicate model id: {model['id']}")
        model_ids.add(model["id"])
        if not isinstance(model["hosting"], list) or not all(
            isinstance(item, str) and item for item in model["hosting"]
        ):
            raise ValueError(f"{model['id']} hosting must be a string list")
        discovery = model.get("discovery")
        if discovery is not None:
            if not isinstance(discovery, dict):
                raise ValueError(f"{model['id']} discovery must be an object")
            for key in (
                "family",
                "version",
                "openrouter",
                "artificial_analysis",
                "discovered_at",
            ):
                if not isinstance(discovery.get(key), str) or not discovery[key]:
                    raise ValueError(f"{model['id']} discovery.{key} must be text")
            try:
                datetime.fromisoformat(discovery["discovered_at"].replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError(f"{model['id']} discovery timestamp is invalid") from exc
        if not isinstance(model["values"], dict):
            raise ValueError(f"{model['id']} values must be an object")
        if set(model["values"]) != set(metrics):
            raise ValueError(f"{model['id']} values must match every metric exactly")
        for metric_id, value in model["values"].items():
            if value is not None:
                try:
                    metric_value(metrics[metric_id], value)
                except ValueError as exc:
                    raise ValueError(f"{model['id']}.{metric_id}: {exc}") from exc
        provenance = model.get("provenance")
        if not isinstance(provenance, dict):
            raise ValueError(f"{model['id']} provenance must be an object")
        if set(provenance) - set(metrics):
            raise ValueError(f"{model['id']} provenance refers to unknown metrics")
        for metric_id, value in model["values"].items():
            meta = provenance.get(metric_id)
            if value is None:
                if meta is not None:
                    raise ValueError(
                        f"{model['id']} provenance must be absent for null {metric_id}"
                    )
                continue
            if not isinstance(meta, dict):
                raise ValueError(
                    f"{model['id']} is missing provenance for {metric_id}"
                )
            source = meta.get("source")
            if source not in SOURCE_PRECEDENCE:
                raise ValueError(
                    f"{model['id']}.{metric_id} provenance source is invalid"
                )
            expected_basis = basis_for(metric_id)
            if meta.get("basis") != expected_basis:
                raise ValueError(
                    f"{model['id']}.{metric_id} provenance basis must be {expected_basis}"
                )
            fetched_at = meta.get("fetched_at")
            if source == "seed":
                if fetched_at is not None:
                    raise ValueError(
                        f"{model['id']}.{metric_id} seed provenance must not have fetched_at"
                    )
            else:
                if not isinstance(fetched_at, str):
                    raise ValueError(
                        f"{model['id']}.{metric_id} provenance fetched_at must be a timestamp"
                    )
                try:
                    datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
                except ValueError as exc:
                    raise ValueError(
                        f"{model['id']}.{metric_id} provenance fetched_at is invalid"
                    ) from exc
        off_peak = model.get("off_peak")
        if off_peak is not None:
            if not isinstance(off_peak, dict):
                raise ValueError(f"{model['id']} off_peak must be an object")
            if off_peak.get("source") != "ollama" or off_peak.get("basis") != "off-peak":
                raise ValueError(
                    f"{model['id']} off_peak must be Ollama off-peak pricing"
                )
            fetched_at = off_peak.get("fetched_at")
            if not isinstance(fetched_at, str):
                raise ValueError(
                    f"{model['id']} off_peak fetched_at must be a timestamp"
                )
            try:
                datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError(f"{model['id']} off_peak fetched_at is invalid") from exc
            off_values = off_peak.get("values")
            if not isinstance(off_values, dict) or not off_values:
                raise ValueError(
                    f"{model['id']} off_peak values must be a non-empty object"
                )
            if set(off_values) - set(PRICE_METRICS):
                raise ValueError(
                    f"{model['id']} off_peak values may only contain input_price and output_price"
                )
            for metric_id, value in off_values.items():
                try:
                    metric_value(metrics[metric_id], value)
                except ValueError as exc:
                    raise ValueError(
                        f"{model['id']}.off_peak.{metric_id}: {exc}"
                    ) from exc


def parse_aa_row(row: Mapping[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for metric_id, (path, multiplier) in AA_FIELDS.items():
        raw = nested(row, path)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            continue
        if not math.isfinite(raw):
            continue
        values[metric_id] = round(raw * multiplier, 6)
    return values


def fetch_artificial_analysis(
    session: requests.Session,
    api_key: str,
    base_url: str = AA_BASE_URL,
    timeout: float = 20,
) -> dict[str, dict[str, Any]]:
    """Fetch all documented Pro+ pages and key rows by exact slug."""
    url = base_url.rstrip("/") + "/language/models"
    rows_by_slug: dict[str, dict[str, Any]] = {}
    for page in range(1, 51):
        response = session.get(
            url,
            headers={"x-api-key": api_key, "Accept": "application/json"},
            params={"page": page},
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
        rows = payload.get("data")
        if not isinstance(rows, list):
            raise ValueError("Artificial Analysis response has no data list")
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("slug"), str):
                rows_by_slug[row["slug"]] = parse_aa_row(row)
        pagination = payload.get("pagination")
        if not isinstance(pagination, dict) or not isinstance(
            pagination.get("has_more"), bool
        ):
            raise ValueError("Artificial Analysis response has invalid pagination")
        if not pagination["has_more"]:
            return rows_by_slug
    raise ValueError("Artificial Analysis pagination exceeded 50 pages")


def fetch_openrouter(
    session: requests.Session,
    url: str = OPENROUTER_URL,
    timeout: float = 20,
) -> dict[str, dict[str, Any]]:
    response = session.get(
        url,
        headers={"Accept": "application/json"},
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise ValueError("OpenRouter response has no data list")
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        pricing = row.get("pricing")
        if not isinstance(pricing, dict):
            continue
        values: dict[str, Any] = {}
        for source_key, metric_id in (
            ("prompt", "input_price"),
            ("completion", "output_price"),
        ):
            raw = pricing.get(source_key)
            if isinstance(raw, bool) or raw is None:
                continue
            try:
                per_token = float(raw)
            except (TypeError, ValueError):
                continue
            if math.isfinite(per_token):
                values[metric_id] = per_token * 1_000_000
        result[row["id"]] = values
    return result


def fetch_ollama(
    session: requests.Session,
    model_slug: str,
    timeout: float = 20,
) -> dict[str, dict[str, float]]:
    """Read only the explicit cloud cost block on an exact model page.

    The first price in each row is the standard list price. A second price is
    recorded as off-peak pricing only when both input and output rows carry
    one. Return {"list": {...}} or {"list": {...}, "off_peak": {...}}.
    """
    response = session.get(
        "https://ollama.com/library/" + model_slug,
        headers={"Accept": "text/html"},
        timeout=timeout,
    )
    response.raise_for_status()
    text = BeautifulSoup(response.text, "html.parser").get_text(" ", strip=True)
    section = re.search(r"\bCost\s*/1M tokens\b(.*?)\bContext\b", text, re.DOTALL)
    if not section:
        return {}
    body = section.group(1)
    price = r"\$([0-9]+(?:\.[0-9]+)?)(?:\s+\$([0-9]+(?:\.[0-9]+)?))?"
    input_match = re.search(price + r"\s+input\b", body, re.DOTALL)
    if not input_match:
        return {}
    cached = re.search(r"\bcached\b", body)
    tail = body[cached.end():] if cached else body[input_match.end():]
    output_match = re.search(price + r"\s+output\b", tail, re.DOTALL)
    if not output_match:
        return {}
    result: dict[str, dict[str, float]] = {
        "list": {
            "input_price": float(input_match.group(1)),
            "output_price": float(output_match.group(1)),
        }
    }
    if input_match.group(2) is not None and output_match.group(2) is not None:
        result["off_peak"] = {
            "input_price": float(input_match.group(2)),
            "output_price": float(output_match.group(2)),
        }
    return result


def apply_values(
    data: dict[str, Any],
    model: dict[str, Any],
    incoming: Mapping[str, Any],
    source: str,
    fetched_at: str,
) -> list[str]:
    """Coalesce each metric from the highest-priority source that supplies it."""
    metrics = {item["id"]: item for item in data["metrics"]}
    provenance = model.setdefault("provenance", {})
    changed: list[str] = []
    new_rank = SOURCE_PRECEDENCE[source]
    for metric_id, value in incoming.items():
        if metric_id not in metrics or value is None:
            continue
        try:
            valid = metric_value(metrics[metric_id], value)
        except ValueError as exc:
            print(f"warning: reject {model['id']}.{metric_id}: {exc}", file=sys.stderr)
            continue
        basis = basis_for(metric_id)
        current = model["values"].get(metric_id)
        current_meta = provenance.get(metric_id)
        if current is None or current_meta is None:
            model["values"][metric_id] = valid
            provenance[metric_id] = {
                "source": source,
                "basis": basis,
                "fetched_at": fetched_at,
            }
            changed.append(f"{model['id']}.{metric_id}")
            continue
        current_rank = SOURCE_PRECEDENCE[current_meta["source"]]
        if new_rank < current_rank:
            continue
        same_source = current_meta["source"] == source
        same_basis = current_meta["basis"] == basis
        if new_rank == current_rank and not (same_source and same_basis):
            # Equal precedence never lets a different source or basis overwrite.
            continue
        if new_rank == current_rank and valid == current:
            # True no-op: leave fetched_at untouched so the file stays byte-stable.
            continue
        model["values"][metric_id] = valid
        provenance[metric_id] = {
            "source": source,
            "basis": basis,
            "fetched_at": fetched_at,
        }
        changed.append(f"{model['id']}.{metric_id}")
    return changed


def apply_off_peak(
    data: dict[str, Any],
    model: dict[str, Any],
    prices: Mapping[str, Any],
    fetched_at: str,
) -> list[str]:
    """Store Ollama off-peak prices separately; never touch list values."""
    metrics = {item["id"]: item for item in data["metrics"]}
    values: dict[str, Any] = {}
    for metric_id in PRICE_METRICS:
        value = prices.get(metric_id)
        if value is None:
            continue
        try:
            values[metric_id] = metric_value(metrics[metric_id], value)
        except ValueError as exc:
            print(
                f"warning: reject {model['id']}.off_peak.{metric_id}: {exc}",
                file=sys.stderr,
            )
            return []
    if not values:
        return []
    current = model.get("off_peak")
    if (
        isinstance(current, dict)
        and current.get("source") == "ollama"
        and current.get("basis") == "off-peak"
        and current.get("values") == values
    ):
        return []
    model["off_peak"] = {
        "source": "ollama",
        "basis": "off-peak",
        "fetched_at": fetched_at,
        "values": values,
    }
    if not isinstance(current, dict):
        return [f"{model['id']}.off_peak"]
    old_values = current.get("values") or {}
    changed = [
        f"{model['id']}.off_peak.{metric_id}"
        for metric_id in values
        if old_values.get(metric_id) != values[metric_id]
    ]
    return changed or [f"{model['id']}.off_peak"]


def atomic_write(path: Path, data: Mapping[str, Any]) -> None:
    """Write beside the target, fsync, then replace without a partial JSON state."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode if path.exists() else 0o100644
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            temporary = handle.name
            json.dump(data, handle, indent=2, ensure_ascii=False, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            os.unlink(temporary)


def utc_timestamp(value: datetime | None = None) -> str:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must include a timezone")
    return current.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def run(
    data_path: Path = DATA_PATH,
    session: requests.Session | None = None,
    environ: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> bool:
    """Refresh the file. Return True only when model or metric data changed."""
    env = os.environ if environ is None else environ
    path = Path(data_path)
    with path.open(encoding="utf-8") as handle:
        original = json.load(handle)
    validate_dataset(original)
    data = deepcopy(original)
    http = session or requests.Session()
    http.headers.update({"User-Agent": "llm-benchmark-dashboard/1.0"})
    try:
        timeout = float(env.get("HTTP_TIMEOUT_SECONDS", "20"))
    except ValueError:
        raise ValueError("HTTP_TIMEOUT_SECONDS must be numeric")

    try:
        openrouter = fetch_openrouter(
            http,
            env.get("OPENROUTER_URL", OPENROUTER_URL),
            timeout,
        )
    except (requests.RequestException, ValueError) as exc:
        print(f"warning: OpenRouter unavailable: {exc}", file=sys.stderr)
        openrouter = {}

    api_key = env.get("ARTIFICIAL_ANALYSIS_API_KEY", "").strip()
    if api_key:
        try:
            artificial_analysis = fetch_artificial_analysis(
                http,
                api_key,
                env.get("ARTIFICIAL_ANALYSIS_BASE_URL", AA_BASE_URL),
                timeout,
            )
        except (requests.RequestException, ValueError) as exc:
            print(f"warning: Artificial Analysis unavailable: {exc}", file=sys.stderr)
            artificial_analysis = {}
    else:
        print("Artificial Analysis skipped: ARTIFICIAL_ANALYSIS_API_KEY is not set")
        artificial_analysis = {}

    current_time = now or datetime.now(timezone.utc)
    fetched_at = utc_timestamp(current_time)
    additions = discover_new_models(
        data,
        openrouter,
        artificial_analysis,
        MODEL_SOURCES,
        current_time,
    )
    if additions:
        data["models"].extend(additions)
        print("Discovered new models: " + ", ".join(model["id"] for model in additions))

    changed: list[str] = []
    for model in data["models"]:
        source = MODEL_SOURCES.get(model["id"])
        discovery = model.get("discovery")
        if source is None and discovery:
            source = {
                "aa": discovery["artificial_analysis"],
                "openrouter": discovery["openrouter"],
                "ollama": None,
            }
        if source is None:
            print(f"warning: no source mapping for {model['id']}", file=sys.stderr)
            continue
        changed.extend(
            apply_values(
                data,
                model,
                artificial_analysis.get(source["aa"], {}),
                "artificial_analysis",
                fetched_at,
            )
        )
        changed.extend(
            apply_values(
                data,
                model,
                openrouter.get(source["openrouter"], {}),
                "openrouter",
                fetched_at,
            )
        )
        if source["ollama"]:
            try:
                ollama = fetch_ollama(http, source["ollama"], timeout)
            except (requests.RequestException, ValueError) as exc:
                print(
                    f"warning: Ollama unavailable for {model['id']}: {exc}",
                    file=sys.stderr,
                )
            else:
                changed.extend(
                    apply_values(
                        data, model, ollama.get("list", {}), "ollama", fetched_at
                    )
                )
                changed.extend(
                    apply_off_peak(
                        data, model, ollama.get("off_peak", {}), fetched_at
                    )
                )

    original_models = {model["id"]: model for model in original["models"]}
    net_changes: list[str] = []
    for model in data["models"]:
        original_model = original_models.get(model["id"])
        if original_model is None:
            net_changes.append(f"model:{model['id']}")
            continue
        original_provenance = original_model.get("provenance", {})
        for metric_id, value in model["values"].items():
            label = f"{model['id']}.{metric_id}"
            if value != original_model["values"][metric_id]:
                net_changes.append(label)
            elif model["provenance"].get(metric_id) != original_provenance.get(metric_id):
                net_changes.append(f"{label}.provenance")
        if model.get("off_peak") != original_model.get("off_peak"):
            net_changes.append(f"{model['id']}.off_peak")
    if not net_changes:
        print("No model or metric values changed; dataset left untouched")
        return False
    data["last_updated"] = fetched_at
    validate_dataset(data)
    atomic_write(path, data)
    print(f"Updated {len(net_changes)} model/metric changes: {', '.join(net_changes)}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA_PATH)
    args = parser.parse_args()
    try:
        run(args.data)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
