import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./nemotron-readiness.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { reviewNemotronReadiness: review, NEMOTRON_ULTRA: model } = module.exports;
const saved = { provider: "nemotron-local", mode: "SMART", allow_paid: true, model,
  nemotron_local_endpoint: "http://127.0.0.1:8000/v1", nemotron_local_alias: "",
  nemotron_local_thinking: "default", nemotron_local_usage_enabled: false };
const local = review(saved, "nemotron-local");
assert.equal(local.status, "review_required");
assert.ok(local.checks.some(item => item.label === "Identity and cost unverified"));
assert.ok(local.checks.some(item => item.label === "Requested model ID" && item.detail === model));
assert.ok(local.checks.some(item => item.label === "Streaming usage" && item.detail.includes("not requested")));
const configured = review({ ...saved, nemotron_local_thinking: "on", nemotron_local_usage_enabled: true }, "nemotron-local");
assert.ok(configured.checks.some(item => item.label === "Saved thinking preference" && item.detail.includes("on")));
assert.ok(configured.checks.some(item => item.label === "Streaming usage" && item.detail.includes("unverified")));
assert.throws(() => review({ ...saved, nemotron_local_thinking: "invalid" }, "nemotron-local"));
assert.throws(() => review({ ...saved, nemotron_local_usage_enabled: "true" }, "nemotron-local"));
assert.equal(review({ ...saved, mode: "FREE" }, "nemotron-local").status, "blocked");
assert.equal(review({ ...saved, allow_paid: false }, "nemotron-local").status, "blocked");
const alias = review({ ...saved, nemotron_local_endpoint: "http://[::1]:65535/v1", nemotron_local_alias: "local/ultra:1" }, "nemotron-local");
assert.ok(alias.checks.some(item => item.label === "Requested model ID" && item.detail === "local/ultra:1"));
for (const endpoint of ["http://localhost:8000/v1", "http://192.168.1.1:8000/v1", "http://127.00.0.1:8000/v1",
  "http://127.0.0.1:65536/v1", "http://127.0.0.1:80/v1?token=x", "https://127.0.0.1:8000/v1"]) {
  assert.throws(() => review({ ...saved, nemotron_local_endpoint: endpoint }, "nemotron-local"));
}
for (const changes of [{ provider: "nvidia" }, { model: "other" }, { mode: "unknown" }, { allow_paid: "true" },
  { nemotron_local_alias: "../bad" }, { nemotron_local_alias: null }]) {
  assert.throws(() => review({ ...saved, ...changes }, "nemotron-local"));
}
for (const mode of ["FREE", "SMART", "PERFORMANCE"]) {
  assert.equal(review({ ...saved, provider: "nvidia", mode }, "nvidia").status, "blocked");
}
assert.throws(() => review(null, "nvidia"));
assert.throws(() => review(saved, "other"));
console.log("Nemotron saved route review checks passed");
