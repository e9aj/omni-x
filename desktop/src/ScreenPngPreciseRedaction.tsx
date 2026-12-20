import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { preparePreciseScreenRedaction } from "./screen-png-precise-redaction";
import type { ScreenRegionPixelResult } from "./screen-png-region-check";

type Preview = Awaited<ReturnType<typeof preparePreciseScreenRedaction>> & {
  source: Blob; reviewed: ScreenRegionPixelResult[]; url: string;
};

export default function ScreenPngPreciseRedaction({ source, reviewed, disabled }: {
  source: Blob | null; reviewed?: ScreenRegionPixelResult[]; disabled: boolean;
}) {
  const [preview, setPreview] = useState<Preview>();
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const saveLock = useRef(false);
  const mounted = useRef(false);
  const live = useRef({ source, reviewed, disabled, preview, consent });
  live.current = { source, reviewed, disabled, preview, consent };
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    generation.current++; setPreview(undefined); setConsent(false); setBusy(false); setNotice("");
    return () => { generation.current++; };
  }, [source, reviewed]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url); }, [preview]);
  const current = preview && preview.source === source && preview.reviewed === reviewed ? preview : undefined;

  async function prepare() {
    if (!source || !reviewed?.length || disabled || busy || saving) return;
    const ticket = ++generation.current;
    setBusy(true); setPreview(undefined); setConsent(false); setNotice("Preparing opaque redactions locally…");
    try {
      const result = await preparePreciseScreenRedaction(source, reviewed.map(item => item.region));
      if (ticket !== generation.current || live.current.disabled || live.current.source !== source || live.current.reviewed !== reviewed) return;
      setPreview({ ...result, source, reviewed, url: URL.createObjectURL(result.blob) });
      setNotice("Selected regions were verified as opaque black in the prepared PNG. Inspect the entire image.");
    } catch {
      if (ticket === generation.current) setNotice("The redacted PNG could not be prepared and verified. The source remains unchanged.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  async function save() {
    if (!current || !consent || disabled || busy || saveLock.current ||
        live.current.source !== current.source || live.current.reviewed !== current.reviewed ||
        live.current.preview !== current || !live.current.consent || live.current.disabled) return;
    const ticket = ++generation.current;
    saveLock.current = true; setSaving(true); setConsent(false); setNotice("Opening the local save dialogue…");
    try {
      const bytes = new Uint8Array(await current.blob.arrayBuffer());
      if (ticket !== generation.current || live.current.disabled ||
          live.current.source !== current.source || live.current.reviewed !== current.reviewed || live.current.preview !== current) return;
      const saved = await invoke<boolean>("save_reviewed_screen_png", bytes);
      if (ticket === generation.current) setNotice(saved ? "Redacted PNG saved as a new local file." : "Save cancelled. No file was created.");
    } catch {
      if (ticket === generation.current) setNotice("Save could not be confirmed. Check the selected destination before retrying.");
    } finally { saveLock.current = false; if (mounted.current) setSaving(false); }
  }

  return <details className="candidate">
    <summary>Redact the checked regions in a new PNG</summary>
    <p>Check the selected regions above first. This replaces their pixels with opaque black in a new local PNG. The source stays unchanged. Other private details may remain.</p>
    <fieldset disabled={disabled || busy || saving}><legend>Precise local image redaction</legend>
      <button type="button" disabled={!source || !reviewed?.length} onClick={() => void prepare()}>Prepare exact redacted PNG</button>
      {current && <>
        <img className="clipboard-image-preview" src={current.url} alt="Exact redacted PNG awaiting review" />
        <p>{current.width} × {current.height} pixels · {current.regions.length} regions replaced.</p>
        <label className="checkbox-row"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} />
          I reviewed the entire redacted PNG and intend to save it.</label>
        <button type="button" disabled={!consent} onClick={() => void save()}>Save redacted PNG as a new file</button>
        <button type="button" onClick={() => { generation.current++; setPreview(undefined); setConsent(false); setNotice("Preview discarded."); }}>Discard redacted preview</button>
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
