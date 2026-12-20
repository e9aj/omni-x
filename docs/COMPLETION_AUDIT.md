# OMNI-X completion audit

Checkpoint `ae22fcc`, 19 December 2026. This is a source and test evidence review. The classifications apply to the whole requirement, including its stated acceptance conditions. Local fixture tests do not establish packaged acceptance, live provider eligibility, legal compliance or production isolation. The historical audit in RELEASE_READINESS.md remains useful for its original date.

| Requirement | Classification | Evidence and remaining work |
|---|---|---|
| P0-01 | Partially implemented | [Lifecycle tests](../desktop/src-tauri/src/main.rs) cover owned children and recovery. Current strict packaged smoke still fails. |
| P0-02 | Implemented but unverified | [TaskService](../src/omnix/task_service.py) owns execution and recovery. [Goal tests](../tests/test_goals.py) cover local state. Current packaged restart acceptance remains open. |
| P0-03 | Blocked | [Streaming fixture](../tests/test_fixture_stream_provider.py) passes locally. Live provider eligibility and authorisation are required. |
| P0-04 | Partially implemented | [Windows journey](../scripts/windows_ui_brain_journey.ps1) exercises installed controls. Exact 2879c57 Windows Desktop failed smoke and actual LPAC workers. Later corrections need hosted proof. |
| P0-05 | Blocked | [Worker launcher](../src/omnix/windows_lpac_worker.py) and [tests](../tests/test_windows_lpac_worker.py) verify policy checks locally. Actual packaged workers fail Python loading; all four boundaries need independent proof. |
| P0-06 | Blocked | [Startup measurements](../scripts/measure_windows_process_cold_startup.ps1) distinguish fresh profiles from reused profiles. Exact 2879c57 recorded 658/783/656 ms and 608/610/613 ms respectively. OS-cold three-second target remains unproved. |
| P1-01 | Implemented but unverified | [Desktop UI](../desktop/src/App.tsx) preserves monochrome navigation and canonical logo. Historical visual checks exist; current complete accessibility and packaged review remain open. |
| P1-02 | Partially implemented | [Brain search tests](../tests/test_current_brain_search.py) and [graph tests](../tests/test_brain_graph_api.py) cover local notes and search. Full packaged persistence and recovery remain open. |
| P1-03 | Partially implemented | [Workflow tests](../tests/test_workflow.py) cover persistent execution. Full current packaged create, simulate, run and recover journey remains open. |
| P1-04 | Partially implemented | [Skill draft tests](../tests/test_skill_draft.py) cover reviewed disabled drafts. External activation and isolated execution remain constrained. |
| P1-05 | Partially implemented | [Voice tests](../tests/test_voice.py) cover local capabilities. Microphone and speech recognition require supported hardware and explicit approvals. |
| P1-06 | Partially implemented | [Governor tests](../tests/test_governor.py) cover deterministic request-local deduplication. Live provider token comparisons remain unauthorised and unverified. |
| P1-07 | Partially implemented | [Goal tests](../tests/test_goals.py) and [schedule tests](../tests/test_cron_search.py) cover bounded scheduling and recovery. Complete packaged autonomous restart acceptance remains open. |
| P1-08 | Implemented but unverified | [Workflow preview tests](../tests/test_workflow_preview.py) verify read-only simulation. Current packaged acceptance is outstanding. |
| P1-09 | Partially implemented | [Matched outcome tests](../tests/test_workforce_matched_comparison.py) and [monitor tests](../tests/test_workforce_applied_monitor.py) cover governed comparison. Observational outcomes cannot prove causation; packaged review remains open. |
| P1-10 | Partially implemented | [Guardian tests](../tests/test_security_assessments.py) and [timeline tests](../tests/test_guardian_assessment_timeline.py) cover bounded local review and reporting. Isolated scanner execution remains disabled. |
| P2-08 | Partially implemented | [Schedule search benchmark](../scripts/benchmark_cron_search.py) measures calendar search. Full idle process-tree CPU and memory measurements remain outstanding. |
| PRODUCT-01 Screen Awareness | Partially implemented | [Screen comparison](../desktop/src/screen-text-comparison.ts) supports reviewed local text; [redaction tests](../desktop/src/screen-selective-redaction.test.mjs) cover selection. Packaged capture and privacy acceptance remain open. |
| PRODUCT-02 Browser and computer control | Blocked | [Local browser tests](../tests/test_native_browser.py) cover read-only inspection. Interactive execution stays disabled pending isolation proof. |
| PRODUCT-03 AI Migration | Partially implemented | [Migration tests](../tests/test_conversation_migration.py) and [duplicate tests](../tests/test_migration_duplicates.py) cover selective local import. Other formats and packaged acceptance remain open. |
| PRODUCT-04 Brain | Partially implemented | [Graph tests](../tests/test_brain_graph_api.py) cover local knowledge. Current packaged persistence and complete recovery require validation. |
| PRODUCT-05 Universal search | Implemented but unverified | [Search tests](../tests/test_universal_search.py) cover bounded local search. Current packaged navigation remains unverified. |
| PRODUCT-06 Interactive artefacts | Partially implemented | [Studio](../desktop/src/StudioView.tsx) supports reviewed local Markdown and decision matrix import/export. [Matrix import tests](../desktop/src/studio-matrix-import.test.mjs) cover exact snapshot validation. Packaged acceptance and executable artefacts remain open. |
| PRODUCT-07 Extension Hub | Partially implemented | [Skill draft tests](../tests/test_skill_draft.py) cover reviewed local instructions. Full package lifecycle and isolated extension execution remain open. |
| PRODUCT-08 Studio | Partially implemented | [Studio view](../desktop/src/StudioView.tsx) supports local text and decision drafts. Advanced media creation and packaged acceptance remain incomplete. |
| PRODUCT-09 Voice and meetings | Partially implemented | [Voice tests](../tests/test_voice.py) and [meeting review](../desktop/src/MeetingMinutesReview.tsx) cover local workflows. Capture and device-dependent recognition remain unverified. |
| PRODUCT-10 Simulation | Implemented but unverified | [Preview tests](../tests/test_workflow_preview.py) cover non-executing workflow simulation. Current packaged journey remains open. |
| PRODUCT-11 Natural-language workflows | Partially implemented | [Workflow text tests](../tests/test_workflow_text.py) cover bounded draft creation. Full autonomous synthesis and current packaged acceptance remain open. |
| PRODUCT-12 Proactive assistance | Partially implemented | [TaskService](../src/omnix/task_service.py) supports explicit schedules. Consented event-triggered suggestions need further work. |
| PRODUCT-13 External federation | Partially implemented | [Federation tests](../tests/test_federation_probe.py) cover bounded discovery. Live interoperability and external runtime enforcement remain unverified. |
| PRODUCT-14 Provider connectivity | Partially implemented | [Provider tests](../tests/test_provider.py) cover local policy. Live eligibility, pricing and model capabilities remain unverified. |
| PRODUCT-15 Workspace configurations | Partially implemented | [Profile import](../desktop/src/workspace-profile-import.ts) supports reviewed portable preferences. Full current packaged acceptance remains open. |
| PRODUCT-16 Offline functionality | Partially implemented | [Brain tests](../tests/test_brain_graph_api.py) cover local data. Complete offline reconciliation remains unverified. |
| PRODUCT-17 Portable encrypted backups | Partially implemented | [Backup tests](../tests/test_portable_backup.py) cover encrypted staging. Full live cutover and packaged recovery remain open. |
| PRODUCT-18 Secure updates | Partially implemented | [Update review](../desktop/src/SecureUpdateReview.tsx) supports local review. Signed release and installation/rollback acceptance remain unverified. |
| PRODUCT-19 Hierarchical instructions | Partially implemented | [Scope implementation](../src/omnix/custom_instructions.py) and [tests](../tests/test_custom_instructions.py) cover six explicit versioned scopes, review, restore and unsent Chat staging. Automatic runtime composition remains deferred pending policy design and packaged acceptance. |
| PRODUCT-20 Diagnostics and onboarding | Partially implemented | [Diagnostics tests](../tests/test_diagnostics.py) cover bounded local exports. Complete first-run acceptance remains open. |
| INTEL-01 Self-improvement | Partially implemented | [Applied monitoring tests](../tests/test_workforce_applied_monitor.py) cover reviewed revisions and observational comparisons. Packaged approval and rollback remain unverified. |
| INTEL-02 Autonomous Goal Mode | Partially implemented | [Goal tests](../tests/test_goals.py) and [dependency tests](../tests/test_goal_dependencies.py) cover bounded continuation. Current packaged restart and recovery remain open. |
| INTEL-03 Persistent message queue | Partially implemented | [Queue tests](../tests/test_session_queue.py) and [round-trip tests](../tests/test_queued_chat_roundtrip.py) cover recovery and fresh checks. Reviewed attachment support is limited to one to three saved Brain notes; other files and packaged acceptance remain open. |
| INTEL-04 Nemotron 3 Ultra | Partially implemented | [Provider tests](../tests/test_provider.py) cover routing policy. Hosted pricing and actual inference are unverified; unknown-cost routes remain blocked. |
| INTEL-05 Token and resource optimisation | Partially implemented | [Governor tests](../tests/test_governor.py) and [cron benchmark](../scripts/benchmark_cron_search.py) cover deterministic local improvements. Live token savings and OS-cold startup remain unmeasured. |

