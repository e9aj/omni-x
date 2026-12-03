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
| P0-04 | Windows installer lifecycle | Current source `7e39ad1` passed packaged acceptance; unsigned development build only | Windows `47048588992` produced installer SHA-256 `8AB36FA15AB27CD8B4EB6F211155D1DCD0BF47C583F4BAA66550DD26A292E4AE` (`NotSigned`). Ten launches passed (2296, 2318, 2604, 2277, 2586, 5745, 2839, 2271, 2869, 3307 ms). Portable profiles, Workforce, Brain, workflows, Voice handoff, Provider Hub controls, Mission Control, streaming/cancellation and navigation passed. CI `47048588956` and Security `47048588963` passed. No live provider or OAuth call was made. This is not signing or release evidence. |
| P0-05 | Secure execution boundaries | Partially implemented | Guardian/Vault/Sandbox gaps remain; Windows arbitrary-executable filesystem, network and credential isolation is not verified. Unsafe execution stays disabled. |
| P0-06 | Three-second interactivity target | Not met; latest packaged cold accessible input 12,603 ms | Windows `47048588992`: backend authenticated readiness 1,820 ms; health marker 1,939 ms; hidden window complete 6,842 ms; first frame 7,482 ms; composer marker 7,503 ms; accessible input 12,603 ms. The latest sample remains over target. Hosted measurements vary, and no causal cold-start improvement is claimed. |

## P1 — core product

| ID | Area | Status | Next evidence |
|---|---|---|---|
| P1-01 | Premium monochrome UI and branding | Packaged visual review completed at reference/laptop sizes | Windows `47048588992` captures and exact three-column geometry passed at 1680×945 and 1366×768. Dense Brain, Workflow, Voice, Settings and Mission Control layouts now reflow to the centre pane; screenshots were visually reviewed. Preserve official logo and continue the remaining accessibility and per-screen interaction audit. |
| P1-02 | Brain and governed memory | Deterministic/local features implemented | Validate recovery and privacy boundaries in packaged app. |
| P1-03 | Workflows | Persistent editor, runs, cancellation and scheduling implemented | Add conditional/parallel/checkpoint features only after P0 evidence. |
| P1-04 | Skills and integrations | Catalogue and bounded adapters implemented | Keep external activation explicit and credential-scoped. |
| P1-05 | Local voice interaction | Packaged local playback controls and transcript handoff passed at `7e39ad1` | `47048588992` validates speech play/stop controls and exact transcript handoff without submission. Synthetic runner reports no local STT engine; microphone recording and speech recognition still require supported local hardware/engine and explicit approvals. |
| P1-06 | Intelligence Governor | Request-local exact large tool-result deduplication, prompt/schema/output-allowance forecast and exact duplicate specialist rejection implemented locally | Verify exact provider behavior and meaningful provider-token savings on an authorised free route; no live or paid request is authorised by this change. Semantic task deduplication/model latency-aware routing remain open. |
| P1-07 | Autonomous task lifecycle | Task Queue provides explicit schedule creation plus persistent list/pause/resume/delete for task and workflow schedules; per-run security and cost policy remains authoritative. Task occurrences are atomically queued; workflow occurrences persist an execution receipt and interrupted runs require review. | Exact-head Windows journey `47031440365` on `06eb634` passed the synthetic recurring schedule lifecycle. In-flight task replay after crash can repeat partial side effects. Pause/delete do not cancel already-claimed work. |
| P1-08 | Guardian simulation | Read-only Workflow and Workforce simulations report validated dependency stages, current provider/model/mode, declared specialist scopes, approval conditions, possible workspace writes, external transfer limits and unavailable integrations. No provider, approval, persistence, tool or external callback runs. | Focused tests assert authenticated routes and zero execution side effects. Token/cost are not estimated without requests. Exact packaged journey pending; static analysis does not predict model tool choices or external outcomes. |
| P2-08 | Idle runtime resource use | Task worker uses event-driven waiting bounded by next schedule/30-second clock horizon, with wake on local queue lifecycle updates | Polling frequency reduced by design; process-tree CPU and RAM benchmark still required. External cross-process schedule changes may wait up to 30 seconds. |

## P2–P4 — deferred expansion

Continue independent P2–P4 work while release blockers remain open. Browser/computer execution remains disabled until OS-enforced isolation passes; advanced voice and creative providers remain optional and capability-gated. Prioritise end-to-end features that do not depend on those blocked capabilities.

## 2026-12-03 — governed task learning

IMP-032 adds local, authenticated, bounded feedback and explicit evaluation for completed tasks. Feedback is retained per task and delegated role; it is not sent to a model. User-written instruction suggestions remain inert until separately reviewed; approval is for manual use only. A strong evaluation can open the existing workflow editor with a draft copied from the task, which remains editable and does not run automatically. The SQLite migration is additive and preserves a verified pre-change backup. Per-project data partitioning, stable agent identities, recurrence analysis, model/tool recommendations and automatic test/compare/rollback remain open work. Current source tests pass; packaged Windows UI acceptance is pending.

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
