# OMNI-X security and compliance risk register

Owner and due dates are intentionally `TBD` until the project owner supplies
the operating entity, target markets, data categories and launch scope.

| ID | Risk | Severity | Status | Mitigation/evidence | Owner |
|---|---|---|---|---|---|
| R-001 | Prompt injection causes unsafe model-directed action | High | Open | backend schemas, approvals, untrusted-content rules; adversarial tests needed | TBD |
| R-002 | Provider or model receives confidential/personal data | High | Open | prompt minimisation and provider policy; DPIA/terms review needed | TBD |
| R-003 | Child agent expands credentials or tool permissions | High | Controlled | inherited policy and isolation tests | Runtime owner |
| R-004 | Paid route selected in FREE mode | High | Controlled | explicit free catalogue, zero spend, fail-closed tests | Routing owner |
| R-005 | Malicious/unreviewed skill or MCP integration executes code | High | Open | immutable whole-package hashes and explicit external skill-link rejection added; natural-language references, runtime isolation and an OS sandbox remain unresolved. Microsoft documents stable AppContainer token/capability/DACL isolation; the newly documented `Experimental_CreateProcessInSandbox` entry point is Windows 11 experimental with no public header and is not adopted as a release foundation. arbitrary-executable, filesystem, network and credential isolation still lack packaged evidence. | Integrations owner |
| R-006 | Desktop IPC spoofing or sidecar mis-ownership | High | Open | bearer token, origin and process-identity checks; child wait-error recovery now retains ownership, but startup release-to-bind race and ambiguous fallback remain | Desktop owner |
| R-007 | SQLite memory poisoning or retention breach | Medium | Open | session ownership and additive migrations; retention/deletion decision needed | Data owner |
| R-008 | Installer/update is unsigned or blocked by Windows reputation policy | High | Open | hosted packaging evidence; signing and authorised test environment required | Release owner |
| R-009 | Licence/attribution or model terms are incomplete | Medium | Open | register and notices; per-release review required | Legal owner |
| R-010 | No incident owner or breach process | High | Open | incident runbook added; named contacts required before launch | Owner |
| R-011 | Brain path replacement redirects reads or writes | High | Open | POSIX descriptor-relative no-follow access and Windows ancestor/final-file handle checks reduce exposure. Controlled Windows ancestor and leaf rename-during-read tests plus POSIX symlink-swap tests pass. POSIX root relocation and complete filesystem-semantic guarantees remain unresolved. | Data owner |
| R-012 | Governor prompt estimate differs from provider tokenisation, or a model misuses a duplicate-result reference | Medium | Open | Metrics are counts only and explicitly labelled heuristic; compaction requires exact same-tool output >=256 characters, retains the first full result and all call/result identifiers, and is request-local. Regression tests verify structure and lower estimated input. | Runtime owner |
| R-013 | Explicit scheduled work starts unattended or repeats an in-flight side effect after a crash | Medium | Open | Schedule creation is an explicit user action; existing per-run Guardian, permission and spending gates remain. Due claim and task queue insert are atomic; due workflow claim and run receipt are atomic. Restart recovers queued jobs and marks interrupted workflow runs failed for review instead of replay. Exact-head packaged schedule journey `47031440365` passed. | Runtime owner |
| R-014 | Learning feedback or proposal poisoning changes agent behaviour across task/project boundaries | Medium | Controlled for current implementation | Feedback is local, bounded, escaped as text, attached to one completed task and role, and never injected into inference or applied to instructions. Review approval only authorises manual use. Project/workspace data isolation and stable Workforce-agent identity remain unavailable; do not reuse proposals across those boundaries. Migration has a verified pre-change backup and recovery-to-new-path procedure. | Product/runtime owner |
| R-015 | Static workflow/workforce simulation is confused with safe execution or a cost forecast | Medium | Controlled in UI/API | Preview routes validate and report a plan only; tests assert they make no provider/approval callback, persistence write or execution. UI identifies unknown token/cost, external enforcement limits and ignored model overrides. | Product/runtime owner |

No item is marked accepted merely because a mitigation exists.
