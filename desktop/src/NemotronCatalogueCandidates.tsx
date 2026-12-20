import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseLocalCatalogue, type LocalCatalogue } from "./nemotron-local-catalogue";

export default function NemotronCatalogueCandidates({ endpoint, disabled, onChoose }: {
  endpoint: string; disabled: boolean; onChoose: (id: string) => void;
}) {
  const [catalogue, setCatalogue] = useState<LocalCatalogue>();
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const current = useRef({ endpoint, disabled });
  current.current = { endpoint, disabled };
  useEffect(() => {
    ++generation.current; setCatalogue(undefined); setSelected(""); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [endpoint, disabled]);

  async function inspect() {
    if (disabled || busy || !endpoint) return;
    const ticket = ++generation.current;
    const active = () => ticket === generation.current && current.current.endpoint === endpoint && !current.current.disabled;
    setBusy(true); setCatalogue(undefined); setSelected(""); setNotice("");
    try {
      const result = parseLocalCatalogue(await invoke<unknown>("backend_nemotron_local_catalogue"), endpoint);
      if (active()) { setCatalogue(result); setNotice("Local catalogue read. No inference was sent."); }
    } catch { if (active()) setNotice("The saved local catalogue could not be reviewed. Check the endpoint and try again."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }

  return <details className="candidate">
    <summary>Review advertised local model IDs</summary>
    <p>Explicitly read the saved loopback service's model catalogue. This makes one catalogue request and sends no conversation or credentials. An advertised ID does not establish model identity, cost or forwarding behaviour.</p>
    <button type="button" disabled={disabled || busy || !endpoint} onClick={() => void inspect()}>{busy ? "Reading catalogue…" : "Read saved local catalogue"}</button>
    {catalogue && <>
      <p>Saved endpoint · {catalogue.endpoint} · requested ID · {catalogue.requested_id}</p>
      {catalogue.omitted > 0 && <p>{catalogue.omitted} entries omitted because their IDs cannot be used safely.</p>}
      {catalogue.models.length > 0 ? <>
        <label>Advertised ID<select disabled={disabled || busy} value={selected} onChange={event => setSelected(event.target.value)}>
          <option value="">Choose an ID</option>
          {catalogue.models.map(item => <option key={item.id} value={item.id}>{item.id} · context {item.context_length ?? "unknown"}</option>)}
        </select></label>
        <button type="button" disabled={disabled || busy || !selected || !catalogue.models.some(item => item.id === selected)} onClick={() => {
          onChoose(selected); setNotice("ID copied to the unsaved binding editor. Review its identity before saving.");
        }}>Copy ID to binding editor</button>
      </> : <p>No usable IDs were advertised.</p>}
    </>}
    <p role="status">{notice}</p>
  </details>;
}
