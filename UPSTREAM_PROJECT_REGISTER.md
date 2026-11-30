# OMNI-X Upstream Project Register

Updated: 2026-11-30

This is a research register, not an approval to add dependencies. Canonical URLs, exact versions, licences and security claims must be verified from primary sources before reuse.

| Project/group | Decision state | Current use or relevance | Required review |
|---|---|---|---|
| Hermes Agent | Optional compatibility / reference | Existing browser and agent lineage remains bounded and non-authoritative | Verify current licence, source version and replacement plan before removing compatibility code. |
| OpenClaw | Reference only | Layout and operational patterns inform design; no mandatory runtime dependency | Verify primary security disclosures before recording findings. |
| Playwright | Review candidate | Structured browser automation is preferred over visual automation | Pin version, licence, browser provenance and Windows process cleanup. |
| MCP | Bounded implemented protocol | Authenticated loopback/stdio and host policy controls exist | Continue schema, redirect, DNS and tool-poisoning regression review. |
| LiteLLM/OpenRouter/OmniRoute | Provider-routing references | OMNI-X keeps routing and FREE policy authoritative | Review data transfer, fallback and credential handling before any live integration. |
| Ollama/llama.cpp/vLLM/MLX | Optional local inference | No mandatory local engine | Review resource, licensing and platform packaging only when activated. |
| Mem0/Letta/GraphRAG/Graphiti | Research references | OMNI-X uses governed local Brain storage and feature-hash search | Compare provenance, poisoning controls and resource cost before reuse. |
| Docling/MarkItDown/Tika/Unstructured | Research references | Bounded local TXT/DOCX/PDF extraction exists | Verify licences and parser security before adding engines. |
| Whisper/faster-whisper/Piper/OpenWakeWord | Optional voice references | Local voice controls are capability-gated | Verify model licences, offline operation and microphone shutdown. |
| n8n/Activepieces/Windmill/Temporal | Workflow references | OMNI-X uses one native TaskService | Do not introduce a competing scheduler; compare only deterministic features. |
| Open WebUI/LibreChat | Interface references | Used for information architecture comparison only | Avoid protected branding and copied proprietary assets. |
| Sigstore/TUF/OSV-Scanner/Gitleaks/SBOM tooling | Security tooling candidates | Hosted scans already include secret, dependency, Rust and SBOM checks | Select additions only where measurable coverage improves. |

Research backlog: complete canonical-source, licence, maintenance, CVE/advisory, privacy, dependency, Windows and resource reviews for each candidate before implementation. No absence-of-CVE inference is permitted.
