import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { reviewedMigrationMarkdown } from "./migration-markdown-export";

type Review = { conversation_id: string; source_sha256: string; content: string };
type Receipt = { conversation_id: string; source_sha256: string; content_sha256: string };

export default function MigrationReviewedMarkdownExport({ review, receipt, source, id, disabled, subject = "note" }: {
  review: Review; receipt: Receipt; source: string; id: string; disabled: boolean; subject?: "note" | "part";
}) {
  const [preview, setPreview] = useState<{ text: string; review: Review; digest: string; source: string; id: string }>();
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const latest = useRef({ review, receipt, source, id, disabled });
  latest.current = { review, receipt, source, id, disabled };
  useEffect(() => {
    generation.current++; setPreview(undefined); setConsent(false); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [review, receipt.content_sha256, receipt.conversation_id, receipt.source_sha256, source, id, disabled]);
  const current = preview && preview.review === review && preview.digest === receipt.content_sha256 &&
    preview.source === source && preview.id === id && receipt.conversation_id === id && receipt.source_sha256 === source
    ? preview : undefined;
  async function prepare() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setPreview(undefined); setConsent(false); setNotice("");
    try {
      const text = await reviewedMigrationMarkdown(review, receipt, source, id);
      const live = latest.current;
      if (ticket === generation.current && !live.disabled && live.review === review && live.source === source &&
          live.id === id && live.receipt.content_sha256 === receipt.content_sha256 &&
          live.receipt.conversation_id === id && live.receipt.source_sha256 === source) {
        setPreview({ text, review, digest: receipt.content_sha256, source, id });
      }
    } catch { if (ticket === generation.current) setNotice("The reviewed note could not be verified. Review it again before exporting."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function save() {
    if (disabled || busy || !consent || !current) return;
    const ticket = ++generation.current;
    setBusy(true); setConsent(false); setNotice("Opening the local save dialog…");
    try {
      const saved = await invoke<boolean>("save_reviewed_migration_markdown", { text: current.text });
      if (ticket === generation.current) {
        setNotice(saved ? "Reviewed Markdown saved as a new local file." : "Save cancelled. No file was created.");
        if (saved) setPreview(undefined);
      }
    } catch {
      if (ticket === generation.current) setNotice("Save could not be confirmed. Check the chosen destination before retrying.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section aria-label="Export reviewed migration note">
    <h4>Export reviewed {subject} as Markdown</h4>
    <p className="muted">This plaintext file contains the exact reviewed note, including its title and source path. Keep it private. To re-import, place the file in the local workspace and use Markdown import. That import adds a provenance notice and normalises line endings.</p>
    {subject === "part" && <p>Each part is saved separately. Choose a distinct filename that preserves the part number and order.</p>}
    <button type="button" disabled={disabled || busy} onClick={() => void prepare()}>Prepare reviewed Markdown export</button>
    {current && <><label>Exact plaintext file contents<textarea className="document-preview" readOnly value={current.text} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={consent} disabled={disabled || busy}
        onChange={event => setConsent(event.target.checked)} /> I reviewed this private plaintext file.</label>
      <button type="button" disabled={disabled || busy || !consent} onClick={() => void save()}>Save as a new Markdown file</button>
      <button type="button" disabled={busy} onClick={() => { setPreview(undefined); setConsent(false); }}>Discard export preview</button></>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
