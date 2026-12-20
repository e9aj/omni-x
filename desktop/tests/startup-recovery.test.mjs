import assert from "node:assert/strict";
import { mkdtempSync, realpathSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { performance } from "node:perf_hooks";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { createServer } from "vite";

// Synthetic SSR measures initial rendering and storage reads only. It does not
// measure WebView, effects, layout or accessible-input timing.
const keys = ["omnix-screen-note-recovery-v1", "omnix-studio-matrix-recovery-v1",
  "omnix-migration-selection-plan-v1", "omnix-conversation-note-recovery-v1", "omnix-markdown-note-recovery-v1"];
const values = new Map();
let reads = [];
const storage = { getItem(key) { reads.push(key); return values.get(key) ?? null; },
  setItem() { throw Error("Unexpected storage write"); }, removeItem() { throw Error("Unexpected storage removal"); } };
globalThis.localStorage = storage;
globalThis.window = { localStorage: storage, innerWidth: 1280, innerHeight: 800,
  matchMedia: () => ({ matches: false, addListener() {}, removeListener() {} }) };
const temp = realpathSync(tmpdir());
const cache = mkdtempSync(join(temp, "omnix-recovery-startup-test-"));
const servers = [];

async function createTestServer(eager = false) {
  const server = await createServer({ root: fileURLToPath(new URL("..", import.meta.url)), configFile: false,
    cacheDir: cache, esbuild: { jsx: "automatic" }, optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true, hmr: false, ws: false }, appType: "custom",
    plugins: eager ? [{ name: "eager-recovery-baseline", enforce: "pre", transform(code, id) {
      if (!id.replaceAll("\\", "/").endsWith("/src/App.tsx")) return;
      const anchor = "export function App() {";
      assert.ok(code.includes(anchor));
      return `import { readMigrationRecovery as eagerReadMigrationRecovery } from "./migration-recovery";\n` +
        code.replace(anchor, `${anchor}\n  loadScreenRecovery(() => localStorage); loadStudioRecovery(() => localStorage); loadMigrationRecovery(() => localStorage, eagerReadMigrationRecovery);`);
    } }] : [] });
  servers.push(server);
  return server;
}

try {
  const server = await createTestServer();
  const helpers = await server.ssrLoadModule("/src/startup-recovery.ts");
  const migrationRecovery = await server.ssrLoadModule("/src/migration-recovery.ts");
  assert.equal(helpers.recoveryFeature("Chat", "Chat"), null);
  assert.equal(helpers.recoveryFeature("Tools & Skills", "Browser"), null);
  assert.equal(helpers.recoveryFeature("Tools & Skills", "Hands"), "screen");
  assert.equal(helpers.recoveryFeature("Studio", "Studio"), "studio");
  assert.equal(helpers.recoveryFeature("Memory", "Brain"), "migration");
  reads = [];
  values.set(keys[0], JSON.stringify({ version: 1, notes: [{ path: "review.md", note_sha256: "a".repeat(64), note_bytes: 10 }] }));
  assert.equal(helpers.loadScreenRecovery(() => storage).value[0].path, "review.md");
  assert.deepEqual(reads, [keys[0]]);
  values.set(keys[2], "invalid");
  reads = [];
  const migration = helpers.loadMigrationRecovery(() => storage, migrationRecovery.readMigrationRecovery);
  assert.ok(migration.plan.issue);
  assert.equal(migration.conversation.issue, "");
  assert.equal(migration.markdown.issue, "");
  assert.deepEqual(reads, keys.slice(2));
  assert.ok(helpers.loadStudioRecovery(() => ({ ...storage, getItem() { throw Error("unavailable"); } })).issue);
  const unavailable = () => { throw Error("storage getter denied"); };
  assert.ok(helpers.loadScreenRecovery(unavailable).issue);
  assert.ok(helpers.loadStudioRecovery(unavailable).issue);
  const blocked = helpers.loadMigrationRecovery(unavailable, migrationRecovery.readMigrationRecovery);
  assert.ok(blocked.plan.issue && blocked.conversation.issue && blocked.markdown.issue);
  assert.equal(values.get(keys[2]), "invalid");
  values.clear();
  const deferred = (await server.ssrLoadModule("/src/App.tsx")).App;
  const eagerServer = await createTestServer(true);
  const eager = (await eagerServer.ssrLoadModule("/src/App.tsx")).App;
  function render(app) {
    reads = [];
    const start = performance.now();
    const html = renderToString(createElement(app));
    assert.match(html, /role="status"/);
    return { ms: performance.now() - start, keys: reads.filter((key) => keys.includes(key)) };
  }
  assert.deepEqual(render(deferred).keys, []);
  assert.deepEqual(render(eager).keys, keys);
  if (process.argv.includes("--compare")) {
    const samples = { eager: [], deferred: [] };
    for (let i = 0; i < 22; i++) for (const mode of i % 2 ? ["deferred", "eager"] : ["eager", "deferred"]) {
      const result = render(mode === "eager" ? eager : deferred);
      assert.equal(result.keys.length, mode === "eager" ? 5 : 0);
      if (i >= 2) samples[mode].push(result.ms);
    }
    for (const mode of ["eager", "deferred"]) {
      const sorted = samples[mode].sort((a, b) => a - b);
      console.log(`${mode}: synthetic SSR median ${((sorted[9] + sorted[10]) / 2).toFixed(2)} ms, journal reads ${mode === "eager" ? 5 : 0}`);
    }
  }
  console.log("Startup recovery deferral checks passed");
} finally {
  for (const server of servers) await server.close();
  if (dirname(realpathSync(cache)) !== temp) throw Error("Unexpected test cache location");
  rmSync(cache, { recursive: true, force: true });
}
