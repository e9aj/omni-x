# OMNI-X Windows owner testing checklist

This is a controlled development checklist, not approval to publish or bypass Windows protections. There is no current owner-test candidate. Use only an exact-head Windows Desktop run that passes its full packaged acceptance journey.

## Identify the candidate

- [ ] Record branch `codex/critical-overhaul`, full source SHA, Windows Desktop run ID, installer EXE SHA-256 and byte size. Verify the downloaded EXE against the run evidence.
- [ ] Record Authenticode status. An unsigned development installer is not a signed release.
- [ ] Confirm exact-source CI and Security jobs passed. A green installer build alone is insufficient.
- [ ] Make a recoverable copy of the existing OMNI-X data directory before testing installation, upgrade or restore. Keep that copy outside the installer directory.

## Installed Windows lifecycle

- [ ] Install and launch on an authorised Windows 11 test device without disabling SmartScreen or antivirus. Check the original OMNI-X logo and monochrome shell.
- [ ] Run ten cold/warm launch-close cycles. Record backend health, first WebView frame, enabled accessible Chat input, shutdown time, idle CPU/RAM and the complete owned process tree. Inspect for freezes and orphan processes.
- [ ] Force-close a disposable test session, reopen, and confirm recovery does not silently replay an uncertain provider request or queued message.
- [ ] Check clean uninstall and reinstall without deleting the backed-up user data. Test upgrade only with an explicitly identified prior development build.

## Product journeys using synthetic local data

- [ ] Save a Brain note, require exact authenticated readback, close and reopen, then verify the same text and version history. Check Markdown preview and Universal Search exact-result navigation.
- [ ] Inspect a ChatGPT export, select one conversation, verify the local-only disclosure and absence of any note before confirmation, then import and open the attributed note. Do not use a real private export for acceptance.
- [ ] Save, apply, export and import a portable workspace profile. Reopen and verify exact appearance, reasoning, selected team/workflow/Brain context, and the warning before replacing unsaved Brain edits.
- [ ] Exercise Goal Mode plan, bounded budget, native Workforce delegation, milestone evidence review, pause/cancel and restart recovery. No failed or uncertain external action may be replayed silently.
- [ ] Exercise the saved-chat FIFO queue, changed-item rejection, Strict Free continuation, interruption quarantine and explicit retry review. Check current provider and permission policy for each send.
- [ ] In Settings → Diagnostics, refresh and download the JSON. Check that it contains only version, capture time, database quick-check state and four operational counts; no prompt, result, token, path, account or raw log may appear.
- [ ] Navigate every sidebar route and Settings tab at 1680×945 and 1366×768. Verify keyboard focus, screen-reader names, responsive scroll, reduced motion, error/loading states and functional actions. Preserve the canonical logo and monochrome design.

## Security boundaries and release decision

- [ ] Confirm Windows command, arbitrary browser/computer execution, stdio MCP and external scanner execution remain disabled while filesystem, network, process and credential isolation lack adversarial packaged proof.
- [ ] Run only synthetic/local security fixtures. Live provider, external target, account, spending and remote delegation checks need separate exact-scope authorisation.
- [ ] Stop and report any failed privacy, persistence, ownership, isolation, startup or shutdown assertion with the exact source SHA and reproducible steps. Do not mark a partially completed journey as passed.
- [ ] Keep public release, production deployment, monetisation and signing claims blocked until the release-readiness gates and owner decisions are complete.

## Hosted foreground limitation at exact `8c95711`

The installer passed Brain Save, selective conversation import, profile import/export and Markdown source import on the hosted runner. Later navigation failed because Windows `SearchHost` kept foreground. The runner cannot prove the remaining keyboard/pointer journeys in that state. On an authorised interactive Windows test device, use only synthetic local data and record the exact source SHA, installer hash, app HWND/process, foreground owner and each control's actual readback. Continue from the imported Markdown note through Chat/Brain navigation, a second note, Goal Mode, queue, Guardian, Diagnostics and every sidebar route. This supplementary device evidence must not be described as a green hosted Windows workflow or a release waiver. The hosted run also measured 34,556 ms cold accessible input; repeat cold and warm timings on the owner device without changing WebView2 or Windows security settings, and report the hardware and WebView2 version.

## Additional checks for the next verified candidate

