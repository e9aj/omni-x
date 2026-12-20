import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { catalogueSnapshot, compareCatalogues, type CatalogueSnapshot } from "./connection-catalogue-review";

const PAGE_SIZE = 20;

export default function ConnectionCatalogueReview({ id, name, model, disabled }: {
  id: string; name: string; model: string; disabled: boolean;
}) {
  const [baseline, setBaseline] = useState<CatalogueSnapshot>();
  const [latest, setLatest] = useState<CatalogueSnapshot>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [category, setCategory] = useState<"added" | "removed" | "unchanged">("added");
  const [page, setPage] = useState(0);
  const generation = useRef(0);
  useEffect(() => {
    generation.current++; setBaseline(undefined); setLatest(undefined); setBusy(false); setNotice(""); setPage(0);
    return () => { generation.current++; };
  }, [id]);
  const delta = baseline && latest ? compareCatalogues(baseline, latest) : undefined;
  const rows = delta?.[category] ?? [];
  const currentPage = Math.min(page, Math.max(0, Math.ceil(rows.length / PAGE_SIZE) - 1));
  async function discover() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setLatest(undefined); setNotice("Waiting for the local approval and discovery result…"); setPage(0);
    try {
      const raw: unknown = await invoke("backend_connection_request", { id, action: "health", model: null, prompt: null });
      const snapshot = catalogueSnapshot(raw, Date.now() / 1000);
      if (generation.current !== ticket) return;
      setLatest(snapshot); setNotice("Discovery completed. No inference was requested.");
    } catch {
      if (generation.current === ticket) setNotice("Discovery was denied or could not be verified. The saved baseline remains unchanged.");
    } finally { if (generation.current === ticket) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Compare model catalogues · {name}</summary>
    <p className="muted">Each discovery requires separate approval and may contact the configured service. Pin a successful result as a session-only baseline, then discover again to compare exact model IDs. No inference is requested and no model is selected automatically.</p>
    <fieldset disabled={disabled || busy}><legend>Approved catalogue checks</legend>
      <button type="button" onClick={() => void discover()}>{busy ? "Checking catalogue…" : "Request model discovery"}</button>
      {latest && <><p>Latest successful check · {new Date(latest.checkedAt * 1000).toLocaleString()} · {latest.models.length} model(s)</p>
        <button type="button" onClick={() => { setBaseline(latest); setPage(0); setNotice("Latest catalogue pinned as the session baseline."); }}>Use latest as baseline</button>
        {model.trim() && <p>Entered model ID {latest.models.includes(model.trim()) ? "is advertised" : "is not advertised"} in the latest result.</p>}
      </>}
      {baseline && <><p>Baseline · {new Date(baseline.checkedAt * 1000).toLocaleString()} · {baseline.models.length} model(s)</p>
        {delta && <>
          <p>{delta.added.length} added · {delta.removed.length} removed · {delta.unchanged.length} unchanged</p>
          <label>Model ID changes<select value={category} onChange={(event) => { setCategory(event.target.value as typeof category); setPage(0); }}>
            <option value="added">Added</option><option value="removed">Removed</option><option value="unchanged">Unchanged</option>
          </select></label>
          {!rows.length ? <p>No model IDs in this category.</p> : <ul>{rows.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE)
            .map((id) => <li key={id}><code>{id}</code></li>)}</ul>}
          {rows.length > PAGE_SIZE && <div><button type="button" disabled={!currentPage} onClick={() => setPage(currentPage - 1)}>Previous IDs</button>
            <span> Page {currentPage + 1} of {Math.ceil(rows.length / PAGE_SIZE)} </span>
            <button type="button" disabled={(currentPage + 1) * PAGE_SIZE >= rows.length} onClick={() => setPage(currentPage + 1)}>Next IDs</button></div>}
        </>}
        <button type="button" onClick={() => { setBaseline(undefined); setPage(0); setNotice("Session baseline cleared."); }}>Clear baseline</button>
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