No release is approved. Require exact-head CI, Security and strict packaged Windows results, actual worker boundary proof, and owner review of remaining high risks.

### 19 December 2026 - follow-up evidence

INTEL-01 remains partially implemented. Matched post-rollback comparisons now use verified saved lineage and recorded route/tool/model cohorts. INTEL-02 remains partially implemented. A changed manual result can be re-reviewed against the exact settled goal-owned task without resuming. PRODUCT-01 adds temporary text-change recovery. PRODUCT-03 adds bounded selection-plan recovery without saved conversation content or review receipts. PRODUCT-07 adds retained local skill revision lineage and disabled-draft staging. Focused tests passed; current packaged journeys remain unverified.

P0-05 remains blocked for production isolation. P0-06 remains unproved for OS-cold input. The same-checkout asset comparison reduced initial JS/CSS by 7,237 bytes; it does not measure WebView creation. Exact fc58ddd Windows Desktop failed while CI and Security passed. Its fresh-profile input samples were 980, 1,175 and 933 ms and reused-profile samples were 1,034, 927 and 938 ms. OS caches were uncontrolled. Strict smoke failed matrix score readback and the separate WebView control could not establish its exact window. The focus correction awaits packaged validation.

### 19 December 2026 - protected runtime and governed journeys

The classifications above remain open. [Protected staging](../src/omnix/windows_lpac_worker.py) now gates both product worker launchers. [Actual worker checks](../scripts/check_packaged_lpac_immutable.py) still require hosted proof of every boundary. P0-05 remains Blocked. [Shared input observation](../scripts/windows_accessible_input.ps1) and [asset measurements](../desktop/scripts/measure-startup-assets.mjs) improve measurement and initial assets. P0-06 remains Blocked for OS-cold performance.

