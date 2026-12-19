import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { encodeReviewedScreenPng, screenExportSourceMatches, type ScreenExportSource } from "./screen-png-export";

type Preview = { source: ScreenExportSource; blob: Blob; url: string };

export default function ScreenPngExport({ source, readCurrent, disabled }: {
  source: ScreenExportSource;
  readCurrent: () => ScreenExportSource | null;
  disabled: boolean;
}) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    generation.current++;
    setPreview(null); setAcknowledged(false); setStatus(""); setBusy(false);
    return () => { generation.current++; };
  }, [source.blob, source.revision, source.width, source.height]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url); }, [preview]);

  async function prepare() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setAcknowledged(false); setPreview(null); setStatus("Preparing a local PNG preview…");
    try {
      const blob = await encodeReviewedScreenPng(source);
      if (ticket !== generation.current || !screenExportSourceMatches(source, readCurrent())) return;
      const url = URL.createObjectURL(blob);
      setPreview({ source, blob, url });
      setStatus("Inspect this exact PNG before saving. Visible private details may remain.");
    } catch {
      if (ticket === generation.current) setStatus("The local PNG preview could not be prepared. The screenshot is unchanged.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  async function save() {
    if (!preview || !acknowledged || disabled || busy) return;
    if (!screenExportSourceMatches(preview.source, readCurrent())) {
      setPreview(null); setAcknowledged(false); setStatus("The screenshot changed. Prepare a new preview."); return;
    }
    setBusy(true);
    try {
      const bytes = new Uint8Array(await preview.blob.arrayBuffer());
      if (!screenExportSourceMatches(preview.source, readCurrent())) throw new Error("stale");
      const saved = await invoke<boolean>("save_reviewed_screen_png", bytes);
      setStatus(saved ? "Reviewed PNG saved to the selected new local file." : "Save cancelled. No file was created.");
      setAcknowledged(false);
    } catch {
      setStatus("The PNG was not confirmed saved. Choose an unused local filename and check the destination if writing failed.");
      setAcknowledged(false);
    } finally { setBusy(false); }
  }

  const currentPreview = preview && screenExportSourceMatches(preview.source, source) ? preview : null;
  return <section className="candidate" aria-label="Export reviewed screenshot locally">
    <h4>Export reviewed screenshot</h4>
    <p className="muted">Create a new local PNG from the current image. Source metadata is removed and transparent pixels are flattened to white. Visible private details are not automatically removed. Use the crop and opaque redaction controls first. Choose a local, non-synchronised folder in the save dialog.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void prepare()}>{busy ? "Working locally…" : "Prepare exact PNG preview"}</button>
    {currentPreview && <>
      <img className="clipboard-image-preview" src={currentPreview.url} alt="Exact PNG prepared for local export" />
      <p>{currentPreview.blob.size.toLocaleString()} bytes · {source.width} × {source.height} pixels</p>
      <label><input type="checkbox" checked={acknowledged} disabled={disabled || busy} onChange={(event) => setAcknowledged(event.target.checked)} /> I reviewed the entire PNG and it contains only information I intend to save.</label>
      <button type="button" disabled={disabled || busy || !acknowledged} onClick={() => void save()}>Save reviewed PNG as a new file</button>
      <button type="button" disabled={busy} onClick={() => { setPreview(null); setAcknowledged(false); setStatus("PNG preview discarded."); }}>Discard PNG preview</button>
    </>}
    {status && <p role="status" className="muted">{status}</p>}
  </section>;
}
