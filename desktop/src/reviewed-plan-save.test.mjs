import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

// Exercise the actual component handlers without opening a native dialogue.
function component(file, dependencies) {
  const slots = [];
  let cursor = 0;
  let effects = [];
  const react = {
    useState(initial) {
      const index = cursor++;
      if (!(index in slots)) slots[index] = initial;
      return [slots[index], value => { slots[index] = typeof value === "function" ? value(slots[index]) : value; }];
    },
    useRef(initial) {
      const index = cursor++;
      if (!(index in slots)) slots[index] = { current: initial };
      return slots[index];
    },
    useEffect(effect, deps) {
      const index = cursor++;
      const previous = slots[index];
      if (!previous || !deps || deps.some((value, i) => value !== previous.deps[i])) {
        effects.push(() => { previous?.cleanup?.(); slots[index] = { deps, cleanup: effect() }; });
      }
    },
  };
  const jsx = (type, props) => ({ type, props });
  const source = readFileSync(new URL(`./${file}.tsx`, import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
  } }).outputText;
  const module = { exports: {} };
  new Function("module", "exports", "require", code)(module, module.exports, id => {
    if (id === "react") return react;
    if (id === "react/jsx-runtime") return { jsx, jsxs: jsx, Fragment: Symbol.for("fragment") };
    if (!(id in dependencies)) throw new Error(`Unexpected import ${id}`);
    return dependencies[id];
  });
  return {
    render(props) {
      cursor = 0; effects = [];
      const tree = (module.exports.default ?? module.exports.BackupBatchPlanFile)(props);
      effects.forEach(run => run());
      return tree;
    },
  };
}

function find(tree, predicate) {
  if (!tree || typeof tree !== "object") return undefined;
  if (Array.isArray(tree)) return tree.map(child => find(child, predicate)).find(Boolean);
  if (predicate(tree)) return tree;
  return find(tree.props?.children, predicate);
}
function button(tree, label) {
  const result = find(tree, node => node.type === "button" && node.props.children === label);
  assert.ok(result, `Missing button ${label}`);
  return result.props;
}
function checkbox(tree, index = 0) {
  let count = 0;
  const result = find(tree, node => node.type === "input" && node.props.type === "checkbox" && count++ === index);
  assert.ok(result);
  return result.props;
}
const settle = () => new Promise(resolve => setImmediate(resolve));

test("backup export requires consent, preserves cancelled preview and uses native kind", async () => {
  const calls = [];
  let result = false;
  const view = component("BackupBatchPlanFile", {
    "./backup-batch-plan-file": { exportBackupPlan: batch => JSON.stringify(batch), importBackupPlan: () => [] },
    "./save-reviewed-json": { saveReviewedJson: async (...args) => { calls.push(args); return result; } },
  });
  const props = { archive: "fixture", listing: [{}], batch: [{ path: "note.md" }], onImport: () => true };
  const render = () => view.render(props);
  button(render(), "Preview batch plan for saving").onClick();
  assert.equal(button(render(), "Save reviewed plan as a new file").disabled, true);
  checkbox(render()).onChange({ target: { checked: true } });
  button(render(), "Save reviewed plan as a new file").onClick(); await settle();
  assert.deepEqual(calls, [["backup-plan", '[{"path":"note.md"}]']]);
  assert.equal(checkbox(render()).checked, false);
  result = true;
  checkbox(render()).onChange({ target: { checked: true } });
  button(render(), "Save reviewed plan as a new file").onClick(); await settle();
  assert.equal(calls.length, 2);
  assert.equal(find(render(), node => node.type === "textarea"), undefined);
});

test("migration export clears consent on failure and rejects stale preview", async () => {
  const calls = [];
  const view = component("MigrationPortablePlan", {
    "./migration-portable-plan": { encodeMigrationPortablePlan: async plan => JSON.stringify(plan) },
    "./save-reviewed-json": { saveReviewedJson: async (...args) => { calls.push(args); throw new Error("fixture"); } },
  });
  let props = { plan: { folder: "first" }, disabled: false, onImport: () => true };
  const render = () => view.render(props);
  render(); button(render(), "Prepare saved plan for export").onClick(); await settle();
  checkbox(render()).onChange({ target: { checked: true } });
  button(render(), "Save reviewed plan as a new file").onClick(); await settle();
  assert.deepEqual(calls, [["migration-plan", '{"folder":"first"}']]);
  assert.equal(checkbox(render()).checked, false);
  props = { ...props, plan: { folder: "changed" } };
  assert.equal(find(render(), node => node.type === "textarea"), undefined);
});

