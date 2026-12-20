import { strict as assert } from "node:assert";
import { buildSync } from "esbuild";
import { fileURLToPath } from "node:url";

const code = buildSync({ entryPoints: [fileURLToPath(new URL("./workflow-definition.ts", import.meta.url))],
  bundle: true, platform: "node", format: "cjs", write: false }).outputFiles[0].text;
const module = { exports: {} };
new Function("module", "exports", code)(module, module.exports);
const { workflowDefinition } = module.exports;
const node = (action, payload) => ({ id: action, action, x: 0, y: 0, depends_on: [], payload });
assert.deepEqual(workflowDefinition([
  node("agent", { prompt: "review", text: "unused" }),
  node("text", { operation: "replace", source_step: "agent", find: "a", replace: "b", text: "unused" }),
  node("approval", { action: "review", prompt: "unused" }),
  node("external_agent", { prompt: "review", model: "local", connection_id: "fixture", text: "unused" }),
]).nodes.map(item => item.payload), [
  { prompt: "review" }, { operation: "replace", source_step: "agent", find: "a", replace: "b" },
  { action: "review" }, { prompt: "review", model: "local", connection_id: "fixture" },
]);
assert.deepEqual(workflowDefinition([node("text", {})]).nodes[0].payload, { operation: "literal", text: "" });
console.log("Workflow definition checks passed");
