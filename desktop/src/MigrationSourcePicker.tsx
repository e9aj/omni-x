import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { validMigrationSourcePath } from "./migration-source-picker";

export default function MigrationSourcePicker({ kind, disabled, onSelect }: {
  kind: "conversation" | "markdown"; disabled: boolean; onSelect: (path: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const locked = useRef(false);
  const mounted = useRef(false);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const latest = useRef({ disabled, kind, onSelect });
  latest.current = { disabled, kind, onSelect };
  async function choose() {
    if (disabled || locked.current) return;
    locked.current = true; setBusy(true); setNotice("");
    try {
      const path = await invoke<string | null>("pick_migration_source", { kind });
      if (!mounted.current || latest.current.disabled || latest.current.kind !== kind) return;
      if (path === null) { setNotice("Selection cancelled. The current source is unchanged."); return; }
      if (!validMigrationSourcePath(path, kind)) throw new Error();
      latest.current.onSelect(path);
      setNotice("Workspace source selected. Inspect it before importing.");
    } catch { if (mounted.current) setNotice("The source could not be selected. Choose a supported file inside the OMNI-X workspace."); }
    finally { locked.current = false; if (mounted.current) setBusy(false); }
  }
  return <div>
    <button type="button" disabled={disabled || busy} onClick={() => void choose()}>{busy ? "Choosing source…" : "Browse workspace files"}</button>
    {notice && <p role="status">{notice}</p>}
  </div>;
}
