# OMNI-X Master Roadmap

Updated: 2026-12-03
Branch: `codex/critical-overhaul`

### Adaptive learning increment — 2026-12-03

Saved Workforce specialists now receive stable local identities (legacy identities are deterministically derived until the team is saved). A run is attributed only after the backend confirms the submitted team, context and current revision exactly match the saved team. The authenticated learning endpoint exposes per-agent and exact-revision outcomes from real child-job state, user ratings and provider-reported usage; prompts/results/feedback and task IDs are excluded. Unsaved runs remain role-only. No migration, provider call or new dependency. Focused tests and local desktop build pass; hosted packaged validation is pending. This enables descriptive version comparison, not causal efficacy claims. Project/workspace isolation, safe recurrence analysis, isolated replay and recommendations remain open; permissions, instructions and budgets never change automatically.

This roadmap is the execution index for the Master Development Directive V2.0. It records scope without presenting fixture tests or documentation as shipped capability.

## P0 — release-blocking foundation

| ID | Area | Status | Next evidence |
|---|---|---|---|
| P0-01 | Native runtime stability and recovery | In progress | Reproduce packaged crash or close the evidence gap with repeated hosted lifecycle runs. |
| P0-02 | Single TaskService ownership | Implemented with residual risks | Maintain hosted multi-process, cancellation and recovery coverage. |
| P0-03 | Genuine provider streaming | Fixture-tested; live-provider blocked | Run only with an explicitly authorised provider and bounded test budget. |
| P0-04 | Windows installer lifecycle | Current source `7e39ad1` passed packaged acceptance; unsigned development build only | Windows `47048588992` produced installer SHA-256 `8AB36FA15AB27CD8B4EB6F211155D1DCD0BF47C583F4BAA66550DD26A292E4AE` (`NotSigned`). Ten launches passed (2296, 2318, 2604, 2277, 2586, 5745, 2839, 2271, 2869, 3307 ms). Portable profiles, Workforce, Brain, workflows, Voice handoff, Provider Hub controls, Mission Control, streaming/cancellation and navigation passed. CI `47048588956` and Security `47048588963` passed. No live provider or OAuth call was made. This is not signing or release evidence. |
| P0-05 | Secure execution boundaries | Partially implemented | Guardian/Vault/Sandbox gaps remain; Windows arbitrary-executable filesystem, network and credential isolation is not verified. Unsafe execution stays disabled. |
| P0-06 | Three-second interactivity target | Not met; latest packaged cold accessible input 15,245 ms | Windows `47082960844`: backend readiness 1,839 ms; frontend frame 9,356 ms; accessible input 15,245 ms; post-ready UIA value round-trip 53 ms. The sample remains over target; hosted measurements vary, and no causal cold-start improvement is claimed. |

Latest current-head lifecycle recheck: Windows `47082960844` built unsigned installer SHA-256 `8750C0D4AAF4AA8A35203C571A42853F3ED6C48E17D8D2822ADD1522143B4919` (`NotSigned`), passed ten launches (4,197, 4,896, 9,937, 5,644, 3,381, 2,441, 3,409, 3,351, 2,621 and 2,472 ms), recovery, streaming, cancellation and crash handling. The project-folder filter now passed. The UI journey then stopped because WebView2 UIA did not expose the task UUID as text; the fixture had searched a different parent task from the task ID returned by the learning seeder. The harness now searches the exact child-task prompt, verifies exact ID/reference via authenticated API, then verifies its prompt is visible in the desktop preview. CI `47082960931` and Security `47082961083` passed. Cold accessible input was 15,245 ms, still over target. Exact-head packaged acceptance remains pending.

## P1 — core product

| ID | Area | Status | Next evidence |
|---|---|---|---|
| P1-01 | Premium monochrome UI and branding | Packaged visual review completed at reference/laptop sizes | Windows `47048588992` captures and exact three-column geometry passed at 1680×945 and 1366×768. Dense Brain, Workflow, Voice, Settings and Mission Control layouts now reflow to the centre pane; screenshots were visually reviewed. Preserve official logo and continue the remaining accessibility and per-screen interaction audit. |
| P1-02 | Brain and governed memory | Deterministic/local features implemented, including safe Markdown editing preview | Validate recovery, preview rendering, and privacy boundaries in packaged app. |

Brain increment (2026-12-03): selective ChatGPT export import is now implemented in the existing Brain UI. Exact-head hosted package validation is pending; scope is local JSON/ZIP exports, per-conversation opt-in, source attribution, no auto-learning and no model calls. Document extraction now uses pinned-handle reads for local text/PDF/DOCX/OCR inputs to protect against path replacement.

