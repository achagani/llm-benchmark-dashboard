// Render and verify index.html in an existing leased headed-Chrome tab.
// Usage: HEADED_CDP=http://127.0.0.1:<port> node tests/verify_dashboard.mjs <targetId> <index.html> <output-dir>
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const [targetId, file, outputDir] = process.argv.slice(2);
if (!targetId || !file || !outputDir) throw new Error("targetId, index.html, and output-dir are required");
const base = process.env.HEADED_CDP;
if (!base) throw new Error("HEADED_CDP must come from the native browser status result");
mkdirSync(outputDir, { recursive: true });

async function http(path, options) {
  const response = await fetch(base + path, options);
  const text = await response.text();
  try { return JSON.parse(text); } catch { return text; }
}
const target = (await http("/json/list")).find((item) => item.id === targetId);
if (!target) throw new Error("The leased target is not present in CDP");
const ws = new WebSocket(target.webSocketDebuggerUrl);
let sequence = 0;
const pending = new Map();
const exceptions = [];
ws.addEventListener("message", (event) => {
  const message = JSON.parse(event.data);
  if (message.method === "Runtime.exceptionThrown") exceptions.push(message.params.exceptionDetails.text);
  if (message.id && pending.has(message.id)) {
    const { resolve: done, reject } = pending.get(message.id);
    pending.delete(message.id);
    message.error ? reject(new Error(JSON.stringify(message.error))) : done(message.result);
  }
});
function send(method, params = {}) {
  return new Promise((done, reject) => {
    const id = ++sequence;
    pending.set(id, { resolve: done, reject });
    ws.send(JSON.stringify({ id, method, params }));
    setTimeout(() => {
      if (pending.has(id)) {
        pending.delete(id);
        reject(new Error(`${method} timed out`));
      }
    }, 30000);
  });
}
await new Promise((resolveOpen) => ws.addEventListener("open", resolveOpen, { once: true }));
await send("Page.enable");
await send("Runtime.enable");

async function evaluate(expression) {
  const response = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (response.exceptionDetails) throw new Error(response.exceptionDetails.text);
  return response.result.value;
}
async function waitFor(expression, timeoutMs = 10000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    if (await evaluate(expression)) return;
    await new Promise((resolveWait) => setTimeout(resolveWait, 100));
  }
  throw new Error(`Timed out waiting for: ${expression}`);
}
async function viewport(width, height = 900) {
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
  await new Promise((resolveWait) => setTimeout(resolveWait, 120));
  const actual = await evaluate("innerWidth");
  if (actual !== width) throw new Error(`Viewport override failed: wanted ${width}, got ${actual}`);
}
async function screenshot(name) {
  const height = await evaluate("document.documentElement.scrollHeight");
  const width = await evaluate("innerWidth");
  const shot = await send("Page.captureScreenshot", {
    format: "png",
    captureBeyondViewport: true,
    clip: { x: 0, y: 0, width, height, scale: 1 },
  });
  writeFileSync(resolve(outputDir, name), Buffer.from(shot.data, "base64"));
}

await viewport(1280);
await send("Page.navigate", { url: "about:blank" });
await new Promise((resolveWait) => setTimeout(resolveWait, 100));
const { frameTree } = await send("Page.getFrameTree");
await send("Page.setDocumentContent", { frameId: frameTree.frame.id, html: readFileSync(file, "utf8") });
await waitFor(`!document.getElementById('table-section')?.hidden && document.querySelectorAll('#benchmark-table thead th').length === 8`);

