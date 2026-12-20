import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { matchesOfflineDraft, validOfflineDraft } from "./offline-draft-export";

export default function OfflineDraftExport({ draft }: { draft: string }) {
  const latest = useRef(draft);
  latest.current = draft;
  const [review, setReview] = useState<string>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => { setReview(undefined); setConfirmed(false); setNotice(""); }, [draft]);
  const current = matchesOfflineDraft(review, draft);
  async function save() {
    if (busy || !confirmed || !matchesOfflineDraft(review, latest.current)) return;
    const text = latest.current;
    setBusy(true); setNotice("");
    try {
      const saved = await invoke<boolean>("save_unsent_chat_draft", { text });
      setNotice(saved === true ? "The reviewed text was written to a new local file. The Chat draft remains unchanged."
        : saved === false ? "Export cancelled. No file was created." : "Export could not be confirmed. Inspect the selected destination before retrying.");
    } catch { setNotice("Export could not be confirmed. Inspect the selected destination before retrying."); }
    finally { setBusy(false); setReview(undefined); setConfirmed(false); }
  }
  if (!validOfflineDraft(draft)) return null;
  return <section className="candidate" aria-label="Preserve unsent Chat text">
    <h4>Preserve unsent Chat text</h4>
    <p className="muted">Review and save the current text to a new local .txt file without contacting the runtime. The file is plaintext and may contain private information or credentials. Remove secrets before exporting. It excludes attachments, settings and instructions outside the draft.</p>
    <button type="button" disabled={busy} onClick={() => { setReview(draft); setConfirmed(false); setNotice(""); }}>Preview current text</button>
    {current && <div><pre aria-label="Exact unsent text for export" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: "20rem", overflow: "auto" }}>{review}</pre>
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={e => setConfirmed(e.target.checked)} /> I reviewed the text and authorise a plaintext local copy.</label>
      <button type="button" disabled={busy || !confirmed} onClick={() => void save()}>{busy ? "Choosing destination…" : "Choose new local file"}</button>
      <button type="button" disabled={busy} onClick={() => { setReview(undefined); setConfirmed(false); }}>Cancel preview</button></div>}
    {review !== undefined && !current && <p role="status">The draft changed. Preview it again before exporting.</p>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
