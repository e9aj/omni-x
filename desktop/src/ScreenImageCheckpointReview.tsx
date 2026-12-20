import { useEffect, useState } from "react";
import { matchesScreenImageCheckpoint, type ScreenImageCheckpoint } from "./screen-image-checkpoint";

export default function ScreenImageCheckpointReview({ enabled, checkpoint, current, disabled, onEnable, onForget, onRestore }: {
  enabled: boolean; checkpoint: ScreenImageCheckpoint | null; current: Blob | null; disabled: boolean;
  onEnable: (enabled: boolean) => void; onForget: () => void; onRestore: (checkpoint: ScreenImageCheckpoint) => boolean;
}) {
  const [preview, setPreview] = useState<{ checkpoint: ScreenImageCheckpoint; url: string } | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [notice, setNotice] = useState("");
  const available = matchesScreenImageCheckpoint(checkpoint, current) ? checkpoint : null;
  useEffect(() => { setPreview(null); setConfirmed(false); }, [checkpoint, current]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url); }, [preview]);
  const showing = preview && preview.checkpoint === available ? preview : null;
  return <details className="candidate">
    <summary>Recover the previous image edit</summary>
    <p>Optionally retain one previous image in this window before each crop, resize or opaque redaction. It may contain private pixels removed later. Images must be no larger than 12 MB. Restoring clears the current text review after confirmation. Nothing is saved or sent.</p>
    <fieldset disabled={disabled}><legend>Temporary image recovery</legend>
      <label className="checkbox-row"><input type="checkbox" checked={enabled} onChange={event => {
        setPreview(null); setConfirmed(false); setNotice(""); onEnable(event.target.checked);
      }} /> Retain the image before each edit until replaced or cleared</label>
      {available && <>
        <p>One previous image is available · {available.width} × {available.height} pixels.</p>
        {!showing && <button type="button" onClick={() => {
          setPreview({ checkpoint: available, url: URL.createObjectURL(available.before) }); setConfirmed(false);
          setNotice("Inspect the previous image for private pixels before restoring.");
        }}>Preview previous image</button>}
        {showing && <>
          <img className="clipboard-image-preview" src={showing.url} alt="Previous local screenshot, which may contain removed private pixels" />
          {available.lineage && <p>Previous image preparation · {available.lineage.crops} crops · {available.lineage.redactions} redaction passes · {available.lineage.resizes} resizes.</p>}
          <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I reviewed the previous image and accept that private pixels may return.</label>
          <button type="button" disabled={!confirmed} onClick={() => {
            if (available && confirmed && onRestore(available)) { setNotice("Previous image restored locally."); setPreview(null); setConfirmed(false); }
            else { setNotice("Restore cancelled or the image changed. Preview again before restoring."); setPreview(null); setConfirmed(false); }
          }}>Restore reviewed previous image</button>
          <button type="button" onClick={() => { setPreview(null); setConfirmed(false); setNotice("Preview hidden."); }}>Hide previous image</button>
        </>}
        <button type="button" onClick={() => { setPreview(null); setConfirmed(false); onForget(); setNotice("Previous image released from recovery."); }}>Forget previous image</button>
      </>}
    </fieldset>
    <p role="status">{notice}</p>
  </details>;
}
