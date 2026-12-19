import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { integrationEventLabels, requireIntegrationHistory, type IntegrationHistoryPage } from "./integration-history";

export function IntegrationHistory({ name, connected }: { name: string; connected: boolean }) {
  const [page, setPage] = useState<IntegrationHistoryPage | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function load(before: string | null) {
    if (busy || !connected) return;
    setBusy(true); setError("");
    try {
      const response = await invoke<unknown>("backend_integration_history", { name, before });
      setPage(requireIntegrationHistory(response, name, before));
    } catch { setError("History could not be verified. Refresh and try again."); }
    finally { setBusy(false); }
  }
  return <section aria-label={`Lifecycle history for ${name}`}>
    {page === null ? <button type="button" disabled={!connected || busy} onClick={() => void load(null)}>Review lifecycle history</button> : <>
      <h4>Recorded lifecycle history</h4>
      <p className="muted">Local registry events only. These records do not prove software installation, connectivity or permission enforcement.</p>
      {page.events.length ? <ul>{page.events.map((entry) => <li key={entry.id}>{integrationEventLabels[entry.event]} · {new Date(entry.created * 1000).toLocaleString()}</li>)}</ul> : <p>No recognised lifecycle events recorded.</p>}
      {page.next_before && <button type="button" disabled={!connected || busy} onClick={() => void load(page.next_before)}>Older events</button>}
      <button type="button" disabled={!connected || busy} onClick={() => void load(null)}>Refresh history</button>
      <button type="button" disabled={busy} onClick={() => { setPage(null); setError(""); }}>Close history</button>
    </>}
    {busy && <p role="status">Loading lifecycle history…</p>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
