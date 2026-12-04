# OMNI-X security test plan

Tests are evidence, not a certification. Use synthetic data and authorised
local/CI environments only.

## Automated gates

- Python unit/integration suite and Windows matrix.
- Frontend typecheck/build and Tauri packaging on an authorised Windows runner.
- Secret scanning; dependency vulnerability and licence checks; Python SAST;
  npm audit; Rust audit; SBOM generation.
- Security regression tests for authentication, origin checks, schema validation,
  narrative tool-call rejection, workspace containment, approval expiry,
  credential isolation/revocation, FREE-mode rejection, child-policy inheritance,
  cancellation and owned-process shutdown.
- Task Learning tests must use synthetic completed jobs, reject pending tasks
  and credential-shaped feedback, verify prompt/result text is absent from
  evidence, require explicit single-use proposal decisions, support evaluation
  deletion, and verify the migration's pre-change backup and restore path.
  Approval must not modify Workforce instructions, permissions or routing.
- Guardian simulation routes must require authenticated loopback requests,
  reject malformed/cyclic workflow graphs, report configured scopes and
  limitations, and prove that neither approval/provider callbacks nor task,
  workflow, team or external execution occurs. Token/cost values must remain
  explicitly unknown when no provider request was sent.
- Workforce learning aggregation must be authenticated and capped, include
  bounded role-level indicators and per-agent/per-exact-revision outcomes only
  when the backend validated the current saved team, omit task prompts/results,
  feedback and task IDs, and label comparisons observational rather than causal.
  Test stale revisions, modified assignments, duplicate/foreign agent IDs,
  stable update/restore, new IDs on team copies, API attribution and packaged
  dashboard readback. Explicitly test that unsaved jobs receive no stable-agent
  attribution and disclose that project/workspace ACL isolation is absent.

## Manual or controlled validation

- Inspect Hermes/OmniRoute revisions, licences and provider terms before changes.
- Validate installer signature/provenance, sidecar ownership, recovery and clean
  uninstall on an authorised Windows 11 environment.
- Run bounded live inference only with an eligible free route; record provider,
  model, tokens, latency, tool evidence and failure reason.
- Review SQLite migration, retention, backup/restore and sensitive-data paths.
- Review accessibility, privacy notice, PECR/cookie scope and international
  transfers when the product facts are supplied by the owner.

## Evidence rules

“Not run” and “blocked” are not passed. Simulated model responses do not prove
live inference. A narrated tool description does not prove tool execution.
Sanitise logs and never record credentials or personal data unnecessarily.

- Workforce history migration must create an integrity-checked pre-change backup,
  backfill saved teams, cap snapshots per team, cascade deletion, reject tampered
  revision hashes and protect restore with current-revision CAS. Verify packaged
  compare/rollback with synthetic instructions only.

- Workforce token aggregates may include only provider-returned usage, must
  exclude zero/missing records from sample count, remain bounded and omit task
  content/IDs. Verify UI labels distinguish tokens from cost and avoid quality
  or efficiency claims.

- Applying an approved learning proposal must require selecting an existing
  same-role Workforce target, show an explicit confirmation, stage exact text
  only in an unsaved instruction draft, preserve model/tools/permissions, and
  require normal CAS-protected save. Packaged journey must verify new history
  revision and no task/provider execution.

- Proposal lineage writes must verify the review is approved and its exact text
  appears under a same-role agent within the same SQLite transaction as the
  expected-revision update. Existing history tables lacking the nullable column
  must be backed up/integrity checked before migration; old snapshots remain
  unlinked. Test pending/rejected, mismatched text/role, approved writes, stale
  CAS, migration backup and packaged compare display.

- Brain Universal Search must remain behind the authenticated desktop API,
  avoid interpolating query text into SQL, reject empty/oversized terms, cap returned
  previews, and never call an inference provider. Test current vault-note
  containment, conversations, tasks, memories, Workforce/roles, workflows,
  secret-pattern redaction, and unauthenticated rejection. State clearly that
  workspace profiles are not access-control boundaries and test the packaged
  search journey on the exact current head.

- Pinned conversations store at most 200 bounded session identifiers in the
  desktop WebView only. Do not store message content, credentials or provider
  tokens for this feature. Ignore malformed/oversized storage values and report
  persistence failure; packaged UI verifies pin and unpin controls against a
  synthetic saved conversation.

- Conversation branching must remain authenticated and require explicit user
  confirmation. Test its 1,000-message/2 MB bounds, atomic rollback, omission of
  old system/error messages, source-history immutability, reinsertion of the
  current runtime system policy before inference, and that branch creation makes
  no provider call. Verify the complete packaged UI path on exact head.

- Goal Mode regression: verify create/edit bounds, default-off paid authorization, paid policy conjunction with runtime mode, shared request/token limits, priority ordering, atomic goal/job binding, authenticated API access, evidence required only after a completed non-empty task result, exact assigned criteria, pause/cancel/retry bounds, migration backup integrity and single-job restart recovery. Verify no approval or policy is inherited across queued milestones and confirm exact packaged UI journey. Do not treat manually entered evidence as independent verification.
- Chat follow-up queue regression: verify authenticated session scoping, 50-item/8,000-character bounds, common credential-pattern rejection, FIFO add/edit/move/remove persistence, additive migration backup and inert queue records without stored approvals/provider choice. Verify default-off foreground continuation, explicit first-item start, five-message cap, exact-row deletion before advancing, fresh confirmation for each auto-continued item, current provider/spending/Guardian policy and stop on failure, cancellation, declined confirmation, session change or row-removal failure. Restart must not dispatch. A packaged test of the toggle is not proof that the provider-backed automatic chain works; test that path with an isolated synthetic provider.

- Goal history must expose no more than 100 ordered goal lifecycle events and must not copy objective text, provider output, task error or owner evidence into event detail. Test created, queued, settled, paused, resumed, cancelled, retried and evidence-accepted transitions.
