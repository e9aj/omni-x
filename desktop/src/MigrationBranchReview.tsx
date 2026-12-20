import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { migrationFullReviewPage, migrationFullReviewPagesShown } from "./migration-full-review";
import { parseMigrationBranches, parseMigrationBranchPreview, type MigrationBranch, type BranchPreview } from "./migration-branches";

export default function MigrationBranchReview({ path, conversationId, source, title, disabled, onStage, onImport }: {
  path: string; conversationId: string; source: string; title: string; disabled: boolean;
  onStage: (content: string, title: string) => boolean;
  onImport: (preview: BranchPreview, destination: string) => Promise<boolean>;
}) {
  const context = JSON.stringify([path, conversationId, source]);
  const live = useRef({ context, disabled, onStage, onImport });
  live.current = { context, disabled, onStage, onImport };
  const generation = useRef(0);
  const [branches, setBranches] = useState<MigrationBranch[]>();
  const [selected, setSelected] = useState("");
  const [preview, setPreview] = useState<BranchPreview>();
  const [page, setPage] = useState(0);
  const [highest, setHighest] = useState(0);
  const [reviewed, setReviewed] = useState(false);
  const [destination, setDestination] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    ++generation.current;
    setBranches(undefined); setSelected(""); setPreview(undefined); setPage(0); setHighest(0);
    setReviewed(false); setDestination(""); setConfirmed(false); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [context]);

  function current(ticket: number) {
    return ticket === generation.current && live.current.context === context && !live.current.disabled;
  }
  const expected = { conversation_id: conversationId, source_sha256: source };
  const request = (action: "list" | "preview", branchId?: string) => invoke<unknown>("backend_brain_migration_branches", {
    action, path, conversationId, sourceSha256: source, ...(branchId ? { branchId } : {}),
  });
  async function list() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setBranches(undefined); setPreview(undefined); setSelected(""); setReviewed(false); setConfirmed(false); setNotice("");
    try {
      const result = parseMigrationBranches(await request("list"), expected);
      if (current(ticket)) { setBranches(result); setNotice(result.length ? "Choose an alternate visible branch." : "No distinct alternate visible branches were found."); }
    } catch {
      if (current(ticket)) setNotice("Alternate branches could not be verified. This requires a bounded valid ChatGPT tree and the unchanged export.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  async function inspect() {
    const branch = branches?.find(item => item.branch_id === selected);
    if (!branch || disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setPreview(undefined); setReviewed(false); setConfirmed(false); setPage(0); setHighest(0); setNotice("");
    try {
      const result = await parseMigrationBranchPreview(await request("preview", branch.branch_id), expected, branch);
      if (current(ticket)) { setPreview(result); setNotice("Review every page of this exact bounded branch before staging."); }
    } catch { if (current(ticket)) setNotice("The selected branch could not be verified. Inspect branches again."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function stage() {
    const branch = branches?.find(item => item.branch_id === selected);
    if (!branch || !preview || !reviewed || !migrationFullReviewPagesShown(preview.content, highest) ||
        disabled || busy || preview.content.length > 100_000) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice("");
    try {
      const checked = await parseMigrationBranchPreview(await request("preview", branch.branch_id), expected, branch);
      if (!current(ticket)) return;
      if (checked.content_sha256 !== preview.content_sha256 || checked.content !== preview.content) throw new Error();
      const staged = live.current.onStage(checked.content, (title.slice(0, 79) + " (alternate branch)").trim());
      setNotice(staged ? "Reviewed branch staged as an unsaved Studio draft." : "Studio draft was not replaced.");
    } catch { if (current(ticket)) setNotice("The source changed or could not be verified. Nothing was staged."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function importBranch() {
    if (!preview || !reviewed || !confirmed || !destination.trim() || disabled || busy ||
        !migrationFullReviewPagesShown(preview.content, highest)) return;
    setBusy(true); setConfirmed(false); setNotice("");
    try {
      const imported = await live.current.onImport(preview, destination.trim());
      setNotice(imported ? "The reviewed branch was created and verified." : "Import did not complete. Check the migration status and recovery journal before retrying.");
      if (imported) { setPreview(undefined); setReviewed(false); setDestination(""); }
    } catch { setNotice("The import outcome could not be confirmed. Check the migration recovery journal."); }
    finally { setBusy(false); }
  }
  const shown = preview ? migrationFullReviewPage(preview.content, page) : undefined;
  return <details className="candidate">
    <summary>Review alternate visible branches</summary>
    <p>Inspect other terminal branches of this ChatGPT conversation locally. Hidden and internal messages remain excluded. Review first, then choose an unsaved Studio draft or a new Brain note.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void list()}>Find alternate branches</button>
    {branches && branches.length > 0 && <>
      <label>Alternate branch<select value={selected} disabled={disabled || busy} onChange={event => {
        setSelected(event.target.value); setPreview(undefined); setReviewed(false); setConfirmed(false); setNotice("");
      }}><option value="">Choose a branch</option>{branches.map((item, index) =>
        <option key={item.branch_id} value={item.branch_id}>Branch {index + 1} · {item.message_count} messages{item.import_truncated ? " · bounded" : ""}</option>)}</select></label>
      <button type="button" disabled={disabled || busy || !selected} onClick={() => void inspect()}>Preview selected branch</button>
    </>}
    {preview && shown && <>
      {preview.import_truncated && <p role="alert">This branch exceeds the local note limit. The preview contains the bounded portion only.</p>}
      <label>Exact branch note · page {shown.page + 1} of {shown.pages}
        <textarea className="document-preview" readOnly value={shown.text} /></label>
      <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous page</button>
      <button type="button" disabled={page + 1 >= shown.pages} onClick={() => {
        const next = page + 1; setPage(next); setHighest(value => Math.max(value, next));
      }}>Next page</button>
      <label className="checkbox-row"><input type="checkbox" checked={reviewed}
        disabled={disabled || busy || !migrationFullReviewPagesShown(preview.content, highest)}
        onChange={event => setReviewed(event.target.checked)} /> I reviewed every page of this exact branch note.</label>
      {preview.content.length > 100_000 && <p role="alert">This note exceeds the Studio draft size limit.</p>}
      <button type="button" disabled={disabled || busy || !reviewed || preview.content.length > 100_000}
        onClick={() => void stage()}>Recheck and stage unsaved Studio draft</button>
      <label>New Brain note path<input maxLength={400} value={destination} disabled={disabled || busy}
        onChange={event => { setDestination(event.target.value); setConfirmed(false); }} placeholder="imports/alternate.md" /></label>
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={disabled || busy || !reviewed || !destination.trim()}
        onChange={event => setConfirmed(event.target.checked)} /> Create this exact reviewed branch at the new path.</label>
      <button type="button" disabled={disabled || busy || !reviewed || !confirmed || !destination.trim()}
        onClick={() => void importBranch()}>Create and verify new Brain note</button>
    </>}
    <p role="status">{notice}</p>
  </details>;
}
