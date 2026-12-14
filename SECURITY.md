# Security Model

The supplied UK Software Security, Legal & Compliance Handbook is preserved at
`docs/security/SOFTWARE_SECURITY_LEGAL_COMPLIANCE_HANDBOOK.pdf` and is the
project baseline. The handbook is general guidance, not legal advice or a
compliance certification. OMNI-X-specific controls and evidence are documented
in `docs/security/`.

## Current controls

- The desktop generates its default loopback bearer token from operating-system randomness; an explicit `OMNIX_IPC_TOKEN` override remains available for controlled test environments and must be kept secret.
- API keys are stored with Windows DPAPI. New non-Windows fallback records use AES-256-GCM with a key derived from `OMNIX_MASTER_KEY` and secret-name associated data. Legacy custom-format records are validated and atomically upgraded when read. The fallback remains development-only; protect the master key and local data directory, and rotate high-value credentials after upgrading a store that used legacy records.
- OpenRouter desktop authorisation uses the provider's PKCE API-key exchange through the bounded DNS-pinned HTTPS transport. One-time codes and PKCE verifiers stay in backend memory; returned keys are written only to the encrypted credential store and never returned to the UI. Account replacement requires confirmation. Eligibility and billing are not verified; paid OpenRouter models remain blocked unless paid use is explicitly enabled, and Strict Free blocks paid models. Local sign-out does not revoke the remote API key or remove an environment key; the UI directs users to revoke the key in their OpenRouter account.
- Secrets are never included in provider errors, task events, or source control.
- Provider HTTP response bodies are not copied into returned errors or provider-health records, provider requests reject redirects, and provider URLs reject embedded user information, queries and fragments.
- Relative and absolute tool paths must remain inside the configured workspace.
- File writes require an approval callback. Windows command and legacy Hermes browser execution are unavailable pending verified OS-enforced isolation; on other platforms command execution remains approval-gated and is not a sandbox.
- Tool calls are schema-checked and malformed JSON fails the task instead of executing.
- Tasks have bounded steps and timeouts and can be cancelled.
- Skills are read as instructions only; OMNI-X does not automatically execute code discovered in a skill or repository.
- MCP stdio servers are disabled on Windows pending verified isolation and require explicit executable authorisation elsewhere. HTTP MCP uses an exact host allowlist and connects to validated pinned addresses with TLS hostname verification; private LAN addresses are unavailable, and unencrypted HTTP is limited to numeric loopback. Redirects and URL credentials are rejected, responses are bounded, and tool calls require an explicit permission callback and schema validation. Live public TLS interoperability is unverified.
- Hands clipboard preview uses the official Tauri clipboard manager with only `clipboard-manager:allow-read-text` granted to the main window; no clipboard write, clear or image permission is enabled. OMNI-X reads text only after the user clicks the preview control, bounds the displayed preview to 20,000 characters, and keeps it in the current window until cleared. It is not saved or sent automatically; the user must separately stage it into an unsent draft and press Send. Clipboard contents may still include secrets, and any text is untrusted input.
- Optional user-approved external Hermes/OpenClaw delegation uses scoped
  credentials and local audit, but the external runtime controls its own tools,
  data, spending and cancellation. Strict FREE blocks unknown-cost delegation.
  OmniRoute is not trusted to enforce FREE mode on OMNI-X's behalf.
- Child agents inherit the parent's tool, workspace, credential, spending and
  runtime restrictions and cannot broaden them.
- The desktop UI cannot execute or approve tools directly; approvals are
  enforced by the authenticated Python backend.
- The on-demand Diagnostics Centre uses authenticated loopback access and a
  fixed export schema: runtime version, capture time, SQLite quick-check state
  and four operational counts. It does not export prompts, results, errors,
  paths, accounts, credentials, logs or opaque task/session identifiers. A
  shared export still reveals activity timing/counts, and quick check is not a
  verified restore or complete integrity guarantee.
- Saved-chat follow-up text is bounded and session-scoped in local SQLite. Queue entries contain no saved provider or approval. Default-off foreground continuation starts only after the user explicitly sends the first item, is bounded to five entries and reuses current provider/spending/Guardian checks. Each automatic continuation requires fresh confirmation; prior tool approvals are not reused. SQLite atomically claims a row before sending. After interruption, an unresolved dispatch stays blocked until the user checks the conversation and explicitly marks it for review; any retry is a new authorised send because provider acceptance may be unknown. The queue never dispatches automatically on restart. Each item must still be reviewed as ordinary prompt data.

## Known limitations

- The fallback secret store is intended for development on platforms without DPAPI; use a platform keyring before production deployment.
- Approval is interactive in the CLI and is not yet a durable policy engine.
- Prompt-injection detection, network egress restrictions, TruffleHog integration, and sandboxed subprocess execution remain roadmap work. Dependency auditing, secret scanning, Rust auditing and SBOM generation are enforced in the hosted security workflow.
- Live Hermes tool calling and delegated execution remain experimental when the
  selected free provider emits no executable function call.
- No platform currently provides a verified filesystem and network sandbox for untrusted command or browser code.
- Guardian can import a bounded user-selected SARIF 2.1.0 report only under a current local assessment authorisation, explicit report-import method and exact target allowlist. The import parser is not a scanner: it discards raw messages/snippets, stores only rule identifiers, conservative path hints, reported level, digest and counts, marks all claims/provenance unverified, and makes no network or subprocess call. Imported metadata remains untrusted and may contain sensitive or misleading information.

Report vulnerabilities privately to the repository owner rather than opening a public issue with exploit details.