Profile increment (2026-12-03): an explicitly supplied writing sample is measured locally for sentence length, then discarded. OMNI-X suggests one of its existing communication preferences; the user reviews or changes it and explicitly applies it for future chats. The raw sample is neither saved nor sent to a provider. Exact-head packaged interaction validation is pending.

Voice increment (2026-12-03): from an existing transcript, users can prepare editable chat prompts for a meeting summary, decisions/actions with owners/dates only when stated, or a follow-up email draft. The prompt remains unsent in the Chat composer until the user explicitly sends it through existing provider, spending and usage controls. No provider call or task starts from Voice. Exact-head packaged interaction validation is pending.
| P1-03 | Workflows | Persistent editor, deterministic transforms, runs, cancellation, scheduling and local natural-language draft creation implemented | Add conditional/parallel/checkpoint features only after P0 evidence; validate the packaged instruction-draft journey. |
| P1-04 | Skills and integrations | Catalogue and bounded adapters implemented | Keep external activation explicit and credential-scoped. |
| P1-05 | Local voice interaction | Packaged local playback controls and transcript handoff passed at `7e39ad1` | `47048588992` validates speech play/stop controls and exact transcript handoff without submission. Synthetic runner reports no local STT engine; microphone recording and speech recognition still require supported local hardware/engine and explicit approvals. |
| P1-06 | Intelligence Governor | Request-local exact large tool-result deduplication, prompt/schema/output-allowance forecast and exact duplicate specialist rejection implemented locally | Verify exact provider behavior and meaningful provider-token savings on an authorised free route; no live or paid request is authorised by this change. Semantic task deduplication/model latency-aware routing remain open. |
| P1-07 | Autonomous task lifecycle | Task Queue provides explicit schedule creation plus persistent list/pause/resume/delete for task and workflow schedules; per-run security and cost policy remains authoritative. Task occurrences are atomically queued; workflow occurrences persist an execution receipt and interrupted runs require review. | Exact-head Windows journey `47031440365` on `06eb634` passed the synthetic recurring schedule lifecycle. In-flight task replay after crash can repeat partial side effects. Pause/delete do not cancel already-claimed work. |
| P1-08 | Guardian simulation | Read-only Workflow and Workforce simulations report validated dependency stages, current provider/model/mode, declared specialist scopes, approval conditions, possible workspace writes, external transfer limits and unavailable integrations. No provider, approval, persistence, tool or external callback runs. | Focused tests assert authenticated routes and zero execution side effects. Token/cost are not estimated without requests. Exact packaged journey pending; static analysis does not predict model tool choices or external outcomes. |
| P1-09 | Workforce learning dashboard | Bounded, authenticated role-level and saved-agent/exact-revision outcomes from actual delegated task records, ratings and provider-reported usage appear in Workforce. Unchanged saved-team runs only; unsaved runs remain role aggregates. | Store/service/API/frontend and synthetic package journey added. Exact-head packaged validation pending. Prompts/results/feedback/task IDs remain excluded. Runtime learning data is not project/workspace isolated; outcomes are observational and cannot establish that a configuration caused better performance. |
| P2-08 | Idle runtime resource use | Task worker uses event-driven waiting bounded by next schedule/30-second clock horizon, with wake on local queue lifecycle updates | Polling frequency reduced by design; process-tree CPU and RAM benchmark still required. External cross-process schedule changes may wait up to 30 seconds. |

## P2–P4 — deferred expansion

Continue independent P2–P4 work while release blockers remain open. Browser/computer execution remains disabled until OS-enforced isolation passes; advanced voice and creative providers remain optional and capability-gated. Prioritise end-to-end features that do not depend on those blocked capabilities.

### 2026-12-03 — Brain search record navigation

Universal Search now opens the exact saved-memory value and task detail for a selected result rather than landing on a general page. Reads use authenticated local commands, fetch only the selected record and make no provider request. Focused API and frontend tests pass. Exact-head packaged click-through is pending.

### 2026-12-03 — Temporary chat

Added an opt-in temporary Chat session within the existing Chat module. Bounded process-memory transcript storage expires after 30 minutes idle and clears on explicit end or runtime shutdown. SQLite retains task status, provider usage and bounded audit metadata, not transcript messages or prompts. Provider failure/health records retain only a generic temporary-chat error instead of raw provider diagnostics. Provider disclosure and the fact that approved local tools can still change the workspace are visible. Specialist delegation is unavailable in this mode to prevent prompt persistence in child job records. API/runtime regression tests pass; the Windows packaged control journey is pending. This does not guarantee provider-side deletion or secure erasure from OS memory facilities.

### 2026-12-03 — Council answer ordering and score honesty

Removed a text-length/diversity heuristic that had been presented as a Council score and used to select the synthesized answer. Candidates now remain in configured model order, and the answer is selected from the first successful configured candidate; the UI explicitly states that OMNI-X computes no confidence or quality score.

