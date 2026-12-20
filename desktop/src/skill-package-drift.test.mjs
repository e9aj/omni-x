import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./skill-package-drift.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseSkillPackageDrift: parse } = module.exports;

test("only bounded manifest metadata for the exact current digest is accepted", () => {
  const old = "a".repeat(64), current = "b".repeat(64);
  const file = { path: "SKILL.md", type: "file", size: 20, mode: 0o666, sha256: old };
  const change = { path: "SKILL.md", kind: "changed", previous: file, current: { ...file, sha256: current } };
  const valid = { status: "changed", previous_sha256: old, current_sha256: current, changes: [change] };
  assert.deepEqual(parse(valid, current), valid);
  assert.ok(parse({ status: "unavailable", previous_sha256: null, current_sha256: current, changes: [] }, current));
  for (const invalid of [{ ...valid, current_sha256: old }, { ...valid, changes: [change, change] },
    { ...valid, changes: [{ ...change, path: "../outside" }] },
    { ...valid, changes: [{ ...change, current: { ...change.current, content: "private" } }] },
    { ...valid, changes: [{ ...change, kind: "added" }] }, { ...valid, status: "unchanged" }]) assert.equal(parse(invalid, current), undefined);
});
