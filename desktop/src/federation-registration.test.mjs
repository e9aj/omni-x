import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./federation-registration.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { prepareAgentRegistration: prepare, agentCatalogue: catalogue, assertAgentAvailable: available,
  confirmAgentRegistration: confirm, matchingAgentRegistrations: matches } = module.exports;
const endpoint = "https://example.com/.well-known/agent-card.json";
const review = prepare(" Example agent ", endpoint, "none");
const id = "12345678-1234-4234-8234-123456789abc";
const saved = { ...review, id, revoked: false };

test("registration is discovery-only, local metadata and an exact reviewed snapshot", () => {
  assert.deepEqual(review, { name: "Example agent", endpoint, kind: "agent", protocol: "a2a", auth: "none",
    billing: "unknown", execution_policy: "discovery-only", permissions: ["discover"] });
  assert.deepEqual(confirm(review, "Example agent", endpoint, "none", []), review);
  assert.throws(() => confirm(review, "Changed", endpoint, "none", []));
  assert.throws(() => confirm(review, "Example agent", endpoint, "bearer", []));
});

test("rejects unsafe URLs, secrets and hidden controls without fetching anything", () => {
  for (const value of ["http://example.com/card", "https://user:pass@example.com/card",
    "https://example.com/card?", "https://example.com/card#", "https://example.com/card?token=x", "https://example.com/card#part", "https://example.com/\\evil",
    "https://example.com/\u202ehidden", "https://example.com/sk-abcdefghijklmnop1234"]) {
    assert.throws(() => prepare("Agent", value, "none"), value);
  }
  assert.throws(() => prepare("password=synthetic", endpoint, "none"));
  assert.throws(() => prepare("Agent", endpoint, "api-key"));
});

test("rechecks collisions and confirms only exact active readback", () => {
  assert.deepEqual(catalogue({ connections: [saved] }), [saved]);
  assert.throws(() => available(review, [saved]));
  assert.throws(() => available(review, [{ ...saved, name: "Other", endpoint: "https://EXAMPLE.com/.well-known/agent-card.json" }]));
  assert.doesNotThrow(() => available(review, [{ ...saved, revoked: true }]));
  assert.deepEqual(matches(review, [saved, { ...saved, revoked: true }, { ...saved, permissions: ["delegate"] }]), [saved]);
  assert.throws(() => catalogue({ connections: Array(100).fill(saved) }));
  assert.throws(() => available(review, Array(99).fill({ ...saved, revoked: true })));
  assert.throws(() => catalogue({ connections: [{ ...saved, id: "bad" }] }));
});