const report = { targetId, viewports: [], interactions: {}, exceptions };
for (const width of [1280, 390, 360]) {
  await viewport(width);
  const measurement = await evaluate(`(() => {
    const root = document.documentElement;
    const offenders = [...document.querySelectorAll('body *')].filter((el) => {
      if (el.closest('.table-scroll') || el.closest('dialog:not([open])')) return false;
      const r = el.getBoundingClientRect();
      return r.width && (r.right > innerWidth + 1 || r.left < -1);
    }).map((el) => ({ tag: el.tagName, id: el.id, class: el.className, right: el.getBoundingClientRect().right }));
    const scroller = document.querySelector('.table-scroll');
    return {
      title: document.title,
      readyState: document.readyState,
      hasRoot: !!document.getElementById('benchmark-table'),
      bodyLength: root.outerHTML.length,
      vw: innerWidth,
      clientW: root.clientWidth,
      scrollW: root.scrollWidth,
      overflow: root.scrollWidth - root.clientWidth,
      offenders,
      modelColumns: document.querySelectorAll('#benchmark-table thead th').length - 1,
      metricRows: document.querySelectorAll('#benchmark-table tbody:not(:first-of-type) tr:not(.section-row):not(.coverage-row)').length,
      coverageRows: document.querySelectorAll('#benchmark-table tr.coverage-row').length,
      tableWidth: document.getElementById('benchmark-table').getBoundingClientRect().width,
      tableScroller: { clientW: scroller.clientWidth, scrollW: scroller.scrollWidth },
    };
  })()`);
  if (!measurement.hasRoot || measurement.title !== "LLM Benchmark Atlas") throw new Error("Render identity gate failed");
  if (measurement.overflow !== 0) throw new Error(`Page overflow at ${width}: ${JSON.stringify(measurement)}`);
  if (width === 1280 && (measurement.metricRows !== 13 || measurement.coverageRows !== 13)) {
    throw new Error(`Metric or coverage row count gate failed: ${JSON.stringify(measurement)}`);
  }
  if (width === 1280 && (measurement.modelColumns !== 7 || measurement.tableScroller.scrollW > measurement.tableScroller.clientW + 1)) {
    throw new Error(`Desktop table gate failed: ${JSON.stringify(measurement)}`);
  }
  report.viewports.push(measurement);
  if (width === 1280) await screenshot("desktop-1280.png");
  if (width === 390) await screenshot("phone-390.png");
}