[Matched evidence review](../src/omnix/workforce_matched_review.py), [Goal dependency review](../src/omnix/goal_dependency_add.py), [migration difference review](../desktop/src/migration-recovery-differences.ts) and [Guardian decision review](../desktop/src/SecurityRiskReview.tsx) extend local governed journeys. INTEL-01, INTEL-02 and the related product requirements remain Partially implemented pending packaged acceptance. No release is approved.

### 19 December 2026 - implementation checkpoint

P1-03 and P1-07 remain partially implemented despite additional workflow drafting and Goal prerequisite recovery coverage. PRODUCT-01 remains partially implemented with opt-in temporary edit history. Model selection remains subject to provider eligibility and packaged acceptance. P0-05 and P0-06 remain blocked pending actual packaged isolation and comparable operating-system-cold evidence. No release readiness claim is made.

### 19 December 2026 - isolation and review checkpoint

P0-05 remains blocked. The native access fixture passed at de99091, while both packaged workers failed bootstrap. The redacted File I/O trace did not identify the missing dependency. P0-06 remains blocked pending an explanation of the hidden WebView outlier and comparable OS-cold evidence. PRODUCT-09 and P1-10 remain partially implemented with local review and recovery tests. Packaged acceptance is still outstanding.

### 20 December 2026 - further local evidence

