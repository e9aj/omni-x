import { useEffect, useRef, useState } from "react";
import { matchesScreenFileReview, prepareScreenFile, type PreparedScreenFile } from "./screen-file-review";
import { safeScreenImageInputError } from "./screen-image-input";

type Preview = { image: PreparedScreenFile; url: string; revision: number; text: string };

export default function ScreenFileReview({ revision, text, hasImage, disabled, onApply }: {
  revision: number; text: string; hasImage: boolean; disabled: boolean;
  onApply: (image: PreparedScreenFile, revision: number, text: string) => boolean;
}) {
  const [preview, setPreview] = useState<Preview>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const live = useRef({ revision, text, disabled });
  live.current = { revision, text, disabled };
  useEffect(() => () => { generation.current++; }, []);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url); }, [preview]);
  const current = !!preview && matchesScreenFileReview(preview, { revision, text });
  const replacing = hasImage || !!text.trim();

  async function select(file?: File) {
    const ticket = ++generation.current, expected = { revision, text };
    setPreview(undefined); setConfirmed(false); setNotice("");
    if (!file || disabled) { setBusy(false); return; }
    setBusy(true); setNotice("Preparing a local image preview…");
    try {
      const image = await prepareScreenFile(file);
      if (ticket !== generation.current || live.current.disabled || !matchesScreenFileReview(expected, live.current)) {
        if (ticket === generation.current) setNotice("The current review changed. Choose the file again.");
        return;
      }
      setPreview({ image, url: URL.createObjectURL(image.blob), ...expected });
      setNotice("Preview ready. The current screenshot and text are unchanged.");
    } catch (error) {
      if (ticket === generation.current) setNotice(`The file could not be prepared. ${safeScreenImageInputError(error)} The current review was kept.`);
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  function apply() {
    if (disabled || busy || !preview || !current || (replacing && !confirmed) ||
        live.current.disabled || !matchesScreenFileReview(preview, live.current)) return;
    if (!onApply(preview.image, preview.revision, preview.text)) {
      setNotice("The current review changed or is busy. Choose the file again."); return;
    }
    setPreview(undefined); setConfirmed(false);
    setNotice("Reviewed local image applied. No image was sent or saved.");
  }

  return <section className="candidate" aria-label="Review a local screenshot file">
    <label>Choose screenshot file (8 MB maximum)<input type="file" accept="image/png,image/jpeg,image/webp" disabled={disabled || busy}
      onChange={event => { const file = event.target.files?.[0]; event.target.value = ""; void select(file); }} /></label>
    <p className="muted">The selected file is decoded locally into a PNG preview. Its original metadata is excluded. Applying replaces the current screenshot review and clears its transcription. An exact staged screenshot block is removed from the unsent Chat draft. Edited or duplicated blocks remain protected for manual review.</p>
    {preview && <>
      <img className="clipboard-image-preview" src={preview.url} alt="Selected local screenshot awaiting review" />
      <p>{preview.image.width} × {preview.image.height} pixels · {preview.image.blob.size.toLocaleString()} bytes</p>
      {!current && <p role="alert">The current review changed. Choose the file again before applying.</p>}
      {replacing && <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
        I reviewed the new image and intend to replace the current screenshot and text.</label>}
      <button type="button" disabled={disabled || busy || !current || (replacing && !confirmed)} onClick={apply}>Apply reviewed local screenshot</button>
      <button type="button" disabled={busy} onClick={() => { setPreview(undefined); setConfirmed(false); setNotice("Preview discarded. The current review was kept."); }}>Discard file preview</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
