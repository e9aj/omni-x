import { lazy, Suspense, useRef, useState, type ComponentType, type Dispatch, type ReactNode, type SetStateAction } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { ModelInfo } from "./model-view-types";
import NemotronModelReview from "./NemotronModelReview";
import ModelToolProbe from "./ModelToolProbe";

const ModelProbeEvidence = lazy(() => import("./ModelProbeEvidence").then((module) => ({ default: module.ModelProbeEvidence })));
const NemotronLocalEndpoint = lazy(() => import("./NemotronLocalEndpoint"));
const NemotronReadinessReview = lazy(() => import("./NemotronReadinessReview"));
const ModelRoutingPreview = lazy(() => import("./ModelRoutingPreview"));
const GatewayAdmissionReview = lazy(() => import("./GatewayAdmissionReview"));

type Setter<T> = Dispatch<SetStateAction<T>>;
type ModelsViewProps = {
  Boundary: ComponentType<{ children: ReactNode; feature?: string }>;
  status: { connected: boolean }; provider: string; model: string; routingMode: string;
  models: ModelInfo[]; modelsError?: string; modelsLoading: boolean; gatewayAdmission?: unknown;
  providerCredentialState: Record<string, { stored_locally: boolean }>; nvidiaCredentialMessage?: string;
  setProvider: Setter<string>; setModel: Setter<string>; setRoutingMode: Setter<string>;
  setModels: Setter<ModelInfo[]>; setModelsError: Setter<string | undefined>; setModelsRefresh: Setter<number>;
  setNvidiaCredentialMessage: Setter<string | undefined>; setProviderCredentialRefresh: Setter<number>;
};

