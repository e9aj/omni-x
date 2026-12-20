import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(name, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, key => {
    if (!(key in dependencies)) throw new Error("Unexpected dependency");
    return dependencies[key];
  });
  return module.exports;
}
const minutes = load("./meeting-minutes.ts");
const { buildMeetingMinutesExport: build, parseMeetingMinutesFile: parse } =
  load("./meeting-minutes-file.ts", { "./meeting-minutes": minutes });
const transcript = "Decision: Private original decision\nAction: Private original action\nOpen question: Private question";
const extracted = minutes.extractMeetingMinutes(transcript).items;
const items = extracted.map((item, index) => ({ ...item, text: `Edited ${item.kind}`, reviewed: index !== 1 }));
const json = build("Planning", items, transcript, transcript);
assert.ok(!json.includes("Private") && !json.includes("Edited action"));
const restored = parse(json, transcript);
assert.equal(restored.title, "Planning");
assert.deepEqual(restored.items.map(item => [item.kind, item.text, item.reviewed]), [
  ["decision", "Edited decision", false], ["question", "Edited question", false],
]);
assert.throws(() => build("Planning", items, transcript, transcript + "\nChanged"), /current transcript/);
assert.throws(() => build("Planning", [{ ...items[0], source: "changed" }], transcript, transcript), /invalid/);
assert.throws(() => parse(json, "Action: Different"), /matched/);
assert.throws(() => parse(json.replace('"format":', '"format": "bad", "format":'), transcript), /unchanged/);
const modified = JSON.parse(json);
modified.items.push(modified.items[0]);
assert.throws(() => parse(JSON.stringify(modified, null, 2), transcript), /duplicate/);
modified.items.pop();
modified.items[0].text = "Unsafe\u202Etext";
assert.throws(() => parse(JSON.stringify(modified, null, 2), transcript), /invalid/);
assert.throws(() => parse("x".repeat(128 * 1024 + 1), transcript), /bounded/);
console.log("Portable meeting minutes checks passed");
