import assert from "node:assert/strict";
import { performance } from "node:perf_hooks";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const server = await createServer({ root: fileURLToPath(new URL("../", import.meta.url)), server: { middlewareMode: true }, appType: "custom" });
try {
  const { default: Icon, createNavigationIconPaths } = await server.ssrLoadModule("/src/NavigationIcon.tsx");
  const names = Object.keys(createNavigationIconPaths());
  const legacy = ({ name, size = 18 }) => {
    const paths = createNavigationIconPaths();
    return createElement("svg", { "aria-hidden": "true", width: size, height: size, viewBox: "0 0 24 24",
      fill: "none", stroke: "currentColor", strokeWidth: "1.7", strokeLinecap: "round", strokeLinejoin: "round" }, paths[name] ?? paths.chat);
  };
  for (const name of [...names, "unknown"]) {
    for (const size of [15, 18]) {
      assert.equal(renderToStaticMarkup(createElement(Icon, { name, size })), renderToStaticMarkup(legacy({ name, size })));
    }
    assert.equal(Icon({ name }).props.children, Icon({ name }).props.children, "SVG path catalogue should be reused");
  }
  assert.equal(Icon({ name: "unknown" }).props.children, Icon({ name: "chat" }).props.children);
  console.log("Navigation icon rendering and catalogue reuse checks passed");

  if (process.argv.includes("--benchmark")) {
    const workload = Array.from({ length: 40 }, (_, i) => names[i % names.length]);
    const run = (render) => {
      const start = performance.now();
      for (let round = 0; round < 100; round++) for (const name of workload) render({ name });
      return performance.now() - start;
    };
    for (let i = 0; i < 3; i++) { run(legacy); run(Icon); }
    const before = [], after = [];
    for (let i = 0; i < 9; i++) {
      if (i % 2) { after.push(run(Icon)); before.push(run(legacy)); }
      else { before.push(run(legacy)); after.push(run(Icon)); }
    }
    const median = (values) => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];
    console.log(JSON.stringify({ scope: "Synthetic React element construction in Vite development mode, excluding DOM and WebView", icons_per_sample: 4000,
      samples: 9, previous_median_ms: median(before), cached_median_ms: median(after) }, null, 2));
  }
} finally {
  await server.close();
}
