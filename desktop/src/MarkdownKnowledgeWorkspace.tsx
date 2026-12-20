import { lazy, Suspense } from "react";
import MigrationSourcePicker from "./MigrationSourcePicker";
import { FeatureLoadBoundary } from "./FeatureLoadBoundary";
import { markdownDestinationAvailable, type UnconfirmedMarkdownNote } from "./markdown-migration-recovery";
import { matchesMarkdownImportConfirmation, type MarkdownImportConfirmation } from "./markdown-import-confirmation";
import type { SelectedMarkdown } from "./MarkdownPageSelection";
import type { VerifiedMarkdownImport } from "./migration-markdown-worklist";

const MarkdownSourceExcerpt = lazy(() => import("./MarkdownSourceExcerpt"));
const MarkdownLinkReview = lazy(() => import("./MarkdownLinkReview").then((module) => ({ default: module.MarkdownLinkReview })));
const MarkdownImportCheck = lazy(() => import("./MarkdownImportCheck").then((module) => ({ default: module.MarkdownImportCheck })));
const MarkdownPageSelection = lazy(() => import("./MarkdownPageSelection").then((module) => ({ default: module.MarkdownPageSelection })));
const MarkdownRecoveryReview = lazy(() => import("./MarkdownRecoveryReview"));
const MarkdownSourceWorklist = lazy(() => import("./MarkdownSourceWorklist"));

export type MarkdownMigrationPreview = { source_sha256: string; note_sha256: string; note_bytes: number;
  characters: number; offset: number; next_offset: number | null; preview: string; truncated: boolean };

type Props = {
  connected: boolean; toolsReady: boolean; studioSaving: boolean;
  markdownMigrationPath: string; setMarkdownMigrationPath: (value: string) => void;
  markdownMigrationDestination: string; setMarkdownMigrationDestination: (value: string) => void;
  markdownMigrationPreview?: MarkdownMigrationPreview; setMarkdownMigrationPreview: (value: MarkdownMigrationPreview | undefined) => void;
  markdownSelectionMode: boolean; setMarkdownSelectionMode: (value: boolean) => void;
  markdownSelectedPages?: SelectedMarkdown; setMarkdownSelectedPages: (value: SelectedMarkdown | undefined) => void;
  markdownImportPreview?: MarkdownMigrationPreview | SelectedMarkdown;
  markdownMigrationConfirming?: MarkdownImportConfirmation; setMarkdownMigrationConfirming: (value: MarkdownImportConfirmation | undefined) => void;
  markdownMigrationStatus: string; setMarkdownMigrationStatus: (value: string) => void;
  markdownMigrationBusy: boolean; markdownRecoveryIssue: string; markdownMigrationUnconfirmed: UnconfirmedMarkdownNote[];
  inspectMarkdownMigration: () => Promise<void>; inspectMarkdownMigrationPage: (offset: number) => Promise<void>;
  importMarkdownMigration: (confirm?: boolean) => Promise<void>; discardUnreadableMarkdownRecovery: () => void;
  inspectUnconfirmedMarkdownNote: (note: UnconfirmedMarkdownNote) => Promise<void>;
  releaseReviewedDifferentMarkdownNote: (note: UnconfirmedMarkdownNote) => boolean;
  stageReviewedLocalDraft: (content: string, title: string) => boolean;
  markdownVerifiedImport?: VerifiedMarkdownImport;
};

