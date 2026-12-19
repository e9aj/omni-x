import { strict as assert } from "node:assert";
import { createHash, webcrypto } from "node:crypto";
import { readFileSync } from "node:fs";
import ts from "typescript";

if (!globalThis.crypto) globalThis.crypto = webcrypto;
const modules = new Map();
function load(name) {
  if (modules.has(name)) return modules.get(name).exports;
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
  } }).outputText;
  const module = { exports: {} };
  modules.set(name, module);
  new Function("module", "exports", "require", script)(module, module.exports, (path) => load(path.slice(2)));
  return module.exports;
}
const { planBackupNoteDestinations: plan, matchesReviewedBackupPlan: matches } = load("backup-note-destination-plan");
const hash = (value) => createHash("sha256").update(value).digest("hex");
const items = ["missing", "identical", "different"].map((name) => ({
  note: { path: `old/${name}.md`, sha256: hash("same"), bytes: 4 }, destination: `new/${name}.md`,
}));
const reads = [];
async function read(path) {
  reads.push(path);
  if (path.includes("missing")) throw new Error("Brain note not found");
  return { path, content: path.includes("identical") ? "same" : "else" };
}
const result = await plan(items, read);
assert.deepEqual(result.map((entry) => entry.status), ["missing", "identical", "different"]);
assert.deepEqual(reads, items.map((item) => item.destination));
assert.equal(matches(result, result), false);
const safe = result.slice(0, 2);
assert.equal(matches(safe, safe), true);
assert.equal(matches(safe, [safe[0], { ...safe[1], status: "missing" }]), false);
assert.equal(matches(safe, [{ ...safe[0], sha256: hash("other") }, safe[1]]), false);
await assert.rejects(plan([items[0]], async () => { throw new Error("unavailable"); }), /could not be checked/);
await assert.rejects(plan([items[0]], async () => ({ path: "wrong.md", content: "same" })), /Invalid readback/);
for (const path of ["../bad.md", "NUL.md", "attachments/a.md", ".history/a.md", "x:stream.md"]) {
  await assert.rejects(plan([{ ...items[0], destination: path }], async () => assert.fail("unexpected read")), /unique valid/);
}
await assert.rejects(plan([items[0], { ...items[0], destination: items[0].destination.toUpperCase() }], read), /unique valid/);
console.log("backup destination plan checks passed");
