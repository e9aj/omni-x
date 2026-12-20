import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { diagnosisPageOffset } from "./backup-diagnosis-navigation";

type State = "match" | "missing" | "different" | "unavailable";
type Diagnosis = {
  database_state: State; notes: Record<State, number>; snapshot: string;
  differences: { path: string; state: State }[]; offset: number; next_offset: number | null;
  writes_performed: false; full_stage_verified: false;
};
const states: State[] = ["match", "missing", "different", "unavailable"];
function validDiagnosis(value: Diagnosis, offset: number): boolean {
  return !!value && states.includes(value.database_state) && value.writes_performed === false &&
    value.full_stage_verified === false && /^[a-f0-9]{64}$/.test(value.snapshot) && value.offset === offset &&
    !!value.notes && states.every(state => Number.isSafeInteger(value.notes[state]) &&
      value.notes[state] >= 0 && value.notes[state] <= 1000) &&
    states.reduce((sum, state) => sum + value.notes[state], 0) <= 1000 &&
    Array.isArray(value.differences) && value.differences.length <= 50 &&
    value.differences.every(item => !!item && typeof item.path === "string" && item.path.length <= 400 &&
      states.includes(item.state) && item.state !== "match") &&
    (value.next_offset === null || value.next_offset === offset + 50);
}

export function BackupStageDiagnosis({ connected }: { connected: boolean }) {
  const [archive, setArchive] = useState("");
  const [stage, setStage] = useState("");
  const [result, setResult] = useState<Diagnosis>();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const generation = useRef(0);

  async function inspect(form: HTMLFormElement, direction?: "previous" | "next") {
    const page = direction && result ? diagnosisPageOffset(result.offset, result.next_offset, direction) : null;
    if (!connected || lock.current || (direction && page === null)) return;
    const input = form.elements.namedItem("diagnosisPassphrase") as HTMLInputElement;
    if (!input.reportValidity()) return;
    const passphrase = input.value;
    input.value = "";
    const offset = page ?? 0;
    const ticket = ++generation.current;
    lock.current = true; setBusy(true); setNotice("");
    if (!direction) setResult(undefined);
    try {
      const response = await invoke<Diagnosis>("backend_backup_stage_diagnose", {
        archive, stage, passphrase, offset, ...(direction && result ? { snapshot: result.snapshot } : {}),
      });
      if (ticket !== generation.current) return;
      if (!validDiagnosis(response, offset) || (direction && response.snapshot !== result?.snapshot)) throw new Error();
      setResult(response);
      setNotice("Expected entries inspected locally. This does not verify the complete stage.");
    } catch {
      if (ticket !== generation.current) return;
      setResult(undefined);
      setNotice("Diagnosis could not be completed or the stage changed. Start a new inspection. No files were changed.");
    } finally { lock.current = false; setBusy(false); }
  }
  function changed() { generation.current++; setResult(undefined); setNotice(""); }
  return <section className="candidate" aria-label="Diagnose an incomplete recovery directory">
    <h4>Diagnose an incomplete recovery directory</h4>
    <p>Compare the database and expected Brain notes with an authenticated archive. This read-only check does not inspect unexpected files or repair the directory. Use a new directory for another restore and verify it separately.</p>
    <form onSubmit={event => { event.preventDefault(); void inspect(event.currentTarget); }}>
      <fieldset disabled={busy}>
        <label>Encrypted archive path<input required maxLength={400} value={archive}
          onChange={event => { setArchive(event.target.value); changed(); }} /></label>
        <label>Existing recovery directory<input required maxLength={400} value={stage}
          onChange={event => { setStage(event.target.value); changed(); }} /></label>
        <label>Archive passphrase<input required name="diagnosisPassphrase" type="password" autoComplete="off" minLength={12} maxLength={1024} /></label>
      </fieldset>
      <button type="submit" disabled={!connected || busy}>Inspect expected entries</button>
      {result && result.offset > 0 && <button type="button" disabled={!connected || busy}
        onClick={event => { const form = event.currentTarget.form; if (form) void inspect(form, "previous"); }}>Inspect previous page</button>}
      {result?.next_offset != null && <button type="button" disabled={!connected || busy}
        onClick={event => { const form = event.currentTarget.form; if (form) void inspect(form, "next"); }}>Inspect next page</button>}
    </form>
    <p role="status">{notice}</p>
    {result && <div>
      <p>Database · {result.database_state}</p>
      <p>Brain notes · {states.map(state => `${state}: ${result.notes[state]}`).join(" · ")}</p>
      {!!result.differences.length && <ul>{result.differences.map(item =>
        <li key={item.path}>{item.path} · {item.state}</li>)}</ul>}
      {result.offset > 0 && <p>Showing differences from position {result.offset + 1}.</p>}
      <p>Unavailable entries may be redirected, inaccessible or unsafe to read. A match covers expected entries only.</p>
    </div>}
  </section>;
}
