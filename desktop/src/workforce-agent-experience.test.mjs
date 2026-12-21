import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("./workforce-agent-experience.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
} }).outputText;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { agentExperiencePage } = module.exports;
const agents = Array.from({ length: 23 }, (_, i) => ({
  team_name: i < 12 ? "Research" : "Operations", role: "Reviewer", agent_id: `agent-${i}`,
  workforce_revision: `revision-${i}`,
}));

test("saved agent evidence pages remain bounded and filter exact revision metadata", () => {
  assert.equal(agentExperiencePage(agents, "", 0).rows.length, 10);
  assert.equal(agentExperiencePage(agents, "", 2).rows.length, 3);
  assert.equal(agentExperiencePage(agents, "", 99).page, 2);
  assert.equal(agentExperiencePage(agents, "  research ", 1).rows.length, 2);
  assert.equal(agentExperiencePage(agents, "revision-22", 0).rows[0].agent_id, "agent-22");
  assert.equal(agentExperiencePage(agents, "missing", -1).total, 0);
  assert.equal(agentExperiencePage(agents, "missing", -1).page, 0);
});
