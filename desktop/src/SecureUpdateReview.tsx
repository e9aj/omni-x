import { useEffect, useRef, useState } from "react";
import { MAX_UPDATE_ARTIFACT_BYTES, normaliseUpdateFingerprint, verifyLocalUpdate, type UpdateManifest } from "./secure-update-review";
import { compareUpdateVersion } from "./update-version-comparison";
import { compareVerifiedUpdates, type VerifiedUpdateRecord } from "./update-review-comparison";
import UpdateKeyTransitionReview from "./UpdateKeyTransitionReview";
import UpdateRollbackReview from "./UpdateRollbackReview";

type FileKind = "manifest" | "signature" | "publicKey" | "artifact";
const fileLabels: Record<FileKind, { label: string; accept: string }> = {
  manifest: { label: "Canonical manifest JSON", accept: ".json,application/json" },
  signature: { label: "Detached Ed25519 signature (64 raw bytes)", accept: ".sig" },
  publicKey: { label: "Independently supplied public key (SPKI PEM)", accept: ".pem,.pub" },
  artifact: { label: "Local update artifact", accept: ".exe,.msi,.zip" },
};

export default function SecureUpdateReview() {
  const [files, setFiles] = useState<Partial<Record<FileKind, File>>>({});
  const [fingerprint, setFingerprint] = useState("");
  const [result, setResult] = useState<UpdateManifest | null>(null);
  const [verifiedFingerprint, setVerifiedFingerprint] = useState<string | null>(null);
  const [reference, setReference] = useState<VerifiedUpdateRecord | null>(null);
  const [installedVersion, setInstalledVersion] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [generation, setGeneration] = useState(0);
  const operation = useRef(0);
  useEffect(() => () => { operation.current++; }, []);

  function changed() {
    operation.current++;
    setResult(null); setVerifiedFingerprint(null); setInstalledVersion(null); setMessage(""); setBusy(false);
  }
  function select(kind: FileKind, file?: File) {
    changed();
    setFiles((current) => ({ ...current, [kind]: file }));
  }
  function resetSelection() {
    changed(); setFiles({}); setFingerprint(""); setGeneration((value) => value + 1);
  }
  function clear() {
    resetSelection(); setReference(null);
    setMessage("Local review cleared. No files were installed or modified.");
  }
  function useReference() {
    if (!result || !verifiedFingerprint || busy) return;
    setReference({ manifest: result, fingerprint: verifiedFingerprint });
    resetSelection();
    setMessage("Verified reference held in this window. Select and independently verify another update to compare.");
  }
  async function verify() {
    if (!files.manifest || !files.signature || !files.publicKey || !files.artifact) return;
    const ticket = ++operation.current;
    setBusy(true); setResult(null); setMessage("Verifying locally…");
    try {
      const pinned = normaliseUpdateFingerprint(fingerprint);
      const manifest = await verifyLocalUpdate({
        manifest: files.manifest, signature: files.signature, publicKey: files.publicKey,
        artifact: files.artifact, expectedFingerprint: fingerprint,
      });
      let version: string | null = null;
      try {
        const { getVersion } = await import("@tauri-apps/api/app");
        version = await getVersion();
      } catch { /* Signature verification remains available without a version comparison. */ }
      if (ticket !== operation.current) return;
      setInstalledVersion(version);
      setVerifiedFingerprint(pinned);
      setResult(manifest); setMessage("Signature and artifact digest match the supplied, fingerprint-pinned key.");
    } catch (error) {
      if (ticket !== operation.current) return;
      setMessage(error instanceof Error ? error.message : "Local verification failed.");
    } finally { if (ticket === operation.current) setBusy(false); }
  }
  const ready = !!(files.manifest && files.signature && files.publicKey && files.artifact && fingerprint.trim());
  const relation = result ? compareUpdateVersion(result.version, installedVersion) : "unknown";
  const comparison = result && verifiedFingerprint && reference
    ? compareVerifiedUpdates(reference, { manifest: result, fingerprint: verifiedFingerprint }) : null;
  return <section className="candidate" aria-label="Offline update verification">
    <h3>Verify a local update</h3>
    <p className="muted">Review a signed Windows update without downloading or installing anything. Obtain the public-key SHA-256 fingerprint from an independently trusted owner channel. A key supplied with the update alone cannot establish trust.</p>
    <p className="muted">Select the canonical manifest, raw signature, public key and artifact. The artifact limit is {(MAX_UPDATE_ARTIFACT_BYTES / (1024 * 1024)).toFixed(0)} MiB. Files remain in this window and are never sent or saved by this review.</p>
    {(["manifest", "signature", "publicKey", "artifact"] as const).map((kind) => <label key={kind + generation}>
      {fileLabels[kind].label}
      <input type="file" accept={fileLabels[kind].accept} disabled={busy} onChange={(event) => select(kind, event.target.files?.[0])} />
    </label>)}
    <label>Independently verified public-key SHA-256 fingerprint
      <input value={fingerprint} disabled={busy} spellCheck={false} autoComplete="off" maxLength={95}
        onChange={(event) => { changed(); setFingerprint(event.target.value); }} placeholder="64 hexadecimal characters" />
    </label>
    <button type="button" disabled={!ready || busy} onClick={() => void verify()}>{busy ? "Verifying…" : "Verify local update"}</button>
    <button type="button" onClick={clear}>Clear local review</button>
    {reference && <div className="candidate" aria-label="Verified comparison reference">
      <p>Reference: {reference.manifest.version} · {reference.manifest.artifact_name}</p>
      <p>Supplied key SHA-256 <code>{reference.fingerprint}</code></p>
      <p>SHA-256 <code>{reference.manifest.sha256}</code></p>
      <button type="button" onClick={() => setReference(null)}>Remove comparison reference</button>
    </div>}
    {message && <p role="status" className="muted">{message}</p>}
    {result && <div className="candidate" aria-label="Verified update details">
      <p><strong>{result.product} {result.version}</strong> · {result.platform}</p>
      <p>{result.artifact_name} · {result.artifact_size.toLocaleString()} bytes</p>
      <p>SHA-256 <code>{result.sha256}</code></p>
      <p>Supplied key SHA-256 <code>{verifiedFingerprint}</code></p>
      <p role="status">Installed version: {installedVersion ?? "unavailable"}. {relation === "newer" ? "The signed version is newer than this installation." : relation === "same" ? "The signed version has the same precedence as this installation." : relation === "older" ? "Warning: the signed version is older than this installation." : "Version precedence could not be established."}</p>
      <p className="muted">This checks the supplied signature and file bytes. Version comparison cannot establish release freshness, revocation, the key owner's identity, Windows code-signing status or safety. No installation is authorised.</p>
      <button type="button" onClick={useReference}>Use as comparison reference</button>
      {comparison && <section aria-label="Verified update comparison">
        <h4>Comparison with reference</h4>
        {!comparison.sameKey ? <p role="status">The independently supplied keys differ. No shared signing-key comparison can be established.</p> : <>
          <p>Candidate version relative to reference: {comparison.version}.</p>
          <p>Artifact bytes: {comparison.sameArtifactBytes ? "same signed digest and size" : "different signed digest or size"}. File name: {comparison.sameArtifactName ? "same" : "different"}.</p>
          {comparison.conflictingVersion && <p role="alert">The same version precedence has different signed artifact bytes under the same supplied key. Ask the release owner to resolve this discrepancy.</p>}
        </>}
        <p className="muted">Both updates were verified locally. This comparison cannot establish which release is current or whether either key has been revoked.</p>
        {reference && verifiedFingerprint && <UpdateRollbackReview
          key={JSON.stringify([reference, result, verifiedFingerprint, installedVersion])}
          reference={reference} candidate={{ manifest: result, fingerprint: verifiedFingerprint }} installedVersion={installedVersion} />}
      </section>}
    </div>}
    <UpdateKeyTransitionReview />
  </section>;
}
