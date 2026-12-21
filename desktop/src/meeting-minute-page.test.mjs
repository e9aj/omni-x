import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./meeting-minute-page.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { meetingMinutePage } = module.exports;

test("minutes search and pagination preserve original review indices", () => {
  const items = Array.from({ length: 45 }, (_, i) => ({
    kind: i % 2 ? "Action" : "Decision", source: `Source ${i}`, text: `Item ${i}`, line: i + 1, reviewed: i === 42,
  }));
  assert.equal(meetingMinutePage(items, "", 2).rows.length, 5);
  assert.equal(meetingMinutePage(items, "", 999).page, 2);
  const filtered = meetingMinutePage(items, " decision ", 1);
  assert.equal(filtered.total, 23);
  assert.equal(filtered.rows[2].index, 44);
  assert.equal(meetingMinutePage(items, "Item 42", 0).rows[0].index, 42);
  assert.equal(meetingMinutePage(items, "Item 42", 0).rows[0].item.reviewed, true);
  assert.equal(meetingMinutePage(items, "absent", -1).total, 0);
});
