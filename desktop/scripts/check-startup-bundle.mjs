import { readFileSync } from "node:fs";
import { resolve } from "node:path";

// Keep clipboard access and its native image wrapper out of the initial graph.
const manifest = JSON.parse(readFileSync(resolve(process.argv[2] ?? "dist", ".vite/manifest.json"), "utf8"));
const entries = Object.keys(manifest).filter(key => manifest[key].isEntry);
if (entries.length !== 1) throw new Error("Expected one production entry");
function visit(key, seen, includeDynamic) {
  if (seen.has(key)) return;
  const item = manifest[key];
  if (!item) throw new Error("Missing production manifest entry");
  seen.add(key);
  for (const dependency of item.imports ?? []) visit(dependency, seen, includeDynamic);
  if (includeDynamic) for (const dependency of item.dynamicImports ?? []) visit(dependency, seen, true);
}
const initial = new Set();
const all = new Set();
visit(entries[0], initial, false);
visit(entries[0], all, true);
const clipboard = "node_modules/@tauri-apps/plugin-clipboard-manager/dist-js/index.js";
if (!manifest[clipboard]?.isDynamicEntry || !all.has(clipboard) || initial.has(clipboard)) {
  throw new Error("Clipboard must be reachable only after an explicit feature import");
}
const recovery = "src/OfflineRecoveryDisclosure.tsx";
if (!manifest[recovery]?.isDynamicEntry || !all.has(recovery) || initial.has(recovery)) {
  throw new Error("Offline recovery must be deferred from the initial production bundle");
}
const integrations = "src/IntegrationsCatalogue.tsx";
if (!manifest[integrations]?.isDynamicEntry || !all.has(integrations) || initial.has(integrations)) {
  throw new Error("Integration catalogue must be deferred from the initial production bundle.");
}
const browser = "src/BrowserWorkspace.tsx";
if (!manifest[browser]?.isDynamicEntry || !all.has(browser) || initial.has(browser)) {
  throw new Error("Browser workspace must be deferred from the initial production bundle.");
}
const canvas = "src/BrainCanvasView.tsx";
if (!manifest[canvas]?.isDynamicEntry || !all.has(canvas) || initial.has(canvas)) {
  throw new Error("Brain canvas must be deferred from the initial production bundle.");
}
console.log("Clipboard, offline recovery, integrations, browser and Brain canvas are deferred from the initial production bundle.");
