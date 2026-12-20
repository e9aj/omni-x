import { useEffect, useRef, useState } from "react";
import { readScreenTextCheckpoint, SCREEN_CHECKPOINT_MAX_BYTES, type ScreenTextCheckpoint } from "./screen-text-checkpoint";
import ScreenCheckpointComparison from "./ScreenCheckpointComparison";

export default function ScreenLocalCheckpointCompare({ text, disabled, onStage, onApply }: {
  text: string; disabled: boolean; onStage: (content: string, title: string) => boolean; onApply: (text: string) => void;
}) {
  const [second, setSecond] = useState<ScreenTextCheckpoint>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ text, disabled });
  live.current = { text, disabled };
  useEffect(() => {
    generation.current++; setSecond(undefined); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [text]);
  async function load(file?: File) {
    const ticket = ++generation.current;
    setSecond(undefined); setNotice(""); setBusy(false);
    if (!file || disabled) return;
    setBusy(true);
    try {
      if (!file.size || file.size > SCREEN_CHECKPOINT_MAX_BYTES) throw new Error("Choose a valid bounded checkpoint file.");
      const result = await readScreenTextCheckpoint(new Uint8Array(await file.arrayBuffer()));
      if (ticket !== generation.current || live.current.disabled || live.current.text !== text) return;
      setSecond(result); setNotice("Second checkpoint integrity matched. Review its text before comparing.");
    } catch {
      if (ticket === generation.current) setNotice("The second checkpoint could not be verified.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate"><summary>Compare with another saved checkpoint</summary>
    <p className="muted">Choose a second local checkpoint to compare against this recovered draft. No screenshot is required. Checkpoint origin and accuracy remain unverified.</p>
    <fieldset disabled={disabled || busy}><legend>Second local checkpoint</legend>
      <label>Choose checkpoint JSON<input type="file" accept=".json,application/json" onChange={event => {
        const file = event.target.files?.[0]; event.target.value = ""; void load(file);
      }} /></label>
      {second && <><label>Second checkpoint text<textarea className="document-preview" readOnly value={second.text} /></label>
        <ScreenCheckpointComparison localFiles baseline={text} current={second.text} disabled={disabled} onStage={onStage} onApply={onApply} />
        <button type="button" onClick={() => { generation.current++; setSecond(undefined); setNotice("Second checkpoint cleared."); }}>Clear second checkpoint</button></>}
    </fieldset>{notice && <p role="status">{notice}</p>}
  </details>;
}
