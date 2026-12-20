import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("./guardian-selected-report.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { selectedGuardianReport: report, selectedGuardianReportStillCurrent: current } = module.exports;
const assessmentId = "12345678-1234-4234-8234-123456789abc";
const findingId = "12345678-1234-4234-8234-123456789def";
const otherId = "22345678-1234-4234-8234-123456789def";
const finding = {
  id: findingId, assessment_id: assessmentId, severity: "high", state: "triaged",
  title: "Example title", target: "workspace://current", summary: "Example summary",
  recommendation: "Example guidance", source: "private source",
  remediation: { owner: "Team", due_date: "2026-12-31", plan: "Example plan", verification_note: "private evidence" },
  latest_retest: { observation: "private retest" },
};
const assessment = { id: assessmentId, updated: 123, title: "private assessment", targets: ["private target"], findings: [finding, { ...finding, id: otherId, title: "other finding" }] };
const minimal = report(assessment, [findingId], []);
assert.match(minimal.text, /Severity: high/);
assert.doesNotMatch(minimal.text, /Example|private|workspace|other finding/);
const full = report(assessment, [findingId], ["title", "guidance", "target", "plan"]);
for (const value of ["Example title", "Example summary", "Example guidance", "workspace://current", "Example plan", "2026-12-31"]) assert.ok(full.text.includes(value));
assert.doesNotMatch(full.text, /private|other finding/);
assert.equal(current(full, assessment), true);
assert.equal(current(full, { ...assessment, updated: 124 }), false);
assert.equal(current(full, { ...assessment, findings: [{ ...finding, summary: "changed" }] }), false);
assert.equal(current(full, { ...assessment, findings: [] }), false);
assert.equal(current(minimal, { ...assessment, findings: [{ ...finding, summary: "changed" }] }), true);
const hostile = report({ ...assessment, findings: [{ ...finding, summary: "password=synthetic-value\nContact test@example.org\n~~~\n<script>alert(1)</script>" }] }, [findingId], ["guidance"]);
assert.doesNotMatch(hostile.text, /synthetic-value|test@example\.org/);
assert.match(hostile.text, /~~~~text/);
for (const bad of [
  { ...finding, assessment_id: otherId }, { ...finding, severity: "high<script>" },
  { ...finding, state: "unknown" }, { ...finding, summary: "x".repeat(2001) },
]) assert.throws(() => report({ ...assessment, findings: [bad] }, [findingId], ["guidance"]));
assert.throws(() => report({ ...assessment, findings: [finding, finding] }, [findingId], []));
assert.throws(() => report(assessment, [], []));
assert.throws(() => report(assessment, [findingId, findingId], []));
assert.throws(() => report(assessment, [findingId], ["unexpected"]));
assert.throws(() => report({ ...assessment, findings: [{ ...finding, title: "~".repeat(65) }] }, [findingId], ["title"]));
console.log("Selected Guardian report checks passed");
