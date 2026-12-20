import { useEffect, useRef, useState } from "react";
import type { MeetingAction } from "./meeting-action-register";
import type { FollowUpStatus } from "./meeting-follow-up-plan";
import { buildMeetingFollowUpFile, MEETING_FOLLOW_UP_FILE_LIMIT, readMeetingFollowUpFile } from "./meeting-follow-up-file";
import { useMeetingJsonSave } from "./meeting-json-save";

export function MeetingFollowUpFile({ items, source, transcript, statuses, asOf, onRestore }: {
  items: MeetingAction[]; source: string; transcript: string; statuses: FollowUpStatus[]; asOf: string;
  onRestore: (statuses: FollowUpStatus[], asOf: string) => void;
}) {
  const signature = JSON.stringify([items, source, transcript, statuses, asOf]);
  const [exported, setExported] = useState<{ signature: string; text: string }>();
  const [imported, setImported] = useState<{ signature: string; text: string; plan: string }>();
  const [consent, setConsent] = useState(false);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const { saving, save } = useMeetingJsonSave();
  const generation = useRef(0);
  const live = useRef(signature);
  live.current = signature;
  useEffect(() => () => { generation.current++; }, []);
  useEffect(() => {
    generation.current++;
    setExported(undefined); setImported(undefined); setConsent(false); setNotice(""); setBusy(false);
  }, [signature]);
  function clear() { setExported(undefined); setImported(undefined); setConsent(false); setNotice(""); }
  function prepare() {
    clear();
    try {
      setExported({ signature, text: buildMeetingFollowUpFile(items, source, transcript, statuses, asOf) });
      setNotice("Inspect the exact JSON before saving it locally.");
    } catch (error) { setNotice(error instanceof Error ? error.message : "The file could not be prepared."); }
  }
  async function download() {
    if (saving || !exported || !consent || exported.signature !== live.current) return;
    try {
      const text = buildMeetingFollowUpFile(items, source, transcript, statuses, asOf);
      if (text !== exported.text) throw new Error("The follow-up changed. Preview again.");
      const saved = await save(text);
      if (saved === undefined) return;
      clear(); setNotice(saved ? "Reviewed follow-up saved as a new local file." : "Save cancelled. No file was created.");
    } catch { clear(); setNotice("Save could not be confirmed. Check the selected destination before retrying."); }
  }
  async function choose(file?: File) {
    const ticket = ++generation.current, expected = signature;
    clear(); setBusy(false);
    if (!file) return;
    if (!file.size || file.size > MEETING_FOLLOW_UP_FILE_LIMIT) { setNotice("Choose a follow-up file of at most 32 KB."); return; }
    setBusy(true);
    try {
      const text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      const result = readMeetingFollowUpFile(text, items, source, transcript);
      if (ticket !== generation.current || live.current !== expected) return;
      setImported({ signature: expected, text, plan: result.plan });
      setNotice("Compare the saved choices with the current reviewed actions before restoring.");
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "The file could not be read.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  function restore() {
    if (!imported || !consent || imported.signature !== live.current) return;
    try {
      const result = readMeetingFollowUpFile(imported.text, items, source, transcript);
      if (result.plan !== imported.plan) throw new Error();
      onRestore(result.statuses, result.asOf); clear();
      setNotice("Follow-up choices restored locally. Review the plan before staging.");
    } catch { clear(); setNotice("The current actions changed. Choose the file again."); }
  }
  return <details className="candidate">
    <summary>Save or reopen follow-up choices</summary>
    <p>Files contain reviewed action text, owners, dates and unverified status choices. They are unencrypted. No transcript is included. Reopen only after reviewing the matching actions in the current transcript.</p>
    <button type="button" disabled={busy || saving} onClick={prepare}>Prepare follow-up JSON</button>
    <label>Local follow-up JSON<input type="file" accept=".json,application/json" disabled={busy || saving || !source || source !== transcript}
      onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; void choose(file); }} /></label>
    {exported?.signature === signature && <>
      <label>Exact export JSON<textarea className="document-preview" readOnly value={exported.text} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} /> I reviewed this unencrypted export.</label>
      <button type="button" disabled={saving || !consent} onClick={() => void download()}>Save reviewed follow-up JSON as a new file</button>
    </>}
    {imported?.signature === signature && <>
      <label>Exact selected JSON<textarea className="document-preview" readOnly value={imported.text} /></label>
      <label>Proposed follow-up plan<textarea className="document-preview" readOnly value={imported.plan} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} /> I checked the actions and status choices and intend to replace the current follow-up choices.</label>
      <button type="button" disabled={!consent} onClick={restore}>Restore reviewed follow-up choices</button>
    </>}
    {(exported || imported) && <button type="button" disabled={saving} onClick={clear}>Discard file preview</button>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
