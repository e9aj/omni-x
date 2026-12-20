import assert from "node:assert/strict";
import { mkdtempSync, realpathSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join } from "node:path";
import { performance } from "node:perf_hooks";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { createServer } from "vite";

// Synthetic server rendering covers the initial tree and scheduling helper.
// It does not measure WebView, browser layout, effects or accessible input.
const storage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.localStorage = storage;
globalThis.window = { localStorage: storage, innerWidth: 1280, innerHeight: 800,
  matchMedia: () => ({ matches: false, addListener() {}, removeListener() {} }) };
const temp = realpathSync(tmpdir());
const cache = mkdtempSync(join(temp, "omnix-startup-shell-test-"));
const servers = [];

async function loadApp(baseline = false) {
  const server = await createServer({ root: fileURLToPath(new URL("..", import.meta.url)), configFile: false, cacheDir: cache,
    esbuild: { jsx: "automatic" }, optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true, hmr: false, ws: false }, appType: "custom",
    plugins: baseline ? [{ name: "previous-startup-shell", enforce: "pre", transform(code, id) {
      if (!id.replaceAll("\\", "/").endsWith("/src/App.tsx")) return;
      code = code.replaceAll("\r\n", "\n");
      const start = code.indexOf("  // The workspace is covered by this screen");
      const end = code.indexOf("  return (\n    <div className={`app-shell", start);
      assert.ok(start >= 0 && end > start, "Previous startup shell anchor missing");
      const result = code.slice(0, start) + code.slice(end);
      const sidebar = '      <aside className="sidebar"';
      assert.ok(result.includes(sidebar), "Sidebar anchor missing");
      return result.replace(sidebar, `      {booting && <div className="boot-screen" role="status" aria-live="polite"><img src={logo} alt="OMNI-X" /><strong>OMNI-X</strong><span>Starting local runtime</span></div>}\n${sidebar}`);
    } }] : [] });
  servers.push(server);
  return (await server.ssrLoadModule("/src/App.tsx")).App;
}

try {
  const App = await loadApp();
  const html = renderToString(createElement(App));
  assert.match(html, /class="boot-screen"/);
  assert.match(html, /role="status"/);
  assert.match(html, /Starting local runtime/);
  assert.doesNotMatch(html, /<(?:button|textarea|input|select)\b/);
  assert.doesNotMatch(html, /aria-label="Primary navigation"/);
  const { scheduleWorkspaceFrame } = await servers[0].ssrLoadModule("/src/startup-frame.ts");
  let pending, cancelled = [], opened = 0, unavailable = 0;
  const request = (callback) => { pending = callback; return 42; };
  const cancel = (handle) => cancelled.push(handle);
  const open = () => opened++;
  const fallback = () => unavailable++;
  const dispose = scheduleWorkspaceFrame(request, cancel, open, fallback);
  assert.equal(opened, 0);
  pending(0); pending(1);
  assert.equal(opened, 1);
  dispose();
  assert.deepEqual(cancelled, [42]);
  const cancelledStartup = scheduleWorkspaceFrame(request, cancel, open, fallback);
  cancelledStartup(); pending(2);
  assert.equal(opened, 1);
  scheduleWorkspaceFrame(() => { throw Error("synthetic"); }, cancel, open, fallback)();
  assert.equal(unavailable, 1);

  if (process.argv.includes("--compare")) {
    const Previous = await loadApp(true);
    const previousHtml = renderToString(createElement(Previous));
    assert.match(previousHtml, /Primary navigation/);
    const samples = { previous: [], splash: [] };
    const sizes = { previous: previousHtml.length, splash: html.length };
    for (let i = 0; i < 12; i++) {
      for (const mode of i % 2 ? ["splash", "previous"] : ["previous", "splash"]) {
        const start = performance.now();
        renderToString(createElement(mode === "previous" ? Previous : App));
        const elapsed = performance.now() - start;
        if (i >= 2) samples[mode].push(elapsed);
      }
    }
    for (const mode of ["previous", "splash"]) {
      const sorted = samples[mode].sort((a, b) => a - b);
      console.log(`${mode}: median SSR ${((sorted[4] + sorted[5]) / 2).toFixed(2)} ms, ${sizes[mode]} HTML characters`);
    }
  }
  console.log("Startup shell and frame scheduling checks passed");
} finally {
  for (const server of servers) await server.close();
  if (dirname(realpathSync(cache)) !== temp || !basename(cache).startsWith("omnix-startup-shell-test-")) {
    throw Error("Unexpected startup test cache location");
  }
  rmSync(cache, { recursive: true, force: true });
}
