import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import { fileURLToPath } from "node:url";

const server = await createServer({ root: fileURLToPath(new URL("../", import.meta.url)),
  server: { middlewareMode: true, hmr: false, watch: null }, appType: "custom" });
try {
  const { GoalOutlineFileReview } = await server.ssrLoadModule("/src/GoalOutlineFileReview.tsx");
  const { default: DiagnosticsExportReview } = await server.ssrLoadModule("/src/DiagnosticsExportReview.tsx");
  const goal = renderToStaticMarkup(createElement(GoalOutlineFileReview, {
    objective: "Synthetic objective", criteria: "Review fixture", disabled: false, onStage() {}, exportOnly: true,
  }));
  assert.match(goal, /Preview outline export/);
  assert.doesNotMatch(goal, /Save reviewed outline|type="file"/);
  const disabled = renderToStaticMarkup(createElement(GoalOutlineFileReview, {
    objective: "Synthetic objective", criteria: "Review fixture", disabled: true, onStage() {},
  }));
  assert.match(disabled, /<fieldset disabled=""/);
  const diagnostics = renderToStaticMarkup(createElement(DiagnosticsExportReview, { snapshot: {
    version: "1.2.3", database_check: "passed", captured_at: 1, queued_jobs: 0,
    running_jobs: 0, active_goals: 0, queue_items_needing_review: 0,
  } }));
  assert.match(diagnostics, /Preview sanitised JSON/);
  assert.match(diagnostics, /Runtime version/);
  assert.doesNotMatch(diagnostics, /Save reviewed JSON|Download reviewed JSON/);
  console.log("Reviewed JSON export view checks passed");
} finally { await server.close(); }
