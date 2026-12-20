import { useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { SkillRevisionComparison } from "./SkillRevisionComparison";
import { confirmImportedSkillRevision, prepareImportedSkillRevision, type ImportedSkillRevision } from "./skill-imported-revision";
import type { LocalSkillFileReview } from "./skill-file-review";
import type { SkillRevisionSnapshot } from "./skill-revision-comparison";
import { selectedSkillRevision, skillImportParts, suggestSkillRevisionName, type SelectedSkillRevision } from "./skill-import-selection";

export default function SkillImportedRevisionReview({ imported, connected, occupiedNames, onStage }: {
  imported: LocalSkillFileReview; connected: boolean; occupiedNames: string[];
  onStage: (source: SkillRevisionSnapshot, draft: SelectedSkillRevision) => boolean;
}) {
  const [review, setReview] = useState<ImportedSkillRevision | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [name, setName] = useState("");
  const [useDescription, setUseDescription] = useState(false);
  const [changes, setChanges] = useState<number[]>([]);
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current;
    setReview(null); setBusy(false); setMessage("");
    return () => { ++generation.current; };
  }, [imported, connected]);
  const current = review?.imported.exactSource === imported.exactSource ? review : null;
  const parts = useMemo(() => current ? skillImportParts(current) : [], [current]);
  let draft: SelectedSkillRevision | undefined;
  let draftError = "";
  if (current) {
    try { draft = selectedSkillRevision(current, name, occupiedNames, useDescription, changes); }
    catch (error) { draftError = error instanceof Error ? error.message : "Review the selection again."; }
  }
  async function prepare() {
    if (!connected || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setReview(null); setMessage("");
    try {
      const value = await invoke<unknown>("backend_skill_inspect", { name: imported.name });
      const next = await prepareImportedSkillRevision(value, imported);
      if (ticket === generation.current) {
        setReview(next);
        setName(suggestSkillRevisionName(next.source.name, occupiedNames));
        setUseDescription(next.source.description !== next.imported.description);
        setChanges(skillImportParts(next).flatMap((part) => part.kind === "change" ? [part.index] : []));
      }
    } catch (error) {
      if (ticket === generation.current) setMessage(error instanceof Error ? error.message : "The saved skill could not be reviewed.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  async function stage() {
    if (!connected || busy || !current || !draft) return;
    const ticket = ++generation.current;
    setBusy(true); setMessage("");
    try {
      const value = await invoke<unknown>("backend_skill_inspect", { name: imported.name });
      const checked = await confirmImportedSkillRevision(current, value, imported);
      if (ticket !== generation.current) return;
      const selected = selectedSkillRevision(checked, name, occupiedNames, useDescription, changes);
      if (selected.name !== draft.name || selected.description !== draft.description || selected.instructions !== draft.instructions) {
        throw new Error("The selected draft changed.");
      }
      if (onStage(checked.source, selected)) setReview(null);
      else setMessage("The draft was kept. No skill was created or enabled.");
    } catch {
      if (ticket === generation.current) { setReview(null); setMessage("The saved skill changed or could not be verified. Compare it again."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section aria-label="Compare imported skill with saved skill">
    <p className="muted">Compare this file with the current saved instruction-only skill of the same name. Select changes for a separate disabled draft. The saved source stays intact.</p>
    <button type="button" disabled={!connected || busy} onClick={() => void prepare()}>{busy ? "Checking saved skill…" : "Compare with saved skill"}</button>
    {current && <>
      <label>New skill name<input value={name} maxLength={64} disabled={busy} onChange={(event) => setName(event.target.value)} /></label>
      {current.source.description !== current.imported.description && <label className="checkbox-row"><input type="checkbox" checked={useDescription} disabled={busy}
        onChange={(event) => setUseDescription(event.target.checked)} /> Use imported description · {current.imported.description}</label>}
      {parts.filter((part) => part.kind === "change").map((part) => <div key={part.index} className="candidate">
        <label className="checkbox-row"><input type="checkbox" checked={changes.includes(part.index)} disabled={busy} onChange={(event) => {
          const checked = event.target.checked;
          setChanges((prior) => checked ? [...prior, part.index] : prior.filter((index) => index !== part.index));
        }} /> Use instruction change {part.index + 1}</label>
        <small>Saved text</small><pre className="skill-file-preview">{part.before.join("\n") || "(none)"}</pre>
        <small>Imported text</small><pre className="skill-file-preview">{part.after.join("\n") || "(none)"}</pre>
      </div>)}
      <p className="muted">Partial instruction selections use standard line endings. Review the complete merged draft before staging.</p>
      {draft ? <><SkillRevisionComparison source={current.source} name={draft.name} description={draft.description} instructions={draft.instructions} />
        <h5>Exact proposed instructions</h5><pre className="skill-file-preview">{draft.instructions}</pre></> : <p role="status">{draftError}</p>}
      <button type="button" disabled={!connected || busy || !draft} onClick={() => void stage()}>Stage reviewed selection as a separate revision</button>
      <button type="button" disabled={busy} onClick={() => { setReview(null); setMessage("Comparison discarded."); }}>Discard comparison</button>
    </>}
    {message && <p role="status">{message}</p>}
  </section>;
}
