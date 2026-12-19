import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./migration-recovery.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { migrationDestinationsAvailable } = module.exports;

const pending = [{ path: "imports/Café.md", conversation_id: "fixture@0", source_sha256: "a".repeat(64), content_sha256: "b".repeat(64) }];
assert.equal(migrationDestinationsAvailable([], []), false);
assert.equal(migrationDestinationsAvailable(["imports/new.md"], pending), true);
assert.equal(migrationDestinationsAvailable(["IMPORTS/CAFÉ.MD"], pending), false);
assert.equal(migrationDestinationsAvailable(["imports/Cafe\u0301.md"], pending), false);
assert.equal(migrationDestinationsAvailable(["imports/new.md", "IMPORTS/NEW.MD"], []), false);
assert.equal(migrationDestinationsAvailable(["imports/one.md", "imports/two.md"], pending), true);
console.log("migration destination recovery checks passed");