export default function MarkdownKnowledgeWorkspace(props: Props) {
  function changeSource(value: string) {
    props.setMarkdownMigrationPath(value);
    props.setMarkdownMigrationPreview(undefined);
    props.setMarkdownMigrationConfirming(undefined);
    props.setMarkdownSelectionMode(false);
    props.setMarkdownSelectedPages(undefined);
  }
  const { connected, toolsReady, studioSaving, markdownMigrationPath, setMarkdownMigrationPath,
    markdownMigrationDestination, setMarkdownMigrationDestination, markdownMigrationPreview, setMarkdownMigrationPreview,
    markdownSelectionMode, setMarkdownSelectionMode, markdownSelectedPages, setMarkdownSelectedPages, markdownImportPreview,
    markdownMigrationConfirming, setMarkdownMigrationConfirming, markdownMigrationStatus, setMarkdownMigrationStatus,
    markdownMigrationBusy, markdownRecoveryIssue, markdownMigrationUnconfirmed, inspectMarkdownMigration,
    inspectMarkdownMigrationPage, importMarkdownMigration, discardUnreadableMarkdownRecovery, inspectUnconfirmedMarkdownNote,
    releaseReviewedDifferentMarkdownNote, stageReviewedLocalDraft } = props;
  return (
            <section className="candidate" aria-label="Markdown and Obsidian knowledge import">
              <h3>Import Markdown knowledge</h3>
              <p className="muted">Review a Markdown file from the local workspace in 8,000-character pages, then copy the complete unchanged file into a new Brain note (up to 5 MB). Use a destination such as projects/my-project/notes.md to organise project knowledge. Source content is untrusted and is not added to agent context or sent to a provider. Existing notes are never overwritten.</p>
              <label>Markdown source path<input aria-label="Markdown source path" maxLength={400} value={markdownMigrationPath} disabled={markdownMigrationBusy} onChange={(event) => changeSource(event.target.value)} placeholder="relative/path/to/note.md" /></label>
              <MigrationSourcePicker kind="markdown" disabled={!connected || markdownMigrationBusy} onSelect={changeSource} />
              <Suspense fallback={<p role="status">Loading source worklist…</p>}><MarkdownSourceWorklist
                currentPath={markdownMigrationPath} verified={props.markdownVerifiedImport}
                disabled={!connected || markdownMigrationBusy}
                onOpen={path => {
                  if (markdownMigrationBusy || path === markdownMigrationPath.trim()) return;
                  if (markdownMigrationPreview && !window.confirm("Switch sources and discard the current unsaved review? Saved notes remain unchanged.")) return;
                  changeSource(path); setMarkdownMigrationDestination(""); setMarkdownMigrationStatus("");
                }} /></Suspense>
              <button type="button" disabled={!connected || markdownMigrationBusy || !markdownMigrationPath.trim()} onClick={() => void inspectMarkdownMigration()}>{markdownMigrationBusy ? "Inspecting…" : "Inspect Markdown source"}</button>
              {markdownMigrationPreview && <>
                <p className="muted" role="status">Showing characters {markdownMigrationPreview.offset + 1}–{markdownMigrationPreview.offset + Array.from(markdownMigrationPreview.preview).length} of {markdownMigrationPreview.characters.toLocaleString()}. {markdownSelectionMode ? "Import copies only the selected pages." : "Import copies the complete file, including pages you have not viewed."}</p>
                <textarea className="document-preview" aria-label="Markdown knowledge preview" readOnly value={markdownMigrationPreview.preview} />
                <FeatureLoadBoundary feature="Markdown excerpt review"><Suspense fallback={<p role="status">Loading Markdown excerpt review…</p>}>
                  <MarkdownSourceExcerpt key={`${markdownMigrationPreview.source_sha256}:${markdownMigrationPreview.offset}`}
                    source={{ source_sha256: markdownMigrationPreview.source_sha256, page: markdownMigrationPreview.offset / 8_000 + 1, text: markdownMigrationPreview.preview }}
                    disabled={markdownMigrationBusy || studioSaving} onStage={stageReviewedLocalDraft} />
                </Suspense></FeatureLoadBoundary>
                {(markdownMigrationPreview.offset > 0 || markdownMigrationPreview.next_offset !== null) && <div className="migration-pages" role="group" aria-label="Markdown source review pages"><button type="button" disabled={markdownMigrationBusy || markdownMigrationPreview.offset === 0} onClick={() => void inspectMarkdownMigrationPage(markdownMigrationPreview.offset - 8_000)}>Previous page</button><button type="button" disabled={markdownMigrationBusy || markdownMigrationPreview.next_offset === null} onClick={() => void inspectMarkdownMigrationPage(markdownMigrationPreview.next_offset!)}>Next page</button></div>}
                <Suspense fallback={<p role="status">Loading link review…</p>}><MarkdownLinkReview
                  key={`${markdownMigrationPath.trim()}:${markdownMigrationPreview.source_sha256}:${markdownMigrationPreview.offset}`}
                  path={markdownMigrationPath.trim()} page={markdownMigrationPreview} destination={markdownMigrationDestination}
                  disabled={!connected || markdownMigrationBusy || studioSaving} onStage={stageReviewedLocalDraft} /></Suspense>
                <Suspense fallback={<p role="status">Loading page selection…</p>}><MarkdownPageSelection key={`${markdownMigrationPath.trim()}:${markdownMigrationPreview.source_sha256}`}
                  path={markdownMigrationPath.trim()} sourceSha256={markdownMigrationPreview.source_sha256}
                  characters={markdownMigrationPreview.characters} viewedPage={markdownMigrationPreview.offset / 8_000 + 1} mode={markdownSelectionMode}
                  disabled={!connected || markdownMigrationBusy}
                  onMode={(mode) => { setMarkdownSelectionMode(mode); setMarkdownSelectedPages(undefined); setMarkdownMigrationConfirming(undefined); }}
                  onSelect={(selection) => { setMarkdownSelectedPages(selection); setMarkdownMigrationConfirming(undefined); }} /></Suspense>
                <label>New Brain note path<input aria-label="Markdown Brain destination" maxLength={400} value={markdownMigrationDestination} onChange={(event) => { setMarkdownMigrationDestination(event.target.value); setMarkdownMigrationConfirming(undefined); }} placeholder="projects/my-project/notes.md" /></label>
                {markdownImportPreview && <Suspense fallback={<p role="status">Loading import verification…</p>}><MarkdownImportCheck
                  sourcePath={markdownMigrationPath.trim()} fingerprint={markdownImportPreview}
                  scope={markdownSelectionMode && markdownSelectedPages ? { kind: "pages", first: markdownSelectedPages.first_page,
                    last: markdownSelectedPages.last_page, pages: markdownSelectedPages.pages } : { kind: "full" }}
                  suggestedDestination={markdownMigrationDestination} disabled={!connected || markdownMigrationBusy} /></Suspense>}
                {!markdownMigrationConfirming && <button type="button" disabled={!connected || markdownMigrationBusy || !markdownImportPreview || !!markdownRecoveryIssue || !toolsReady || markdownMigrationUnconfirmed.length >= 10 || !markdownDestinationAvailable(markdownMigrationDestination.trim(), markdownMigrationUnconfirmed)} onClick={() => void importMarkdownMigration()}>{markdownMigrationBusy ? "Reviewing…" : "Review Markdown import"}</button>}
                {markdownMigrationConfirming && <div className="candidate" role="group" aria-label={markdownSelectionMode ? "Confirm selected Markdown import" : "Confirm complete Markdown import"}><p className="muted">{markdownSelectionMode && markdownSelectedPages ? `Copy source pages ${markdownSelectedPages.pages?.join(", ") ?? `${markdownSelectedPages.first_page}–${markdownSelectedPages.last_page}`} into a new Brain note.` : "Copy the complete unchanged file, including any pages not viewed, into a new Brain note."} No provider request or agent-memory update will occur.</p><p>Source: {markdownMigrationConfirming.sourcePath}</p><p>Source SHA-256: <code>{markdownMigrationConfirming.sourceSha256}</code></p><p>Destination: {markdownMigrationConfirming.destination}</p><p>Complete note: {markdownMigrationConfirming.noteBytes.toLocaleString()} bytes · {markdownMigrationConfirming.characters.toLocaleString()} source characters</p><button type="button" disabled={!connected || markdownMigrationBusy || !!markdownRecoveryIssue || !toolsReady || !matchesMarkdownImportConfirmation(markdownMigrationConfirming, markdownMigrationPath, markdownMigrationDestination, markdownImportPreview) || !markdownDestinationAvailable(markdownMigrationDestination.trim(), markdownMigrationUnconfirmed)} onClick={() => void importMarkdownMigration(true)}>{markdownMigrationBusy ? "Importing…" : markdownSelectionMode ? "Confirm selected-page import" : "Confirm complete-file import"}</button><button type="button" disabled={markdownMigrationBusy} onClick={() => { setMarkdownMigrationConfirming(undefined); setMarkdownMigrationStatus("Markdown import cancelled. No note was created."); }}>Cancel import</button></div>}
              </>}
              {markdownRecoveryIssue && <div className="candidate" role="alert"><p>{markdownRecoveryIssue}</p><button type="button" disabled={markdownMigrationBusy || !toolsReady} onClick={discardUnreadableMarkdownRecovery}>Discard recovery metadata after inspecting Brain</button></div>}
              {markdownMigrationStatus && <p className="muted" role="status">{markdownMigrationStatus}</p>}
              {markdownMigrationUnconfirmed.length > 0 && <div className="candidate"><p>Unconfirmed create-only Markdown destinations remain locked across restart and source or path edits. Check each exact Brain note before importing there again.</p>{markdownMigrationUnconfirmed.map((note) => <div key={note.path}>
                <button type="button" disabled={!connected || markdownMigrationBusy || !!markdownRecoveryIssue} onClick={() => void inspectUnconfirmedMarkdownNote(note)}>Check exact Markdown note {note.path}</button>
                <Suspense fallback={<p role="status">Loading note review…</p>}><MarkdownRecoveryReview note={note} disabled={!connected || markdownMigrationBusy || !!markdownRecoveryIssue} onKeep={releaseReviewedDifferentMarkdownNote} /></Suspense>
              </div>)}</div>}
            </section>
  );
}
