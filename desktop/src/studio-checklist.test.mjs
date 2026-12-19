import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./studio-checklist.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { previewStudioChecklist: preview, reviewedStudioChecklist: reviewed, parseStudioChecklistMarkdown: parse } = module.exports;
const items = [{ text: "Review <script>", done: true }, { text: "Check *draft*", done: false }];
const result = preview("Fixture", items);
assert.equal(result.completed, 1);
assert.equal(result.total, 2);
assert.ok(result.text.includes("- [x] Review &lt;script&gt;"));
assert.ok(result.text.includes("- [ ] Check \\*draft\\*"));
assert.equal(reviewed(result, "Fixture", items).text, result.text);
assert.throws(() => reviewed(result, "Fixture", [{ ...items[0], done: false }, items[1]]), /changed/);
assert.throws(() => preview("Fixture", []));
assert.throws(() => preview("Fixture", [{ text: "bad\nheading", done: false }]));
assert.throws(() => preview("Fixture", Array(31).fill(items[0])));
const special = { title: "Review [A] & <B>", items: [
  { text: "Check \\ path, &lt;literal&gt; and café", done: true },
  { text: "Review *draft* | [link](target)", done: false },
] };
const snapshot = preview(special.title, special.items).text;
assert.deepEqual(parse(snapshot), special);
assert.throws(() => parse(snapshot.replace("1 of 2", "2 of 2")), /unchanged/);
assert.throws(() => parse(snapshot.replace("- [x]", "- [X]")), /unchanged/);
assert.throws(() => parse(snapshot + "extra"), /unchanged/);
assert.throws(() => parse(snapshot.replace("café", "<script>")), /unchanged/);
assert.throws(() => parse("x".repeat(100_001)), /valid/);
console.log("Studio checklist checks passed");
