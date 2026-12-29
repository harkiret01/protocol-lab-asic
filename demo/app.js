"use strict";

const ui = Object.fromEntries([
  "program", "edits", "edit-buttons", "source", "prove", "reset", "status",
  "results", "verdicts", "coverage", "boundary", "waveform", "scenario",
  "wave-description", "legend", "chart", "levels", "run-details", "run-data",
  "runtime", "hashes",
].map((id) => [id, document.getElementById(id)]));

let manifest;
let worker;
let ready = false;
let pending;
let timer;

function currentExample() {
  return manifest.examples.find((example) => example.id === ui.program.value);
}

function add(parent, tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  parent.append(node);
  return node;
}

function markEdit(index) {
  [...ui["edit-buttons"].children].forEach((button, i) => {
    button.setAttribute("aria-pressed", String(i === index));
  });
  ui.results.hidden = true;
  ui.status.textContent = index < 0 ? "" : "Broken version loaded. Select Prove to check it.";
}

function loadExample() {
  const example = currentExample();
  ui.source.value = example.source;
  ui["edit-buttons"].replaceChildren();
  example.edits.forEach((edit, index) => {
    const button = add(ui["edit-buttons"], "button", edit.label);
    button.type = "button";
    button.addEventListener("click", () => {
      ui.source.value = edit.source;
      markEdit(index);
    });
  });
  markEdit(-1);
}

function setBusy(busy) {
  [ui.program, ui.edits, ui.source, ui.prove, ui.reset].forEach((control) => {
    control.disabled = busy;
  });
}

function clearRun() {
  window.clearTimeout(timer);
  pending = undefined;
  setBusy(false);
}

function stopWorker(message) {
  worker?.terminate();
  worker = undefined;
  ready = false;
  clearRun();
  ui.status.textContent = message;
}

function startProof() {
  ui.status.textContent = "Checking the program against the contract…";
  window.clearTimeout(timer);
  timer = window.setTimeout(() => stopWorker("The browser stopped waiting for the proof. No verdict was reached."), 90_000);
  worker.postMessage({ type: "prove", example: pending.id, source: pending.source });
}

const loadFailure = "Could not load the Python runtime. Check your connection to cdn.jsdelivr.net and serve this folder over HTTP, then select Prove again.";

function receive({ data }) {
  if (data.type === "ready") {
    ready = true;
    startProof();
  } else if (data.type === "load-error") {
    stopWorker(loadFailure);
  } else if (data.type === "run-error") {
    clearRun();
    ui.status.textContent = "The proof could not run. See the error in the browser console.";
    console.error(data.reason);
  } else if (data.type === "result") {
    const example = pending.example;
    clearRun();
    render(data.result, example);
  }
}

function requestProof() {
  if (pending) return;
  const example = currentExample();
  pending = { id: example.id, example, source: ui.source.value };
  ui.results.hidden = true;
  setBusy(true);
  if (ready) {
    startProof();
    return;
  }
  ui.status.textContent = "Loading Python from the public CDN…";
  try {
    worker = new Worker("worker.js");
    worker.addEventListener("message", receive);
    worker.addEventListener("error", () => stopWorker(ready ? "The proof worker stopped before returning a verdict." : loadFailure));
    timer = window.setTimeout(() => stopWorker(loadFailure), 45_000);
    worker.postMessage({ type: "load", version: manifest.pyodide, files: manifest.worker_files });
  } catch (error) {
    stopWorker(loadFailure);
  }
}

const hex = (byte) => "0x" + byte.toString(16).toUpperCase().padStart(2, "0");

function verdictCard(label, verdict, timing = false) {
  const texts = {
    PROVED: timing ? "Timing checks proved" : "Program proved",
    FAILED: timing ? "Timing checks failed" : "Found an input that breaks it",
    INVALID: "Invalid program",
    UNKNOWN: "No verdict reached",
  };
  const card = add(ui.verdicts, "div", "");
  add(card, "h2", label);
  add(card, "p", texts[verdict], verdict === "PROVED" ? "good" : verdict === "FAILED" ? "bad" : "");
}

function render(result, example) {
  ui.verdicts.replaceChildren();
  verdictCard("Bits and timing", result.verdict);
  if (result.timing) verdictCard("Timing only", result.timing.verdict, true);
  ui.coverage.textContent = result.verdict === "PROVED" ? example.coverage : result.reason ?? result.plot?.summary ?? "";
  ui.boundary.textContent = result.timing
    ? "Both checks use the cycle model. The timing-only check ignores payload values. Silicon behavior is outside the proof."
    : "";
  ui.waveform.hidden = !result.plot;
  if (result.plot) renderWave(result.plot, example);
  ui["run-details"].hidden = !result.program_sha256;
  const witness = result.counterexample;
  const details = [
    result.scope,
    witness && `First unmet rule: ${witness.obligation}`,
    witness && Object.keys(witness.peer_timing).length
      ? "Peer response delays (clocks): " + Object.entries(witness.peer_timing).map(([key, value]) => `${key}=${value}`).join(", ")
      : "",
    witness?.scenario.stretch !== undefined && `Clock stretch: ${witness.scenario.stretch} clocks`,
    result.timing?.reason && `Timing-only check: ${result.timing.reason}`,
    result.program_sha256 && `Program SHA-256: ${result.program_sha256}`,
    result.contract_sha256 && `Contract SHA-256: ${result.contract_sha256}`,
    result.python && `Python ${result.python} · 40 MHz · L1 (early fetch) off · Shifter (USB and Ethernet send) off`,
  ];
  ui["run-data"].textContent = details.filter(Boolean).join("\n\n");
  ui.results.hidden = false;
  ui.status.textContent = ui.verdicts.querySelector("p").textContent + ".";
}

