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
| P0-04 | Windows installer lifecycle | Ten launches and broad journeys pass; Voice text edit remains blocked by UIA timing | Run `47009804563` at `2b643dd` built unsigned installer SHA-256 `5B7DF0D5900E7FC7E6F57D9A7159931BFDF38FCDF32B78B3D1D8D670AAC4AD60`. Ten launches passed (2236, 2219, 2276, 2288, 3342, 2270, 2275, 7188, 8297, 8505 ms), as did lifecycle recovery, Workforce, Brain, workflow edit/cancel, skill review, layout, Mission Control, profile policy invariance, conversation history, Browser cancellation and all route navigation. The Voice test failed exact readback while entering a synthetic 3,280-character string. `scripts/windows_ui_brain_journey.ps1` now sends 64-character Unicode batches and allows a bounded length-proportional UIA readback window; exact full-string assertion remains. Exact-head validation is pending. |
| P0-05 | Secure execution boundaries | Partially implemented | Guardian/Vault/Sandbox gaps remain; do not claim full isolation. |
| P0-06 | Three-second interactivity target | Not met; latest accessible input was 15,207 ms at `2b643dd`, run `47009804563` | Backend health 1,920 ms, hidden window build 8,768 ms, first frame 9,316 ms, composer marker 9,337 ms and accessible input 15,207 ms. Ten launch readiness samples ranged from 2,219 to 8,505 ms. Hosted cold-start variability remains significant; no causal startup optimisation is claimed. Continue profiling without weakening lifecycle safety. |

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
