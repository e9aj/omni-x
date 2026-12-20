import assert from "node:assert/strict";
import { mkdtempSync, realpathSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { performance } from "node:perf_hooks";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { createServer } from "vite";

// Synthetic SSR measures only the initial React render and storage access.
// It does not measure WebView, browser layout, effects or accessible input.
const profiles = Array.from({ length: 12 }, (_, index) => ({ id: `profile-${index}`, name: `Preset ${index}`,
  appearance: { theme: "dark", density: "comfortable", accent: "white", fontSize: 14,
    sidebarWidth: 296, contextWidth: 428, contextVisible: true, reducedMotion: false }, sidebarCollapsed: false }));
const encoded = JSON.stringify(profiles);
let profileReads = 0;
const storage = { getItem(key) { if (key === "omnix-workspace-profiles") { profileReads++; return encoded; } return null; },
  setItem() {}, removeItem() {} };
globalThis.localStorage = storage;
globalThis.window = { localStorage: storage, innerWidth: 1280, innerHeight: 800,
  matchMedia: () => ({ matches: false, addListener() {}, removeListener() {} }) };
const temp = realpathSync(tmpdir());
const cache = mkdtempSync(join(temp, "omnix-profile-startup-test-"));
const servers = [];

async function loadApp(baseline) {
  const server = await createServer({ root: fileURLToPath(new URL("..", import.meta.url)), configFile: false, cacheDir: cache,
    esbuild: { jsx: "automatic" }, optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true, hmr: false, ws: false }, appType: "custom",
    plugins: baseline ? [{ name: "eager-profile-baseline", enforce: "pre", transform(code, id) {
      if (!id.replaceAll("\\", "/").endsWith("/src/App.tsx")) return;
      const anchor = "useState<WorkspaceProfile[]>([])";
      assert.ok(code.includes(anchor), "Eager profile baseline anchor missing");
      return code.replace(anchor, "useState<WorkspaceProfile[]>(() => loadWorkspaceProfiles(localStorage.getItem(WORKSPACE_PROFILES_KEY)))");
    } }] : [] });
  servers.push(server);
  return (await server.ssrLoadModule("/src/App.tsx")).App;
}

try {
  const deferred = await loadApp(false), eager = await loadApp(true);
  const render = (app) => { profileReads = 0; const start = performance.now();
    const html = renderToString(createElement(app));
    assert.match(html, /role="status"/);
    return { ms: performance.now() - start, reads: profileReads }; };
  assert.equal(render(deferred).reads, 0);
  assert.equal(render(eager).reads, 1);
  if (process.argv.includes("--compare")) {
    const samples = { eager: [], deferred: [] };
    for (let i = 0; i < 22; i++) for (const mode of i % 2 ? ["deferred", "eager"] : ["eager", "deferred"]) {
      const result = render(mode === "eager" ? eager : deferred);
      assert.equal(result.reads, mode === "eager" ? 1 : 0);
      if (i >= 2) samples[mode].push(result.ms);
    }
    for (const mode of ["eager", "deferred"]) {
      const sorted = samples[mode].sort((a, b) => a - b);
      console.log(`${mode}: synthetic SSR median ${((sorted[9] + sorted[10]) / 2).toFixed(2)} ms, profile reads ${mode === "eager" ? 1 : 0}`);
    }
  }
  console.log("Workspace profile startup deferral checks passed");
} finally {
  for (const server of servers) await server.close();
  if (dirname(realpathSync(cache)) !== temp) throw Error("Unexpected test cache location");
  rmSync(cache, { recursive: true, force: true });
}
