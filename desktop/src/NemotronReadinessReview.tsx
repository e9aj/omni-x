import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { reviewNemotronReadiness, type NemotronReadiness } from "./nemotron-readiness";

export default function NemotronReadinessReview({ provider, connected }: { provider: string; connected: boolean }) {
  const [review, setReview] = useState<NemotronReadiness | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function inspect() {
    if (!connected || busy) return;
    setBusy(true); setReview(null); setMessage("");
    try {
      const settings = await invoke<unknown>("backend_settings");
      setReview(reviewNemotronReadiness(settings, provider));
      setMessage("Saved settings reviewed locally. No provider request was made.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Saved settings could not be reviewed.");
    } finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Nemotron saved route readiness">
    <h3>Review saved Nemotron route</h3>
    <p className="muted">Inspect the saved local policy before deciding whether to use this route. This check does not contact a service, verify pricing or change settings.</p>
    <button type="button" disabled={!connected || busy} onClick={() => void inspect()}>{busy ? "Reviewing…" : "Review saved route"}</button>
    {review && <><p><strong>{review.status === "blocked" ? "Inference blocked by saved policy" : "Further checks required before inference"}</strong></p>
      <dl>{review.checks.map(check => <div key={check.label}><dt>{check.label}</dt><dd>{check.detail}</dd></div>)}</dl>
      <button type="button" onClick={() => { setReview(null); setMessage("Route review cleared."); }}>Clear review</button>
    </>}
    <p role="status">{message}</p>
  </section>;
}
