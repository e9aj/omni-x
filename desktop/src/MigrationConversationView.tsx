import { lazy, Suspense, type Dispatch, type SetStateAction, type RefObject, type ReactElement } from "react";
import type { MigrationBatchItem, MigrationReviewReceipt, MigrationBatchPlan } from "./migration-batch";
import { reviewedMigrationSelectionCount, updateMigrationBatchSelection } from "./migration-batch";
import type { MigrationTitleSearch } from "./migration-search";
import type { UnconfirmedMigrationNote, MigrationRecoveryCheck } from "./migration-recovery";
import type { MigrationSelectionPlan } from "./migration-selection-plan";
import type { MigrationBatchReceipt } from "./migration-batch-audit";
import type { RedactedMigrationDraft } from "./migration-redacted-draft";
import type { WindowDraft } from "./migration-message-window";
import type { MultiWindowDraft } from "./migration-multi-window";
import type { LongMessageDraft } from "./migration-long-message";
import { migrationFullReviewPagesShown } from "./migration-full-review";
import { migrationPreflightTargets } from "./migration-import-preflight";
import MigrationMediaWarning from "./MigrationMediaWarning";
import MigrationSourcePicker from "./MigrationSourcePicker";
import SpecialRecoveryStorageReview from "./SpecialRecoveryStorageReview";

type MigrationConversation = { id: string; title: string; preview: string; message_count: number; preview_truncated: boolean; import_truncated: boolean; omitted_media_blocks?: number };
type BackendStatus = { connected: boolean };

const MigrationExcerpt = lazy(() => import("./MigrationExcerpt"));
const MigrationBranchReview = lazy(() => import("./MigrationBranchReview"));
const MigrationCoverage = lazy(() => import("./MigrationCoverage"));
const MigrationRecoveryComparison = lazy(() => import("./MigrationRecoveryComparison"));
const MigrationWindowRecovery = lazy(() => import("./MigrationWindowRecovery"));
const MigrationFragmentRecovery = lazy(() => import("./MigrationFragmentRecovery"));
const MigrationMultiWindowRecovery = lazy(() => import("./MigrationMultiWindowRecovery"));
const MigrationVisibleSearch = lazy(() => import("./MigrationVisibleSearch"));
const MigrationImportPreflight = lazy(() => import("./MigrationImportPreflight"));
const MigrationSavedNoteCheck = lazy(() => import("./MigrationSavedNoteCheck"));
const MigrationBatchAudit = lazy(() => import("./MigrationBatchAudit"));
const MigrationBatchReceiptReview = lazy(() => import("./MigrationBatchReceiptReview"));
const MigrationPortablePlan = lazy(() => import("./MigrationPortablePlan"));
const MigrationCompleteParts = lazy(() => import("./MigrationCompleteParts"));
const MigrationReviewedMarkdownExport = lazy(() => import("./MigrationReviewedMarkdownExport"));