### 2026-12-03 — bounded Council source research

Council Research now accepts explicitly selected excerpts from the existing approval-gated pinned HTTPS Browser fetch path. It shows source URLs, excerpt hashes, and whether returned citation labels map to the selected sources. This is provenance and label matching, not verification that a cited source supports a claim; no confidence score is inferred. Source excerpts are bounded and held in process memory for 30 minutes, and provider transfer is disclosed. Research remains FREE-only. Temporary Council transcripts now follow the existing in-memory session store; generic task, usage and audit metadata remain durable. Full isolated Python regression passes (`591 passed, 49 skipped`), Rust `18/18`, and frontend build passes. Exact-head hosted CI/Security/package validation is pending. Next: add comparative evidence and contradiction presentation without representing label matching as a fact-check.

### 2026-12-03 — natural-language workflow drafts

The existing Workflows page now turns up to 12 user-authored instruction lines into editable sequential agent steps. Drafting is deterministic and local: it sends no provider request, saves nothing and starts no workflow. Users can inspect instructions, simulate policy/permissions and save explicitly; the UI warns that step output is not implicitly passed to later agent steps. API and service tests check authentication, bounds, plan ordering and no persistence/execution. Packaged desktop journey is added; exact-head hosted validation is pending.

### 2026-12-03 — safe Brain Markdown preview

The existing Brain editor now switches between source editing and a formatted preview for a small Markdown subset. React renders all source as text; raw HTML, script-like text and remote resources are not interpreted or fetched. Preview reflects unsaved editor content, and only the existing explicit Save action persists. A packaged regression checks formatting, inert script-like text and exact source round-trip; hosted acceptance is pending.

### 2026-12-03 — reusable chat prompts

Chat now offers explicit save, load and delete for named prompt drafts using bounded device-local WebView storage. Loading fills the composer only; packaged coverage checks that conversation history does not change. This is separate from Brain memory and never injects prompts into future chats automatically. No schema, network or dependency change.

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

## 2026-12-03 — Workforce version history

IMP-035 adds integrity-checked, capped Workforce configuration history with explicit comparison and confirmed rollback as a new revision. This advances the governed improvement lifecycle (observe, review, version, roll back) without self-modification. The additive migration writes a verified pre-change SQLite backup, backfills current teams and retains at most 50 snapshots per team; team deletion cascades. Local tests cover migration, retention, CAS restore, tampering and authenticated API. Exact packaged acceptance is pending. Open: stable agent identity, project/workspace partitioning, isolated proposal regression/evaluation and measured quality or token efficiency improvements. Snapshots retain local user-authored instructions and shared context until pruned or deleted.

Workforce learning now includes provider-reported token totals and averages where a provider actually returned non-zero usage, on the existing bounded, role-level dashboard. Missing provider usage is excluded; these metrics are not cost, are not complexity-normalised and do not prove quality. Synthetic Store/API regressions verify aggregation and privacy; hosted/package validation remains pending. No new schema or dependency.

Approved learning proposals can now be staged into an explicitly selected same-role Workforce draft. The saved team changes only after the owner reviews the exact prompt and confirms normal CAS-protected save; version history makes the previous configuration restorable. Specialist model, tools and permissions stay unchanged; no inference, task run or automatic mutation occurs. The exact packaged journey is pending. This is a human-governed learning step, not autonomous self-improvement or stable agent identity.

Approved manual instruction updates now retain a direct proposal ID in their Workforce version history. Approval state, exact proposal text and target role are rechecked within the same SQLite transaction as the CAS-protected revision write. This gives the learning dashboard an auditable link without allowing automated self-modification. Migration and exact packaged validation remain underway.

Brain now exposes folder-derived project navigation over the existing Markdown vault (`projects/<name>/...`), keeping conversations/notes organised without a standalone Projects module or new schema. The packaged fixture exercises a synthetic project folder. Workspace and project access-control boundaries remain a separate unfinished roadmap item; folder filtering is not a security boundary.

Brain Universal Search now combines local keyword matches across conversations/messages, tasks, saved memories, Workforce teams and specialist roles, workflows and current Markdown vault notes. Search previews stay local, are bounded and redact common credential markers; the authenticated endpoint sends no inference request. Existing vault path checks are reused for note reads. This does not index arbitrary PDF/Office attachments or create project/workspace isolation; the new packaged journey and full test suite remain required before acceptance.

Chat's existing Recent sidebar now supports pin/unpin and a separate Pinned group. Only up to 200 session IDs are stored locally in the WebView; no chat contents are copied into browser storage. The IDs are convenience references, not a security boundary or cloud sync. Exact packaged interaction validation is pending.

