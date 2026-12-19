// Run with: node --experimental-strip-types scripts/measure-saved-prompt-startup.mjs
// Synthetic JS work only. This does not measure WebView or disk latency.
import { performance } from "node:perf_hooks";
import { readSavedPromptLibrary } from "../src/saved-prompt-library.ts";

const prompts = Array.from({ length: 40 }, (_, index) => ({
  id: `00000000-0000-0000-0000-${String(index).padStart(12, "0")}`,
  name: `Synthetic ${index}`, text: "x".repeat(3900),
}));
const source = JSON.stringify(prompts);
const counts = { reads: 0, writes: 0 };
const storage = { getItem() { counts.reads++; return source; }, setItem() { counts.writes++; } };
function previousStartup() {
  const raw = storage.getItem("omnix-saved-prompts");
  const items = JSON.parse(raw).filter((item) => typeof item.id === "string" && /^[a-f0-9-]{36}$/i.test(item.id) &&
    typeof item.name === "string" && item.name.trim().length > 0 && item.name.length <= 80 &&
    typeof item.text === "string" && item.text.trim().length > 0 && item.text.length <= 4000).slice(0, 40);
  storage.setItem("omnix-saved-prompts", JSON.stringify(items));
}
function measure(action) {
  const start = performance.now();
  action();
  return performance.now() - start;
}
const previous = [], deferred = [], open = [];
let previousOperations, deferredOperations;
for (let round = 0; round < 30; round++) {
  const before = { ...counts };
  previous.push(measure(previousStartup));
  previousOperations = { reads: counts.reads - before.reads, writes: counts.writes - before.writes };
  const beforeDeferred = { ...counts };
  deferred.push(measure(() => { /* closed library performs no storage work */ }));
  deferredOperations = { reads: counts.reads - beforeDeferred.reads, writes: counts.writes - beforeDeferred.writes };
  open.push(measure(() => readSavedPromptLibrary(storage)));
}
const median = (values) => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];
console.log(JSON.stringify({ scope: "synthetic JS and in-memory storage; excludes WebView and disk latency",
  source_chars: source.length, rounds: 30, previous_startup_median_ms: median(previous),
  deferred_startup_median_ms: median(deferred), deferred_open_median_ms: median(open),
  previous_startup_operations_per_launch: previousOperations, deferred_startup_operations_per_launch: deferredOperations }, null, 2));