test("PNG receipt requires separate consent and a current screenshot", async () => {
  const calls = [];
  const source = { blob: new Blob(["fixture"]), revision: 1, width: 1, height: 1 };
  let current = source;
  const receipt = { format: "omnix-screen-png-receipt", version: 1, sha256: "a".repeat(64), bytes: 45, width: 1, height: 1 };
  const view = component("ScreenPngExport", {
    "@tauri-apps/api/core": { invoke: async () => true },
    "./screen-png-export": { encodeReviewedScreenPng: async () => source.blob, screenExportSourceMatches: (a, b) => a === b },
    "./screen-png-receipt": { createScreenPngReceipt: async () => receipt },
    "./ScreenPngReadback": {},
    "./ScreenPngRegionReview": {},
    "./save-reviewed-json": { saveReviewedJson: async (...args) => { calls.push(args); return false; } },
  });
  const render = () => view.render({ source, readCurrent: () => current, disabled: false, lineage: null });
  render(); button(render(), "Prepare exact PNG preview").onClick(); await settle();
  checkbox(render()).onChange({ target: { checked: true } });
  button(render(), "Save reviewed PNG as a new file").onClick(); await settle();
  assert.equal(button(render(), "Save reviewed PNG receipt as a new file").disabled, true);
  checkbox(render(), 1).onChange({ target: { checked: true } });
  button(render(), "Save reviewed PNG receipt as a new file").onClick(); await settle();
  assert.deepEqual(calls, [["screen-png-receipt", JSON.stringify(receipt, null, 2)]]);
  checkbox(render(), 1).onChange({ target: { checked: true } });
  current = { ...source, revision: 2 };
  button(render(), "Save reviewed PNG receipt as a new file").onClick(); await settle();
  assert.equal(calls.length, 1);
});

test("region receipt saves the exact reviewed metadata and clears consent on cancellation", async () => {
  const calls = [];
  const receipt = { format: "omnix-screen-png-region-review", version: 1, png: { width: 1, height: 1 }, regions: [] };
  const view = component("ScreenPngRegionReceiptReview", {
    "./screen-png-region-receipt": { createScreenRegionReceipt: async () => receipt },
    "./screen-png-readback": { SCREEN_PNG_READBACK_LIMIT: 100 },
    "./save-reviewed-json": { saveReviewedJson: async (...args) => { calls.push(args); return false; } },
  });
  const props = { png: new Blob(["fixture"]), results: [{}], disabled: false, onRestore: async () => true };
  const render = () => view.render(props);
  render(); button(render(), "Prepare checked region receipt").onClick(); await settle();
  assert.equal(button(render(), "Save reviewed region receipt as a new file").disabled, true);
  checkbox(render()).onChange({ target: { checked: true } });
  button(render(), "Save reviewed region receipt as a new file").onClick(); await settle();
  assert.deepEqual(calls, [["screen-region-receipt", JSON.stringify(receipt, null, 2)]]);
  assert.equal(checkbox(render()).checked, false);
});

test("batch receipt saves only the reviewed JSON and requires fresh consent after cancellation", async () => {
  const calls = [];
  const view = component("MigrationBatchReceiptReview", {
    "@tauri-apps/api/core": { invoke: async () => { throw new Error("Unexpected access"); } },
    "./migration-batch-receipt-plan": { encodeMigrationBatchReceipt: async () => '{"fixture":true}' },
    "./migration-batch-repair": {},
    "./migration-receipt-difference": {},
    "./MigrationReceiptDifference": {},
    "./migration-provenance-recovery": {},
    "./save-reviewed-json": { saveReviewedJson: async (...args) => { calls.push(args); return false; } },
  });
  let props = { sourcePath: "fixture.zip", sourceHash: "a".repeat(64), receipts: [{}], disabled: false, onOpenSource: () => {} };
  const render = () => view.render(props);
  render(); button(render(), "Prepare current batch receipt").onClick(); await settle();
  assert.equal(button(render(), "Save reviewed receipt").disabled, true);
  checkbox(render()).onChange({ target: { checked: true } });
  button(render(), "Save reviewed receipt").onClick(); await settle();
  assert.deepEqual(calls, [["migration-batch-receipt", '{"fixture":true}']]);
  assert.equal(checkbox(render()).checked, false);
  checkbox(render()).onChange({ target: { checked: true } });
  props = { ...props, sourcePath: "changed.zip" }; render();
  assert.equal(find(render(), node => node.type === "textarea"), undefined);
});

test("passage plan save reports failure without retaining consent or accepting a changed draft", async () => {
  const calls = [];
  const view = component("MigrationPassagePlanTransfer", {
    "./migration-passage-plan": { encodeMigrationPassagePlan: async () => '{"fixture":true}' },
    "./save-reviewed-json": { saveReviewedJson: async (...args) => { calls.push(args); throw new Error("fixture"); } },
  });
  let props = { path: "fixture.zip", id: "id@1", sha: "a".repeat(64), draft: {}, reviewed: true, disabled: false };
  const render = () => view.render(props);
  render(); button(render(), "Prepare reviewed passage plan").onClick(); await settle();
  checkbox(render()).onChange({ target: { checked: true } });
  button(render(), "Save reviewed passage plan").onClick(); await settle();
  assert.deepEqual(calls, [["migration-passage-plan", '{"fixture":true}']]);
  assert.equal(checkbox(render()).checked, false);
  assert.equal(button(render(), "Save reviewed passage plan").disabled, true);
  props = { ...props, draft: {} };
  assert.equal(find(render(), node => node.type === "textarea"), undefined);
});