function plotWindow(plot, example) {
  if (plot.clock !== undefined) {
    return [Math.max(0, plot.clock - example.zoom), Math.max(plot.clock + 1, plot.actual.end)];
  }
  const eventClocks = plot.actual.changes.slice(1).map(([clock]) => clock);
  const margin = example.zoom / 4;
  return eventClocks.length
    ? [Math.max(0, Math.floor(eventClocks[0] - margin)), Math.min(plot.actual.end, Math.ceil(eventClocks.at(-1) + margin))]
    : [0, Math.max(1, plot.actual.end)];
}

function busAt(trace, clock) {
  let bus = trace.changes[0][1];
  for (const [at, next] of trace.changes) {
    if (at > clock) break;
    bus = next;
  }
  return bus;
}

function svg(tag, attrs) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
  return element;
}

function drawTrack(name, pin, plot, from, to) {
  const row = add(ui.chart, "div", "", "track");
  add(row, "strong", name);
  const graphic = svg("svg", { viewBox: "0 0 640 42", preserveAspectRatio: "none" });
  row.append(graphic);
  const x = (clock) => 640 * (clock - from) / Math.max(1, to - from);
  const y = (bus, offset) => (bus >> pin & 1 ? 8 : 29) + offset;
  for (const [kind, offset] of [["expected", 5], ["actual", 0]]) {
    const trace = plot[kind];
    if (!trace) continue;
    let path = `M 0 ${y(busAt(trace, from), offset)}`;
    for (const [clock, bus] of trace.changes) {
      if (clock > from && clock <= to) path += ` H ${x(clock)} V ${y(bus, offset)}`;
    }
    graphic.append(svg("path", { class: kind, d: path + " H 640" }));
  }
  if (plot.clock !== undefined) {
    const at = x(plot.clock);
    graphic.append(svg("line", { class: "marker", x1: at, x2: at, y1: 0, y2: 42 }));
  }
}

function renderWave(plot, example) {
  const failed = plot.clock !== undefined;
  const input = plot.tx.length ? `Send bytes ${plot.tx.map(hex).join(", ")}` : "Empty send queue";
  const peer = example.id === "spi" ? ` · reply byte ${hex(plot.peer)}` : "";
  ui.scenario.textContent = `${failed ? "Failing input" : "One example input"} · ${input}${peer} · ${plot.scenario}`;
  ui["wave-description"].textContent = failed
    ? `First unmet rule at clock ${plot.clock.toLocaleString()}. The dashed line shows the original program on the same input and clock scale.`
    : "Each trace shows a pin switching between low and high. The plot centers on the active part of this example.";
  ui.legend.replaceChildren();
  add(ui.legend, "span", failed ? "Actual pin levels" : "Pin levels");
  if (failed) {
    add(ui.legend, "span", "Expected example", "expected");
    add(ui.legend, "span", "Failure clock", "marker");
  }
  const [from, to] = plotWindow(plot, example);
  ui.chart.replaceChildren();
  const pins = Object.entries(example.pins);
  for (const [pin, name] of pins) drawTrack(name, Number(pin), plot, from, to);
  const axis = add(ui.chart, "div", "", "axis");
  add(axis, "span", "Clock");
  const ends = add(axis, "span", "");
  add(ends, "span", from.toLocaleString());
  add(ends, "span", to.toLocaleString());
  const snapshot = (trace) => pins.map(([pin, name]) => `${name} ${busAt(trace, plot.clock) >> pin & 1}`).join(", ");
  const event = (trace) => {
    const { push, fault } = trace.at_focus;
    return `${push === null ? "" : `; returned ${hex(push)}`}${fault ? `; fault ${fault}` : ""}`;
  };
  ui.levels.textContent = failed
    ? `Clock ${plot.clock} · Actual ${snapshot(plot.actual)}${event(plot.actual)} · Original ${snapshot(plot.expected)}${event(plot.expected)}`
    : `Clocks ${from.toLocaleString()}–${to.toLocaleString()}`;
}

async function init() {
  try {
    const response = await fetch("manifest.json");
    if (!response.ok) throw new Error("Missing manifest");
    manifest = await response.json();
    for (const example of manifest.examples) {
      add(ui.program, "option", example.name).value = example.id;
    }
    ui.runtime.textContent = `Pyodide ${manifest.pyodide} from the public jsDelivr CDN.`;
    for (const [name, hash] of Object.entries(manifest.files).sort()) {
      add(ui.hashes, "dt", name);
      add(ui.hashes, "dd", hash);
    }
    ui.program.addEventListener("change", loadExample);
    ui.reset.addEventListener("click", () => {
      ui.source.value = currentExample().source;
      markEdit(-1);
    });
    ui.source.addEventListener("input", () => markEdit(-1));
    ui.prove.addEventListener("click", requestProof);
    loadExample();
    setBusy(false);
  } catch (error) {
    ui.status.textContent = "Could not load the demo files. Build the demo and open its HTTP address.";
  }
}

init();
