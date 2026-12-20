import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./guardian-finding-lineage.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { parseFindingLineage } = module.exports;
const id = (n) => `00000000-0000-0000-0000-${String(n).padStart(12, "0")}`;
const row = { assessment_id: id(3), finding_id: id(4), assessment_title: "Earlier assessment", title: "Earlier finding",
  severity: "low", state: "triaged", updated: 12 };
const data = { assessment_id: id(1), finding_id: id(2), updated: 20, ancestors: [row], truncated: false,
  provenance: "saved_links_current_metadata_not_historical_verification" };
const parse = (value) => parseFindingLineage(value, id(1), id(2), 20);
assert.deepEqual(parse(data), data);
for (const change of [{ updated: 21 }, { finding_id: id(8) }, { truncated: true }, { provenance: "verified" },
  { ancestors: [row, row] }, { ancestors: [{ ...row, finding_id: "bad" }] },
  { ancestors: [{ ...row, observation: "private" }] }, { ancestors: [{ ...row, state: "verified" }] },
  { ancestors: [{ ...row, title: "bad\ntext" }] }]) assert.throws(() => parse({ ...data, ...change }));
console.log("Guardian finding lineage checks passed");