await viewport(1280);
report.interactions.initial = await evaluate(`(() => {
  const row = [...document.querySelectorAll('#benchmark-table tr')].find((r) => r.textContent.includes('Input / 1M'));
  const empty = [...document.querySelectorAll('.empty-cell')];
  return { columns: document.querySelectorAll('#benchmark-table thead th').length - 1,
    cells: row.querySelectorAll('td').length,
    best: row.querySelector('[data-rank="best"]')?.textContent,
    worstCount: row.querySelectorAll('[data-rank="worst"]').length,
    nullCells: empty.length,
    nullLabels: [...new Set(empty.map((el) => el.textContent.trim()))],
    coverageRows: document.querySelectorAll('#benchmark-table tr.coverage-row').length,
    firstCoverage: row.nextElementSibling?.textContent,
    priceTitle: row.querySelector('td')?.title };
})()`);
if (report.interactions.initial.coverageRows !== 13) throw new Error("Coverage row missing for a metric");
if (!report.interactions.initial.nullLabels.every((label) => label === "Not published")) {
  throw new Error(`Null cells are not labelled Not published: ${JSON.stringify(report.interactions.initial.nullLabels)}`);
}
if (!report.interactions.initial.firstCoverage?.includes("published")) throw new Error("Coverage row has no coverage text");
if (!report.interactions.initial.priceTitle?.includes("Source:")) throw new Error("Price cell has no provenance tooltip");
report.interactions.contrast = await evaluate(`(() => {
  const lum = (rgb) => { const c = rgb.match(/[\\d.]+/g).slice(0, 3).map((v) => {
    const x = Number(v) / 255; return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
  }); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
  const ratios = [...document.querySelectorAll('.heat-cell:not(.empty-cell)')].map((el) => {
    const a = lum(getComputedStyle(el).color), b = lum(getComputedStyle(el).backgroundColor);
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  });
  return { cells: ratios.length, minimum: Math.min(...ratios) };
})()`);
if (report.interactions.contrast.minimum < 4.5) throw new Error(`Heatmap contrast failed: ${report.interactions.contrast.minimum}`);
await evaluate(`document.querySelector('[data-filter="ollama"]').click()`);
report.interactions.ollama = await evaluate(`(() => {
  const row = [...document.querySelectorAll('#benchmark-table tr')].find((r) => r.textContent.includes('Input / 1M'));
  const embedded = JSON.parse(document.getElementById('embedded-data').textContent);
  return { columns: document.querySelectorAll('#benchmark-table thead th').length - 1,
    expected: embedded.models.filter((model) => model.hosting.includes('Ollama Cloud')).length,
    names: [...document.querySelectorAll('#benchmark-table .model-edit')].map((el) => el.textContent),
    best: row.querySelector('[data-rank="best"]')?.textContent,
    worst: row.querySelector('[data-rank="worst"]')?.textContent,
    colors: [...row.querySelectorAll('td')].map((el) => getComputedStyle(el).backgroundColor) };
})()`);
if (report.interactions.ollama.columns !== report.interactions.ollama.expected) throw new Error("Ollama filter did not re-render the Ollama Cloud columns");
await evaluate(`document.querySelector('[data-filter="all"]').click()`);
await evaluate(`(() => {
  for (const group of ['coding', 'reasoning', 'medical']) {
    const input = document.getElementById('weight-' + group);
    input.value = 0;
    input.dispatchEvent(new Event('input', { bubbles: true }));
  }
  const cost = document.getElementById('weight-cost');
  cost.value = 100;
  cost.dispatchEvent(new Event('input', { bubbles: true }));
  document.getElementById('sort-fit').click();
})()`);
report.interactions.ranking = await evaluate(`(() => ({
  names: [...document.querySelectorAll('#benchmark-table .model-edit')].map((el) => el.textContent),
  fits: [...document.querySelectorAll('.fit-row td')].map((el) => el.textContent),
}))()`);
if (report.interactions.ranking.names[0] !== "DS V4.1 Flash 1017") throw new Error("Cost-only ranking did not put the cheapest model first");
await evaluate(`(() => {
  for (const group of ['cost', 'coding', 'reasoning', 'medical']) {
    const input = document.getElementById('weight-' + group);
    input.value = 25;
    input.dispatchEvent(new Event('input', { bubbles: true }));
  }
  document.getElementById('sort-fit').click();
  document.getElementById('add-model').click();
})()`);
report.interactions.dialog = await evaluate(`(() => ({ open: document.getElementById('model-dialog').open,
  metricInputs: document.querySelectorAll('#metric-inputs input').length }))()`);
if (!report.interactions.dialog.open || report.interactions.dialog.metricInputs !== 13) throw new Error("Model editor did not open with 13 metric inputs");
await evaluate(`document.querySelector('#model-form button[type="submit"]').click()`);
report.interactions.validation = await evaluate(`document.getElementById('form-error').textContent`);
if (!report.interactions.validation.includes("model name")) throw new Error("Required-field validation did not render");
await evaluate(`document.getElementById('cancel-dialog').click()`);
await screenshot("desktop-final.png");
report.final = await evaluate(`({ columns: document.querySelectorAll('#benchmark-table thead th').length - 1,
  dialogOpen: document.getElementById('model-dialog').open,
  visible: !document.getElementById('table-section').hidden,
  errorDisplay: getComputedStyle(document.getElementById('error-state')).display,
  loadingDisplay: getComputedStyle(document.getElementById('loading-state')).display })`);
if (report.final.errorDisplay !== "none" || report.final.loadingDisplay !== "none") {
  throw new Error("A hidden loading or error panel is still displayed");
}
writeFileSync(resolve(outputDir, "verification.json"), JSON.stringify(report, null, 2));
console.log(JSON.stringify(report, null, 2));
ws.close();
