import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./queue-draft.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { stoppedTaskAttachments, prepareStoppedTaskFollowUp } = module.exports;
assert.deepEqual(stoppedTaskAttachments(["notes/a.md", "", "notes/b.md"], 0), ["notes/a.md", "notes/b.md"]);
assert.equal(stoppedTaskAttachments(["", ""], 2), undefined);
assert.throws(() => stoppedTaskAttachments(["notes/a.md"], 1));
assert.throws(() => stoppedTaskAttachments(["a", "a"], 0));
assert.throws(() => stoppedTaskAttachments([], 4));
assert.throws(() => prepareStoppedTaskFollowUp("revision", "already-queued"));
assert.equal(prepareStoppedTaskFollowUp(" revision "), "revision");
