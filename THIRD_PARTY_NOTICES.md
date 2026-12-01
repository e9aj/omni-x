# Third-party notices

## Interface design reference

The OMNI-X desktop spacing, grayscale-token and compact-layout review consulted
[Unslop](https://github.com/heydamir/unslop) by Damir Sokolovsky, licensed
under CC BY 4.0. This is attribution for design guidance only; no Unslop source
code, assets or bundled skill files are included in the application.

## Hermes Agent execution adapter

OMNI-X includes an adapted execution boundary and tool-call bridge from the Hermes Agent
from [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent),
specifically the XML/bare-JSON tool-call contract from
`agent/acp_openai_bridge.py`.

The migration branch also invokes the unmodified Hermes `run_agent.AIAgent`
from the installer-managed source at runtime for an opt-in text-only probe.
This does not enable Hermes tools, memory or persistence and does not replace
the OMNI-X runtime.

Hermes Agent is licensed under the MIT License, copyright © 2025 Nous Research.
The adaptation includes the bounded conversation-loop and tool-executor
boundaries used by OMNI-X's `HermesExecutionBackend`; OMNI-X retains its own
branded runtime, provider routing, SQLite store, tool registry, approval policy,
and secure credential handling. Optional Hermes browser, scheduler, background
review, and delegated-worker services are not represented as integrated.

When `OMNIX_HERMES_SOURCE` is explicitly configured, OMNI-X also invokes
Hermes's `tools/browser_use_cli.py` for browser tasks and reads selected Hermes
`SKILL.md` trees. Those paths remain subject to OMNI-X approval and allowlist
controls; the MIT copyright and licence above apply to the reused source.

## Phase 3 desktop dependencies

The desktop foundation uses Tauri 2 (`@tauri-apps/api`, Apache-2.0 OR MIT),
React (MIT), Vite (MIT), and Tailwind CSS (MIT). Their notices are supplied by
the package distributions under `desktop/node_modules` during development and
must be included in any packaged distribution according to the final lockfile
and installer build.

## Sign in with ChatGPT token verification

The local open-source Sign in with ChatGPT client uses PyJWT 2.15.1
([MIT licence](https://github.com/jpadilla/pyjwt/blob/2.15.1/LICENSE)) and
cryptography 50.0.2 ([Apache-2.0 or BSD-3-Clause](https://github.com/pyca/cryptography/tree/50.0.2)).
On CPython, cryptography also depends on cffi and pycparser; their distribution
licence notices remain applicable. The installer build must retain the matching
licence files/notices for the resolved dependencies.

## Local document extraction

OMNI-X uses pypdf 7.2.0 under BSD-3-Clause for bounded local PDF text
extraction. Its use is limited to files selected from the configured workspace;
OMNI-X also enforces file-size, page-count and extracted-text limits. The
upstream release includes security fixes for parser memory consumption and
publishes PyPI provenance; the packaged SBOM and licence review should include
this version.

## Security handbook reference

`docs/security/SOFTWARE_SECURITY_LEGAL_COMPLIANCE_HANDBOOK.pdf` is a
user-supplied project policy reference copied byte-for-byte from the supplied
source. It is not an OMNI-X dependency and is not represented as legal advice,
a certification, or a third-party licence grant.
### GODMOD3 reference architecture

OMNI-X reviewed [MSL135/GODMOD3](https://github.com/MSL135/GODMOD3), identified
by its upstream repository as AGPL-3.0. No GODMOD3 source code is included in
OMNI-X. The independent OMNI-X Council implementation does not inherit its
telemetry, public dataset publishing, jailbreak prompts or safeguard-
circumvention mechanisms. Any future source reuse requires a separate legal
review and preservation of applicable AGPL-3.0 obligations.