P0-05 remains Blocked. [Hosted worker comparison](https://github.com/e9aj/omni-x/actions/runs/50561733950) passed the native access fixture and host controls, but actual protected workers failed. [Boot category reporting](../scripts/check_lpac_experimental_core.py) is diagnostic only. P0-06 remains Blocked for OS-cold performance. The same run measured product/control fresh-profile input medians of 741/590 ms and warm medians of 624/575 ms under uncontrolled OS caches.

INTEL-02 remains Partially implemented. [Short automatic result checks](../tests/test_goal_short_automatic_result.py) and [task inspection](../tests/test_goal_recovery_inspection.py) have local evidence. INTEL-01 remains Partially implemented with [historical decision review](../tests/test_workforce_monitor_decision.py). PRODUCT-01 and PRODUCT-03 remain Partially implemented with [Screen recovery](../desktop/src/screen-note-recovery.ts) and [redacted migration recovery](../desktop/src/migration-redacted-recovery.ts). Local checks do not establish packaged acceptance.

Exact d5c6c10 passed 1,787 Python tests with 47 skipped. Current hosted validation and full packaged user journeys remain outstanding. No requirement is marked complete solely from these local results.

### 20 December 2026 - additional evidence

INTEL-03 and PRODUCT-19 remain partially implemented. [Reviewed next-message preferences](../desktop/src/ChatInstructionReview.tsx) are opt-in, revision-bound and excluded from queued and Goal requests. PRODUCT-12 remains partially implemented with [consented rejected-milestone suggestions](../src/omnix/proactive_assistance.py). PRODUCT-20 remains partially implemented with [local connection recovery guidance](../desktop/src/OfflineRecoveryReview.tsx).

INTEL-05 remains partially implemented. The [exact length cache benchmark](../scripts/benchmark_governor_length_cache.py) uses synthetic offline input and preserves the existing accounting result. Exact db05944 passed 1,810 Python tests with 47 skipped. Rust tests passed 31 with one ignored and Clippy passed. Exact 6d01e32 passed the local Bandit medium/high check with an existing nosec warning.

P0-05 remains Blocked. [Hosted run 50563541175](https://github.com/e9aj/omni-x/actions/runs/50563541175) failed actual worker boot and strict packaged smoke. A disposable comparison reached Python importer bootstrap. P0-06 remains Blocked for OS-cold performance. That run recorded an 8,159 ms process-cold input sample and a 6,897 ms builder return, with 78 ms desktop process CPU during the build. Three fresh-profile samples were 1,008, 1,195 and 1,036 ms. OS caches were uncontrolled. No release is approved.

### 20 December 2026 - exact checkpoint follow-up

P0-05 remains Blocked. [Hosted run 50566029454](https://github.com/e9aj/omni-x/actions/runs/50566029454) identified `_socket` access denied after a disposable source-built Python reached import bootstrap. The native fixture passed and the original runtime still failed. This does not establish production isolation. P0-06 remains Blocked for OS-cold performance. A paired local benchmark measured workflow import deferral from 231.483 to 224.721 ms median total startup over ten synthetic fresh processes per variant. OS caches were uncontrolled.

INTEL-03 remains partially implemented with [reviewed encrypted text attachments](../src/omnix/queued_text_files.py). INTEL-02 remains partially implemented with [undispatched reservation recovery](../tests/test_goal_undispatched_pause.py). PRODUCT-01, PRODUCT-07 and P1-10 remain partially implemented with reviewed comparison handoffs, selective skill imports and Guardian worklist drafts. Exact 0d72117 passed 1,832 Python tests with 47 skipped. Packaged acceptance remains open.

### 20 December 2026 — product and validation follow-up

P0-04 remains Partially implemented. [Windows run 50573864632](https://github.com/e9aj/omni-x/actions/runs/50573864632) failed responsive smoke and protected workers. The responsive evidence showed a 140 px Conversation offset in a 1,680 px UI Automation root after an earlier sidebar-changing journey. Source and recorded journey state point to a collapsed sidebar after the earlier profile journey failed. The ordering correction awaits hosted validation.

P0-05 and P0-06 remain Blocked. The native LPAC fixture passed, while actual protected workers failed. Fresh-profile timing is not OS-cold evidence. The [startup shell](../desktop/src/startup-frame.ts) avoids rendering hidden controls before the first frame, and its synthetic render test does not measure WebView latency.

P1-07, P1-09, P1-10, PRODUCT-01, PRODUCT-08 and PRODUCT-09 remain Partially implemented. Recent local journeys cover [Goal dispatch](../src/omnix/goal_dispatch_window.py), [Workforce review](../src/omnix/workforce_restored_monitor.py), [Guardian retests](../src/omnix/guardian_retest.py), [Screen recovery](../desktop/src/screen-recovered-merge.ts), [Studio thresholds](../desktop/src/StudioView.tsx) and [meeting actions](../desktop/src/MeetingActionRegister.tsx). Packaged acceptance remains outstanding.

### 20 December 2026 — isolation and product follow-up

[Windows run 50575141851](https://github.com/e9aj/omni-x/actions/runs/50575141851) failed actual protected workers despite passing the native fixture. The source-built Python/socket comparison did not establish isolation. [Run 50575701493](https://github.com/e9aj/omni-x/actions/runs/50575701493) identified `_ctypes` loader execution as the next failure after the disposable bootstrap changes. A fixed-image hosted comparison now distinguishes core loading from `_ctypes` loading. It remains diagnostic only.

Local changes extend paged visible-message migration, metadata-only backup-plan recovery, saved Screen PNG inspection and Council routing evidence. Smart fallback no longer guesses model IDs at other providers. The protected worker resolves Windows system directories through native APIs. Exact packaged acceptance and OS-cold startup remain unverified. Restricted execution stays disabled.

### 20 December 2026 - evidence supplement

P0-05 remains Blocked. [The f7212b9 Windows run](https://github.com/e9aj/omni-x/actions/runs/50598587468) failed original-runtime protected worker boot. Source-built narrow candidate valid/forged-parent protocols, native access, product rejection checks and bundle identity passed, but instrumented boundary proof did not complete. Signed inventory validation is implemented locally with synthetic tests and no provisioned production key.

P0-06 remains Blocked for OS-cold input. [The asset measurement](../desktop/scripts/measure-startup-recovery-split.mjs) confirms deferred conversation recovery and 1,212 fewer initial gzip-9 JavaScript bytes across clean cf8da6a and dcf3f17 builds. This does not measure WebView or accessible input.

INTEL-01 remains Partially implemented with [historical reconsideration](../src/omnix/workforce_reconsideration_inbox.py). INTEL-03 remains Partially implemented with [protected text reconciliation](../src/omnix/queued_send_reconciliation.py). PRODUCT-03 and PRODUCT-06 remain Partially implemented with deferred local recovery and Studio checkpoints. Current packaged acceptance remains outstanding.
