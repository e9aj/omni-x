import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

// Load the actual view without opening a listener or contacting any provider.
const server = await createServer({ server: { middlewareMode: true, hmr: false, watch: null }, appType: "custom" });
try {
  const { default: ModelsView } = await server.ssrLoadModule("/src/ModelsView.tsx");
  const noop = () => {};
  const props = { Boundary: ({ children }) => children, status: { connected: true }, provider: "omniroute", model: "fixture",
    routingMode: "FREE", models: [{ id: "fixture", owned_by: "local", free: true, capabilities: {} }], modelsLoading: false,
    providerCredentialState: {}, setProvider: noop, setModel: noop, setRoutingMode: noop, setModels: noop,
    setModelsError: noop, setModelsRefresh: noop, setNvidiaCredentialMessage: noop, setProviderCredentialRefresh: noop };
  const render = (overrides = {}) => renderToStaticMarkup(createElement(ModelsView, { ...props, ...overrides }));
  const local = render();
  assert.match(local, /Available models/);
  assert.match(local, /Strict Free/);
  assert.match(local, /fixture/);
  assert.doesNotMatch(local, /NVIDIA API key<input/);
  const nvidia = render({ provider: "nvidia", routingMode: "SMART", models: [], providerCredentialState: { nvidia: { stored_locally: true } } });
  assert.match(nvidia, /type="password"/);
  assert.match(nvidia, /Remove saved key/);
  assert.match(nvidia, /hosted Nemotron inference is disabled/i);
  const offline = render({ status: { connected: false }, models: [] });
  assert.match(offline, /Connect the local runtime/);
  console.log("Models view rendering checks passed");
} finally { await server.close(); }
