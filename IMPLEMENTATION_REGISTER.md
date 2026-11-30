# OMNI-X Implementation Register

Updated: 2026-11-30

| ID | Priority | Implementation | Status | Security requirements | Evidence / commit | Limitation / next action |
|---|---|---|---|---|---|---|
| IMP-001 | P0 | TaskService ownership, worker lock and cancellation | Implemented | One scheduler authority; fail closed on ownership and cancellation races | Hosted Windows/Linux coverage through `6c18f09` | Orphan descendants after owner crash remain unproven. |
| IMP-002 | P0 | Native detached CLI hand-off | Implemented | Isolated data directory; no credentials in hosted fixture | `7334a91`, hosted CI/security/Windows passed | Live provider and descendant termination not tested. |
| IMP-003 | P0 | Provider streaming and activity events | Fixture-tested | Bounded events; cancellation and timeout paths; no secret event payloads | `2f424dc`, `362062f`, `d1c5710` | Live provider streaming remains unauthorised/unverified. |
| IMP-004 | P0 | Windows packaged lifecycle | In progress | Authenticated loopback, clean install/uninstall, no signing claim | Current run `46444397575` | Awaiting current-head installer smoke and hash. |
| IMP-005 | P1 | Monochrome compact desktop redesign | Implemented; packaged review pending | No new data transfer; disabled unsupported actions | `f19cd56` through `5b4ddde`; frontend build passes | Full accessibility and packaged visual review remain. |
| IMP-006 | P1 | Workflow editor inspector and saved editing | Implemented | Shape-check definitions; preserve dependencies; no direct provider calls | `99e9362`, `5b4ddde`; workflow/task tests pass | Integration nodes remain visible but unavailable until backend support exists. |
| IMP-007 | P1 | Brain, documents and memory governance | Partially implemented | Local bounded reads; explicit OCR and memory approval | Checkpoint history and focused tests | Semantic index is feature-hash based, not neural. |
| IMP-008 | P1 | Skills/integration catalogues | Partially implemented | Reviewed metadata and explicit enablement | Hosted security workflow | External live accounts are not connected. |
| IMP-009 | P0 | Windows Job Object containment for approved commands | Implemented locally; hosted packaged proof pending | Kill-on-close descendant ownership; approval, workspace and timeout controls remain mandatory | `src/omnix/process_isolation.py`; focused tool/process tests pass | Windows runners that prohibit nested jobs may require an explicit isolation capability check; this is not a complete filesystem/network sandbox. |
| IMP-010 | P0 | Secret-free environment for approved shell commands | Implemented | Credentials and session tokens are filtered before subprocess creation | `src/omnix/tools.py`, `tests/test_tools.py` | Commands needing explicit credentials must use a reviewed scoped integration instead of inherited process state. |
| IMP-011 | P0 | Command argument and handle exposure controls | Implemented locally | Secret-like command references are rejected; command length is bounded; inherited handles are closed | `a048ab6` follow-up; `tests/test_tools.py` passes | Workspace files and OS credential stores remain outside the current isolation boundary. |
| IMP-012 | P0 | Ten consecutive packaged Windows launches | Implemented in hosted workflow; evidence pending | Each launch requires a native window, authenticated backend readiness and owned-backend cleanup | `.github/workflows/desktop.yml` repeat-launch loop; PowerShell parse passes | Current-head hosted run must complete before claiming evidence. |
| IMP-013 | P0 | Disposable profile and direct-network command restrictions | Implemented locally | Approved commands receive isolated profile paths and common network utilities are denied | `tests/test_tools.py` passes | Python/other arbitrary binaries can still open network sockets; OS firewall/AppContainer policy remains required. |
| IMP-013 | P0 | Cold input responsiveness measurement | Instrumented in hosted workflow; evidence pending | Measures accessible chat input readiness from process launch without synthetic typing claims | `.github/workflows/desktop.yml` logs cold chat input readiness | Current-head Windows run must report the marker; no target claim is made yet. |

Statuses are evidence states, not product marketing claims. New items must include a test reference and rollback approach before being marked implemented.