type Props = {
  migrationBusy: boolean;
  migrationPath: string;
  setMigrationPath: Dispatch<SetStateAction<string>>;
  setMigrationItems: Dispatch<SetStateAction<MigrationConversation[]>>;
  setMigrationSourceHash: Dispatch<SetStateAction<string>>;
  setMigrationSourceVerified: Dispatch<SetStateAction<boolean>>;
  setMigrationTitleSearch: Dispatch<SetStateAction<MigrationTitleSearch | undefined>>;
  setMigrationTitleSearchNotice: Dispatch<SetStateAction<string>>;
  setMigrationOffset: Dispatch<SetStateAction<number>>;
  setMigrationTotal: Dispatch<SetStateAction<number>>;
  setMigrationNextOffset: Dispatch<SetStateAction<number | null>>;
  setMigrationSelection: Dispatch<SetStateAction<string>>;
  setMigrationFullReview: Dispatch<SetStateAction<{ conversation_id: string; source_sha256: string; content: string; message_count: number; import_truncated: boolean; } | undefined>>;
  setMigrationSingleReviewed: Dispatch<SetStateAction<MigrationReviewReceipt | null>>;
  setMigrationImportedPath: Dispatch<SetStateAction<string>>;
  setMigrationConfirming: Dispatch<SetStateAction<boolean>>;
  setMigrationBatchSelected: Dispatch<SetStateAction<MigrationBatchItem[]>>;
  setMigrationBatchReviewed: Dispatch<SetStateAction<MigrationReviewReceipt[]>>;
  setMigrationBatchConfirming: Dispatch<SetStateAction<boolean>>;
  setMigrationBatchStatus: Dispatch<SetStateAction<string>>;
  setMigrationBatchImportedPaths: Dispatch<SetStateAction<string[]>>;
  status: BackendStatus;
  inspectConversationExport: (offset?: number, focusId?: string | undefined, revalidate?: boolean) => Promise<void>;
  migrationSourceHash: string;
  migrationSourceVerified: boolean;
  migrationOffset: number;
  migrationSelection: string;
  migrationItems: MigrationConversation[];
  migrationBatchSelected: MigrationBatchItem[];
  discardInspectedConversationExport: () => void;
  migrationUnconfirmedNotes: UnconfirmedMigrationNote[];
  migrationRecoveryIssue: string;
  discardUnreadableMigrationRecovery: () => void;
  migrationBatchAudit: { sourcePath: string; sourceHash: string; receipts: MigrationBatchReceipt[]; } | undefined;
  searchConversationTitles: (offset?: number) => Promise<void>;
  migrationTitleQuery: string;
  setMigrationTitleQuery: Dispatch<SetStateAction<string>>;
  migrationTitleSearchNotice: string;
  migrationTitleSearch: MigrationTitleSearch | undefined;
  migrationTotal: number;
  migrationNextOffset: number | null;
  setMigrationReviewError: Dispatch<SetStateAction<string>>;
  inspectFullConversation: (conversationId?: string) => Promise<void>;
  migrationReviewError: string;
  migrationFullReview: { conversation_id: string; source_sha256: string; content: string; message_count: number; import_truncated: boolean; } | undefined;
  renderMigrationFullReviewPages: (label: string) => ReactElement | null;
  migrationHighestReviewPageShown: number;
  markSingleConversationReviewed: () => Promise<void>;
  studioSaving: boolean;
  stageReviewedLocalDraft: (content: string, title?: string) => boolean;
  importReviewedBranch: (preview: import("./migration-branches").BranchPreview, destination: string) => Promise<boolean>;
  importReviewedCompletePart: (preview: import("./migration-complete-parts").CompleteMigrationPart, destination: string) => Promise<boolean>;
  importReviewedConversationExcerpt: (preview: import("./migration-excerpt").MigrationExcerpt, destination: string) => Promise<void>;
  importReviewedRedactedConversation: (preview: RedactedMigrationDraft, destination: string) => Promise<void>;
  importReviewedMessageWindow: (draft: WindowDraft, destination: string) => Promise<void>;
  importReviewedMultiWindow: (draft: MultiWindowDraft, destination: string) => Promise<void>;
  importReviewedLongMessage: (draft: LongMessageDraft, destination: string) => Promise<void>;
  migrationSingleReviewed: MigrationReviewReceipt | null;
  migrationDestination: string;
  setMigrationDestination: Dispatch<SetStateAction<string>>;
  migrationConfirming: boolean;
  migrationTools: typeof import("./migration-recovery") | null;
  importSelectedConversation: (confirmed?: boolean) => Promise<void>;
  migrationStatus: string;
  setMigrationStatus: Dispatch<SetStateAction<string>>;
  migrationImportedPath: string;
  openNote: (path: string, discardConfirmed?: boolean) => Promise<boolean>;
  inspectAllUnconfirmedMigrationNotes: () => Promise<void>;
  migrationRecoveryChecking: boolean;
  migrationRecoveryBatchCancelRef: RefObject<boolean>;
  inspectUnconfirmedMigrationNote: (note: UnconfirmedMigrationNote) => Promise<void>;
  migrationRecoveryChecks: MigrationRecoveryCheck[];
  reviewDifferentUnconfirmedMigrationNote: (path: string) => Promise<void>;
  migrationRecoveryReview: { note: UnconfirmedMigrationNote; content: string; sha256: string; } | undefined;
  keepReviewedDifferentMigrationNote: () => Promise<void>;
  recoverReviewedMigrationToNewNote: (request: import("./MigrationAlternateRecovery").MigrationAlternateRecoveryRequest) => Promise<boolean>;
  recoverReviewedMigrationSelectionToNewNote: (request: import("./migration-selection-alternate-recovery").MigrationSelectionAlternateRequest) => Promise<boolean>;
  recoverReviewedMigrationRedactedToNewNote: (request: import("./migration-redacted-alternate-recovery").RedactedAlternateRecoveryRequest) => Promise<boolean>;
  setMigrationRecoveryReview: Dispatch<SetStateAction<{ note: UnconfirmedMigrationNote; content: string; sha256: string; } | undefined>>;
  migrationSelectionPlan: MigrationSelectionPlan | null;
  migrationPlanIssue: string;
  restoreSavedMigrationSelectionPlan: () => Promise<void>;
  clearMigrationSelectionPlan: () => void;
  importMigrationSelectionPlan: (plan: MigrationSelectionPlan) => boolean;
  migrationPlanNotice: string;
  migrationBatchFolder: string;
  setMigrationBatchFolder: Dispatch<SetStateAction<string>>;
  plannedBatchConversations: () => MigrationBatchPlan[];
  saveMigrationSelectionPlan: () => void;
  migrationBatchReviewed: MigrationReviewReceipt[];
  markBatchConversationReviewed: (item: MigrationBatchItem) => Promise<void>;
  migrationBatchConfirming: boolean;
  importSelectedConversationBatch: (confirm?: boolean) => Promise<void>;
  migrationBatchStatus: string;
  migrationBatchImportedPaths: string[];
};