The Chat header now offers a confirmed local branch that creates a separate conversation from a bounded user/assistant transcript, excluding old system instructions and errors. AgentRuntime reinserts the current system policy before the next inference; branching itself incurs no model request. Branch lineage graph and conversation deletion remain unfinished; packaged validation is pending.

Voice-to-Brain increment (2026-12-03): the Voice page can create a new local Brain note from the current transcript. It asks for confirmation, uses the vault create-without-overwrite path, labels transcript material untrusted/unverified and clears the in-memory Voice copy after success. Packaged UI validation is pending.

Council evidence-check prompt (2026-12-03): an optional review prompt now asks for claim-level supported/contradicted/not-established distinctions from selected, approved excerpts, explicit conflict notes and uncertainty. It switches to source-gated Research mode but makes no provider request until the user presses Run Council. Citation-label matching remains only a source map; OMNI-X does not certify factual support or model confidence. Packaged journey validates the draft instructions and disabled source gate with no task started.

Brain import and project navigation increment (2026-12-03): the existing folder-derived project filter is now searchable, and the existing selective-import area accepts a single reviewed Markdown/Obsidian file. Import is previewed, source-hash bound, create-only, provenance labelled and marked untrusted; it remains local and starts no task. This adds a practical path for selective migration beyond ChatGPT export without introducing a separate Projects or migration module. Packaged acceptance remains pending. Follow-up priorities: extend selective import with user-selected provider export formats only after schema/security review; add project-scoped knowledge access only alongside enforceable data boundaries; never imply folder filtering is isolation.

Hands clipboard increment (2026-12-03): a user-triggered local clipboard preview can be reviewed and staged as an unsent, untrusted Chat draft. The user must still press Send under the existing provider disclosure and spending gate. Nothing is posted to the backend or persisted by this handoff. The packaged test checks exact preview/draft content and no task started. Global shortcut/overlay, screen awareness and direct desktop control remain unsatisfied; they require separate permission, privacy and isolation work.

### 2026-12-03 — personal writing-style learning

Extended the existing local writing-sample analysis beyond sentence length. It derives a small, allowlisted profile for sentence length, prose/list formatting, first-person voice and contractions. The user reviews or edits each trait; the source sample is cleared and never stored, logged or transmitted. The saved profile stays in the local WebView preferences, and provider transfer is separately off by default. When enabled, only those bounded traits accompany Chat requests as ephemeral presentation guidance; the backend and Tauri boundary reject extra instruction fields, and Runtime never stores the guidance in the transcript. This improves Brain/profile learning and communication personalisation without an external model call, additional module, dependency or database schema. Local API/runtime tests and frontend build/typecheck pass; the new packaged Settings journey is pending. Trait preferences can still be identifying and follow selected provider retention when explicitly enabled. Further work: validate actual packaged UI and add user-reported outcome evaluation without representing style adherence as a quality score.

### Voice meeting actions

The Voice transcript editor locally surfaces only explicit `Action:` lines or bullets under an `Actions:` heading. A reviewed action can be placed into the existing Task Queue as an editable unsent draft after confirmation. It is labelled untrusted and must still be reviewed and explicitly queued. This reuses Voice and Task Queue rather than adding a module or inferred commitments. Hosted Windows acceptance is pending. Automated schedules, microphone consent, Brain selection and task execution continue to use their existing gates.

### Configurable temporary-chat retention

The existing temporary-chat control now allows an explicit 5/15/30/60-minute inactivity window, defaulting to 30. The authenticated API and Rust IPC enforce the same exact allowlist; the in-memory store retains per-session expiry and refreshes only that session's timer. The disclosure renders the selected duration. Tests validate duration selection, bounds and no durable transcript storage. Hosted packaged acceptance pending. This is an inactivity timer, not secure erasure, and provider retention remains external.

## Goal Mode increment — 2026-12-04

Persistent goals now run bounded, criterion-derived milestones through the existing TaskService. Each milestone requires owner review and evidence before the next is queued; request and estimated-token allowances are shared for the goal, priorities are respected, and active queued work recovers without duplicate jobs after restart. Pause/resume/cancel and bounded retry are implemented. Paid inference remains separately default-off and requires both the goal choice and current runtime policy. This is not autonomous planning: AI decomposition, dependencies, specialist delegation, adaptive replanning, independent verification and unattended continuation remain open. Exact packaged UI, current-head hosted CI/security and Windows validation are pending.

Goal progress visibility increment — lifecycle events for draft changes, queueing, task outcomes, retries, pause/resume/cancel and owner evidence acceptance now appear in each goal's bounded history. Events reuse the existing task ledger and omit the goal prompt, result and evidence text. Exact packaged acceptance is pending.
