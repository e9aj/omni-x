import type { Dispatch, FormEvent, SetStateAction } from "react";
import { CouncilRoutingPreview } from "./CouncilRoutingPreview";
import { councilModelIds } from "./council-routing-review";

export type CouncilResult = {
  answer: string;
  session_id: string;
  mode: string;
  selection_basis?: "explicit" | "selected" | "discovery_and_local_probe_health";
  sources: Array<{ reference: string; url: string; excerpt: string; sha256: string }>;
  citation_check: { referenced: string[]; unknown: string[] };

  candidates: Array<{
    provider: string;
    model: string;
    content: string;
    content_truncated: boolean;
    latency_ms: number;
    input_tokens: number;
    output_tokens: number;
    usage_reported: boolean;
    error?: string | null;
  }>;
};

export type CouncilViewProps = {
  councilMode: string;
  setCouncilMode: Dispatch<SetStateAction<string>>;
  councilModels: string;
  setCouncilModels: Dispatch<SetStateAction<string>>;
  councilPrompt: string;
  setCouncilPrompt: Dispatch<SetStateAction<string>>;
  prepareEvidenceCheckPrompt: () => void;
  councilSources: Array<{ source_id: string; url: string }>;
  setCouncilSources: Dispatch<SetStateAction<Array<{ source_id: string; url: string }>>>;
  setCouncilResult: Dispatch<SetStateAction<CouncilResult | undefined>>;
  councilResult: CouncilResult | undefined;
  status: { connected: boolean };
  running: boolean;
  runCouncil: (event: FormEvent<HTMLFormElement>) => void | Promise<void>;
  temporarySession: boolean;
};

export function CouncilView({
  councilMode, setCouncilMode, councilModels, setCouncilModels, councilPrompt,
  setCouncilPrompt, prepareEvidenceCheckPrompt, councilSources, setCouncilSources,
  setCouncilResult, councilResult, status, running, runCouncil, temporarySession,
}: CouncilViewProps) {
  const { models: routingModels, valid: validModels } = councilModelIds(councilModels);
  return (
          <section className="panel panel-council">
            <p className="eyebrow">Free-first inference</p>
            <h2>Ask the Council</h2>
            <p className="muted">
              Standard uses one model by default. Council uses three, Advanced
              five, and Research requires an explicit model group plus at least
              one page fetched and approved in Browser. Selected excerpts are
              sent to the configured free-eligible provider; source text is
              untrusted. OMNI-X checks citation labels against those fetched
              pages, not whether each claim is supported.
            </p>
            {temporarySession && <p className="offline-notice temporary-chat-notice" role="status">Temporary Council · the prompt and answer stay in this runtime’s bounded in-memory transcript; task and usage metadata remain local. Selected excerpts are sent to your configured providers, whose retention rules apply.</p>}
            <form className="council-form" onSubmit={runCouncil}>
              <label>
                Mode{" "}
                <select
                  value={councilMode}
                  onChange={(event) => setCouncilMode(event.target.value)}
                >
                  <option value="standard">Standard · 1 model</option>
                  <option value="council">Council · 3 models</option>
                  <option value="advanced">Advanced · 5 models</option>
                  <option value="research">Research · sourced model group</option>
                </select>
              </label>
              <label>
                Model group{" "}
                <input
                  value={councilModels}
                  onChange={(event) => setCouncilModels(event.target.value)}
                  placeholder="Optional comma-separated model IDs"
                />
              </label>
              {!validModels && <p role="alert">Enter up to five distinct model IDs, each at most 200 characters.</p>}
              <CouncilRoutingPreview key={JSON.stringify([councilMode, councilModels])} mode={councilMode} models={routingModels}
                validModels={validModels} connected={status.connected} onAdopt={setCouncilModels} />
              <textarea
                aria-label="Council prompt"
                value={councilPrompt}
                onChange={(event) => setCouncilPrompt(event.target.value)}
                placeholder="What should the Council compare?"
                rows={5}
              />
              <button type="button" onClick={prepareEvidenceCheckPrompt}>Prepare evidence-check prompt</button>
              <section className="council-sources" aria-label="Council evidence sources">
                <strong>Approved page sources ({councilSources.length}/5)</strong>
                {!councilSources.length ? <p className="muted">Fetch public pages in Browser and add them here. Research mode requires a source.</p> : councilSources.map((source, index) => (
                  <div className="council-source-row" key={source.source_id}>
                    <span>[S{index + 1}] {source.url}</span>
                    <button type="button" aria-label={`Remove Council source ${index + 1}`} onClick={() => { setCouncilSources((items) => items.filter((item) => item.source_id !== source.source_id)); setCouncilResult(undefined); }}>Remove</button>
                  </div>
                ))}
              </section>
              <button
                type="submit"
                disabled={!status.connected || running || !validModels || !councilPrompt.trim() || (councilMode === "research" && !councilSources.length)}
              >
                {running ? "Working…" : "Run Council"}
              </button>
            </form>
            {councilResult && (
              <div className="council-result">
                <p className="muted">{councilResult.selection_basis === "discovery_and_local_probe_health"
                  ? "Automatic choices use discovered free models and local availability, success and latency probes. Untested models may be included."
                  : "Responses follow the selected model order."} Compare model responses and sources yourself. OMNI-X does not verify agreement, source support or assign a confidence score.</p>
                <h3>{councilResult.answer}</h3>
                {councilResult.sources.length > 0 && <section className="council-result-sources" aria-label="Fetched sources and citation check">
                  <p className="muted">Citation-label check: {councilResult.citation_check.unknown.length ? `unknown labels ${councilResult.citation_check.unknown.join(", ")}` : councilResult.citation_check.referenced.length ? `references map to ${councilResult.citation_check.referenced.join(", ")}` : "no fetched-source labels were returned"}. Label matching does not verify claim support; compare the source excerpts below.</p>
                  {councilResult.sources.map((source) => <article className="candidate" key={source.reference}>
                    <a href={source.url} target="_blank" rel="noreferrer">[{source.reference}] {source.url}</a>
                    <pre>{source.excerpt}</pre>
                    <small>Fetched excerpt SHA-256: {source.sha256}</small>
                  </article>)}
                </section>}
                {councilResult.candidates.map((candidate, index) => (
                  <article
                    className="candidate"
                    key={`${candidate.provider}/${candidate.model}/${index}`}
                  >
                    <strong>
                      {candidate.provider}/{candidate.model}
                    </strong>
                    <span>
                      {Math.round(candidate.latency_ms)}ms ·{" "}
                      {candidate.usage_reported ? `${candidate.input_tokens + candidate.output_tokens} reported tokens` : "Token usage unavailable"}
                    </span>
                    {candidate.error && <small>{candidate.error}</small>}
                    {candidate.content && <details><summary>Compare this model response</summary><pre>{candidate.content}{candidate.content_truncated ? "\n\n[Response preview truncated at 20,000 characters]" : ""}</pre></details>}
                  </article>
                ))}
              </div>
            )}
          </section>
  );
}
