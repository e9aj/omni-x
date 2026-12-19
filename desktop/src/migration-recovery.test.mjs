import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./migration-recovery.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { migrationDestinationsAvailable, readMigrationRecovery, writeMigrationRecovery,
  migrationRecoveryMatches, MIGRATION_RECOVERY_KEY } = module.exports;

const pending = [{ path: "imports/Café.md", conversation_id: "fixture@0", source_sha256: "a".repeat(64), content_sha256: "b".repeat(64) }];
assert.equal(migrationDestinationsAvailable([], []), false);
assert.equal(migrationDestinationsAvailable(["imports/new.md"], pending), true);
assert.equal(migrationDestinationsAvailable(["IMPORTS/CAFÉ.MD"], pending), false);
assert.equal(migrationDestinationsAvailable(["imports/Cafe\u0301.md"], pending), false);
assert.equal(migrationDestinationsAvailable(["imports/new.md", "IMPORTS/NEW.MD"], []), false);
assert.equal(migrationDestinationsAvailable(["imports/one.md", "imports/two.md"], pending), true);
let saved = null;
const store = { getItem: () => saved, setItem: (_key, value) => { saved = value; }, removeItem: () => { saved = null; } };
writeMigrationRecovery(store, pending);
assert.equal(JSON.parse(saved).notes[0].conversation_id, undefined);
assert.equal(saved.includes("fixture@0"), false);
const recovered = readMigrationRecovery(store);
assert.equal(recovered[0].path, pending[0].path);
assert.equal(recovered[0].conversation_id, "");
assert.equal(migrationRecoveryMatches(recovered, pending), true);
assert.equal(migrationDestinationsAvailable(["imports/Cafe\u0301.md"], recovered), false);
assert.throws(() => writeMigrationRecovery({ getItem: () => null, setItem: () => { throw new Error("storage blocked"); }, removeItem: () => undefined }, pending), /storage blocked/);
saved = JSON.stringify({ version: 1, notes: [
  { path: "imports/Café.md", source_sha256: "a".repeat(64), content_sha256: "b".repeat(64) },
  { path: "IMPORTS/CAFE\u0301.md", source_sha256: "a".repeat(64), content_sha256: "b".repeat(64) },
] });
assert.throws(() => readMigrationRecovery(store));
saved = "{broken";
assert.throws(() => readMigrationRecovery(store));
assert.equal(MIGRATION_RECOVERY_KEY, "omnix-conversation-note-recovery-v1");
writeMigrationRecovery(store, []);
assert.equal(saved, null);
console.log("migration destination recovery checks passed");
