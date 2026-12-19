import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { COMPATIBILITY_REASONS, parseConnectionCompatibility, type ConnectionCompatibility } from "./connection-compatibility";

export function ConnectionCompatibilityReview({ id, name, connected }: { id: string; name: string; connected: boolean }) {
  const [review, setReview] = useState<ConnectionCompatibility>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function check() {
    if (!connected || busy) return;
    setBusy(true); setReview(undefined); setError("");
    try {
      setReview(parseConnectionCompatibility(await invoke<unknown>("backend_connection_compatibility", { id }), id));
    } catch { setError("Local compatibility could not be reviewed. Reload the connection and try again."); }
    finally { setBusy(false); }
  }
  return <section className="candidate" aria-label={`Local compatibility for ${name}`}>
    <strong>{name} · transport compatibility</strong>
    <p className="muted">Review saved configuration locally. This does not check credentials, resolve the endpoint, verify billing or authorise a request.</p>
    <button type="button" disabled={!connected || busy} onClick={() => void check()}>{busy ? "Reviewing…" : "Review local compatibility"}</button>
    {review && <><p>Last local review · refresh after changing settings. Every request requires fresh checks and separate approval.</p>
      <ul>{(["discover", "infer", "delegate"] as const).map(operation => <li key={operation}>
        {operation} · {review.operations[operation].state.replaceAll("_", " ")} · {COMPATIBILITY_REASONS[review.operations[operation].reason]}
      </li>)}</ul></>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
