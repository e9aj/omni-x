import { useEffect, useRef, useState } from "react";
import { decodeLongPlan, encodeLongPlan, LONG_PLAN_LIMIT, restoreLongPlan } from "./migration-long-plan";
import type { LongMessageDraft, MigrationMessageFragment } from "./migration-long-message";
import { saveReviewedJson } from "./save-reviewed-json";

export default function MigrationLongPlanTransfer({ id, sha, index, draft, reviewed, disabled, read, restore }: {
  id: string; sha: string; index: number; draft?: LongMessageDraft; reviewed: boolean; disabled: boolean;
  read: (offset: number) => Promise<MigrationMessageFragment>; restore: (draft: LongMessageDraft) => void;
}) {
  const [exported, setExported] = useState<{ draft: LongMessageDraft; text: string }>();
  const [recovered, setRecovered] = useState<{ context: string; draft: LongMessageDraft }>();
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const context = JSON.stringify([id, sha, index]);
  const latest = useRef({ context, draft, reviewed, disabled });
  latest.current = { context, draft, reviewed, disabled };
  useEffect(() => {
    generation.current++; setExported(undefined); setRecovered(undefined); setConsent(false); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [context]);
  const exportText = reviewed && exported && exported.draft === draft ? exported.text : "";
  async function prepare() {
    if (!draft || !reviewed || disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setConsent(false); setNotice("");
    try {
      const text = await encodeLongPlan(draft);
      if (ticket === generation.current && latest.current.context === context && latest.current.draft === draft && latest.current.reviewed && !latest.current.disabled) setExported({ draft, text });
    } catch { if (ticket === generation.current) setNotice("The passage plan could not be prepared."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function save() {
    if (!exportText || !consent || disabled || busy) return;
    setBusy(true); setConsent(false);
    try { const saved = await saveReviewedJson("migration-passage-plan", exportText); setNotice(saved ? "Plan saved as a new local file." : "Save cancelled."); }
    catch { setNotice("Save could not be confirmed. Check the destination before retrying."); }
    finally { setBusy(false); }
  }
  async function load(file?: File) {
    if (!file || disabled || busy) return;
    const ticket = ++generation.current;
    const current = () => ticket === generation.current && latest.current.context === context && !latest.current.disabled;
    setBusy(true); setRecovered(undefined); setNotice("");
    try {
      if (!file.size || file.size > LONG_PLAN_LIMIT) throw new Error();
      const plan = await decodeLongPlan(new Uint8Array(await file.arrayBuffer()));
      const result = await restoreLongPlan(plan, id, sha, index, read, current);
      if (current()) { setRecovered({ context, draft: result }); setNotice("Source and text fingerprints matched. Review the reconstructed passage."); }
    } catch { if (current()) setNotice("The plan could not be verified against this exact export and message."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate"><summary>Transfer a long-message passage plan</summary>
    <p className="muted">The unencrypted file contains fingerprints and numeric positions only. Checksums detect changes and cannot authenticate the sender.</p>
    <fieldset disabled={disabled || busy}><legend>Local passage plan</legend>
      <button type="button" disabled={!draft || !reviewed} onClick={() => void prepare()}>Prepare reviewed plan</button>
      {exportText && <><label>Exact plan JSON<textarea className="document-preview" readOnly value={exportText} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} /> I reviewed the unencrypted metadata.</label>
        <button type="button" disabled={!consent} onClick={() => void save()}>Save plan as a new file</button>
        <button type="button" onClick={() => { setExported(undefined); setConsent(false); }}>Discard export</button></>}
      <label>Choose a local plan<input type="file" accept=".json,application/json" onChange={e => { const f = e.target.files?.[0]; e.target.value = ""; void load(f); }} /></label>
      {recovered?.context === context && <><label>Reconstructed passage<textarea className="document-preview" readOnly value={recovered.draft.note} /></label>
        <button type="button" onClick={() => { restore(recovered.draft); setRecovered(undefined); }}>Replace local selection for fresh review</button>
        <button type="button" onClick={() => setRecovered(undefined)}>Discard recovered passage</button></>}
    </fieldset>{notice && <p role="status">{notice}</p>}
  </details>;
}
