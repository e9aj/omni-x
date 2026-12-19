import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./markdown-page-list.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseMarkdownPages: parse } = module.exports;
assert.deepEqual(parse("1, 3, 7", 7), [1, 3, 7]);
for (const input of ["", "0", "1,1", "3,1", "1,", "2.5", "1,8", "1;3", "1,2,3,4,5,6,7,8,9,10,11"]) {
  assert.equal(parse(input, 7), undefined);
}
console.log("markdown page list checks passed");
