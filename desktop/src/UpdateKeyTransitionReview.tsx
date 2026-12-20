import { useEffect, useRef, useState } from "react";
import { verifyUpdateKeyTransition, type KeyTransition } from "./update-key-transition";

const fields = [
  ["statement", "Canonical transition statement", ".json"],
  ["previousKey", "Previous public key", ".pem,.pub"],
  ["nextKey", "Proposed public key", ".pem,.pub"],
  ["previousSignature", "Previous key signature", ".sig"],
  ["nextSignature", "Proposed key signature", ".sig"],
] as const;
type Field = typeof fields[number][0];

export default function UpdateKeyTransitionReview() {
  const [files, setFiles] = useState<Partial<Record<Field, File>>>({});
  const [previous, setPrevious] = useState("");
  const [next, setNext] = useState("");
  const [result, setResult] = useState<KeyTransition | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [generation, setGeneration] = useState(0);
  const operation = useRef(0);
  useEffect(() => () => { operation.current++; }, []);
  function invalidate() {
    operation.current++; setResult(null); setNotice(""); setBusy(false);
  }
  function clear() {
    invalidate(); setFiles({}); setPrevious(""); setNext(""); setGeneration(n => n + 1);
  }
  async function verify() {
    if (!files.statement || !files.previousKey || !files.nextKey || !files.previousSignature || !files.nextSignature) return;
    const ticket = ++operation.current;
    setBusy(true); setResult(null); setNotice("Verifying transition locally…");
    try {
      const transition = await verifyUpdateKeyTransition({
        statement: files.statement, previousKey: files.previousKey, nextKey: files.nextKey,
        previousSignature: files.previousSignature, nextSignature: files.nextSignature,
        previousFingerprint: previous, nextFingerprint: next,
      });
      if (operation.current === ticket) {
        setResult(transition); setNotice("Both supplied keys signed the exact transition statement.");
      }
    } catch (error) {
      if (operation.current === ticket) setNotice(error instanceof Error ? error.message : "Transition verification failed.");
    } finally { if (operation.current === ticket) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Review a signing-key transition</summary>
    <p>Supply both fingerprints from independently trusted owner channels. This checks possession of both keys and the exact transition statement locally. It does not change trusted keys or authorise installation.</p>
    {fields.map(([field, label, accept]) => <label key={field + generation}>{label}
      <input type="file" accept={accept} disabled={busy} onChange={event => {
        invalidate(); const file = event.target.files?.[0]; setFiles(current => ({ ...current, [field]: file }));
      }} />
    </label>)}
    <label>Previous key SHA-256 fingerprint<input value={previous} disabled={busy} maxLength={95} autoComplete="off" spellCheck={false}
      onChange={event => { invalidate(); setPrevious(event.target.value); }} /></label>
    <label>Proposed key SHA-256 fingerprint<input value={next} disabled={busy} maxLength={95} autoComplete="off" spellCheck={false}
      onChange={event => { invalidate(); setNext(event.target.value); }} /></label>
    <button type="button" disabled={busy || !previous.trim() || !next.trim() || fields.some(([field]) => !files[field])}
      onClick={() => void verify()}>{busy ? "Verifying…" : "Verify transition"}</button>
    <button type="button" onClick={clear}>Clear transition review</button>
    <p role="status">{notice}</p>
    {result && <div><p>Previous <code>{result.previous_sha256}</code></p><p>Proposed <code>{result.next_sha256}</code></p>
      <p className="muted">A valid signature cannot establish key ownership, revocation status or release freshness.</p></div>}
  </details>;
}
