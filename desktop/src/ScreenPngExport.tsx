import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { encodeReviewedScreenPng, screenExportSourceMatches, type ScreenExportSource } from "./screen-png-export";
import type { ScreenImageLineage } from "./screen-image-lineage";
import ScreenPngReadback from "./ScreenPngReadback";
import { createScreenPngReceipt, type ScreenPngReceipt } from "./screen-png-receipt";

type Preview = { source: ScreenExportSource; blob: Blob; url: string };

export default function ScreenPngExport({ source, readCurrent, disabled, lineage }: {
  source: ScreenExportSource;
  readCurrent: () => ScreenExportSource | null;
  disabled: boolean;
  lineage: ScreenImageLineage | null;
}) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [receipt, setReceipt] = useState<ScreenPngReceipt>();
  const generation = useRef(0);
  useEffect(() => {
    generation.current++;
    setPreview(null); setAcknowledged(false); setReceipt(undefined); setStatus(""); setBusy(false);
    return () => { generation.current++; };
  }, [source.blob, source.revision, source.width, source.height]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url); }, [preview]);

  async function prepare() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setAcknowledged(false); setPreview(null); setReceipt(undefined); setStatus("Preparing a local PNG preview…");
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
    setReceipt(undefined);
    try {
      const bytes = new Uint8Array(await preview.blob.arrayBuffer());
      const fingerprint = await createScreenPngReceipt(preview.blob);
      if (!screenExportSourceMatches(preview.source, readCurrent())) throw new Error("stale");
      const saved = await invoke<boolean>("save_reviewed_screen_png", bytes);
      if (saved && screenExportSourceMatches(preview.source, readCurrent())) setReceipt(fingerprint);
      setStatus(saved ? "Reviewed PNG saved to the selected new local file." : "Save cancelled. No file was created.");
      setAcknowledged(false);
    } catch {
      setStatus("The PNG was not confirmed saved. Choose an unused local filename and check the destination if writing failed.");
      setAcknowledged(false);
    } finally { setBusy(false); }
  }

  function downloadReceipt() {
    if (!receipt || disabled || busy) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(receipt, null, 2)], { type: "application/json;charset=utf-8" }));
    try {
      const link = document.createElement("a"); link.href = url; link.download = "omnix-screen-png-receipt.json"; link.click();
      setStatus("Receipt download requested. Keep it separately from the PNG if desired.");
    } finally { window.setTimeout(() => URL.revokeObjectURL(url), 1000); }
  }

  const currentPreview = preview && screenExportSourceMatches(preview.source, source) ? preview : null;
  return <section className="candidate" aria-label="Export reviewed screenshot locally">
    <h4>Export reviewed screenshot</h4>
    <p className="muted">Create a new local PNG from the current image. Source metadata is removed and transparent pixels are flattened to white. Visible private details are not automatically removed. Use the crop and opaque redaction controls first. Choose a local, non-synchronised folder in the save dialog.</p>
    <div className="candidate" aria-label="Current screenshot privacy review">
      <h5>Image preparation in this window</h5>
      {lineage ? <>
        <p>Source: {lineage.source === "clipboard" ? "clipboard" : "selected local file"}. Applied operations · {lineage.crops} crops · {lineage.redactions} opaque redaction passes ({lineage.redactedRegions} selected regions) · {lineage.resizes} resizes.</p>
        {!lineage.redactions && <p role="status">No opaque image redaction has been applied to this image.</p>}
      </> : <p role="status">Image preparation history is unavailable. Inspect the full image before saving.</p>}
      <p className="muted">These counts describe operations, not proof that private information was removed. Cropping or resizing may change the visible regions. Editing recognised text changes the text review only, and never redacts image pixels.</p>
      <button type="button" disabled={disabled || busy} onClick={() => document.getElementById("screen-image-region-controls")?.focus()}>Return to image crop and redaction controls</button>
    </div>
    <button type="button" disabled={disabled || busy} onClick={() => void prepare()}>{busy ? "Working locally…" : "Prepare exact PNG preview"}</button>
    {currentPreview && <>
      <img className="clipboard-image-preview" src={currentPreview.url} alt="Exact PNG prepared for local export" />
      <p>{currentPreview.blob.size.toLocaleString()} bytes · {source.width} × {source.height} pixels. Review this PNG for remaining private details.</p>
      <label><input type="checkbox" checked={acknowledged} disabled={disabled || busy} onChange={(event) => setAcknowledged(event.target.checked)} /> I reviewed the entire PNG and it contains only information I intend to save.</label>
      <button type="button" disabled={disabled || busy || !acknowledged} onClick={() => void save()}>Save reviewed PNG as a new file</button>
      <button type="button" disabled={busy} onClick={() => { setPreview(null); setAcknowledged(false); setStatus("PNG preview discarded."); }}>Discard PNG preview</button>
    </>}
    {status && <p role="status" className="muted">{status}</p>}
    {receipt && <div className="candidate">
      <p>The receipt contains only the PNG fingerprint, dimensions and byte count. The fingerprint can link identical copies. It does not contain the image or its path.</p>
      <button type="button" disabled={disabled || busy} onClick={downloadReceipt}>Download saved PNG receipt</button>
      <button type="button" onClick={() => setReceipt(undefined)}>Clear receipt</button>
    </div>}
    <ScreenPngReadback reference={currentPreview?.blob ?? null} disabled={disabled || busy} />
  </section>;
}
