import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./backup-stage-receipt.ts", import.meta.url), "utf8");
const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", output)(module, module.exports);
const { requireBackupStageReceipt } = module.exports;

test("restore acceptance requires all exact stage safeguards", () => {
  assert.deepEqual(requireBackupStageReceipt({ stage_verified: true, live_cutover_supported: false,
    writes_confined_to_new_stage: true }), { stage_verified: true, live_cutover_supported: false,
    writes_confined_to_new_stage: true });
  for (const receipt of [null, [], { stage_verified: "true", live_cutover_supported: false, writes_confined_to_new_stage: true },
    { stage_verified: true, live_cutover_supported: true, writes_confined_to_new_stage: true },
    { stage_verified: true, live_cutover_supported: false, writes_confined_to_new_stage: false },
    { stage_verified: true, live_cutover_supported: false, writes_confined_to_new_stage: true, writes_performed: true },
    { stage_verified: true, writes_confined_to_new_stage: true }]) {
    assert.throws(() => requireBackupStageReceipt(receipt));
  }
});