- [ ] Confirm the exact installer uses the unchanged signed Python runtime. Record the package signature and source SHA-256 evidence.
- [ ] Record the three paired fresh-profile and same-profile startup samples. Keep OS-cold conditions separate and retain every sample.
- [ ] Verify actual packaged provider and Guardian protocol checks and independent filesystem, network, process and credential denials before enabling restricted execution.
- [ ] Exercise the reviewed Goal dependency, Workforce outcome, Guardian remediation, Screen excerpt, Migration saved-note and meeting reconciliation journeys using synthetic local data.
- [ ] Keep the candidate blocked if any exact-head CI, Security or Windows acceptance gate fails or remains incomplete. The experimental runtime is not a release candidate.

### Next candidate checks

- [ ] Record actual packaged provider and Guardian LPAC results, including bounded manifest comparison categories. Require independent filesystem, network, process and credential denials before enabling restricted execution.
- [ ] Record all three fresh-profile and warm startup pairs, including failed or slow samples. A fresh profile does not establish an OS-cold start.
- [ ] Review paused Goal milestone archive/restore, configured content-only verification, Guardian scope coverage and viewed-page Markdown selection using synthetic local data.
- [ ] Require exact-head CI, Security and packaged Windows acceptance. Preserve strict foreground ownership and record any remaining failure.

### Current candidate checks

- [ ] Verify actual packaged provider and Guardian isolation against synthetic filesystem, network, process and credential cases.
- [ ] Capture comparable OS-cold and warm accessible-input measurements and retain slow or failed samples.
- [ ] Review the Guardian timeline, exact migration duplicate check, applied-agent outcome monitoring and paused Goal dependency review with synthetic data.
- [ ] Require successful exact-head CI, Security and complete strict Windows Desktop acceptance before considering release.

### Current governed journey checks

- [ ] Import and export a synthetic Studio matrix and a Markdown draft. Confirm changed previews cannot be exported without another review.
- [ ] Review and restore scoped instructions, then confirm staging only changes the unsent Chat draft.
- [ ] Queue up to three saved Brain notes, change one before dispatch, and verify the stale reference is rejected.
- [ ] Review an unpaid paused Goal allowance increase and resume separately. Check that paid and tool permissions remain unchanged.
- [ ] Stage Guardian finding metadata into the unsent task editor and confirm no target is contacted.
- [ ] Record actual-worker isolation and comparable cold/warm measurements. Keep restricted execution disabled until all boundaries pass.

### Current acceptance additions

- [ ] Review a changed manual Goal result and confirm prior evidence remains in history without resuming the goal.
- [ ] Compare Workforce outcomes after rollback and check unavailable or insufficient samples remain labelled.
- [ ] Review retained skill revisions and stage a separate disabled draft.
- [ ] Save a migration selection plan, reopen the exact export and confirm all review marks require renewal.
- [ ] Undo and redo screenshot text changes, clear history and verify the image and saved copies remain unchanged.
- [ ] Run strict packaged acceptance and actual-worker isolation checks on the exact head. Keep restricted execution disabled until all boundaries pass.

### Current owner checks

- [ ] Review matched Workforce observations and excluded samples before any approval or rollback.
- [ ] Add a Goal prerequisite while paused. Confirm the exact checkpoint and verify no task starts during review.
- [ ] Compare a recovered migration note with its original export and inspect paged differences without overwriting either copy.
- [ ] Review a Guardian risk decision and its exact finding, rationale and expiry before confirming.
- [ ] Require exact-head packaged Windows acceptance, actual worker filesystem/network/process/credential tests, and comparable fresh/reused-profile timing. Keep restricted execution off until all boundaries pass.

### 19 December 2026 - next packaged checks

- Compare two saved Guardian assessments and verify missing scope is distinct from zero activity.
- Reopen a Studio checklist from Brain, change the source before confirmation and verify replacement is refused.
- Review an interrupted Goal without dispatching it, then check a changed checkpoint cannot queue stale work.
- Verify imported skill revision staging and AI Migration skipped-row explanations.
- Recheck strict packaged input, Brain and profile journeys, shutdown and restart. Record fresh/reused profile timings and actual worker isolation results. Restricted execution remains off until every boundary passes.

### 19 December 2026 - additional checks

- Review a failed Goal milestone and its proposed prerequisite before retrying. Confirm earlier attempts remain visible.
- Draft a local text workflow, review its operations and dependencies, then simulate before execution.
- Enable temporary Screen edit history, undo and redo a grouped edit, then clear the image and confirm history is gone.
- Review model selection with existing local probe evidence. Confirm Strict Free and tool restrictions remain enforced.

### 19 December 2026 - model and Guardian review

- Inspect saved model probe evidence in Models. Refreshing the catalogue must not start inference.
- Record a failed Guardian retest and confirm a previous passing note cannot close the finding. Review a fresh passing retest before closure.
- Reopen a saved meeting action register and review each item against the current transcript.

