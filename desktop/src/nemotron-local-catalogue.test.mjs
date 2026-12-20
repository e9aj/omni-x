import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./nemotron-local-catalogue.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { parseLocalCatalogue: parse, validLocalModelId: valid } = module.exports;
const endpoint = "http://127.0.0.1:8123/v1";
const result = { endpoint, requested_id: "nvidia/nemotron-3-ultra-550b-a55b",
  models: [{ id: "local-ultra", context_length: 8192 }, { id: "other/model", context_length: null }],
  omitted: 1, identity_verified: false, inference_sent: false };
assert.deepEqual(parse(result, endpoint), result);
for (const id of ["http://remote", "../model", "", "model/", "a".repeat(201), "line\nbreak"]) assert.equal(valid(id), false);
for (const change of [
  { endpoint: "http://127.0.0.1:9000/v1" }, { identity_verified: true }, { inference_sent: true },
  { models: [result.models[0], result.models[0]] }, { omitted: 201 },
  { models: [{ id: "local", context_length: true }] }, { requested_id: "https://example.com" },
]) assert.throws(() => parse({ ...result, ...change }, endpoint));
console.log("Local catalogue receipt checks passed");
