import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { checkedCompleteMigrationPart, migrationPartIndex, type CompleteMigrationPart } from "./migration-complete-parts";
import { migrationFullReviewPage, migrationFullReviewPagesShown } from "./migration-full-review";

const MigrationReviewedMarkdownExport = lazy(() => import("./MigrationReviewedMarkdownExport"));

export default function MigrationCompleteParts({ path, conversationId, source, disabled, onImport }: {
  path: string; conversationId: string; source: string; disabled: boolean;
  onImport: (part: CompleteMigrationPart, destination: string) => Promise<boolean>;
}) {
  const context = JSON.stringify([path, conversationId, source]);
  const live = useRef({ context, disabled, onImport });
  live.current = { context, disabled, onImport };
  const generation = useRef(0);
  const [part, setPart] = useState<CompleteMigrationPart>();
  const [partNumber, setPartNumber] = useState("");
  const [page, setPage] = useState(0);
  const [highest, setHighest] = useState(0);
  const [reviewed, setReviewed] = useState(false);
  const [destination, setDestination] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    generation.current++; setPart(undefined); setPage(0); setHighest(0); setReviewed(false);
    setDestination(""); setConfirm(false); setBusy(false); setNotice(""); setPartNumber("");
    return () => { generation.current++; };
  }, [context]);
  function current(ticket: number) {
    return ticket === generation.current && live.current.context === context && !live.current.disabled;
  }
  async function read(index: number) {
    if (disabled || busy || index < 0 || index >= 40) return;
    const ticket = ++generation.current;
    setBusy(true); setPart(undefined); setReviewed(false); setConfirm(false); setDestination("");
    setPage(0); setHighest(0); setNotice("Reading the exact local export…");
    try {
      const raw = await invoke<unknown>("backend_brain_inspect_complete_part", { path, conversationId, sourceSha256: source, part: index });
      const checked = await checkedCompleteMigrationPart(raw, conversationId, source, index);
      if (current(ticket)) { setPart(checked); setPartNumber(String(checked.part + 1)); setNotice("Review every page of this part. No note was created."); }
    } catch { if (current(ticket)) setNotice("The complete conversation could not be read within the local limits. Reinspect the export."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function create() {
    if (disabled || busy || !part || !reviewed || !confirm || !destination.trim() ||
        !migrationFullReviewPagesShown(part.content, highest)) return;
    const ticket = ++generation.current;
    setBusy(true); setConfirm(false); setNotice("");
    try {
      const ok = await live.current.onImport(part, destination.trim());
      if (current(ticket)) {
        setNotice(ok ? "This part was created and verified. Review the next part separately." :
          "Creation was not confirmed. Check the migration recovery journal before retrying.");
        if (ok) { setReviewed(false); setDestination(""); }
      }
    } catch { if (current(ticket)) setNotice("Check the migration recovery journal before retrying."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  const shown = part && migrationFullReviewPage(part.content, page);
  return <details className="candidate">
    <summary>Review complete conversation in parts</summary>
    <p className="muted">For long conversations, review all supported visible text in ordered parts. Up to 1,000 messages and 500,000 characters are supported. Hidden and internal messages remain excluded. Each part requires a separate create-only confirmation.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void read(0)}>Inspect first complete part</button>
    {part && shown && <>
      <p>Part {part.part + 1} of {part.total_parts} · {part.note_bytes} bytes</p>
      <label>Conversation part number<input type="number" min={1} max={part.total_parts} step={1}
        value={partNumber} disabled={disabled || busy} onChange={event => setPartNumber(event.target.value)} /></label>
      <button type="button" disabled={disabled || busy || migrationPartIndex(partNumber, part.total_parts) === null}
        onClick={() => { const index = migrationPartIndex(partNumber, part.total_parts); if (index !== null) void read(index); }}>
        Inspect selected part
      </button>
      <label>Exact part note · page {shown.page + 1} of {shown.pages}<textarea className="document-preview" readOnly value={shown.text} /></label>
      <button type="button" disabled={disabled || busy || page === 0} onClick={() => setPage(page - 1)}>Previous note page</button>
      <button type="button" disabled={disabled || busy || page + 1 >= shown.pages} onClick={() => {
        setPage(page + 1); setHighest(value => Math.max(value, page + 1));
      }}>Next note page</button>
      <label className="checkbox-row"><input type="checkbox" checked={reviewed} disabled={disabled || busy || !migrationFullReviewPagesShown(part.content, highest)}
        onChange={event => { setReviewed(event.target.checked); setConfirm(false); }} /> I reviewed every page of this exact part.</label>
      {reviewed && migrationFullReviewPagesShown(part.content, highest) && <Suspense fallback={<p role="status">Loading part export…</p>}>
        <MigrationReviewedMarkdownExport key={`${part.source_sha256}:${part.conversation_id}:${part.part}`}
          review={part} receipt={{ conversation_id: part.conversation_id, source_sha256: part.source_sha256, content_sha256: part.note_sha256 }}
          source={source} id={conversationId} subject="part" disabled={disabled || busy} />
      </Suspense>}
      <label>New Brain note path<input maxLength={400} value={destination} disabled={disabled || busy}
        placeholder={`imports/conversation-part-${part.part + 1}.md`} onChange={event => { setDestination(event.target.value); setConfirm(false); }} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={confirm} disabled={disabled || busy || !reviewed || !destination.trim()}
        onChange={event => setConfirm(event.target.checked)} /> Create this exact reviewed part at the new path.</label>
      <button type="button" disabled={disabled || busy || !reviewed || !confirm || !destination.trim()} onClick={() => void create()}>Create and verify this part</button>
      <button type="button" disabled={disabled || busy || part.part === 0} onClick={() => void read(part.part - 1)}>Previous conversation part</button>
      <button type="button" disabled={disabled || busy || part.part + 1 >= part.total_parts} onClick={() => void read(part.part + 1)}>Next conversation part</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
