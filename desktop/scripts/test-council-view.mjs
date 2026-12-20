import assert from "node:assert/strict";
import { after, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const server = await createServer({
  configFile: false,
  appType: "custom",
  server: { middlewareMode: true, hmr: false },
  esbuild: { jsx: "automatic" },
  optimizeDeps: { noDiscovery: true, include: [] },
});
after(() => server.close());
const { CouncilView } = await server.ssrLoadModule("/src/CouncilView.tsx");
const noop = () => {};
const base = {
  councilMode: "standard", setCouncilMode: noop,
  councilModels: "", setCouncilModels: noop,
  councilPrompt: "Compare claims", setCouncilPrompt: noop,
  prepareEvidenceCheckPrompt: noop, councilSources: [], setCouncilSources: noop,
  setCouncilResult: noop, councilResult: undefined, status: { connected: true },
  running: false, runCouncil: noop, temporarySession: false,
};
const render = (overrides = {}) => renderToStaticMarkup(createElement(CouncilView, { ...base, ...overrides }));

test("Council preserves input and requires sources for Research", () => {
  const standard = render();
  assert.match(standard, /aria-label="Council prompt"/);
  assert.match(standard, /Compare claims/);
  assert.match(standard, /Run Council/);
  assert.doesNotMatch(standard, /type="submit" disabled/);
  assert.match(render({ councilMode: "research" }), /type="submit" disabled/);
  assert.doesNotMatch(render({ councilMode: "research", councilSources: [{ source_id: "one", url: "https://example.test" }] }), /type="submit" disabled/);
  assert.match(render({ status: { connected: false } }), /type="submit" disabled/);
});

test("Council shows temporary-session disclosure and source evidence", () => {
  const html = render({
    temporarySession: true,
    councilResult: {
      answer: "Summary", session_id: "s", mode: "research",
      selection_basis: "discovery_and_local_probe_health",
      sources: [{ reference: "S1", url: "https://example.test", excerpt: "Evidence", sha256: "abc" }],
      citation_check: { referenced: ["S1"], unknown: [] },
      candidates: [{ provider: "local", model: "test", content: "Response", content_truncated: false, latency_ms: 12, input_tokens: 3, output_tokens: 4, usage_reported: true }],
    },
  });
  for (const expected of ["Temporary Council", "Evidence", "abc", "references map to S1", "7 reported tokens", "Compare this model response"]) {
    assert.ok(html.includes(expected), expected);
  }
});

test("Council does not display unreported token counts as measured usage", () => {
  const html = render({ councilResult: {
    answer: "Summary", session_id: "s", mode: "standard", sources: [],
    citation_check: { referenced: [], unknown: [] },
    candidates: [{ provider: "local", model: "test", latency_ms: 12,
      input_tokens: 3, output_tokens: 4, usage_reported: false }],
  } });
  assert.match(html, /Token usage unavailable/);
  assert.doesNotMatch(html, /7 reported tokens/);
});
