import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { WorkforceReconsideration } from "./WorkforceReconsideration";
import { requireReconsiderationPage, type ReconsiderationPage } from "./workforce-reconsideration-inbox";

export function WorkforceReconsiderationInbox({ connected, onChanged }: { connected: boolean; onChanged: () => void }) {
  const [page, setPage] = useState<ReconsiderationPage>();
  const [cursors, setCursors] = useState<Array<string | null>>([]);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const connection = useRef(connected);
  connection.current = connected;
  useEffect(() => () => { generation.current++; }, []);
  useEffect(() => { if (!connected) { generation.current++; setBusy(false); setPage(undefined); setCursors([]); setSelected(""); } }, [connected]);

  async function load(history: Array<string | null>) {
    if (!connection.current || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setSelected(""); setNotice("");
    try {
      const before = history.at(-1) ?? null;
      const result = requireReconsiderationPage(await invoke("backend_workforce_reconsideration_inbox", { before }));
      if (ticket !== generation.current || !connection.current) return;
      if (result.older_cursor && history.includes(result.older_cursor)) throw new Error("Repeated cursor.");
      setPage(result); setCursors(history);
    } catch {
      if (ticket === generation.current) { setPage(undefined); setCursors([]); setNotice("Rejected proposal history changed or could not be verified. Reload the first page."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  function changed() {
    generation.current++; setPage(undefined); setCursors([]); setSelected("");
    setNotice("Proposal returned to pending. Reload the actionable inbox for separate approval.");
    onChanged();
  }
  return <section className="candidate" aria-label="Historical reconsideration inbox">
    <h4>Historical reconsideration inbox</h4>
    <p className="muted">Find older insufficient-evidence rejections. Each review checks for new qualifying outcomes on the exact saved revision. Listing changes nothing.</p>
    <button type="button" disabled={!connected || busy} onClick={() => void load([null])}>{busy ? "Loading…" : page ? "Reload first page" : "Find rejected proposals"}</button>
    {page && <><p role="status">{page.entries.length} eligible rejection record(s) shown from {page.scanned_count} rejected proposal(s) checked. New evidence is verified separately.</p>
      <ul>{page.entries.map(entry => <li key={entry.id}><strong>{entry.role}</strong> · {entry.signal.replaceAll("_", " ")} · revision <code>{entry.source_revision.slice(0, 12)}</code> · rejection {entry.rejection_event_id}
        <button type="button" disabled={!connected || busy} onClick={() => setSelected(selected === entry.id ? "" : entry.id)}>{selected === entry.id ? "Close reconsideration" : "Review new evidence"}</button>
        {selected === entry.id && <WorkforceReconsideration key={entry.id} proposalId={entry.id} onReopened={changed} />}
      </li>)}</ul>
      <button type="button" disabled={!connected || busy || cursors.length < 2} onClick={() => void load(cursors.slice(0, -1))}>Previous page</button>
      <button type="button" disabled={!connected || busy || !page.older_cursor} onClick={() => page.older_cursor && void load([...cursors, page.older_cursor])}>Older rejected proposals</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