### 20 December 2026 - next candidate checks

- [ ] Record the exact source SHA and matching CI, Security and Windows Desktop results. The latest local checks do not clear the packaged gate.
- [ ] Repeat synthetic Brain Save, selective import, profile import/export, Markdown import, remaining navigation and shutdown recovery with exact readback. Record any foreground owner that prevents completion.
- [ ] Record paired fresh-profile and reused-profile input samples and hidden-builder timings without changing security settings. Treat OS-cold performance as unverified until measured comparably.
- [ ] Require actual packaged provider and Guardian filesystem, network, process and credential boundary evidence. Keep restricted execution disabled while any check fails.
- [ ] Review local Goal, adaptive history, Screen recovery and transcription journeys using synthetic data. Preserve existing owner data and keep public release unapproved.

### 20 December 2026 - additional owner acceptance

- Review a saved instruction scope, select it for one direct Chat send and verify a changed revision is rejected. Confirm queued messages and Goals do not inherit it.
- Opt into rejected-milestone suggestions, inspect one paused Goal, dismiss and restore it, then stage an unsent draft. Confirm no execution starts.
- Disconnect the local runtime and inspect the recovery guidance. Retry the bounded health check and confirm it does not restart a process.
- On a disposable Windows runner, verify actual provider and Guardian isolation and strict packaged journeys. Record cold and warm input timings with OS cache conditions. Keep restricted execution disabled until all boundaries pass.

### 20 December 2026 - additional recovery checks

- Pause a Goal before dispatch, restart and explicitly resume. Confirm an already started or uncertain job still requires review.
- Import a small UTF-8 text file with Windows line endings into the queue. Restart, review the exact attachment and confirm its digest before sending.
- Select a subset of portable skill changes and review the exact separate disabled draft. Check name collisions.
- Review a Guardian worklist draft and a screenshot comparison handoff. Confirm neither starts execution or saves content automatically.

### 20 December 2026 — next candidate checks

- [ ] Record the exact source SHA and installer hash. Verify Brain Save, selective import, profile import/export, Markdown import, shutdown and restart against the installed package using synthetic data.
- [ ] Check the expanded and collapsed sidebar states independently before responsive capture. Verify profile application and its visible confirmation without sending input to another application.
- [ ] Exercise Goal dispatch-window expiry, Screen selective recovery, Guardian passing retest review, Workforce post-rollback decisions, Studio threshold preview and Voice action import. Confirm each requires the documented review.
- [ ] Capture comparable fresh-profile, reused-profile and OS-cold input timings. Retain outliers and separate WebView creation from application work.
- [ ] Require actual packaged worker filesystem, network, process and credential denial evidence. Keep restricted execution disabled while any boundary remains unverified.

### 20 December 2026 — current candidate checks

- [ ] On an isolated Windows runner, record the exact source SHA and installer hash. Verify Brain Save, selective import, profile restore/import/export, Markdown import, shutdown and restart using synthetic data.
- [ ] Verify restoring an unchanged profile with its gateway offline. Verify changed routes still require validation and Strict Free remains enforced.
- [ ] Review a paused future Goal revision, including dependencies and automatic-check removal. Confirm saving leaves it paused and starts no work.
- [ ] Review and restart a queue with two or three protected local text files. Confirm order and exact content before sending. Check a reviewed cross-page migration draft remains unsaved in Studio.
- [ ] Save a Screen PNG and its optional receipt. Reopen both after restart, then alter a synthetic copy and confirm the comparison rejects it.
- [ ] Record fresh and reused profile timings and OS-cold conditions separately. Require actual packaged worker filesystem, network, process and credential denial evidence before enabling restricted execution.

### 20 December 2026 - additional acceptance checks

On the exact candidate, verify a failed Goal content check pauses without dispatch and a settled specialist tree advances only under its configured evidence check. Review long visible migration fragments and confirm hidden branches remain excluded. Check a selected PNG region containing both opaque-black and non-black pixels. Confirm Guardian rejects fix closure after a failed or stale structured retest, even after a new note.

Require actual packaged provider and Guardian boundary tests and comparable cold/warm input measurements before enabling restricted execution or claiming the three-second target. No release is approved.

### 20 December 2026 - governed journey checks

