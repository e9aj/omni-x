import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./migration-provenance-recovery.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { rebindMigrationProvenance: rebind } = module.exports;
const sha = "a".repeat(64);
const footer = quoted => `\n\n---\nSource export: \`${quoted}\`\nSource SHA-256: \`${sha}\`\n`;
const note = "Reviewed text" + footer('"new.json"');
assert.equal(rebind(note, "new.json", "old.json", sha), "Reviewed text" + footer('"old.json"'));
assert.equal(rebind(note, "new.json", "old`😀.json", sha),
  "Reviewed text" + footer('"old\\u0060\\ud83d\\ude00.json"'));
assert.throws(() => rebind(note, "wrong.json", "old.json", sha));
assert.throws(() => rebind(note, "new.json", "bad\npath", sha));
assert.throws(() => rebind(note, "new.json", "old.json", "b".repeat(64)));
assert.throws(() => rebind(note + "trailing", "new.json", "old.json", sha));
console.log("Migration provenance recovery checks passed");
