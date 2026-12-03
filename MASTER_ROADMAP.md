# OMNI-X Master Roadmap

Updated: 2026-12-03
Branch: `codex/critical-overhaul`

This roadmap is the execution index for the Master Development Directive V2.0. It records scope without presenting fixture tests or documentation as shipped capability.

## P0 — release-blocking foundation

| ID | Area | Status | Next evidence |
|---|---|---|---|
| P0-01 | Native runtime stability and recovery | In progress | Reproduce packaged crash or close the evidence gap with repeated hosted lifecycle runs. |
| P0-02 | Single TaskService ownership | Implemented with residual risks | Maintain hosted multi-process, cancellation and recovery coverage. |
| P0-03 | Genuine provider streaming | Fixture-tested; live-provider blocked | Run only with an explicitly authorised provider and bounded test budget. |
| P0-04 | Windows installer lifecycle | Ten launches and broad journeys pass; Voice text edit remains blocked by UIA timing | The later pre-fix run `47010971214` at `0da65eb` built unsigned installer SHA-256 `195079B5C911FEB2012B70FD0A79F7FEB046D49B7CFEBBBCD784EAEBAB1C452C`. Ten launches passed (2400, 2368, 2403, 2410, 2400, 2339, 2605, 2392, 2333, 3400 ms), as did lifecycle recovery and all listed synthetic product journeys including runtime-policy invariance. It failed exact readback while entering a synthetic 3,280-character string. Current source `61f0d06` sends 64-character Unicode batches and permits a bounded length-proportional UIA readback window; the full-string assertion remains. CI and Security passed at `0da65eb`; exact-head package is still pending. |
| P0-05 | Secure execution boundaries | Partially implemented | Guardian/Vault/Sandbox gaps remain; do not claim full isolation. |
| P0-06 | Three-second interactivity target | Not met; latest accessible input was 12,623 ms at `0da65eb`, run `47010971214` | Ten consecutive warm launches ranged from 2,333 to 3,400 ms, but cold input was 12,623 ms. This reinforces that repeated launch readiness is not the same as cold WebView responsiveness; no causal startup optimisation is claimed. Continue profiling without weakening lifecycle safety. |

## P1 — core product

| ID | Area | Status | Next evidence |
|---|---|---|---|
| P1-01 | Premium monochrome UI and branding | Approved design passed packaged validation at `70b8371` | Preserve canonical logo and validate future interface changes at runner scale. |
| P1-02 | Brain and governed memory | Deterministic/local features implemented | Validate recovery and privacy boundaries in packaged app. |
| P1-03 | Workflows | Persistent editor, runs, cancellation and scheduling implemented | Add conditional/parallel/checkpoint features only after P0 evidence. |
| P1-04 | Skills and integrations | Catalogue and bounded adapters implemented | Keep external activation explicit and credential-scoped. |
| P1-05 | Local voice interaction | Separate local recording/transcription/playback plus one-step governed record→transcribe journey implemented in `c3e56f2`; exact-head packaged validation pending | Validate visible control in packaged UI; actual recording requires a microphone, local model and two approvals. |

## P2–P4 — deferred expansion

Continue independent P2–P4 work while release blockers remain open. Browser/computer execution remains disabled until OS-enforced isolation passes; advanced voice and creative providers remain optional and capability-gated. Prioritise end-to-end features that do not depend on those blocked capabilities.

Current product increment: saved deterministic workflows now support in-place editing without changing the record ID or losing run history, plus an explicit copy-as-new path. The API, native desktop editor and packaged Windows journey cover editing, reloading, copying, preview and approval cancellation. Hosted exact-head confirmation is pending.

Current voice increment: the Voice page supports optional WebView playback using only device-local voices. Stop now follows explicit playback lifecycle state, and the package journey uses a longer bounded synthetic phrase to verify cancellation. Exact-head validation remains pending. This adds output only; local STT still requires an owner-supplied Whisper model, and no heavy speech engine or download is bundled.