- [ ] Review a tool-free Strict Free Workforce trial with a synthetic case. Verify both reported token counts, independent quality ratings and rejection of a changed route.
- [ ] Create a new encrypted archive with a different passphrase. Verify the original remains usable and an existing destination is never overwritten.
- [ ] Reopen a saved PNG region receipt with the original image and a changed image. Confirm only the matching image passes fresh pixel checks.
- [ ] Preview a selective Guardian report using synthetic findings. Review optional disclosures before saving and confirm changed findings invalidate the preview.
- [ ] Require actual packaged LPAC boundary evidence and strict foreground acceptance. Record uninstrumented cold and warm input timings separately from any ETW trace.

### 20 December 2026 - pending isolation and startup acceptance

- [ ] Review the exact-head CI, Security and Windows Desktop results after hosted jobs complete. Record the SHA and run links.
- [ ] Confirm the actual packaged provider and Guardian workers pass filesystem, network, process and credential boundary tests before enabling restricted execution.
- [ ] Review comparable process-cold and warm samples, including hidden WebView creation and accessible input. Record runner conditions and any uncontrolled OS caches.
- [ ] Repeat packaged Brain Save, selective import, profile import/export, Markdown import and shutdown/restart acceptance. Record any foreground interference.
- [ ] Keep release approval separate. Preserve the pre-migration database backup if restoring a prior version.

### 20 December 2026 - reviewed transfers and isolation candidate

- [ ] Export a saved Goal outline and stage it as a new draft. Verify permissions, budgets and agent selection are reset, and no goal starts.
- [ ] Review Voice transcript export/recovery and Screen recovered-text export using synthetic private text. Verify changed previews are rejected and no image or audio is included.
- [ ] Verify migration duplicate selection rechecks the source and saved note. Change each before selecting and confirm it is rejected.
- [ ] Review exact-head hosted Windows results and distinguish actual product-worker checks from the separately instrumented LPAC probe. Keep restricted execution disabled until all boundaries and provenance are verified.
- [ ] Record process-cold and warm accessible-input timings, runner conditions and uncontrolled OS caches. Retain all outliers.

### 20 December 2026 - recovery and indexing checks

- [ ] Review an older Workforce rejection, recheck qualifying evidence and confirm that reopening still requires separate approval.
- [ ] Import a synthetic Goal outline, restore the previous text and verify that permissions and allowances are never restored automatically.
- [ ] Check a protected-text interrupted send against a unique saved exchange. Verify changed, ambiguous and Brain-reference cases remain blocked.
- [ ] Review Studio checkpoints and verify restoration retains the current draft. Check unavailable local storage leaves recovery actions blocked.
- [ ] On a disposable database, verify the pre-migration backup and index creation. Retain the original database and backup.

### 20 December 2026 - recovery and signed worker acceptance

- [ ] Check the latest exact-head CI, Security and Windows Desktop results. Confirm a stopped Goal recovery cannot keep using SQLite after shutdown.
- [ ] Review the hosted signed-candidate results for the actual broker and Guardian. Require filesystem, network, process and credential proof for the signed product bundle before any restricted execution is enabled.
- [ ] Repeat Brain Save, selective import, profile import/export, Markdown import and shutdown/restart with synthetic data. Keep exact foreground checks and record failures.
- [ ] Compare uninstrumented cold and warm input with the separate hosted WebView trace. Record outliers and uncontrolled OS caches.
- [ ] Review migration media omissions, Voice transcript corrections and Workforce corroboration corrections using synthetic data. Confirm nothing is sent or executed without separate approval.

### 20 December 2026 - current owner acceptance

- [ ] Review CI, Security and Windows Desktop at the exact grouped head. Retain failed and skipped checks in the record.
- [ ] Require successful packaged provider and Guardian boot plus filesystem, network, process and synthetic credential denial. Keep restricted execution disabled until production signing and every boundary are independently verified.
- [ ] Record comparable process-cold and warm accessible-input timings, including outliers and uncontrolled OS caches. The 29,316 ms hosted sample remains above target.
- [ ] Repeat Brain Save, selective import, profile and Markdown import/export, and shutdown/restart with synthetic data. Require exact foreground ownership throughout.

### 20 December 2026 - native save and startup acceptance

- [ ] Save and reopen reviewed Goal, diagnostics, Screen, backup and migration JSON using the native new-file dialogue. Verify cancellation, duplicate destination refusal and unchanged review requirements.
- [ ] Confirm native rollback worksheet export cannot install an update or change trusted keys.
- [ ] Review the packaged narrow worker protocol and adversarial boundary results at the exact head. Keep restricted execution disabled until signed production provenance and all boundaries pass.
- [ ] Compare the same traced launch's native markers and WebView timings with ordinary cold and warm runs. Record uncontrolled OS caches and outliers.