export default function ModelsView({
  Boundary, status, provider, model, routingMode, models, modelsError, modelsLoading, gatewayAdmission, providerCredentialState,
  nvidiaCredentialMessage, setProvider, setModel, setRoutingMode, setModels, setModelsError,
  setModelsRefresh, setNvidiaCredentialMessage, setProviderCredentialRefresh,
}: ModelsViewProps) {
  const nvidiaCredentialInput = useRef<HTMLInputElement>(null);
  const [nemotronSettingsRevision, setNemotronSettingsRevision] = useState(0);
  return (
          <section className="panel panel-models">
            <p className="eyebrow">Model discovery</p>
            <h2>Available models</h2>
            <div className="settings-grid">
              <label>Provider<select aria-label="Inference provider" value={provider} disabled={!status.connected || modelsLoading} onChange={(event) => {
                const next = event.target.value;
                if (next === "nemotron-local") {
                  if (routingMode === "FREE") { setModelsError("Strict Free blocks unverified local endpoints. Choose Smart or Performance first."); return; }
                  if (!window.confirm("Select local Nemotron? Review its saved loopback endpoint before refreshing models. Confirm you control the service and have reviewed its model, licensing and any forwarding or costs. OMNI-X sends no API key and does not verify the service's identity. Continue?")) return;
                }
                if (next === "nvidia") {
                  if (routingMode === "FREE") { setModelsError("Strict Free mode blocks NVIDIA NIM: the prototype trial has limited, account-specific access and may require paid subscription or credits after the allowance is exhausted. Change mode explicitly; separate paid-use approval is still required."); return; }
                  if (!window.confirm("NVIDIA marks this hosted endpoint as a free prototype for eligible Developer Program users, but access and per-account limits can change. OMNI-X cannot verify account pricing or enforce a spend cap, so hosted Nemotron inference is disabled. You may select the provider to review its read-only model catalogue. Do not send confidential, personal or sensitive data to the trial service; NVIDIA also restricts security testing of its API without written authorisation. Continue?")) return;
                }
                if (next === "chatgpt") {
                  if (routingMode === "FREE") { setModelsError("Strict Free mode blocks ChatGPT plan use. Choose Smart or Performance first."); return; }
                  if (!window.confirm("ChatGPT plan use shares your account's plan allowance. If you separately enabled app access to credits, those may be consumed. Review ChatGPT Settings → Usage. OMNI-X will ask before each request and will never fall back to API billing. Continue to connect this provider?")) return;
                }
                void invoke<{ provider: string; mode: string; model: string }>("backend_set_provider", { provider: next })
                  .then((result) => { setProvider(result.provider); setModel(result.model); setRoutingMode(result.mode); setModelsError(undefined); setModels([]); if (result.provider !== "nemotron-local") setModelsRefresh((value) => value + 1); })
                  .catch((error) => setModelsError(String(error)));
              }}>
                {provider && !["omniroute", "chatgpt", "nvidia", "nemotron-local"].includes(provider) && <option value={provider} disabled>{provider} · configured outside this screen</option>}
                {["omniroute", "chatgpt", "nvidia", "nemotron-local"].map((item) => <option key={item} value={item}>{item === "omniroute" ? "OMNI-X local gateway" : item === "chatgpt" ? "ChatGPT plan (Sign in with ChatGPT)" : item === "nemotron-local" ? "Nemotron · local NIM" : "NVIDIA NIM · catalogue only"}</option>)}
              </select></label>
              <label>Routing mode<select aria-label="Routing mode" value={routingMode} disabled={!status.connected} onChange={(event) => {
                const next = event.target.value;
                if (next === "FREE" && ["chatgpt", "nvidia", "nemotron-local"].includes(provider)) { setModelsError("Switch to a provider with verified free eligibility before enabling Strict Free mode."); return; }
                void invoke<{ mode: string }>("backend_set_mode", { mode: next })
                  .then((result) => { setRoutingMode(result.mode); setModelsError(undefined); })
                  .catch((error) => setModelsError(String(error)));
              }}><option value="FREE">Strict Free</option><option value="SMART">Smart</option><option value="PERFORMANCE">Performance</option></select></label>
            </div>
            {provider === "nemotron-local" && <Boundary feature="Local Nemotron endpoint"><Suspense fallback={<p role="status">Loading endpoint settings…</p>}><NemotronLocalEndpoint onSaved={() => { setModels([]); setModelsError(undefined); setNemotronSettingsRevision(value => value + 1); }} /></Suspense></Boundary>}
            {provider === "openrouter" && <p className="muted">The free NVIDIA Nemotron 3 Ultra endpoint prohibits personal or confidential information. OMNI-X blocks inference on that endpoint because conversations can include private workspace context. Its catalogue remains available for review. See the <a href="https://openrouter.ai/nvidia/nemotron-3-ultra-550b-a55b:free" target="_blank" rel="noreferrer">endpoint terms</a>.</p>}
            {provider === "chatgpt" && <p className="muted">ChatGPT plan inference uses the official Responses API. Eligibility remains unknown until a request succeeds; models are account-scoped. Every request asks for confirmation because app access to credits may be enabled in ChatGPT. No API-billing fallback is used. Strict Free mode blocks this route.</p>}
            {provider === "nvidia" && <p className="muted">NVIDIA lists <code>nvidia/nemotron-3-ultra-550b-a55b</code> on its hosted OpenAI-compatible API as a free prototype endpoint for eligible Developer Program members. Trial access and account limits can change. OMNI-X cannot verify account pricing or enforce a spend cap, so hosted Nemotron inference is disabled even when paid use is configured; model catalogue review remains read-only. Strict Free and tool calling remain blocked. To consider enabling inference later, the owner must verify the account's current terms and pricing and implement an enforceable request admission and spend limit. The downloaded model and self-hosted NIM have separate licence and deployment terms; this hosted selector does not configure a local NIM. Trial terms describe collection of session metrics/logs and use of content for service improvement. Do not send confidential, personal or sensitive data; do not use this trial endpoint for security testing unless NVIDIA has given written authorisation. Review the current <a href="https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b" target="_blank" rel="noreferrer">model page</a> and <a href="https://assets.ngc.nvidia.com/products/api-catalog/legal/NVIDIA%20API%20Trial%20Terms%20of%20Service.pdf" target="_blank" rel="noreferrer">trial terms</a> before connecting.</p>}
            {["nvidia", "nemotron-local"].includes(provider) && <NemotronModelReview local={provider === "nemotron-local"} />}
            {["nvidia", "nemotron-local"].includes(provider) && <Boundary feature="Nemotron route review"><Suspense fallback={<p role="status">Loading route review…</p>}>
              <NemotronReadinessReview key={`${provider}:${routingMode}:${model}:${nemotronSettingsRevision}`} provider={provider} connected={status.connected} />
            </Suspense></Boundary>}
            {provider === "nvidia" && <section className="provider-credential-manager" aria-label="NVIDIA NIM credential">
              <h3>NVIDIA API key</h3>
              <p className="muted">The key is sent only to OMNI-X's authenticated local runtime for encrypted credential storage. It is not put in WebView storage or settings. Saving does not contact NVIDIA; use Refresh models to make a separate read-only catalogue request. Removing a saved key does not clear an operating-system environment variable.</p>
              <form onSubmit={(event) => {
                event.preventDefault();
                const credential = nvidiaCredentialInput.current?.value ?? "";
                if (!credential) return;
                void invoke<{ stored_locally: boolean; verified: boolean }>("backend_provider_credential_action", { provider: "nvidia", action: "store", credential })
                  .then(() => { if (nvidiaCredentialInput.current) nvidiaCredentialInput.current.value = ""; setNvidiaCredentialMessage("Key stored locally. It has not been verified or used for inference; choose Refresh models for a read-only connection check."); setProviderCredentialRefresh((value) => value + 1); })
                  .catch((error) => setNvidiaCredentialMessage(String(error)));
              }}>
                <label>NVIDIA API key<input aria-label="NVIDIA API key" ref={nvidiaCredentialInput} type="password" autoComplete="new-password" maxLength={8192} /></label>
                <button type="submit" disabled={!status.connected}>Store key locally</button>
              </form>
              <p role="status">{nvidiaCredentialMessage ?? (providerCredentialState.nvidia?.stored_locally ? "A local credential record exists; account validity and billing have not been checked." : "No local NVIDIA credential record found." )}</p>
              {providerCredentialState.nvidia?.stored_locally && <button type="button" disabled={!status.connected} onClick={() => {
                if (!window.confirm("Remove the NVIDIA API key saved in OMNI-X's encrypted local store? This does not revoke NVIDIA-side keys or remove environment variables.")) return;
                void invoke<{ removed: boolean }>("backend_provider_credential_action", { provider: "nvidia", action: "remove", credential: null })
                  .then(() => { if (nvidiaCredentialInput.current) nvidiaCredentialInput.current.value = ""; setNvidiaCredentialMessage("The local saved key was removed. NVIDIA-side revocation and environment variables are not changed."); setProviderCredentialRefresh((value) => value + 1); })
                  .catch((error) => setNvidiaCredentialMessage(String(error)));
              }}>Remove saved key</button>}
            </section>}
            <p className="muted">
              This screen discovers local gateway models or models exposed for the selected ChatGPT account. Other configured API providers remain outside this desktop selector. Strict Free selects only verified free models; account-funded plan usage is a separate route.
            </p>
            {provider === "omniroute" && <p className="muted">Select a different free catalogue entry to update the gateway's saved free-model list for routing. Refresh models reads the current catalogue without changing the saved selection or running probes. Saved probe evidence comes from the explicit <code>omnix models probe</code> command. Probing sends synthetic requests through the configured gateway.</p>}
            <button disabled={!status.connected || modelsLoading} onClick={() => setModelsRefresh((value) => value + 1)}>Refresh models</button>
            {provider === "omniroute" && status.connected && !modelsLoading && gatewayAdmission !== undefined && (
              <Boundary feature="Gateway admission review"><Suspense fallback={<p role="status">Loading catalogue review…</p>}>
                <GatewayAdmissionReview snapshot={gatewayAdmission} selected={model} />
              </Suspense></Boundary>
            )}
            <Suspense fallback={<p role="status">Loading routing review…</p>}>
              <ModelRoutingPreview key={JSON.stringify([provider, model, routingMode])} connected={status.connected} />
            </Suspense>
            {modelsError && (
              <div className="model-error" role="alert">
                <p>{status.connected ? "Models could not be updated. Check the configured gateway and try again." : "Connect the local runtime to load models."}</p>
                <details><summary>Technical details</summary><pre>{modelsError}</pre></details>
              </div>
            )}
            {models.length === 0 && !modelsError && (
              <p className="muted">
                {!status.connected ? "Connect the local runtime to load models." : modelsLoading ? "Loading models…" : "No models returned. Check your gateway and refresh."}
              </p>
            )}
            {provider === "nemotron-local" && status.connected && !modelsLoading && !modelsError &&
              !models.some((item) => item.id === "nvidia/nemotron-3-ultra-550b-a55b") && (
              <p role="status">The local service does not list the reviewed Nemotron 3 Ultra model. Check its served model ID and refresh. Conversation content will not be sent.</p>
            )}
            {models.map((item) => (
              <article className="candidate" key={item.id}>
                <strong>{item.display_name || item.id}</strong>
                <span>
                  {provider === "nemotron-local" ? "Local service · cost and identity unverified" : item.billing_source === "chatgpt-plan" ? "ChatGPT plan · eligibility unknown" : `${item.owned_by} · ${item.free ? "FREE" : "paid/unverified"}`} ·
                  context {item.context_length ?? "unknown"}
                </span>
                {Object.entries(item.capabilities).some(([, supported]) => supported) && <small>Catalogue capabilities: {Object.entries(item.capabilities).filter(([, supported]) => supported).map(([capability]) => capability.replaceAll("_", " ")).join(" · ")}{item.capabilities.structured_output === false ? " · structured output unsupported on this endpoint" : ""}</small>}
                {provider === "omniroute" && item.free && <Suspense fallback={<small>Loading local probe evidence…</small>}><ModelProbeEvidence evidence={item.local_probe} /></Suspense>}
                {provider === "omniroute" && routingMode === "FREE" && item.free && item.capabilities.tool_calling === true && item.tool_probe_scope && item.tool_probe_gateway && <ModelToolProbe model={item.id} scope={item.tool_probe_scope} gateway={item.tool_probe_gateway} connected={status.connected} onComplete={() => setModelsRefresh(value => value + 1)} />}
                {model === item.id && provider === "omniroute" && <small>Selected</small>}
                {(item.free || (provider === "chatgpt" && item.billing_source === "chatgpt-plan") || (["nvidia", "nemotron-local"].includes(provider) && item.id === "nvidia/nemotron-3-ultra-550b-a55b")) && !(provider === "omniroute" && model === item.id) && (
                  <button
                    disabled={!status.connected}
                      onClick={() => {
                        if (provider === "nvidia" && !window.confirm(`Select ${item.id} for catalogue review? Hosted Nemotron inference remains disabled because OMNI-X cannot verify account pricing or enforce a spend cap. No inference will be sent by this selection.`)) return;
                        void invoke("backend_set_model", { model: item.id })
                        .then(() => setModel(item.id))
                        .catch((error) => setModelsError(String(error)));
                      }}
                  >
                    {model === item.id ? "Selected" : "Select"}
                  </button>
                )}
                {provider === "nvidia" && item.id !== "nvidia/nemotron-3-ultra-550b-a55b" && <small>Catalogue entry only. This model's hosted inference contract has not been reviewed, so it cannot be selected here.</small>}
              </article>
            ))}
          </section>
  );
}
