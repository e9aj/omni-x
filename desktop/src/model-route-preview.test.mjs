import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./model-route-preview.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { parseModelRoutePreview: parse } = module.exports;

test("latency advisory must refer to a permitted saved route", () => {
  const route = { provider: "omniroute", model: "local/model", policy: "local_policy_allows", probe: null };
  const preview = { read_only: true, mode: "FREE", truncated: false, routes: [route], tool_routes: [],
    latency_recommendation: { provider: route.provider, model: route.model, probe_p95_ms: 42,
      successful_probes: 3, basis: "scoped_probe_reliability_then_p95" },
    provider_last_success: { provider: "omniroute", last_success_ms: 50, updated: 1000 } };
  assert.equal(parse(preview), preview);
  assert.throws(() => parse({ ...preview, routes: [{ ...route, policy: "strict_free_blocked" }] }));
  assert.throws(() => parse({ ...preview, latency_recommendation: { ...preview.latency_recommendation, successful_probes: 2 } }));
  assert.throws(() => parse({ ...preview, provider_last_success: { ...preview.provider_last_success, last_success_ms: Infinity } }));
  assert.ok(parse({ ...preview, latency_recommendation: null, provider_last_success: null }));
});
