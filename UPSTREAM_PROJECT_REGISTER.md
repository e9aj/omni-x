# OMNI-X Upstream Project Register

Updated: 2026-11-30

This is a research register, not an approval to add dependencies. Canonical URLs, exact versions, licences and security claims must be verified from primary sources before reuse.

| Project/group | Decision state | Current use or relevance | Required review |
|---|---|---|---|
| Hermes Agent | Optional compatibility / reference | Existing browser and agent lineage remains bounded and non-authoritative | Verify current licence, source version and replacement plan before removing compatibility code. |
| OpenClaw | Reference only | Layout and operational patterns inform design; no mandatory runtime dependency | Verify primary security disclosures before recording findings. |
| Playwright | Review candidate | Structured browser automation is preferred over visual automation | Pin version, licence, browser provenance and Windows process cleanup. |
| OpenClaw security advisories | Preventative controls adopted | Primary [advisories](https://github.com/openclaw/openclaw/security/advisories) include delegation approval bypass (GHSA-pw3x-g8v8-fvj), credential misrouting in OpenAI-compatible transport (GHSA-vhpg-cq3w-v8p9), and durable approval scope issues (GHSA-3mq7-q27j-mq7q) | OMNI-X keeps central approval exact-action scoped, routes credentials by provider, and rejects secret-bearing shell arguments; continue adding regression cases for approval scope and provider identity. |
| Hermes Agent security policy/advisory | Reference only; no mandatory runtime | Hermes [security guidance](https://github.com/NousResearch/hermes-agent/blob/main/SECURITY.md) documents gateway/network hardening and a high-severity terminal environment-variable disclosure advisory (GHSA-p22p-9ph6-gmrh) | OMNI-X now filters inherited secrets, isolates disposable command profiles and keeps Hermes browser execution opt-in; native sandbox remains incomplete. |
| OpenClaw / Hermes gateway discovery | Local read-only probe only; execution disabled | [OpenClaw HTTP API](https://docs.openclaw.ai/gateway/openai-http-api) and [Hermes API configuration](https://hermes-agent.nousresearch.com/docs/reference/environment-variables) document bearer-authenticated model discovery. OpenClaw warns its shared bearer grants full operator authority. | Probe uses approved numeric loopback only, no proxies or redirects, 5-second timeout and bounded responses. It does not delegate; gateway authority and spending cannot currently be restricted by OMNI-X. |
| MCP | Bounded implemented protocol | Authenticated loopback/stdio and host policy controls exist | Continue schema, redirect, DNS and tool-poisoning regression review. |
| LiteLLM/OpenRouter/OmniRoute | Provider-routing references | OMNI-X keeps routing and FREE policy authoritative | Review data transfer, fallback and credential handling before any live integration. |
| Ollama/llama.cpp/vLLM/MLX | Optional local inference | No mandatory local engine | Review resource, licensing and platform packaging only when activated. |
| Mem0/Letta/GraphRAG/Graphiti | Research references | OMNI-X uses governed local Brain storage and feature-hash search | Compare provenance, poisoning controls and resource cost before reuse. |
| [Graphify](https://github.com/Graphify-Labs/graphify) | Reference only, reviewed 2026-12-01 | Repository lists Apache-2.0 and MIT; its broader graph stack and model-assisted document processing were not adopted for local wikilink resolution. No code copied. | Full dependency, licence compatibility and security review required before future adoption. |
| Docling/MarkItDown/Tika/Unstructured | Research references | Bounded local TXT/DOCX/PDF extraction exists | Verify licences and parser security before adding engines. |
| Whisper/faster-whisper/Piper/OpenWakeWord | Optional voice references | Local voice controls are capability-gated | Verify model licences, offline operation and microphone shutdown. |
| n8n/Activepieces/Windmill/Temporal | Workflow references | OMNI-X uses one native TaskService | Do not introduce a competing scheduler; compare only deterministic features. |
| Open WebUI/LibreChat | Interface references | Used for information architecture comparison only | Avoid protected branding and copied proprietary assets. |
| Sigstore/TUF/OSV-Scanner/Gitleaks/SBOM tooling | Security tooling candidates | Hosted scans already include secret, dependency, Rust and SBOM checks | Select additions only where measurable coverage improves. |

Research backlog: complete canonical-source, licence, maintenance, CVE/advisory, privacy, dependency, Windows and resource reviews for each candidate before implementation. No absence-of-CVE inference is permitted.
