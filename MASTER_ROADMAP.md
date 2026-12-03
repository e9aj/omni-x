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
| P0-04 | Windows installer lifecycle | Current-head packaged journeys passed; unsigned development build only | Windows `47021926095` at `67fb43d` built unsigned installer SHA-256 `49BD75DF7D037E3D246422E6D5D6E083AE7984E61FC2ADDE7BA207517B3A8FCD`. Ten launches passed (3329, 2259, 2629, 2548, 3332, 2261, 3561, 2252, 3457, 2851 ms). Packaged Workforce, Brain, workflows, Mission Control CPU/RAM/GPU availability, profile persistence, conversation history, Browser cancellation, navigation, Voice handoff/cancellation, provider controls and streaming/cancellation journeys passed. CI `47021926157` and Security `47021926114` passed. This is not signing, live-provider or release evidence. |
| P0-05 | Secure execution boundaries | Partially implemented | Guardian/Vault/Sandbox gaps remain; Windows arbitrary-executable filesystem, network and credential isolation is not verified. Unsafe execution stays disabled. |
| P0-06 | Three-second interactivity target | Not met; current-head accessible input 15,761 ms | In Windows `47021926095`, backend health was 1,992 ms, hidden window built at 8,930 ms, first frame at 9,817 ms, composer marker at 9,843 ms and accessible input at 15,761 ms; post-ready UIA value round-trip was 116 ms. Prior hosted samples varied substantially, including 10,605–43,664 ms accessible input; no causal startup optimisation is claimed. Investigate renderer/UIA cold-start variability separately from repeated launches. |

## P1 — core product

| ID | Area | Status | Next evidence |
|---|---|---|---|
| P1-01 | Premium monochrome UI and branding | Approved design passed packaged validation at `70b8371` | Preserve canonical logo and validate future interface changes at runner scale. |
| P1-02 | Brain and governed memory | Deterministic/local features implemented | Validate recovery and privacy boundaries in packaged app. |
| P1-03 | Workflows | Persistent editor, runs, cancellation and scheduling implemented | Add conditional/parallel/checkpoint features only after P0 evidence. |
| P1-04 | Skills and integrations | Catalogue and bounded adapters implemented | Keep external activation explicit and credential-scoped. |
| P1-05 | Local voice interaction | Separate local recording/transcription/playback plus one-step governed record→transcribe journey implemented in `c3e56f2`; exact-head packaged validation pending | Validate visible control in packaged UI; actual recording requires a microphone, local model and two approvals. |
| P1-06 | Intelligence Governor | Request-local exact large tool-result deduplication, prompt/schema/output-allowance forecast and exact duplicate specialist rejection implemented locally | Verify exact provider behavior and meaningful provider-token savings on an authorised free route; no live or paid request is authorised by this change. Semantic task deduplication/model latency-aware routing remain open. |
| P1-07 | Autonomous task lifecycle | Task Queue provides explicit schedule creation plus persistent list/pause/resume/delete for task and workflow schedules; per-run security and cost policy remains authoritative. Task occurrences are atomically queued; workflow occurrences persist an execution receipt and interrupted runs require review. | Exact-head Windows journey `47031440365` on `06eb634` passed the synthetic recurring schedule lifecycle. In-flight task replay after crash can repeat partial side effects. Pause/delete do not cancel already-claimed work. |
| P2-08 | Idle runtime resource use | Task worker uses event-driven waiting bounded by next schedule/30-second clock horizon, with wake on local queue lifecycle updates | Polling frequency reduced by design; process-tree CPU and RAM benchmark still required. External cross-process schedule changes may wait up to 30 seconds. |

## P2–P4 — deferred expansion

Continue independent P2–P4 work while release blockers remain open. Browser/computer execution remains disabled until OS-enforced isolation passes; advanced voice and creative providers remain optional and capability-gated. Prioritise end-to-end features that do not depend on those blocked capabilities.

Current product increment: saved deterministic workflows now support in-place editing without changing the record ID or losing run history, plus an explicit copy-as-new path. The API, native desktop editor and packaged Windows journey cover editing, reloading, copying, preview and approval cancellation. Hosted exact-head confirmation is pending.

Current voice increment: the Voice page supports optional WebView playback using only device-local voices. Stop now follows explicit playback lifecycle state, and the package journey uses a longer bounded synthetic phrase to verify cancellation. Exact-head validation remains pending. This adds output only; local STT still requires an owner-supplied Whisper model, and no heavy speech engine or download is bundled.

Workspace profile portability: the Appearance page can export a versioned JSON preset and import it after strict schema/range validation. Portable files intentionally include only appearance, communication and reasoning preferences; provider/account/model selections, file paths, teams, workflows, credentials and authority are omitted. Import does not apply automatically; the normal Apply confirmation remains. Exact packaged import/export acceptance is pending.

