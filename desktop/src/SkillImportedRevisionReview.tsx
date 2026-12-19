import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { SkillRevisionComparison } from "./SkillRevisionComparison";
import { confirmImportedSkillRevision, prepareImportedSkillRevision, type ImportedSkillRevision } from "./skill-imported-revision";
import type { LocalSkillFileReview } from "./skill-file-review";
import type { SkillRevisionSnapshot } from "./skill-revision-comparison";

export default function SkillImportedRevisionReview({ imported, connected, onStage }: {
  imported: LocalSkillFileReview; connected: boolean;
  onStage: (source: SkillRevisionSnapshot, imported: LocalSkillFileReview) => boolean;
}) {
  const [review, setReview] = useState<ImportedSkillRevision | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current;
    setReview(null); setBusy(false); setMessage("");
    return () => { ++generation.current; };
  }, [imported, connected]);
  const current = review?.imported.exactSource === imported.exactSource ? review : null;
  async function prepare() {
    if (!connected || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setReview(null); setMessage("");
    try {
      const value = await invoke<unknown>("backend_skill_inspect", { name: imported.name });
      const next = await prepareImportedSkillRevision(value, imported);
      if (ticket === generation.current) setReview(next);
    } catch (error) {
      if (ticket === generation.current) setMessage(error instanceof Error ? error.message : "The saved skill could not be reviewed.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  async function stage() {
    if (!connected || busy || !current) return;
    const ticket = ++generation.current;
    setBusy(true); setMessage("");
    try {
      const value = await invoke<unknown>("backend_skill_inspect", { name: imported.name });
      const checked = await confirmImportedSkillRevision(current, value, imported);
      if (ticket !== generation.current) return;
      if (onStage(checked.source, checked.imported)) setReview(null);
      else setMessage("The draft was kept. No skill was created or enabled.");
    } catch {
      if (ticket === generation.current) { setReview(null); setMessage("The saved skill changed or could not be verified. Compare it again."); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section aria-label="Compare imported skill with saved skill">
    <p className="muted">Compare this file with the current saved instruction-only skill of the same name. A separate revision keeps the saved source intact and remains disabled until separately reviewed and enabled.</p>
    <button type="button" disabled={!connected || busy} onClick={() => void prepare()}>{busy ? "Checking saved skill…" : "Compare with saved skill"}</button>
    {current && <>
      <SkillRevisionComparison source={current.source} name={`${current.source.name.slice(0, 61).replace(/-+$/, "")}-v2`}
        description={imported.description} instructions={imported.instructions} />
      <button type="button" disabled={!connected || busy} onClick={() => void stage()}>Stage imported text as a separate revision</button>
      <button type="button" disabled={busy} onClick={() => { setReview(null); setMessage("Comparison discarded."); }}>Discard comparison</button>
    </>}
    {message && <p role="status">{message}</p>}
  </section>;
}
