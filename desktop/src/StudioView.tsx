import type { Dispatch, SetStateAction } from "react";
import SafeMarkdown from "./SafeMarkdown";
import { validateStudioMatrix, scoreStudioMatrix, type StudioMatrix, type StudioMatrixCriterion } from "./studio-matrix";
import type { UnconfirmedStudioNote } from "./studio-save-recovery";
import { matrixDestinationAvailable } from "./studio-matrix-recovery";
import { StudioMatrixScenario } from "./StudioMatrixScenario";
import { StudioMatrixScoreScenario } from "./StudioMatrixScoreScenario";
import { StudioMatrixThreshold } from "./StudioMatrixThreshold";
import { StudioChecklist } from "./StudioChecklist";
import { StudioMatrixExport } from "./StudioMatrixExport";
import { StudioMatrixImport } from "./StudioMatrixImport";
import { StudioMatrixCarry } from "./StudioMatrixCarry";
import { StudioMatrixChanges } from "./StudioMatrixChanges";
import { StudioMatrixBrain } from "./StudioMatrixBrain";
import { StudioLocalMarkdown } from "./StudioLocalMarkdown";
import { StudioDraftCheckpoints } from "./StudioDraftCheckpoints";
import { renameStudioMatrixCriterion, renameStudioMatrixOption } from "./studio-matrix-identity";

export type StudioViewProps = {
  studioSaving: boolean;
  stageLocalDraft: (content: string, title: string) => boolean;
  newStudioDraft: () => void | Promise<void>;
  studioSavedPath: string;
  status: { connected: boolean };
  navigateTo: (section: "Memory" | "Studio", tab: string) => void;
  openNote: (path: string) => Promise<boolean>;
  studioUnconfirmed: UnconfirmedStudioNote[];
  inspectUnconfirmedStudioNote: (note: UnconfirmedStudioNote) => void | Promise<void>;
  studioTitle: string;
  setStudioTitle: Dispatch<SetStateAction<string>>;
  studioPath: string;
  setStudioPath: Dispatch<SetStateAction<string>>;
  studioContent: string;
  setStudioContent: Dispatch<SetStateAction<string>>;
  studioDocument: () => string;
  studioOrigin: "local" | "assistant" | "brain" | "screen";
  studioSourcePath: string;
  studioDestinationAvailable: typeof import("./studio-save-recovery").studioDestinationAvailable;
  MAX_STUDIO_CHARS: number;
  studioSavedSnapshot: string;
  saveStudioArtefact: () => void | Promise<void>;
  studioStatus: string;
  matrixTitle: string;
  setMatrixTitle: Dispatch<SetStateAction<string>>;
  matrixPath: string;
  setMatrixPath: Dispatch<SetStateAction<string>>;
  matrixSaving: boolean;
  matrixOptions: string[];
  setMatrixOptions: Dispatch<SetStateAction<string[]>>;
  editMatrixOption: (index: number, value: string) => void;
  removeMatrixOption: (index: number) => void;
  matrixCriteria: StudioMatrixCriterion[];
  setMatrixCriteria: Dispatch<SetStateAction<StudioMatrixCriterion[]>>;
  editMatrixCriterion: (index: number, changes: Partial<StudioMatrixCriterion>) => void;
  matrixLoading: boolean;
  matrixSavedPath: string;
  matrixUnconfirmed: UnconfirmedStudioNote[];
  matrixRecoveryIssue: string;
  inspectUnconfirmedStudioMatrix: (note: UnconfirmedStudioNote) => void | Promise<void>;
  reloadMatrixRecovery: () => void;
  discardUnreadableMatrixRecovery: () => void;
  saveMatrixArtefact: () => void | Promise<void>;
  matrixStatus: string;
  stageStudioMatrix: (matrix: StudioMatrix) => boolean;
};

