import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireMatchedPage, type Matched, type Observation, type Page } from "./workforce-matched-evidence";

export function WorkforceMatchedEvidence({ proposalId, comparison, leftRevision, rightRevision, matched }: {
  proposalId: string; comparison: Page["comparison"]; leftRevision: string; rightRevision: string; matched: Matched;
}) {
  const [page, setPage] = useState<Page>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!matched.review_sha256 || !/^[a-f0-9]{64}$/.test(matched.review_sha256)) return null;
  async function load(offset: number) {
    if (busy || !matched.review_sha256) return;
    setBusy(true); setError("");
    try {
      const value = await invoke<unknown>("backend_workforce_matched_page", {
        id: proposalId, comparison, offset, sha256: matched.review_sha256,
      });
      setPage(requireMatchedPage(value, { proposalId, comparison, leftRevision, rightRevision, matched, offset }));
    } catch { setPage(undefined); setError("Matched evidence changed or is unavailable. Reload the proposal comparison."); }
    finally { setBusy(false); }
  }
  const label = (o: Observation) => <><code>{o.id}</code> · {o.failed ? "failed" : "completed"} ·
    {" "}{o.duration ?? "unavailable"} s · rating {o.rating ?? "unavailable"} · provider tokens {o.tokens}</>;
  const left = comparison === "candidate" ? "Source revision" : "Earlier revision";
  const right = comparison === "candidate" ? "Historical candidate" : "Later revision";
  return <section aria-label={`Matched ${comparison} evidence`}>
    <h5>Inspect matched {comparison} evidence</h5>
    <p className="muted">Only recorded metadata is shown. Rows share an exact verified assignment, provider/model, saved endpoint binding and specialist scope. Unverified assignments and unbound endpoints are excluded. Fingerprints identify routes without exposing their names. Pairing follows recorded order and does not establish equivalent outcomes.</p>
    {!page && <button type="button" disabled={busy} onClick={() => void load(0)}>Load matched observations</button>}
    {page && <>
      <p role="status">Showing {page.offset + 1}–{page.offset + page.pairs.length} of {page.pair_count} matched pairs.</p>
      <details><summary>Why observations were excluded</summary>
        <p className="muted">Unusable metadata includes missing or incomplete provider usage, invalid specialist policy, unbound endpoints and unverified assignments. A missing matching scope means the other revision has no eligible observation with the same assignment, recorded route, endpoint binding, tools and requested model. Surplus observations exceed the other revision’s count within a shared scope.</p>
        <ul>{(["left", "right"] as const).map((side) => <li key={side}>
          {side === "left" ? left : right} · {page.coverage[side].unusable_metadata} unusable metadata · {page.coverage[side].no_matching_scope} no matching scope · {page.coverage[side].surplus_in_scope} surplus in shared scope
        </li>)}</ul>
      </details>
      <ol start={page.offset + 1}>{page.pairs.map(pair => <li key={pair.left.id}>
        <small>Scope SHA-256 <code>{pair.scope_sha256}</code></small>
        <div>Specialist tools · {pair.scope.tools.length ? pair.scope.tools.join(", ") : "none"}</div>
        <div>Assignment · exact saved assignment verified</div>
        <div>Recorded provider/model route fingerprint · <code>{pair.scope.route_sha256}</code></div>
        <div>Saved endpoint scope fingerprint · <code>{pair.scope.endpoint_scope_sha256}</code></div>
        <div>Requested model · {pair.scope.requested_model_sha256
          ? <>explicit <code>{pair.scope.requested_model_sha256}</code></> : "default"}</div>
        <div>{left} · {label(pair.left)}</div><div>{right} · {label(pair.right)}</div>
      </li>)}</ol>
      <button type="button" disabled={busy || page.offset === 0} onClick={() => void load(page.offset - 10)}>Previous pairs</button>
      <button type="button" disabled={busy || page.next_offset === null} onClick={() => page.next_offset !== null && void load(page.next_offset)}>Next pairs</button>
    </>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
