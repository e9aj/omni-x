# OMNI-X Security Risk Register

MCP transport review: the prior DNS comparison did not pin the actual connection. The replacement binds sockets to validated addresses and verifies TLS hostname, with rebinding regression tests. DNS waits are bounded with at most four outstanding OS resolver threads; four stuck lookups fail subsequent lookups closed. DNS and socket phases have separate deadlines. Live public TLS interoperability remains unverified; loopback is not inherently trusted.

Updated: 2026-11-30  
Baseline: `docs/security/SOFTWARE_SECURITY_LEGAL_COMPLIANCE_HANDBOOK.pdf`, `SECURITY.md`, `docs/security/`

| ID | Severity | Risk | Current control | Residual risk / owner decision |
|---|---|---|---|---|
| RISK-001 | High | Packaged Windows crash root cause is not conclusively reproduced | Hosted lifecycle, recovery, shutdown and no-provider smoke coverage | Owner decision: accept further hosted stress work before release; current evidence is not release clearance. |
| RISK-002 | High | A launched root process may leave descendants after abnormal exit | Bounded cancellation, worker ownership and cleanup tests | Requires OS-enforced process isolation/tree proof before claiming complete sandboxing. |
| RISK-003 | High | Live provider streaming/cancellation is unverified | Local fixtures, bounded timeouts and cancellation state guards | Requires explicitly authorised provider test with spend limit. |
| RISK-004 | Medium | Cold startup exceeds three-second target | Warm/cold markers and hosted packaging measurements | Measure input responsiveness and profile before selecting optimisation. |
| RISK-005 | Medium | Optional browser path still has Hermes compatibility dependency | Hermes is opt-in and cannot override OMNI-X policy | Remove or isolate compatibility path only after replacement capability is verified. |
| RISK-006 | Medium | Fallback secret store is development-only | Windows DPAPI and integrity checks | Production deployment requires platform keyring policy and owner review. |
| RISK-007 | Medium | Prompt injection and memory poisoning are not eliminated | Approval gates, provenance and bounded local memory controls | Add deterministic Shield regression cases; do not claim complete defence. |
| RISK-008 | Medium | Unsigned development installer | Hosted checksum and smoke workflow | Signing and release provenance require owner-authorised infrastructure. |
| RISK-009 | High | Windows process containment may be unavailable when the host forbids nested Job Objects | Approved command execution now attaches a kill-on-close Job Object and fails closed when native assignment fails | Must verify on the packaged target and document the host capability; no complete sandbox claim until filesystem/network isolation is added. |
| RISK-010 | High | Approved subprocesses previously inherited provider credentials from the desktop environment | Shell commands now receive a filtered environment without API keys, tokens, cookies or private keys | Scoped integration credential injection is not yet implemented; commands requiring secrets remain unsupported by design. |
| RISK-011 | High | Commands can still read permitted workspace files and OS stores unless stronger Windows isolation is present | Secret-like argument references are rejected, command size is bounded and inherited handles are closed | AppContainer/restricted-token or equivalent filesystem/network policy is still required before claiming complete sandboxing. |
| RISK-012 | High | Upstream agent ecosystems have documented approval-scope and credential-routing failures | OMNI-X uses authenticated loopback, provider-scoped routing, exact approval callbacks, secret filtering and bounded network-command controls | Continue adversarial regression coverage; upstream advisories are not proof of equivalent OMNI-X exposure or complete remediation. |
| RISK-012 | Medium | Context token estimates are approximate and do not prove provider billing or quota usage | Governor applies deterministic local ceilings before each provider turn | Live provider accounting remains unverified; no paid fallback is enabled by default. |
| RISK-012 | High | Arbitrary binaries may bypass utility-name network denial or read secrets through OS APIs | Disposable profile variables, direct-network utility denial and close-on-exec handles reduce exposure | Requires OS-enforced restricted token/AppContainer and explicit per-process network policy; do not claim complete isolation. |

No public upstream vulnerability is recorded here without primary evidence. See the threat model and security test plan for test scope.
