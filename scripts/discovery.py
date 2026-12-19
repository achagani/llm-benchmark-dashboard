"""Conservative same-family model discovery for the benchmark dashboard."""

from __future__ import annotations

from datetime import datetime
import math
import re
from typing import Any, Mapping


FAMILY_RULES = (
    {
        "family": "claude-fable",
        "provider": "Anthropic",
        "pattern": re.compile(r"^anthropic/claude-fable-(?P<major>\d+)\.(?P<minor>\d+)$"),
        "name": "Claude Fable",
    },
    {
        "family": "claude-opus",
        "provider": "Anthropic",
        "pattern": re.compile(r"^anthropic/claude-opus-(?P<major>\d+)\.(?P<minor>\d+)$"),
        "name": "Claude Opus",
    },
    {
        "family": "claude-sonnet",
        "provider": "Anthropic",
        "pattern": re.compile(r"^anthropic/claude-sonnet-(?P<major>\d+)\.(?P<minor>\d+)$"),
        "name": "Claude Sonnet",
    },
    {
        "family": "gpt-astra",
        "provider": "OpenAI",
        "pattern": re.compile(r"^openai/gpt-(?P<major>\d+)\.(?P<minor>\d+)-astra$"),
        "name": "GPT-{version} Astra",
    },
    {
        "family": "kimi-pro",
        "provider": "Moonshot",
        "pattern": re.compile(r"^moonshotai/kimi-k(?P<major>\d+)\.(?P<minor>\d+)-pro$"),
        "name": "Kimi K{version} Pro",
    },
    {
        "family": "deepseek-flash",
        "provider": "DeepSeek",
        "pattern": re.compile(
            r"^deepseek/deepseek-v(?P<major>\d+)\.(?P<minor>\d+)-flash"
            r"(?:-(?P<revision>\d{4}))?$"
        ),
        "name": "DS V{version} Flash",
    },
)

BENCHMARK_METRICS = {
    "intelligence_index",
    "terminal_bench",
    "frontier_code",
    "gpqa_diamond",
    "critpt_v2",
    "hle_diamond",
    "tb_science",
    "aa_healthcare",
    "healthbench_prof",
    "healthbench_adj",
}


def source_slug(openrouter_id: str) -> str:
    """Return the exact normalized slug used for local and AA lookup."""
    return openrouter_id.split("/", 1)[1].lower().replace(".", "-")


def version_key(match: re.Match[str]) -> tuple[int, int, int]:
    groups = match.groupdict()
    return (
        int(groups["major"]),
        int(groups["minor"]),
        int(groups.get("revision") or 0),
    )


def version_text(key: tuple[int, int, int]) -> str:
    return f"{key[0]}.{key[1]}" + (f".{key[2]}" if key[2] else "")


def match_family(openrouter_id: str) -> tuple[Mapping[str, Any], re.Match[str]] | None:
    for rule in FAMILY_RULES:
        match = rule["pattern"].fullmatch(openrouter_id)
        if match:
            return rule, match
    return None


def valid_prices(values: Mapping[str, Any]) -> bool:
    prices = [values.get("input_price"), values.get("output_price")]
    return all(
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and value >= 0
        for value in prices
    )


def has_valid_benchmark(values: Mapping[str, Any]) -> bool:
    return any(
        metric in BENCHMARK_METRICS
        and not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and 0 <= value <= 100
        for metric, value in values.items()
    )


def current_versions(
    models: list[Mapping[str, Any]], model_sources: Mapping[str, Mapping[str, Any]]
) -> dict[str, tuple[int, int, int]]:
    current: dict[str, tuple[int, int, int]] = {}
    for model in models:
        source = model_sources.get(model.get("id"), {})
        openrouter_id = source.get("openrouter")
        if not openrouter_id:
            openrouter_id = model.get("discovery", {}).get("openrouter")
        if not openrouter_id:
            continue
        matched = match_family(openrouter_id)
        if not matched:
            continue
        rule, match = matched
        key = version_key(match)
        current[rule["family"]] = max(current.get(rule["family"], (0, 0, 0)), key)
    return current


def discover_new_models(
    data: Mapping[str, Any],
    openrouter: Mapping[str, Mapping[str, Any]],
    artificial_analysis: Mapping[str, Mapping[str, Any]],
    model_sources: Mapping[str, Mapping[str, Any]],
    discovered_at: datetime,
) -> list[dict[str, Any]]:
    """Return only the newest valid, previously unknown version in each family.

    Discovery never removes or replaces an existing model. An exact OpenRouter
    pattern supplies both prices. An exact normalized Artificial Analysis slug
    must supply at least one valid benchmark. Otherwise no model is returned.
    """
    current = current_versions(list(data["models"]), model_sources)
    selected: dict[str, tuple[tuple[int, int, int], str, Mapping[str, Any], re.Match[str]]] = {}
    for openrouter_id, prices in openrouter.items():
        matched = match_family(openrouter_id)
        if not matched:
            continue
        rule, match = matched
        key = version_key(match)
        if key <= current.get(rule["family"], (0, 0, 0)):
            continue
        if not valid_prices(prices):
            continue
        aa_slug = source_slug(openrouter_id)
        benchmarks = artificial_analysis.get(aa_slug, {})
        if not has_valid_benchmark(benchmarks):
            continue
        previous = selected.get(rule["family"])
        if previous is None or key > previous[0]:
            selected[rule["family"]] = (key, openrouter_id, rule, match)

    additions: list[dict[str, Any]] = []
    for family in sorted(selected):
        key, openrouter_id, rule, _match = selected[family]
        version = version_text(key)
        display_version = f"{key[0]}.{key[1]}"
        if rule["name"].startswith("Claude"):
            name = f"{rule['name']} {display_version}"
        else:
            name = rule["name"].format(version=display_version)
        if key[2]:
            name = f"{name} {key[2]:04d}"
        slug = openrouter_id.split("/", 1)[1].lower()
        additions.append(
            {
                "id": slug,
                "name": name,
                "provider": rule["provider"],
                "hosting": ["API"],
                "effort": "max",
                "values": {metric["id"]: None for metric in data["metrics"]},
                "provenance": {},
                "discovery": {
                    "family": family,
                    "version": version,
                    "openrouter": openrouter_id,
                    "artificial_analysis": source_slug(openrouter_id),
                    "discovered_at": discovered_at.isoformat(timespec="seconds").replace(
                        "+00:00", "Z"
                    ),
                },
            }
        )
    return additions
