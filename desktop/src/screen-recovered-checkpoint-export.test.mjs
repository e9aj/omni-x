import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function load(name, dependencies = {}) {
  const source = readFileSync(new URL(`./${name}.ts`, import.meta.url), "utf8");
  const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", script)(module, module.exports, path => {
    if (!(path in dependencies)) throw new Error(`Unexpected dependency ${path}`);
    return dependencies[path];
  });
  return module.exports;
}
const redaction = load("screen-redaction");
const scan = load("screen-sensitive-scan", { "./screen-redaction.ts": redaction });
const checkpoint = load("screen-text-checkpoint", { "./screen-sensitive-scan.ts": scan });
const handoff = load("screen-recovered-checkpoint-export", { "./screen-text-checkpoint": checkpoint });
const draft = { revision: 2, checkpointSha256: "a".repeat(64), text: "Reviewed public text", history: { past: ["private history"] } };

test("recovered export contains only the edited text and a fresh verifiable fingerprint", async () => {
  const review = await handoff.prepareRecoveredCheckpointExport(draft);
  const json = await handoff.confirmRecoveredCheckpointExport(review, draft);
  const parsed = await checkpoint.readScreenTextCheckpoint(new TextEncoder().encode(json));
  assert.equal(parsed.text, draft.text);
  assert.deepEqual(Object.keys(parsed), ["format", "version", "text", "sha256"]);
  assert.notEqual(parsed.sha256, draft.checkpointSha256);
  assert.ok(!json.includes("private history"));
  assert.ok(!json.includes(draft.checkpointSha256));
});

test("changed drafts, tampered previews and private text fail closed", async () => {
  const review = await handoff.prepareRecoveredCheckpointExport(draft);
  for (const change of [{ revision: 3 }, { checkpointSha256: "b".repeat(64) }, { text: "Changed" }]) {
    assert.equal(handoff.recoveredCheckpointExportMatches(review, { ...draft, ...change }), false);
    await assert.rejects(handoff.confirmRecoveredCheckpointExport(review, { ...draft, ...change }), /changed/);
  }
  await assert.rejects(handoff.confirmRecoveredCheckpointExport({ ...review, json: "tampered" }, draft), /changed/);
  await assert.rejects(handoff.prepareRecoveredCheckpointExport({ ...draft, text: "password=example" }), /private patterns/);
  await assert.rejects(handoff.prepareRecoveredCheckpointExport({ ...draft, revision: -1 }), /invalid/);
});