Native Browser increment: a dedicated desktop page provides one-at-a-time, approved, read-only HTTPS retrieval through the existing pinned transport, with an explicit cancel button and app-close cancellation. It rejects private destinations and redirects, sends no credentials/cookies and executes no page scripts or form actions. Cancellation interrupts an active response socket and returns the caller during DNS lookup; an OS resolver thread itself cannot be killed and holds one of four bounded slots until return. Focused API, public-page and pinned-transport tests pass (23). This does not provide interactive browser or computer control, which remain disabled pending OS-enforced isolation. Exact packaged UI acceptance is still pending.

Workflow runs now refresh in the visible Workflows page while known runs remain active, bounded to five records at 1.5-second intervals. The Stop control gives immediate “Stopping” feedback and still relies on the local TaskService for authoritative cancellation. The Windows journey verifies the exact run it started; the previous hosted run exposed that its older selector only looked for any cancelled run. Current packaged revalidation is pending.

Workspace profiles now snapshot active provider/model/routing, content and communication preference plus references to a saved Workforce team, workflow and selected Brain note. Communication preference is sent as a bounded request option and inserted as an ephemeral style instruction, so it is applied to existing chats without rewriting history. Applying uses one backend settings request (so server-side model/account and Strict Free validation remains authoritative), prompts before changing future inference routing, loads referenced editors, and never executes work or changes budgets/permissions. These are local applyable presets, not isolated data workspaces or permission boundaries; exact packaged confirmation is pending.

Mission Control now reads Windows GPU Engine PDH 3D utilisation for processes in the OMNI-X process tree. The counter is rate-sampled at the existing three-second, visible-panel interval and fails to “Not reported” when unsupported. It does not claim total GPU utilisation; exact-head packaged driver telemetry remains to be verified.

The saved-profile packaged journey emits bounded before/after route and paid-policy values when its existing invariance assertion fails. A synthetic strict-no-spend regression verifies content-style updates preserve provider, model, mode and `allow_paid=false`. This is diagnostic and regression coverage, not a policy change; exact-head package acceptance is pending.

## Current dependency work

Tauri/Rust and JavaScript API/CLI pins are aligned to upstream Tauri 2.13.0. This removes the affected GLib 0.18 stack, advances `pin-project-lite` past its yanked 0.2.17 release and removes `proc-macro-error` from the resolved graph. Exact-head Security `46987061731` reports zero known vulnerabilities and four unmaintained entries in the all-target lockfile: `chrono` has no active `cargo tree` path; `zbus_names`, `zvariant` and `zvariant_derive` are Linux-only through the single-instance plugin. Review of the official current [plugin Cargo manifest](https://github.com/tauri-apps/plugins-workspace/blob/v2/plugins/single-instance/Cargo.toml) confirms v2.5.5 still uses `zbus` on Linux, while its [changelog](https://github.com/tauri-apps/plugins-workspace/blob/v2/plugins/single-instance/CHANGELOG.md) includes lifecycle and race fixes we rely on. Removing the dependency would remove Linux single-instance protection; no safe replacement is currently verified. Keep these maintenance notices visible, do not call the audit warning-free, and reassess when a compatible stable replacement is available.

## Operating rules

- Preserve user data and unrelated untracked directories.
- No production release, paid provider use, external account access or signing claims without explicit authorisation.
- Every item requires code, security/privacy impact, tests, limitations and rollback notes in the implementation register and checkpoint.

The profile now also stores the provider-supported reasoning preference. The current implementation enables it only for direct OpenAI GPT-5.2, and does not silently fallback when using that model-specific parameter. The exact `14aa796` package entered all 3,280 Voice characters, passed local playback start/stop, then exposed a stale speech completion callback that could overwrite the stopped status. The UI now rejects callbacks from superseded speech generations. Packaged revalidation is pending. The provider feature has synthetic tests and has sent no live request.
