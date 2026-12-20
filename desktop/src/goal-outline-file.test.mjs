import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./goal-outline-file.ts", import.meta.url), "utf8");
const module = { exports: {} };
new Function("module", "exports", ts.transpile(source, { module: ts.ModuleKind.CommonJS }))(module, module.exports);
const { buildGoalOutlineFile: build, parseGoalOutlineFile: parse, GOAL_OUTLINE_FILE_LIMIT: limit } = module.exports;
const outline = { objective: "Prepare a local review\nwith evidence", criteria: ["Inspect the inputs", "Record the result"] };

test("outline round trip contains no authority or execution state", () => {
  const json = build({ ...outline, paid: true, workforce: "ignored", budget: 100 });
  assert.deepEqual(parse(json.replace(/\n/g, "\r\n")), outline);
  assert.deepEqual(Object.keys(JSON.parse(json)), ["format", "objective", "criteria"]);
});
test("rejects invalid, oversized, duplicate and multiline criteria", () => {
  for (const criteria of [[], ["one", " ONE "], ["two\nlines"], ["x".repeat(501)], Array(11).fill("x")]) {
    assert.throws(() => build({ ...outline, criteria }));
  }
  assert.throws(() => build({ ...outline, objective: "x".repeat(3001) }));
  assert.throws(() => parse("x".repeat(limit + 1)));
});
test("rejects extra fields, edited formatting, duplicate keys and control characters", () => {
  const json = build(outline);
  assert.throws(() => parse(JSON.stringify({ ...JSON.parse(json), paid: true }, null, 2)));
  assert.throws(() => parse(json.replace('"format":', '"format": "duplicate", "format":')));
  assert.throws(() => parse(JSON.stringify(JSON.parse(json))));
  assert.throws(() => build({ ...outline, objective: "hidden\u202evalue" }));
  assert.throws(() => build({ ...outline, criteria: ["password=synthetic-test-value"] }));
  assert.throws(() => parse(JSON.stringify({ format: "omnix-goal-outline-v1", ...outline, objective: "Bearer syntheticvalue12345" }, null, 2)));
});