Native Browser increment: a dedicated desktop page provides one-at-a-time, approved, read-only HTTPS retrieval through the existing pinned transport, with an explicit cancel button and app-close cancellation. It rejects private destinations and redirects, sends no credentials/cookies and executes no page scripts or form actions. Cancellation interrupts an active response socket and returns the caller during DNS lookup; an OS resolver thread itself cannot be killed and holds one of four bounded slots until return. Focused API, public-page and pinned-transport tests pass (23). This does not provide interactive browser or computer control, which remain disabled pending OS-enforced isolation. Exact packaged UI acceptance is still pending.

Workflow runs now refresh in the visible Workflows page while known runs remain active, bounded to five records at 1.5-second intervals. The Stop control gives immediate “Stopping” feedback and still relies on the local TaskService for authoritative cancellation. The Windows journey verifies the exact run it started; the previous hosted run exposed that its older selector only looked for any cancelled run. Current packaged revalidation is pending.

Workspace profiles now snapshot active provider/model/routing, content and communication preference plus references to a saved Workforce team, workflow and selected Brain note. Communication preference is sent as a bounded request option and inserted as an ephemeral style instruction, so it is applied to existing chats without rewriting history. Applying uses one backend settings request (so server-side model/account and Strict Free validation remains authoritative), prompts before changing future inference routing, loads referenced editors, and never executes work or changes budgets/permissions. These are local applyable presets, not isolated data workspaces or permission boundaries; exact packaged confirmation is pending.

Mission Control now reads Windows GPU Engine PDH 3D utilisation for processes in the OMNI-X process tree. The counter is rate-sampled at the existing three-second, visible-panel interval and fails to “Not reported” when unsupported. Exact-head package `47021926095` passed CPU/RAM and process-scoped GPU availability checks. It reports only OMNI-X process-tree 3D engine utilisation, not total device utilisation or compute/copy engines.

The saved-profile packaged journey emits bounded before/after route and paid-policy values when its existing invariance assertion fails. A synthetic strict-no-spend regression verifies content-style updates preserve provider, model, mode and `allow_paid=false`. This is diagnostic and regression coverage, not a policy change. Exact-head package `47021926095` now passes profile save/change/apply/restore; the harness reads split WebView2 UIA text within the profile-card ancestor anchored to its Apply button and retains the exact restored reasoning-value assertion.

The Governor now counts serialized messages and tool schemas before provider routing, fails closed over the configured context ceiling, and reports a conservative JSON character-count estimate plus output-token ceiling. Within one request it replaces only repeated tool results of at least 256 characters when both tool name and exact result content match, retaining the first full result and all later tool-call/result IDs. The desktop chat usage line distinguishes the estimate from provider-reported usage. This is deterministic and request-local; model choice, policy, provider billing and persistent memory are unaffected. Exact packaged acceptance and live provider-token comparisons remain pending.

## Current dependency work

Tauri/Rust and JavaScript API/CLI pins are aligned to upstream Tauri 2.13.0. This removes the affected GLib 0.18 stack, advances `pin-project-lite` past its yanked 0.2.17 release and removes `proc-macro-error` from the resolved graph. Exact-head Security `46987061731` reports zero known vulnerabilities and four unmaintained entries in the all-target lockfile: `chrono` has no active `cargo tree` path; `zbus_names`, `zvariant` and `zvariant_derive` are Linux-only through the single-instance plugin. Review of the official current [plugin Cargo manifest](https://github.com/tauri-apps/plugins-workspace/blob/v2/plugins/single-instance/Cargo.toml) confirms v2.5.5 still uses `zbus` on Linux, while its [changelog](https://github.com/tauri-apps/plugins-workspace/blob/v2/plugins/single-instance/CHANGELOG.md) includes lifecycle and race fixes we rely on. Removing the dependency would remove Linux single-instance protection; no safe replacement is currently verified. Keep these maintenance notices visible, do not call the audit warning-free, and reassess when a compatible stable replacement is available.

## Operating rules

- Preserve user data and unrelated untracked directories.
- No production release, paid provider use, external account access or signing claims without explicit authorisation.
- Every item requires code, security/privacy impact, tests, limitations and rollback notes in the implementation register and checkpoint.

The profile stores the provider-supported reasoning preference, restricted to direct OpenAI GPT-5.2 without fallback when using that model-specific control. No live inference was sent. Exact package `47021926095` at `67fb43d` passed Voice playback/cancellation and transcript handoff, profile save/change/apply/restore, Provider Hub controls and all other logged packaged journeys. The saved-profile assertion handles WebView2 splitting the preference label and value across accessibility nodes by reading the profile card's descendant text. This remains unsigned development validation; no live OAuth, live inference, public release or sandbox acceptance is claimed.
