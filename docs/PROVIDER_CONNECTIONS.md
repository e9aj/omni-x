# Provider connections

OMNI-X keeps provider selection, credentials and spending policy in the native
runtime. Connection names, health labels and user-declared billing categories
are not proof of a provider's identity, quota or price.

## Supported connection paths

- **ChatGPT account:** use the supported Sign in with ChatGPT flow in
  Connections. Identity authentication and inference eligibility are separate.
  OMNI-X currently reports inference eligibility as unknown and does not make
  this route available in Strict Free mode. Account access does not guarantee
  inference quota or permission to use credits.
- **OpenRouter account:** the desktop uses its PKCE code flow and stores the
  returned API credential through the native secret store. The flow does not
  establish free eligibility or account balance. Strict Free blocks paid or
  unknown-cost models. Local disconnect does not remotely revoke the account
  key; use OpenRouter's account controls to revoke it.
- **OpenAI or Anthropic API credentials:** the CLI has an explicit read-only
  models-endpoint verification command. Verification proves neither inference
  permission, remaining quota nor billing status. API usage may be billed
  separately from a subscription.
- **NVIDIA NIM / Nemotron 3 Ultra:** on the Models screen, choose NVIDIA NIM
  outside Strict Free, then save the NVIDIA API key in the native encrypted
  credential store. Saving is local and does not call NVIDIA. Refresh models
  makes a read-only authenticated catalogue request; it does not test inference
  or establish account pricing, trial eligibility or zero-cost access. OMNI-X
  treats the route as paid/unverified, blocks it in Strict Free and does not
  fall back to another provider. Review the account's current service terms
  before sending prompts.
- **Custom model/agent connections:** only use a protocol offered by the
  current Connections screen. Configure endpoint, authentication, declared
  permissions and policy deliberately. HTTPS endpoints are subject to the
  runtime's transport checks. External agents remain untrusted; OMNI-X cannot
  enforce their internal tools, spending, retention or cancellation.

## Spending and Strict Free

Strict Free is the default fail-closed mode. It blocks paid or unverifiable
routes; there is no silent paid fallback. A “free” or “subscription” label
cannot verify actual provider billing. If cost is unknown, keep the route
disabled in Strict Free. Do not use synthetic credentials or live accounts in
automated tests.

## Credential handling

Enter keys only into the native credential flow, never in prompts, terminal
arguments, source files or screenshots. The NVIDIA key input is transient in
the desktop and is sent over authenticated loopback directly to the native
runtime; it is not saved in WebView storage or settings. Windows uses DPAPI. Non-Windows
fallback records use AES-GCM and require `OMNIX_MASTER_KEY`; the fallback is
development-only. Revoke remote credentials with the provider, then remove the
local connection in OMNI-X. Local removal is not always remote revocation.

## Troubleshooting

If connection discovery fails, verify the endpoint and network access, then
check the generic status in Connections. Do not paste tokens into diagnostics.
See [Troubleshooting](TROUBLESHOOTING.md) for recovery steps.
