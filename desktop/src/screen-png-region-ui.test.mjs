import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import { fileURLToPath } from "node:url";

const server = await createServer({ root: fileURLToPath(new URL("../", import.meta.url)),
  server: { middlewareMode: true, hmr: false, watch: null }, appType: "custom" });
try {
  const { default: ScreenPngExport } = await server.ssrLoadModule("/src/ScreenPngExport.tsx");
  const { default: ScreenPngRegionReview } = await server.ssrLoadModule("/src/ScreenPngRegionReview.tsx");
  const blob = new Blob(["synthetic preview bytes"], { type: "image/png" });
  const exportView = renderToStaticMarkup(createElement(ScreenPngExport, {
    source: { blob, revision: 1, width: 1, height: 1 },
    readCurrent: () => ({ blob, revision: 1, width: 1, height: 1 }),
    disabled: false, lineage: null,
  }));
  assert.match(exportView, /Export reviewed screenshot/);
  assert.match(exportView, /Check opaque black pixels in selected PNG regions/);
  assert.match(exportView, /Export or reopen a local PNG region review/);
  assert.match(exportView, /Choose saved PNG/);
  assert.doesNotMatch(exportView, /Save reviewed region receipt as a new file/);

  const withoutScreenshot = renderToStaticMarkup(createElement(ScreenPngRegionReview, {
    reference: null, disabled: false,
  }));
  assert.match(withoutScreenshot, /Choose saved PNG/);
  assert.match(withoutScreenshot, /Choose region receipt JSON/);
  assert.doesNotMatch(withoutScreenshot, /Use prepared PNG/);
  console.log("Screen PNG region journey checks passed");
} finally { await server.close(); }
