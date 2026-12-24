import { useState } from "react";
import { agentExperiencePage, type SavedAgentExperience } from "./workforce-agent-experience";

export default function WorkforceAgentExperience({ agents, connected, busy, notice, onReview }: {
  agents: SavedAgentExperience[]; connected: boolean; busy: boolean; notice: string;
  onReview: (agent: SavedAgentExperience) => Promise<unknown>;
}) {
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const result = agentExperiencePage(agents, query, page);
  return <section aria-label="Saved agent experience">
    <h4>Agent experience by saved revision</h4>
    <p className="muted">A saved native specialist can prepare an editable skill candidate only when its exact current revision has three consecutive completed attributed tasks and no low owner-rating signal. OMNI-X checks that evidence again when you request a candidate. No skill is created or enabled automatically.</p>
    <label>Search saved agent experience<input value={query} onChange={event => { setQuery(event.target.value); setPage(0); }} placeholder="Team, role, agent ID or revision" /></label>
    <p role="status">{result.total} matching saved agent revision(s).</p>
    {notice && <p role="status">{notice}</p>}
    {result.rows.map(agent => <article className="candidate" key={`${agent.team_id}:${agent.agent_id}:${agent.workforce_revision}`}>
      <strong>{agent.team_name} · {agent.role} · agent {agent.agent_id.slice(0, 8)}</strong>
      <textarea className="document-preview" aria-label={`Saved agent experience ${agent.agent_id.slice(0, 8)}`} readOnly value={`${agent.team_name} · ${agent.role} · agent ${agent.agent_id.slice(0, 8)} · revision ${agent.workforce_revision.slice(0, 12)} · ${agent.observed_tasks} observed task${agent.observed_tasks === 1 ? "" : "s"}`} />
      <span>Team revision {agent.workforce_revision.slice(0, 12)} · {agent.observed_tasks} observed · {agent.completed} completed · {agent.failed} failed · {agent.cancelled} cancelled</span>
      <span>{agent.settled_success_rate == null ? "Settled success rate unavailable" : `${(agent.settled_success_rate * 100).toFixed(1)}% settled success rate`} · {agent.average_attempts == null ? "Attempt count unavailable" : `${agent.average_attempts} average provider attempts per observed task`} · {agent.average_duration_seconds == null ? "Duration unavailable" : `${agent.average_duration_seconds} s average across ${agent.duration_samples} timed task${agent.duration_samples === 1 ? "" : "s"}`}</span>
      <span>{agent.average_user_rating == null ? "No user rating" : `${agent.average_user_rating}/5 across ${agent.rating_count} reviewed task${agent.rating_count === 1 ? "" : "s"}`} · {agent.provider_reported_token_samples ? `${agent.provider_reported_tokens.toLocaleString()} provider-reported tokens across ${agent.provider_reported_token_samples} records · ${agent.average_provider_reported_tokens?.toLocaleString()} average per usage record` : "No provider-reported token usage"}</span>
      <button type="button" disabled={!connected || busy} aria-label={`Review skill candidate from ${agent.role} at revision ${agent.workforce_revision.slice(0, 12)}`} onClick={() => void onReview(agent)}>{busy ? "Checking evidence…" : "Review skill candidate"}</button>
    </article>)}
    {result.pageCount > 1 && <nav aria-label="Saved agent experience pages">
      <button type="button" disabled={result.page === 0} onClick={() => setPage(result.page - 1)}>Previous page</button>
      <span> Page {result.page + 1} of {result.pageCount} </span>
      <button type="button" disabled={result.page + 1 >= result.pageCount} onClick={() => setPage(result.page + 1)}>Next page</button>
    </nav>}
  </section>;
}