export default function StudioView({ stageLocalDraft, studioSaving, newStudioDraft, studioSavedPath, status, navigateTo, openNote, studioUnconfirmed, inspectUnconfirmedStudioNote, studioTitle, setStudioTitle, studioPath, setStudioPath, studioContent, setStudioContent, studioDocument, studioOrigin, studioSourcePath, studioDestinationAvailable, MAX_STUDIO_CHARS, studioSavedSnapshot, saveStudioArtefact, studioStatus, matrixTitle, setMatrixTitle, matrixPath, setMatrixPath, matrixSaving, matrixOptions, setMatrixOptions, editMatrixOption, removeMatrixOption, matrixCriteria, setMatrixCriteria, editMatrixCriterion, matrixLoading, matrixSavedPath, matrixUnconfirmed, matrixRecoveryIssue, inspectUnconfirmedStudioMatrix, reloadMatrixRecovery, discardUnreadableMatrixRecovery, saveMatrixArtefact, matrixStatus, stageStudioMatrix }: StudioViewProps) {
  function renameOption(index: number, label: string) {
    const result = renameStudioMatrixOption({ title: matrixTitle, options: matrixOptions, criteria: matrixCriteria }, index, label);
    if (result.affected && !window.confirm("Changing this option clears its scores and all criterion notes. Continue and review the new option?")) return;
    editMatrixOption(index, label);
    if (result.changed) setMatrixCriteria(result.next.criteria);
  }
  function renameCriterion(index: number, label: string) {
    const result = renameStudioMatrixCriterion({ title: matrixTitle, options: matrixOptions, criteria: matrixCriteria }, index, label);
    if (result.affected && !window.confirm("Changing this criterion resets its weight, scores and note. Continue and review the new criterion?")) return;
    editMatrixCriterion(index, result.next.criteria[index]);
  }
  return (
          <section className="panel panel-studio" aria-label="Studio artefact editor">
            <p className="eyebrow">Local artefact workspace</p>
            <h2>Studio</h2>
            <p className="muted">Edit a bounded Markdown artefact and inspect a safe live preview. Model output is untrusted and may be inaccurate. Studio makes no provider request and saves nothing until you explicitly create a Brain note. Raw HTML, scripts, links and remote media are never executed in the preview.</p>
            <div className="studio-actions"><button type="button" disabled={studioSaving} onClick={newStudioDraft}>New draft</button>{studioSavedPath && <button type="button" disabled={!status.connected} onClick={() => { navigateTo("Memory", "Brain"); void openNote(studioSavedPath); }}>Open saved Brain note</button>}</div>
            {studioUnconfirmed.length > 0 && <div className="candidate" role="alert"><p>These create-only artefact outcomes remain locked in this window, even after replacing the draft. Authenticated readback confirms exact saved text or a fixed missing-note response; no create is retried by this check.</p>{studioUnconfirmed.map((note) => <button type="button" key={note.path} disabled={!status.connected || studioSaving} onClick={() => void inspectUnconfirmedStudioNote(note)}>Check exact Studio note {note.path}</button>)}</div>}
            <div className="studio-fields">
              <label>Artefact title<input aria-label="Studio artefact title" maxLength={100} disabled={studioSaving} value={studioTitle} onChange={(event) => setStudioTitle(event.target.value)} /></label>
              <label>New Brain note path<input aria-label="Studio Brain note path" maxLength={400} disabled={studioSaving} value={studioPath} onChange={(event) => setStudioPath(event.target.value)} placeholder="studio/my-artefact.md" /></label>
            </div>
            <div className="studio-workbench">
              <label className="studio-editor">Markdown draft<textarea aria-label="Studio Markdown draft" maxLength={MAX_STUDIO_CHARS} disabled={studioSaving} rows={18} value={studioContent} onChange={(event) => setStudioContent(event.target.value)} /></label>
              <article className="markdown-note-preview studio-preview" aria-label="Studio safe Markdown preview"><h3>Live preview</h3>{studioContent.trim() ? <SafeMarkdown text={studioDocument()} /> : <p className="muted">Type a draft or choose Edit answer in Studio from a chat response.</p>}</article>
            </div>
            <p className="muted">{studioOrigin === "assistant" ? "Source: assistant answer. Verify claims and remove private content before saving." : studioOrigin === "brain" ? `Source: saved Brain note ${studioSourcePath}. The original note and any unsaved Brain editor changes remain unchanged.` : studioOrigin === "screen" ? "Source: owner-reviewed screenshot text. The image stays in Screen Awareness and is not part of this draft. Review private details before saving." : "Source: local editor."} Drafts remain in this window only; closing it discards unsaved work. Brain notes persist locally and are not sent to a provider by this action.</p>
            {studioOrigin === "brain" && studioPath.trim() === studioSourcePath && <p role="alert">Choose a new Brain note path for this Studio copy. The source note cannot be overwritten here.</p>}
            <button type="button" className="primary-action" disabled={!status.connected || studioSaving || !studioDestinationAvailable(studioPath, studioUnconfirmed) || studioPath.trim() === studioSourcePath || !studioTitle.trim() || !studioContent.trim() || studioContent.length > MAX_STUDIO_CHARS || studioDocument() === studioSavedSnapshot} onClick={() => void saveStudioArtefact()}>{studioSaving ? "Saving and verifying…" : "Create Brain note"}</button>
            {studioStatus && <p role="status" aria-live="polite">{studioStatus}</p>}
            <StudioLocalMarkdown title={studioTitle} content={studioContent} disabled={studioSaving} onStage={stageLocalDraft} />
            <StudioDraftCheckpoints draft={{ title: studioTitle, content: studioContent, origin: studioOrigin, sourcePath: studioSourcePath }} disabled={studioSaving}
              onRestore={(draft) => { setStudioTitle(draft.title); setStudioContent(draft.content); }} />
            <StudioChecklist connected={status.connected} disabled={studioSaving || matrixSaving} onStage={stageLocalDraft} />
            <section className="studio-matrix" aria-label="Decision matrix artefact">
              <p className="eyebrow">Interactive local artefact</p>
              <h3>Decision matrix</h3>
              <p className="muted">Compare options using your own criteria, weights and scores. Totals are arithmetic, not a recommendation or AI confidence. Nothing is sent to a provider. Save a snapshot to a new Brain note only when ready.</p>
              {matrixRecoveryIssue && <div className="candidate" role="alert"><p>{matrixRecoveryIssue}</p><button type="button" disabled={matrixSaving} onClick={reloadMatrixRecovery}>Reload matrix recovery metadata</button><button type="button" disabled={matrixSaving} onClick={discardUnreadableMatrixRecovery}>Discard unreadable metadata after inspecting Brain</button></div>}
              {matrixUnconfirmed.length > 0 && <div className="candidate" role="alert"><p>Check each locked matrix destination through an authenticated Brain read. An exact match or confirmed absence resolves the lock. A different existing note requires your confirmation before the lock can be released. Only paths and content fingerprints are retained locally across restarts. No create is retried.</p>{matrixUnconfirmed.map((note) => <button type="button" key={note.path} disabled={!status.connected || matrixSaving || !!matrixRecoveryIssue} onClick={() => void inspectUnconfirmedStudioMatrix(note)}>Check exact matrix note {note.path}</button>)}</div>}
              <div className="studio-fields">
                <label>Matrix title<input aria-label="Decision matrix title" maxLength={100} disabled={matrixSaving} value={matrixTitle} onChange={(event) => setMatrixTitle(event.target.value)} placeholder="Compare local options" /></label>
                <label>New Brain note path<input aria-label="Decision matrix Brain note path" maxLength={400} disabled={matrixSaving} value={matrixPath} onChange={(event) => setMatrixPath(event.target.value)} placeholder="studio/decision-matrix.md" /></label>
              </div>
              <h4>Options</h4>
              <div className="matrix-options">
                {matrixOptions.map((option, index) => <label key={index}>Option {index + 1}<span><input aria-label={`Option ${index + 1} name`} maxLength={80} disabled={matrixSaving} value={option} onChange={(event) => renameOption(index, event.target.value)} />{matrixOptions.length > 2 && <button type="button" disabled={matrixSaving} aria-label={`Remove option ${index + 1}`} onClick={() => removeMatrixOption(index)}>Remove</button>}</span></label>)}
              </div>
              <button type="button" disabled={matrixSaving || matrixOptions.length >= 5} onClick={() => { setMatrixOptions((items) => [...items, ""]); setMatrixCriteria((items) => items.map((item) => ({ ...item, scores: [...item.scores, null] }))); }}>Add option</button>
              <h4>Criteria</h4>
              {matrixCriteria.map((criterion, index) => <fieldset className="matrix-criterion" key={index} disabled={matrixSaving}>
                <legend>Criterion {index + 1}</legend>
                <div className="matrix-criterion-head">
                  <label>Name<input aria-label={`Criterion ${index + 1} name`} maxLength={100} value={criterion.label} onChange={(event) => renameCriterion(index, event.target.value)} /></label>
                  <label>Weight (1–5)<select aria-label={`Criterion ${index + 1} weight`} value={criterion.weight} onChange={(event) => editMatrixCriterion(index, { weight: Number(event.target.value) })}>{[1, 2, 3, 4, 5].map((weight) => <option key={weight} value={weight}>{weight}</option>)}</select></label>
                  {matrixCriteria.length > 1 && <button type="button" aria-label={`Remove criterion ${index + 1}`} onClick={() => setMatrixCriteria((items) => items.filter((_, position) => position !== index))}>Remove criterion</button>}
                </div>
                <div className="matrix-scores">{matrixOptions.map((option, optionIndex) => <label key={optionIndex}>{option.trim() || `Option ${optionIndex + 1}`} score (0–5)<select aria-label={`Criterion ${index + 1} option ${optionIndex + 1} score`} value={criterion.scores[optionIndex] ?? ""} onChange={(event) => editMatrixCriterion(index, { scores: criterion.scores.map((score, position) => position === optionIndex ? (event.target.value === "" ? null : Number(event.target.value)) : score) })}><option value="">Not scored</option>{[0, 1, 2, 3, 4, 5].map((score) => <option key={score} value={score}>{score}</option>)}</select></label>)}</div>
                <label>Optional note<input aria-label={`Criterion ${index + 1} note`} maxLength={400} value={criterion.note} onChange={(event) => editMatrixCriterion(index, { note: event.target.value })} /></label>
              </fieldset>)}
              <button type="button" disabled={matrixSaving || matrixCriteria.length >= 12} onClick={() => setMatrixCriteria((items) => [...items, { label: "", weight: 1, scores: matrixOptions.map(() => null), note: "" }])}>Add criterion</button>
              {(() => {
                try {
                  const checked = validateStudioMatrix({ title: matrixTitle, options: matrixOptions, criteria: matrixCriteria });
                  return <div className="candidate matrix-totals" aria-label="Calculated matrix totals"><h4>Weighted totals</h4><p className="muted">Each score is multiplied by its criterion weight. Equal totals remain tied; review the input before drawing a conclusion.</p><ul>{scoreStudioMatrix(checked).map((score) => <li key={score.option}>{score.option}: <strong>{score.weighted}/{score.maximum}</strong></li>)}</ul></div>;
                } catch (error) { return <p className="muted" role="status">{String(error)}</p>; }
              })()}
              <StudioMatrixScenario matrix={{ title: matrixTitle, options: matrixOptions, criteria: matrixCriteria }} disabled={matrixSaving || matrixLoading}
                onApply={(criterion, weight) => editMatrixCriterion(criterion, { weight })} />
              <StudioMatrixScoreScenario matrix={{ title: matrixTitle, options: matrixOptions, criteria: matrixCriteria }} disabled={matrixSaving || matrixLoading}
                onApply={(criterion, scores) => editMatrixCriterion(criterion, { scores })} />
              <StudioMatrixThreshold matrix={{ title: matrixTitle, options: matrixOptions, criteria: matrixCriteria }} disabled={matrixSaving || matrixLoading}
                onApply={(criterion, scores) => editMatrixCriterion(criterion, { scores })} />
              <StudioMatrixExport matrix={{ title: matrixTitle, options: matrixOptions, criteria: matrixCriteria }} disabled={matrixSaving || matrixLoading} />
              <StudioMatrixChanges matrix={{ title: matrixTitle, options: matrixOptions, criteria: matrixCriteria }} disabled={matrixSaving || matrixLoading} onStage={stageLocalDraft} />
              <StudioMatrixCarry matrix={{ title: matrixTitle, options: matrixOptions, criteria: matrixCriteria }} disabled={matrixSaving || matrixLoading}
                onApply={(next) => setMatrixCriteria(next.criteria)} />
              <StudioMatrixImport disabled={matrixSaving || matrixLoading} onStage={stageStudioMatrix} />
              <StudioMatrixBrain connected={status.connected} disabled={matrixSaving || matrixLoading} onStage={stageStudioMatrix} />
              <div className="studio-actions"><button type="button" className="primary-action" disabled={!status.connected || matrixSaving || matrixLoading || !!matrixRecoveryIssue || !matrixDestinationAvailable(matrixPath.trim(), matrixUnconfirmed, matrixSavedPath)} onClick={() => void saveMatrixArtefact()}>{matrixSaving ? "Saving and verifying…" : "Create matrix Brain note"}</button>{matrixSavedPath && <button type="button" disabled={!status.connected} onClick={() => { navigateTo("Memory", "Brain"); void openNote(matrixSavedPath); }}>Open saved matrix</button>}</div>
              {matrixStatus && <p role="status" aria-live="polite">{matrixStatus}</p>}
            </section>
          </section>
  );
}
