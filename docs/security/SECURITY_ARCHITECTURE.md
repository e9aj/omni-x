# OMNI-X security architecture

## Authority model

OMNI-X owns request identity, runtime selection, FREE-mode and spending policy,
credentials, permissions, task ownership, SQLite migrations, execution history,
cancellation and recovery for the native runtime. Hermes and OpenClaw remain
optional independent external runtimes, not runtime dependencies. An explicit,
per-request approved delegation can send data to them in non-FREE mode; their
internal tools, costs, data retention and cancellation are not enforced by
OMNI-X. OmniRoute is a provider gateway, not a policy authority.

The desktop UI can request actions but cannot approve or execute tools directly.

## Data and control flow

1. Tauri sends an authenticated, origin-checked request to the loopback Python
   backend.
2. The backend resolves the session, applies content preference and provider
   policy, and constructs the minimum prompt/tool context.
3. The native OMNI-X runtime receives only approved tools, relevant skills and
   scoped credentials.
4. Tool calls are schema-validated and permission-gated in the backend. Narrated
   actions are not evidence of execution.
5. Results, usage, provider/model identifiers, approvals and failures are
   recorded in SQLite without secrets.
6. Task Learning stores bounded local feedback against settled tasks and derives
   specialist identity from the durable child-job policy. Per-agent attribution
   is included only for a saved Workforce run whose exact current team revision
   and contents were revalidated before enqueue. Feedback is never added to
   inference; human approval authorises manual review only, not automatic
   instruction or permission changes. Evaluation deletion removes the learning
   row while preserving the original task history.
6. Owned subprocesses are cancelled or terminated by identity and ownership;
   unrelated processes and shared infrastructure are not targeted.

### Guardian external report intake

SARIF intake is evidence ingestion only. The authenticated local API accepts a
user-selected, size-bounded SARIF 2.1.0 file (a limited parsed subset of the
[OASIS standard](https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/sarif-v2.1.0-errata01-os-complete.html), not a full schema validator) only when a current assessment
authorisation names `report_import` and the caller selects one exact
allowlisted target. Parsing happens in-process and does not execute tools,
contact targets or follow SARIF links. Only bounded rule identifiers, mapped
reported levels, conservative relative path/line hints, report SHA-256 and
counts are persisted. Raw messages, snippets and the source report are
discarded. The interface and exported assessment identify provenance and all
claims as unverified. This does not establish scanner identity, target
ownership, finding validity, or remediation.

## Security invariants

- Default deny for sensitive tools and integrations.
- DPAPI-backed secret values; metadata is scoped and revocable.
- New non-Windows fallback secret records use AES-GCM authenticated encryption
  bound to the record name. Legacy custom-format records are accepted for
  migration and rewritten under the shared store lock on read; the legacy
  validation scheme is weaker and must not be treated as release-grade
  credential storage. Rotate high-value secrets after migration.
- No credential values in frontend state, prompts, logs, fixtures or commits.
- Workspace containment for filesystem tools.
- Child tasks inherit, and cannot expand, parent policy.
- Saved-agent experience is scoped to the local team identity and immutable
  configuration revision, but not to a project/workspace ACL.
- FREE mode rejects paid/unknown routes and uses a zero spending limit.
- Skills are reviewed, explicitly enabled, dependency-checked and audited.
- Browser, terminal, filesystem, MCP and external API access are separate
  permission domains.
- Loopback authentication is not replaced by CORS/origin checks alone.

## Third-party boundaries

Hermes MIT source and notices are recorded in `THIRD_PARTY_NOTICES.md`.
OmniRoute and providers remain independently governed by their licences, terms,
retention, training, quota and residency policies. The integration register is
authoritative for accept/defer/reject decisions.

### Goal continuation

Goal Mode is a policy client of the existing TaskService and Guardian, not an alternate execution authority. A goal stores bounded user criteria, checkpoints and a shared allowance in SQLite; every milestone is a normal durable job with a fresh snapshot of current runtime policy. Goal-level paid authorization can only further restrict or permit the existing paid setting; it cannot override FREE mode, provider restrictions, Guardian or per-action approvals. Continuation requires an owner review and evidence record and stops on failure, exhausted budget, explicit pause/cancel or task-service policy. Goal criteria/evidence are treated as user data and are secret-screened; they are not proof independent of the owner review.

Goal lifecycle history reuses the local `events` ledger under a goal-specific event prefix. Event details are fixed lifecycle labels plus opaque task/step identifiers; goal prompt, model result, error string and owner-entered evidence are never copied into the history projection. The API bounds each goal history to the latest 100 entries.

### Chat follow-up queue

The saved-chat follow-up queue stores bounded text in the same local SQLite database. Entries are scoped to an existing session and contain no provider choice, approval decision, tool permission or credential. Store applies message bounds and pattern screening. Default-off foreground continuation starts only after the user explicitly sends the first queued item and is limited to five queue entries. Every send uses the ordinary provider/spending disclosure and Guardian path. Each continued item also needs a fresh confirmation; ChatGPT plan use is reconfirmed. The next item starts only after a successful response and exact row deletion. Failure, cancellation, declined confirmation, session change or row-deletion failure stops the chain. No pending send resumes after restart or unattended. Temporary chats cannot use this persistent queue; attachments are unsupported.
