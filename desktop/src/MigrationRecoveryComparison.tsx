import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { compareMigrationRecovery, type MigrationRecoveryComparison as Comparison } from "./migration-recovery-comparison";
import type { UnconfirmedMigrationNote } from "./migration-recovery";
import MigrationDifferenceReview from "./MigrationDifferenceReview";
import { parseLocatedConversation, type MigrationLocatedConversation } from "./migration-recovery-locator";
import { compareMigrationExcerptRecovery } from "./migration-excerpt-recovery";
import MigrationRedactedRecovery from "./MigrationRedactedRecovery";
import MigrationAlternateRecovery, { type MigrationAlternateRecoveryRequest } from "./MigrationAlternateRecovery";
import type { MigrationSelectionAlternateRequest } from "./migration-selection-alternate-recovery";
import type { RedactedAlternateRecoveryRequest } from "./migration-redacted-alternate-recovery";
import { compareSpecialRecovery, findSpecialRecovery, locateSpecialConversation, unreadableSpecialRecovery } from "./migration-special-recovery";
import SpecialRecoveryStorageReview from "./SpecialRecoveryStorageReview";
import { rebindMigrationProvenance } from "./migration-provenance-recovery";

export default function MigrationRecoveryComparison({ note, existingSha256, sourcePath, sourceSha256, conversationId, disabled, onRecover, onRecoverSelection, onRecoverRedacted }: {
  note: UnconfirmedMigrationNote; existingSha256: string; sourcePath: string; sourceSha256: string; conversationId: string; disabled: boolean;
  onRecover: (request: MigrationAlternateRecoveryRequest) => Promise<boolean>;
  onRecoverSelection: (request: MigrationSelectionAlternateRequest) => Promise<boolean>;
  onRecoverRedacted: (request: RedactedAlternateRecoveryRequest) => Promise<boolean>;
}) {
  const [result, setResult] = useState<Comparison>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [located, setLocated] = useState<MigrationLocatedConversation>();
  const [specialId, setSpecialId] = useState("");
  const [originalPath, setOriginalPath] = useState("");
  let corrupt = false, storageUnavailable = false;
  try { corrupt = unreadableSpecialRecovery(localStorage) !== null; } catch { storageUnavailable = true; }
  let special: ReturnType<typeof findSpecialRecovery>;
  try { special = findSpecialRecovery(localStorage, note); } catch { special = undefined; }
  const generation = useRef(0);
  useEffect(() => {
    generation.current++; setResult(undefined); setLocated(undefined); setSpecialId(""); setOriginalPath(""); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [note.path, note.source_sha256, note.content_sha256, note.excerpt, existingSha256, sourcePath, sourceSha256, conversationId]);
  const sourceAvailable = !!sourcePath.trim() && sourceSha256 === note.source_sha256;
  const selectedId = special ? specialId : located?.status === "matched" ? located.conversation_id! : conversationId;
  const available = !!selectedId && sourceAvailable;
  async function locate() {
    if (disabled || busy || !sourceAvailable) return;
    const ticket = ++generation.current;
    setBusy(true); setResult(undefined); setLocated(undefined); setNotice("Searching the exact local export…");
    try {
      if (special) {
        const id = await locateSpecialConversation(special, sourcePath, sourceSha256,
          (path, offset) => invoke("backend_brain_import_conversations", { path, offset }), () => generation.current === ticket);
        if (generation.current === ticket) { setSpecialId(id); setNotice("Located the saved conversation position. Compare the exact reviewed selection."); }
        return;
      }
      const raw: unknown = await invoke("backend_brain_locate_reviewed_conversation", {
        path: sourcePath, sourceSha256, contentSha256: note.content_sha256,
      });
      const match = parseLocatedConversation(raw, note, sourceSha256);
      if (generation.current !== ticket) return;
      setLocated(match);
      setNotice(match.status === "matched" ? "One exact reviewed note was located. Compare it with the current Brain note."
        : match.status === "ambiguous" ? "Multiple conversations match. Select the original conversation manually."
        : "No exact match. Use the original export and its original workspace-relative path.");
    } catch { if (generation.current === ticket) setNotice("The original could not be located. Inspect the exact export again."); }
    finally { if (generation.current === ticket) setBusy(false); }
  }
  async function compare() {
    if (disabled || busy || !(note.excerpt ? sourceAvailable : available)) return;
    const ticket = ++generation.current;
    setBusy(true); setResult(undefined); setNotice("Verifying the original import and current Brain note…");
    try {
      const inspect = async (path: string, id: string, sha256: string) => {
        const raw = await invoke<Record<string, unknown>>("backend_brain_inspect_conversation", { path, conversationId: id, sourceSha256: sha256 });
        if (!originalPath || note.excerpt || special) return raw;
        if (typeof raw.content !== "string") throw new Error("The original note could not be verified.");
        return { ...raw, content: rebindMigrationProvenance(raw.content, path, originalPath, sha256) };
      };
      const read = (path: string) => invoke("backend_brain_note", { path });
      const current = () => generation.current === ticket;
      const comparison = special
        ? await compareSpecialRecovery(special, sourcePath, sourceSha256, selectedId, existingSha256,
          (selection, path, conversationId, sourceSha256) => selection.kind === "part"
            ? invoke("backend_brain_inspect_complete_part", { path, conversationId, sourceSha256, part: selection.part })
            : invoke("backend_brain_migration_branches", { action: "preview", path, conversationId, sourceSha256, branchId: selection.branch_id }),
          read, current).then(value => {
            if (value.existingSha256 !== existingSha256) throw new Error("The existing Brain note changed. Review it again.");
            return value;
          })
        : note.excerpt ? await compareMigrationExcerptRecovery(note, existingSha256, sourcePath, sourceSha256,
          (path, offset) => invoke("backend_brain_import_conversations", { path, offset }), inspect, read, current)
        : await compareMigrationRecovery(note, existingSha256, sourcePath, sourceSha256, selectedId, inspect, read, current);
      if (generation.current === ticket) {
        setResult(comparison); setNotice("Both versions were verified for this comparison. No note or recovery lock changed.");
      }
    } catch (error) {
      if (generation.current === ticket) setNotice(error instanceof Error ? error.message : "Comparison could not be verified.");
    } finally { if (generation.current === ticket) setBusy(false); }
  }
  if (storageUnavailable) return <p role="alert">Special migration recovery storage is unavailable. Existing recovery locks remain unchanged.</p>;
  if (corrupt) return <SpecialRecoveryStorageReview disabled={disabled || busy} />;
  if (note.redacted) return <MigrationRedactedRecovery note={note} existingSha256={existingSha256}
    sourcePath={sourcePath} sourceSha256={sourceSha256} conversationId={conversationId} disabled={disabled} onRecover={onRecoverRedacted} />;
  return <section className="candidate" aria-label="Compare original import with existing note">
    <h5>Compare original import</h5>
    <p className="muted">{note.excerpt
      ? "Inspect the exact original export. The saved numeric selection reconstructs the reviewed excerpt for comparison. No conversation text was stored in the recovery journal."
      : "Inspect the original export. If it moved, enter its original path below and select the original conversation manually."} Comparison leaves both notes and the recovery lock unchanged.</p>
    {!note.excerpt && !special && <label>Original export path used for import (optional if unchanged)
      <input value={originalPath} maxLength={400} disabled={disabled || busy} onChange={event => {
        setOriginalPath(event.target.value); setResult(undefined); setLocated(undefined); setNotice("");
      }} />
    </label>}
    {!note.excerpt && <><button type="button" disabled={disabled || busy || !sourceAvailable || !!originalPath} onClick={() => void locate()}>Locate original by reviewed fingerprint</button>
      {!!originalPath && <p className="muted">Select the original conversation in the export list before comparing.</p>}
      {located?.status === "matched" && <p>Located conversation at export position {Number(located.conversation_id!.split("@").at(-1)) + 1}.</p>}</>}
    <button type="button" disabled={disabled || busy || !(note.excerpt ? sourceAvailable : available)} onClick={() => void compare()}>{busy ? "Verifying locally…" : note.excerpt ? "Compare original excerpt" : "Compare original conversation"}</button>
    {result && <>
      <MigrationDifferenceReview key={result.existingSha256} original={result.expected} existing={result.existing} />
      <label>Original reviewed import<textarea className="document-preview" readOnly value={result.expected} /></label>
      <label>Existing Brain note<textarea className="document-preview" readOnly value={result.existing} /></label>
      {!note.excerpt && !special && !originalPath && <MigrationAlternateRecovery key={`${note.path}:${existingSha256}:${sourceSha256}:${selectedId}`}
        context={{ note, existingSha256, sourcePath, sourceSha256, conversationId: selectedId }} disabled={disabled || busy} onRecover={onRecover} />}
      {note.excerpt && <MigrationAlternateRecovery key={`${note.path}:${existingSha256}:${sourceSha256}`} selectionLabel="selected excerpts"
        context={{ kind: "excerpt" as const, note, existingSha256, sourcePath, sourceSha256 }} disabled={disabled || busy} onRecover={onRecoverSelection} />}
      {!!originalPath && !note.excerpt && !special && <p className="muted">Original provenance was checked for comparison only. Creating a new note requires a fresh import from the current export path.</p>}
      <button type="button" onClick={() => { setResult(undefined); setNotice("Comparison cleared from this view."); }}>Clear comparison</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