export default function MigrationConversationView({
  migrationBusy,
  migrationPath,
  setMigrationPath,
  setMigrationItems,
  setMigrationSourceHash,
  setMigrationSourceVerified,
  setMigrationTitleSearch,
  setMigrationTitleSearchNotice,
  setMigrationOffset,
  setMigrationTotal,
  setMigrationNextOffset,
  setMigrationSelection,
  setMigrationFullReview,
  setMigrationSingleReviewed,
  setMigrationImportedPath,
  setMigrationConfirming,
  setMigrationBatchSelected,
  setMigrationBatchReviewed,
  setMigrationBatchConfirming,
  setMigrationBatchStatus,
  setMigrationBatchImportedPaths,
  status,
  inspectConversationExport,
  migrationSourceHash,
  migrationSourceVerified,
  migrationOffset,
  migrationSelection,
  migrationItems,
  migrationBatchSelected,
  discardInspectedConversationExport,
  migrationUnconfirmedNotes,
  migrationRecoveryIssue,
  discardUnreadableMigrationRecovery,
  migrationBatchAudit,
  searchConversationTitles,
  migrationTitleQuery,
  setMigrationTitleQuery,
  migrationTitleSearchNotice,
  migrationTitleSearch,
  migrationTotal,
  migrationNextOffset,
  setMigrationReviewError,
  inspectFullConversation,
  migrationReviewError,
  migrationFullReview,
  renderMigrationFullReviewPages,
  migrationHighestReviewPageShown,
  markSingleConversationReviewed,
  studioSaving,
  stageReviewedLocalDraft,
  importReviewedBranch,
  importReviewedCompletePart,
  importReviewedConversationExcerpt,
  importReviewedRedactedConversation,
  importReviewedMessageWindow,
  importReviewedMultiWindow,
  importReviewedLongMessage,
  migrationSingleReviewed,
  migrationDestination,
  setMigrationDestination,
  migrationConfirming,
  migrationTools,
  importSelectedConversation,
  migrationStatus,
  setMigrationStatus,
  migrationImportedPath,
  openNote,
  inspectAllUnconfirmedMigrationNotes,
  migrationRecoveryChecking,
  migrationRecoveryBatchCancelRef,
  inspectUnconfirmedMigrationNote,
  migrationRecoveryChecks,
  reviewDifferentUnconfirmedMigrationNote,
  migrationRecoveryReview,
  keepReviewedDifferentMigrationNote,
  recoverReviewedMigrationToNewNote,
  recoverReviewedMigrationSelectionToNewNote,
  recoverReviewedMigrationRedactedToNewNote,
  setMigrationRecoveryReview,
  migrationSelectionPlan,
  migrationPlanIssue,
  restoreSavedMigrationSelectionPlan,
  clearMigrationSelectionPlan,
  importMigrationSelectionPlan,
  migrationPlanNotice,
  migrationBatchFolder,
  setMigrationBatchFolder,
  plannedBatchConversations,
  saveMigrationSelectionPlan,
  migrationBatchReviewed,
  markBatchConversationReviewed,
  migrationBatchConfirming,
  importSelectedConversationBatch,
  migrationBatchStatus,
  migrationBatchImportedPaths
}: Props) {
  function changeSource(value: string) {
    setMigrationPath(value); setMigrationItems([]); setMigrationSourceHash(""); setMigrationSourceVerified(false);
    setMigrationTitleSearch(undefined); setMigrationTitleSearchNotice(""); setMigrationOffset(0); setMigrationTotal(0);
    setMigrationNextOffset(null); setMigrationSelection(""); setMigrationFullReview(undefined); setMigrationSingleReviewed(null);
    setMigrationImportedPath(""); setMigrationConfirming(false); setMigrationBatchSelected([]); setMigrationBatchReviewed([]);
    setMigrationBatchConfirming(false); setMigrationBatchStatus(""); setMigrationBatchImportedPaths([]);
  }
  return (
<section className="candidate" aria-label="Selective AI conversation import">
              <h3>Selective AI conversation import</h3>
              <p className="muted">Choose a user-exported ChatGPT or Claude conversations.json file or ZIP in the local workspace. ZIPs may contain one conversations.json or complete numbered conversation shards. Claude support requires a single complete parent chain and accepts text blocks only. Ambiguous branches and unsupported formats are skipped. Inspect and select only the conversations you want before creating Brain notes. Source text is untrusted, stays local, and is not sent to a provider or added to agent memory. Tool/private analysis messages are excluded; each import is capped at 100 messages and 100,000 characters.</p>
              <label>Export file path<input aria-label="AI conversation export path" maxLength={400} disabled={migrationBusy} value={migrationPath} onChange={(event) => changeSource(event.target.value)} placeholder="relative/path/to/export.zip" /></label>
              <MigrationSourcePicker kind="conversation" disabled={!status.connected || migrationBusy} onSelect={changeSource} />
              <button type="button" disabled={!status.connected || migrationBusy || !migrationPath.trim()} onClick={() => void inspectConversationExport(migrationSourceHash && !migrationSourceVerified ? migrationOffset : 0, migrationSourceHash && !migrationSourceVerified ? migrationSelection : undefined, true)}>{migrationBusy ? "Reading export…" : migrationSourceHash && !migrationSourceVerified ? "Recheck exact export and resume" : "Inspect export"}</button>
              {(migrationPath || migrationSourceHash || migrationItems.length > 0 || migrationBatchSelected.length > 0) && <button type="button" disabled={migrationBusy} onClick={discardInspectedConversationExport}>Discard inspected export from this window</button>}
              {migrationUnconfirmedNotes.length > 0 && <p role="status">Unconfirmed Brain note destinations remain locked across restart and remain available below for authenticated readback, even after discarding this export review.</p>}
              <SpecialRecoveryStorageReview disabled={migrationBusy} />
              {migrationRecoveryIssue && <div className="candidate" role="alert"><p>{migrationRecoveryIssue}</p><button type="button" disabled={migrationBusy} onClick={discardUnreadableMigrationRecovery}>Discard recovery metadata after inspecting Brain</button></div>}
              {migrationSourceHash && !migrationSourceVerified && <button type="button" disabled={!status.connected || migrationBusy} onClick={() => void inspectConversationExport(0, undefined, true)}>Inspect file afresh from page 1</button>}
              {migrationSourceHash && !migrationSourceVerified && <p role="alert">Previous export previews and review marks are retained for reference, but searching, reviewing and importing are locked. Recheck the exact local export; only the same source digest can restore those review marks.</p>}
              {migrationSourceHash && <Suspense fallback={<p role="status">Loading export coverage…</p>}><MigrationCoverage key={`${migrationPath.trim()}:${migrationSourceHash}`} path={migrationPath.trim()} source={migrationSourceHash} disabled={!status.connected || migrationBusy || !migrationSourceVerified} onOpenPage={(offset, id) => void inspectConversationExport(offset, id)} /></Suspense>}
              {migrationSourceHash && <Suspense fallback={<p role="status">Loading batch receipt tools…</p>}><MigrationBatchReceiptReview
                sourcePath={migrationPath.trim()} sourceHash={migrationSourceHash}
                receipts={migrationBatchAudit?.sourcePath === migrationPath.trim() && migrationBatchAudit.sourceHash === migrationSourceHash ? migrationBatchAudit.receipts : undefined}
                onOpenSource={(offset, id) => void inspectConversationExport(offset, id)}
                disabled={!status.connected || migrationBusy || !migrationSourceVerified} /></Suspense>}
              {migrationSourceHash && <Suspense fallback={<p role="status">Loading local text search…</p>}><MigrationVisibleSearch key={`${migrationPath.trim()}:${migrationSourceHash}`} path={migrationPath.trim()} source={migrationSourceHash} disabled={!status.connected || migrationBusy || !migrationSourceVerified} onOpen={(offset, id) => void inspectConversationExport(offset, id)} /></Suspense>}
              {migrationSourceHash && <section className="candidate" aria-label="Find a conversation in this export">
                <h4>Find by conversation title</h4>
                <p className="muted">Search only titles in this exact inspected local export. Results contain no message text. Opening a result selects its page for the normal full-note review and create-only import; search itself saves nothing and calls no provider.</p>
                <form onSubmit={(event) => { event.preventDefault(); void searchConversationTitles(); }}><label>Title contains<input aria-label="Search AI conversation titles" maxLength={80} value={migrationTitleQuery} disabled={migrationBusy || !migrationSourceVerified} onChange={(event) => { setMigrationTitleQuery(event.target.value); setMigrationTitleSearch(undefined); setMigrationTitleSearchNotice(""); }} placeholder="At least two characters" /></label><button type="submit" disabled={migrationBusy || !migrationSourceVerified || migrationTitleQuery.trim().length < 2}>Search titles</button></form>
                {migrationTitleSearchNotice && <p role="status" aria-live="polite">{migrationTitleSearchNotice}</p>}
                {migrationTitleSearch && <>
                  <ul>{migrationTitleSearch.matches.map((item) => <li key={item.id}><button type="button" disabled={migrationBusy || !migrationSourceVerified} onClick={() => void inspectConversationExport(item.page_offset, item.id)}>Open conversation {item.title} on page {item.page_offset / 200 + 1}</button><small> · {item.message_count} messages{item.import_truncated ? " · import will be truncated" : ""}</small></li>)}</ul>
                  {migrationTitleSearch.title_matches > 50 && <div className="migration-pages" role="group" aria-label="Conversation title search pages"><button type="button" disabled={migrationBusy || !migrationSourceVerified || migrationTitleSearch.offset === 0} onClick={() => void searchConversationTitles(migrationTitleSearch.offset - 50)}>Previous title matches</button><span role="status">Title matches {migrationTitleSearch.offset + 1}–{Math.min(migrationTitleSearch.offset + 50, migrationTitleSearch.title_matches)} of {migrationTitleSearch.title_matches}</span><button type="button" disabled={migrationBusy || !migrationSourceVerified || migrationTitleSearch.next_offset === null} onClick={() => void searchConversationTitles(migrationTitleSearch.next_offset!)}>Next title matches</button></div>}
                </>}
              </section>}
              {migrationSourceHash && migrationTotal > 200 && <div className="migration-pages" role="group" aria-label="Conversation export pages"><button type="button" disabled={migrationBusy || !migrationSourceVerified || migrationOffset === 0} onClick={() => void inspectConversationExport(migrationOffset - 200)}>Previous page</button><span role="status" aria-live="polite" aria-label={`Conversations ${migrationOffset + 1}–${Math.min(migrationOffset + 200, migrationTotal)} of ${migrationTotal}`}>Conversations {migrationOffset + 1}–{Math.min(migrationOffset + 200, migrationTotal)} of {migrationTotal}</span><button type="button" disabled={migrationBusy || !migrationSourceVerified || migrationNextOffset === null} onClick={() => void inspectConversationExport(migrationNextOffset!)}>Next page</button></div>}
              {migrationItems.length > 0 && <>
                <label>Choose one conversation<select aria-label="Conversation to import" disabled={migrationBusy || !migrationSourceVerified} value={migrationSelection} onChange={(event) => { setMigrationSelection(event.target.value); setMigrationFullReview(undefined); setMigrationReviewError(""); setMigrationSingleReviewed(null); setMigrationConfirming(false); }}>{migrationItems.map((item) => <option key={item.id} value={item.id}>{item.title} · {item.message_count} messages</option>)}</select></label>
                {migrationItems.find((item) => item.id === migrationSelection) && <textarea className="document-preview" aria-label="Selected conversation preview" readOnly value={migrationItems.find((item) => item.id === migrationSelection)?.preview ?? ''} />}
                <MigrationMediaWarning count={migrationItems.find(item => item.id === migrationSelection)?.omitted_media_blocks} />
                <button type="button" disabled={!status.connected || migrationBusy || !migrationSourceVerified || !migrationSelection || !migrationSourceHash} onClick={() => void inspectFullConversation()}>Review full bounded note text locally</button>
                {migrationReviewError && <p role="alert" aria-live="assertive">{migrationReviewError}</p>}
                {migrationFullReview?.conversation_id === migrationSelection && migrationSourceVerified && migrationSourceHash && <Suspense fallback={<p role="status">Loading branch review…</p>}>
                  <MigrationBranchReview key={`${migrationPath.trim()}:${migrationSourceHash}:${migrationSelection}`}
                    path={migrationPath.trim()} conversationId={migrationSelection} source={migrationSourceHash}
                    title={migrationItems.find(item => item.id === migrationSelection)?.title ?? "Conversation"}
                    disabled={!status.connected || migrationBusy || studioSaving} onStage={stageReviewedLocalDraft} onImport={importReviewedBranch} />
                </Suspense>}
                {migrationItems.find(item => item.id === migrationSelection)?.import_truncated && migrationSourceVerified && migrationSourceHash && <Suspense fallback={<p role="status">Loading complete conversation review…</p>}>
                  <MigrationCompleteParts key={`${migrationPath.trim()}:${migrationSourceHash}:${migrationSelection}`}
                    path={migrationPath.trim()} conversationId={migrationSelection} source={migrationSourceHash}
                    disabled={!status.connected || migrationBusy || !!migrationRecoveryIssue} onImport={importReviewedCompletePart} />
                </Suspense>}
                {migrationFullReview?.conversation_id === migrationSelection && migrationFullReview.source_sha256 === migrationSourceHash && !migrationBatchSelected.some((item) => item.id === migrationSelection) && <div className="candidate"><p className="muted">Exact note text, including the source footer, from the inspected export. This local review creates no note or task and sends nothing to a provider.</p>{renderMigrationFullReviewPages("Full selected conversation note review")}<button type="button" disabled={migrationBusy || !migrationSourceVerified || !migrationFullReviewPagesShown(migrationFullReview.content, migrationHighestReviewPageShown)} onClick={markSingleConversationReviewed}>Mark exact note reviewed</button><button type="button" onClick={() => setMigrationFullReview(undefined)}>Clear full review from this window</button><Suspense fallback={<p role="status">Loading excerpt review…</p>}><MigrationExcerpt key={`${migrationFullReview.source_sha256}:${migrationFullReview.conversation_id}`} path={migrationPath.trim()} source={migrationFullReview} disabled={migrationBusy || !migrationSourceVerified || studioSaving} onStage={stageReviewedLocalDraft} onImport={importReviewedConversationExcerpt} onImportRedacted={importReviewedRedactedConversation} onImportWindow={importReviewedMessageWindow} onImportMultiWindow={importReviewedMultiWindow} onImportFragment={importReviewedLongMessage} /></Suspense></div>}
                {migrationFullReview?.conversation_id === migrationSelection && migrationFullReview.source_sha256 === migrationSourceHash &&
                  migrationSingleReviewed?.conversation_id === migrationSelection && migrationSingleReviewed.source_sha256 === migrationSourceHash &&
                  <Suspense fallback={<p role="status">Loading reviewed Markdown export…</p>}><MigrationReviewedMarkdownExport
                    review={migrationFullReview} receipt={migrationSingleReviewed} source={migrationSourceHash} id={migrationSelection}
                    disabled={!status.connected || migrationBusy || !migrationSourceVerified} /></Suspense>}
                {migrationFullReview?.conversation_id === migrationSelection && migrationFullReview.source_sha256 === migrationSourceHash && <Suspense fallback={<p role="status">Loading saved-note check…</p>}><MigrationSavedNoteCheck key={`${migrationPath.trim()}:${migrationSourceHash}:${migrationSelection}`} source={migrationFullReview} sourcePath={migrationPath.trim()} disabled={!status.connected || migrationBusy || !migrationSourceVerified} /></Suspense>}
                {migrationItems.find((item) => item.id === migrationSelection) && reviewedMigrationSelectionCount([{ ...migrationItems.find((item) => item.id === migrationSelection)!, source_sha256: migrationSourceHash }], migrationSingleReviewed ? [migrationSingleReviewed] : [], migrationSourceHash) === 1 && <p role="status">Exact full note marked reviewed for this export{migrationSourceVerified ? "." : ", pending source recheck."}</p>}
                {migrationItems.find((item) => item.id === migrationSelection)?.preview_truncated && <p className="muted">Preview shows only the first 400 characters. The imported note can contain more of this conversation.</p>}
                {migrationItems.find((item) => item.id === migrationSelection)?.import_truncated && <p role="alert">This conversation exceeds the local import limit. Its Brain note will stop at 100 messages or 100,000 characters and include a truncation marker.</p>}
                <label>New Brain note path<input aria-label="Imported conversation note path" maxLength={400} value={migrationDestination} onChange={(event) => { setMigrationDestination(event.target.value); setMigrationConfirming(false); }} placeholder="imports/conversation.md" /></label>
                {!migrationConfirming && migrationSingleReviewed && migrationSingleReviewed.conversation_id === migrationSelection && migrationSourceVerified && <Suspense fallback={<p role="status">Loading import checks...</p>}><MigrationImportPreflight
                  path={migrationPath.trim()} source={migrationSourceHash} reviewLabel="Review local import"
                  targets={migrationPreflightTargets(migrationItems.filter((item) => item.id === migrationSelection).map((item) => ({ conversation_id: item.id, title: item.title, message_count: item.message_count, destination: migrationDestination.trim() })), migrationItems.filter((item) => item.id === migrationSelection).map((item) => ({ ...item, source_sha256: migrationSourceHash })), [migrationSingleReviewed], migrationSourceHash)}
                  disabled={!status.connected || migrationBusy || !!migrationRecoveryIssue || migrationUnconfirmedNotes.length >= 20 || !migrationTools!.migrationDestinationsAvailable([migrationDestination.trim()], migrationUnconfirmedNotes)} onReview={() => void importSelectedConversation()} /></Suspense>}
              {migrationConfirming && <div className="candidate" role="group" aria-label="Confirm local conversation import"><p id="conversation-import-disclosure" className="muted" role="status" aria-live="polite" aria-label={migrationStatus}>{migrationStatus}</p><button type="button" disabled={!status.connected || migrationBusy || !!migrationRecoveryIssue || migrationUnconfirmedNotes.length >= 20 || !migrationSourceVerified || !migrationTools!.migrationDestinationsAvailable([migrationDestination.trim()], migrationUnconfirmedNotes) || !migrationSingleReviewed || migrationSingleReviewed.conversation_id !== migrationSelection || migrationSingleReviewed.source_sha256 !== migrationSourceHash} aria-label="Confirm local conversation import" aria-describedby="conversation-import-disclosure" onClick={() => void importSelectedConversation(true)}>{migrationBusy ? "Importing…" : "Confirm import"}</button><button type="button" disabled={migrationBusy} onClick={() => { setMigrationConfirming(false); setMigrationStatus("Import cancelled. No note was created."); }}>Cancel import</button></div>}
              </>}
              {migrationStatus && !migrationConfirming && <div className="document-preview" role="status" aria-live="polite">{migrationStatus}</div>}
              {migrationImportedPath && <button type="button" onClick={() => void openNote(migrationImportedPath)}>Open imported Brain note</button>}
              {migrationUnconfirmedNotes.length > 0 && <div className="candidate" role="alert"><p>These create-only outcomes are unconfirmed. Each exact destination stays locked across restart and export changes until an authenticated read verifies its reviewed text or confirms it is absent. No import is retried by this check.</p>
                <button type="button" disabled={!status.connected || migrationBusy || !!migrationRecoveryIssue} onClick={() => void inspectAllUnconfirmedMigrationNotes()}>Check all unconfirmed destinations</button>
                {migrationRecoveryChecking && <button type="button" onClick={() => { migrationRecoveryBatchCancelRef.current = true; }}>Stop recovery check</button>}
                {migrationUnconfirmedNotes.map((note) => <button type="button" key={note.path} disabled={!status.connected || migrationBusy || !!migrationRecoveryIssue} onClick={() => void inspectUnconfirmedMigrationNote(note)}>Check exact Brain note {note.path}</button>)}
              </div>}
              {migrationRecoveryChecks.length > 0 && <section className="candidate" aria-label="Last batch recovery check" role="status">
                <h4>Last batch recovery check</h4>
                <ul>{migrationRecoveryChecks.map((check) => <li key={check.path}>{check.path} · {check.state === "verified" ? "Exact reviewed text verified" : check.state === "absent" ? "No note found" : check.state === "different" ? "Different note exists, still locked" : "Read could not be verified, still locked"}
                  {check.state === "verified" && <button type="button" disabled={!status.connected} onClick={() => void openNote(check.path)}>Open verified note</button>}
                  {check.state === "different" && migrationUnconfirmedNotes.some((note) => note.path === check.path) && <button type="button" disabled={!status.connected || migrationBusy || !!migrationRecoveryIssue} onClick={() => void reviewDifferentUnconfirmedMigrationNote(check.path)}>Review different existing note</button>}</li>)}</ul>
                <p className="muted">This check read local Brain notes only. It did not create, replace or retry any note.</p>
              </section>}
              {migrationRecoveryReview && <section className="candidate" aria-label="Review different existing Brain note">
                <h4>Existing note at {migrationRecoveryReview.note.path}</h4>
                <p>Keeping this note releases only the recovery lock. The note stays unchanged and future imports cannot overwrite it.</p>
                <textarea className="document-preview" aria-label="Exact existing Brain note" readOnly value={migrationRecoveryReview.content} />
                <Suspense fallback={<p role="status">Loading combined recovery comparison…</p>}><MigrationMultiWindowRecovery
                  note={migrationRecoveryReview.note} existingSha256={migrationRecoveryReview.sha256}
                  sourcePath={migrationPath.trim()} sourceSha256={migrationSourceVerified ? migrationSourceHash : ""}
                  disabled={!status.connected || migrationBusy || !migrationSourceVerified}
                ><Suspense fallback={<p role="status">Loading recovery comparison…</p>}><MigrationWindowRecovery
                  note={migrationRecoveryReview.note} existingSha256={migrationRecoveryReview.sha256}
                  sourcePath={migrationPath.trim()} sourceSha256={migrationSourceVerified ? migrationSourceHash : ""}
                  disabled={!status.connected || migrationBusy || !migrationSourceVerified}
                ><Suspense fallback={<p role="status">Loading passage recovery…</p>}><MigrationFragmentRecovery
                  note={migrationRecoveryReview.note} existingSha256={migrationRecoveryReview.sha256}
                  sourcePath={migrationPath.trim()} sourceSha256={migrationSourceVerified ? migrationSourceHash : ""}
                  disabled={!status.connected || migrationBusy || !migrationSourceVerified}
                  onRecover={recoverReviewedMigrationSelectionToNewNote}
                ><MigrationRecoveryComparison
                  note={migrationRecoveryReview.note} existingSha256={migrationRecoveryReview.sha256}
                  sourcePath={migrationPath.trim()} sourceSha256={migrationSourceVerified ? migrationSourceHash : ""}
                  conversationId={migrationSelection} disabled={!status.connected || migrationBusy || !migrationSourceVerified}
                  onRecover={recoverReviewedMigrationToNewNote}
                  onRecoverSelection={recoverReviewedMigrationSelectionToNewNote}
                  onRecoverRedacted={recoverReviewedMigrationRedactedToNewNote}
                /></MigrationFragmentRecovery></Suspense></MigrationWindowRecovery></Suspense></MigrationMultiWindowRecovery></Suspense>
                <button type="button" disabled={!status.connected || migrationBusy || !!migrationRecoveryIssue} onClick={() => void keepReviewedDifferentMigrationNote()}>Keep existing note and release recovery lock</button>
                <button type="button" disabled={migrationBusy} onClick={() => setMigrationRecoveryReview(undefined)}>Cancel review</button>
              </section>}
              {(migrationSelectionPlan || migrationPlanIssue) && <section className="candidate" aria-label="Saved migration selection plan">
                <h4>Saved local selection plan</h4>
                {migrationPlanIssue && <p role="alert">{migrationPlanIssue}</p>}
                {migrationSelectionPlan && <>
                  <p>Source SHA-256 {migrationSelectionPlan.source_sha256} · destination folder {migrationSelectionPlan.folder}</p>
                  <p>Export positions: {migrationSelectionPlan.positions.map((position) => position + 1).join(", ")}</p>
                  <button type="button" disabled={!status.connected || migrationBusy || !migrationSourceVerified || migrationSourceHash !== migrationSelectionPlan.source_sha256} onClick={() => void restoreSavedMigrationSelectionPlan()}>Restore selection from exact export</button>
                  <p className="muted">Inspect the same export first. Restoring reads its selected pages and requires fresh full-note reviews. No import is started.</p>
                </>}
                <button type="button" disabled={migrationBusy} onClick={clearMigrationSelectionPlan}>Clear saved selection plan</button>
              </section>}
              <Suspense fallback={<p role="status">Loading selection plan transfer…</p>}><MigrationPortablePlan
                plan={migrationSelectionPlan} disabled={migrationBusy || !!migrationPlanIssue} onImport={importMigrationSelectionPlan} /></Suspense>
              {migrationPlanNotice && <p role="status">{migrationPlanNotice}</p>}
              {(migrationItems.length > 0 || migrationBatchSelected.length > 0) && <details className="migration-batch">
                <summary>Import several reviewed conversations (up to 10)</summary>
                <p className="muted">Select conversations across pages, inspect each exact full bounded note, then mark it reviewed before batch import. Selections and review marks remain only while the exact export is unchanged. Generated filenames use only export position, not titles, to avoid putting private titles in paths. Import reads the unchanged source once, creates new notes only, and stops on the first write failure. Earlier created notes remain if a later create fails; inspect Brain before retrying.</p>
                <label>New Brain folder for this batch<input aria-label="Batch conversation destination folder" maxLength={360} value={migrationBatchFolder} onChange={(event) => { setMigrationBatchFolder(event.target.value); setMigrationBatchConfirming(false); }} placeholder="imports/chatgpt-batch" /></label>
                <button type="button" disabled={migrationBusy || !migrationSourceVerified || !!migrationPlanIssue || !plannedBatchConversations().length} onClick={saveMigrationSelectionPlan}>Save selection plan locally</button>
                <p className="muted">An explicit save stores only the export digest, selected positions and destination folder in this WebView. Titles, conversation IDs, text and review marks are excluded.</p>
                {migrationBatchFolder.trim() && plannedBatchConversations().length === 0 && migrationBatchSelected.length > 0 && <p role="alert">Selections or destination are invalid. Reinspect the unchanged export and use a relative folder containing only letters, digits, underscores, hyphens and forward slashes.</p>}
                <div className="migration-batch-list" role="group" aria-label="Select conversations for a local batch import">{migrationItems.map((item) => {
                  const checked = migrationBatchSelected.some((selected) => selected.id === item.id);
                  return <div className="migration-batch-item" key={item.id}><label><input type="checkbox" aria-label={`Select conversation ${item.title}`} checked={checked} disabled={migrationBusy || !migrationSourceVerified || (!checked && migrationBatchSelected.length >= 10)} onChange={(event) => { try { setMigrationBatchSelected(updateMigrationBatchSelection(migrationBatchSelected, item, migrationSourceHash, event.target.checked)); setMigrationBatchStatus(""); } catch (error) { setMigrationBatchStatus(String(error)); } if (!event.target.checked) { setMigrationBatchReviewed((items) => items.filter((receipt) => receipt.conversation_id !== item.id)); if (migrationFullReview?.conversation_id === item.id) setMigrationFullReview(undefined); } setMigrationBatchConfirming(false); }} /> {item.title} · {item.message_count} messages</label></div>;
                })}</div>
                <p className="muted" role="status" aria-live="polite">{migrationBatchSelected.length} of 10 selected; {reviewedMigrationSelectionCount(migrationBatchSelected, migrationBatchReviewed, migrationSourceHash)} fully reviewed{migrationSourceVerified ? "" : " but locked pending exact export recheck"}. Previews contain bounded user and assistant text. Imports copy only text under the existing limits; images and files are excluded.</p>
                <div className="migration-batch-list" role="group" aria-label="Review selected conversations across export pages">{migrationBatchSelected.map((item) => <div className="migration-batch-item" key={item.id}><strong>{item.title} · export position {Number(item.id.match(/@(\d+)$/)?.[1] ?? -1) + 1} · {item.message_count} messages</strong><MigrationMediaWarning count={"omitted_media_blocks" in item ? item.omitted_media_blocks : undefined} /><small>{reviewedMigrationSelectionCount([item], migrationBatchReviewed, migrationSourceHash) ? migrationSourceVerified ? "Exact full note marked reviewed for this export." : "Review mark retained; exact export recheck required." : "Full note review required before batch import."}</small><textarea className="document-preview" aria-label={`Preview selected conversation ${item.title}`} readOnly value={item.preview} />{item.preview_truncated && <small>Preview shows only the first 400 characters; the import may include more.</small>}{item.import_truncated && <small role="alert">Import will stop at 100 messages or 100,000 characters and mark the Brain note as truncated.</small>}<button type="button" disabled={!status.connected || migrationBusy || !migrationSourceVerified || !migrationSourceHash} onClick={() => void inspectFullConversation(item.id)}>Review full note text for this selection</button><button type="button" disabled={migrationBusy || !migrationSourceVerified} onClick={() => { setMigrationBatchSelected((items) => items.filter((selected) => selected.id !== item.id)); setMigrationBatchReviewed((items) => items.filter((receipt) => receipt.conversation_id !== item.id)); if (migrationFullReview?.conversation_id === item.id) setMigrationFullReview(undefined); setMigrationBatchConfirming(false); }}>Remove {item.title} from batch</button>{migrationFullReview?.conversation_id === item.id && migrationFullReview.source_sha256 === migrationSourceHash && <div className="candidate"><p className="muted">Exact bounded note text and source footer from the inspected export. No note, task or provider request was made.</p>{renderMigrationFullReviewPages(`Full note review for ${item.title}`)}<button type="button" disabled={migrationBusy || !migrationSourceVerified || !migrationFullReviewPagesShown(migrationFullReview.content, migrationHighestReviewPageShown)} onClick={() => markBatchConversationReviewed(item)}>Mark exact note reviewed for batch</button><button type="button" onClick={() => setMigrationFullReview(undefined)}>Clear this full review</button></div>}</div>)}</div>
                {!migrationBatchConfirming && migrationBatchSelected.length > 0 && migrationSourceVerified && reviewedMigrationSelectionCount(migrationBatchSelected, migrationBatchReviewed, migrationSourceHash) === migrationBatchSelected.length && <Suspense fallback={<p role="status">Loading import checks...</p>}><MigrationImportPreflight
                  path={migrationPath.trim()} source={migrationSourceHash} reviewLabel="Review selected destinations"
                  targets={migrationPreflightTargets(plannedBatchConversations(), migrationBatchSelected, migrationBatchReviewed, migrationSourceHash)}
                  disabled={!status.connected || migrationBusy || !!migrationRecoveryIssue || migrationUnconfirmedNotes.length + migrationBatchSelected.length > 20 || !migrationTools!.migrationDestinationsAvailable(plannedBatchConversations().map((item) => item.destination), migrationUnconfirmedNotes)} onReview={() => void importSelectedConversationBatch()} /></Suspense>}
                {migrationBatchConfirming && <div className="candidate" role="group" aria-label="Confirm selected conversation batch import"><p className="muted">{migrationBatchStatus}</p><ol>{plannedBatchConversations().map((item) => <li key={item.conversation_id}>{item.title} → {item.destination}</li>)}</ol><button type="button" disabled={!status.connected || migrationBusy || !!migrationRecoveryIssue || migrationUnconfirmedNotes.length + plannedBatchConversations().length > 20 || !migrationSourceVerified || plannedBatchConversations().length < 1 || !migrationTools!.migrationDestinationsAvailable(plannedBatchConversations().map((item) => item.destination), migrationUnconfirmedNotes) || reviewedMigrationSelectionCount(migrationBatchSelected, migrationBatchReviewed, migrationSourceHash) !== migrationBatchSelected.length} onClick={() => void importSelectedConversationBatch(true)}>Confirm import of selected conversations</button><button type="button" disabled={migrationBusy} onClick={() => { setMigrationBatchConfirming(false); setMigrationBatchStatus("Batch import cancelled. No notes were created by this action."); }}>Cancel batch import</button></div>}
                {migrationBatchStatus && !migrationBatchConfirming && <p role="status" aria-live="polite">{migrationBatchStatus}</p>}
                {migrationBatchImportedPaths.map((path) => <button type="button" key={path} disabled={!status.connected} onClick={() => void openNote(path)}>Open imported note {path}</button>)}
                {!!migrationBatchImportedPaths.length && migrationBatchAudit && migrationBatchAudit.sourcePath === migrationPath.trim() && migrationBatchAudit.sourceHash === migrationSourceHash && <Suspense fallback={<p role="status">Loading batch verification…</p>}><MigrationBatchAudit
                  sourcePath={migrationBatchAudit.sourcePath} sourceHash={migrationBatchAudit.sourceHash} receipts={migrationBatchAudit.receipts} disabled={!status.connected || migrationBusy} /></Suspense>}
              </details>}
            </section>
  );
}
