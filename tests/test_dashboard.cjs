const test = require("node:test");
const assert = require("node:assert/strict");
const {
  normalize,
  weightedFit,
  formatValue,
  csvCell,
  parseHex,
  heatColour,
  coverageSummary,
  coverageText,
  sourceLabel,
  provenanceLabel,
} = require("../assets/app.js");

const metrics = [
  { id: "price", weight_group: "cost", higher_is_better: false, unit: "$" },
  { id: "code", weight_group: "coding", higher_is_better: true, unit: "%" },
];
const models = [
  { id: "a", values: { price: 1, code: 20 } },
  { id: "b", values: { price: 2, code: 80 } },
  { id: "c", values: { price: 3, code: null } },
];

test("normalization uses visible min, midpoint, and max", () => {
  assert.equal(normalize(1, [1, 2, 3], true), 0);
  assert.equal(normalize(2, [1, 2, 3], true), 0.5);
  assert.equal(normalize(3, [1, 2, 3], true), 1);
  assert.equal(normalize(2, [2, 4], true), 0);
});

test("lower-is-better inversion makes the lowest price best", () => {
  assert.equal(normalize(1, [1, 2, 3], false), 1);
  assert.equal(normalize(3, [1, 2, 3], false), 0);
});

test("equal and missing values have explicit neutral states", () => {
  assert.equal(normalize(4, [4, 4], true), 0.5);
  assert.equal(normalize(null, [1, 2], true), null);
  assert.equal(normalize(1, [], true), null);
});

test("fit redistributes weight when a model lacks a group", () => {
  const weights = { cost: 50, coding: 50, reasoning: 0, medical: 0 };
  const a = weightedFit(models[0], models, metrics, weights);
  const b = weightedFit(models[1], models, metrics, weights);
  const c = weightedFit(models[2], models, metrics, weights);
  assert.equal(a, 50);
  assert.equal(b, 75);
  assert.equal(c, 0);
});

test("zero total priority produces no fit score", () => {
  const weights = { cost: 0, coding: 0, reasoning: 0, medical: 0 };
  assert.equal(weightedFit(models[0], models, metrics, weights), null);
});

test("formatting and CSV escaping preserve units and commas", () => {
  assert.equal(formatValue({ unit: "$" }, 0.3), "$0.30");
  assert.equal(formatValue({ unit: "%" }, 65.8), "65.8%");
  assert.equal(formatValue({ unit: "score" }, null), "—");
  assert.equal(csvCell('A, "quoted" model'), '"A, ""quoted"" model"');
});

test("heatmap interpolation hits all three stops", () => {
  const palette = {
    worstBg: parseHex("#fecaca"),
    midBg: parseHex("#fef08a"),
    bestBg: parseHex("#bbf7d0"),
  };
  assert.equal(heatColour(0, palette), "rgb(254, 202, 202)");
  assert.equal(heatColour(0.5, palette), "rgb(254, 240, 138)");
  assert.equal(heatColour(1, palette), "rgb(187, 247, 208)");
});

test("coverage summary counts published values and provenance sources", () => {
  const rows = [
    { id: "a", values: { price: 1 }, provenance: { price: { source: "openrouter" } } },
    { id: "b", values: { price: null }, provenance: {} },
    { id: "c", values: { price: 2 }, provenance: { price: { source: "seed" } } },
    { id: "d", values: { price: 3 }, provenance: { price: { source: "seed" } } },
  ];
  assert.deepEqual(coverageSummary(rows, "price"), {
    published: 3,
    total: 4,
    missing: 1,
    sources: { openrouter: 1, seed: 2 },
  });
  assert.equal(coverageText(rows, "price"), "Coverage · 3/4 published · Seed 2, OpenRouter 1");
});

test("values without provenance count as local coverage", () => {
  const rows = [{ id: "custom", values: { price: 1 } }];
  assert.deepEqual(coverageSummary(rows, "price").sources, { local: 1 });
});

test("source labels and provenance labels stay readable", () => {
  assert.equal(sourceLabel("artificial_analysis"), "Artificial Analysis");
  assert.equal(sourceLabel("openrouter"), "OpenRouter");
  assert.equal(sourceLabel(undefined), "Unknown");
  assert.equal(
    provenanceLabel({ source: "openrouter", basis: "list", fetched_at: "2026-12-19T00:34:27Z" }),
    "Source: OpenRouter, list, 2026-12-19",
  );
  assert.equal(provenanceLabel({ source: "seed", basis: "published", fetched_at: null }), "Source: Seed, published");
  assert.equal(provenanceLabel(undefined), "");
});
