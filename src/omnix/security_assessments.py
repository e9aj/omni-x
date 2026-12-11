"""Local, scope-bound defensive assessment records; this module never scans targets."""
from __future__ import annotations

import ipaddress
import html
import json
import math
import re
import hashlib
import time
from urllib.parse import urlsplit, urlunsplit

METHODS = frozenset({
    "source_review", "dependency_review", "secret_review", "website_passive",
    "api_passive", "network_discovery", "container_review", "infrastructure_review",
    "ai_agent_review", "prompt_injection_review", "permission_review", "configuration_review",
})
SECRET = re.compile(r"(?i)(?:\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*\S+|\bbearer\s+[A-Za-z0-9._~+/-]{12,}|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,})")
EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
SEVERITIES = frozenset({"critical", "high", "medium", "low", "informational"})
FINDING_STATES = frozenset({"open", "triaged", "remediation_approved", "fixed", "accepted"})
PYTHON_RULES = (
    ("python.dynamic-evaluation", "high", re.compile(r"\b(?:eval|exec)\s*\("), "Review dynamic evaluation of input."),
    ("python.pickle-deserialization", "high", re.compile(r"\bpickle\.(?:load|loads)\s*\("), "Avoid deserialising untrusted pickle data."),
    ("python.unsafe-yaml-load", "medium", re.compile(r"\byaml\.load\s*\("), "Use a safe YAML loader for untrusted data."),
    ("python.disabled-tls-verification", "high", re.compile(r"\b(?:verify\s*=\s*False|CERT_NONE)\b"), "Keep TLS certificate verification enabled."),
    ("python.shell-true", "high", re.compile(r"\bsubprocess\.(?:run|Popen|call|check_call|check_output)\s*\([^\n]*\bshell\s*=\s*True"), "Avoid shell execution or strictly separate arguments from shell interpretation."),
    ("python.hardcoded-secret", "high", re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*['\"][^'\"]{8,}['\"]"), "Move credentials to the approved OS-protected secret store."),
)


def normalize_target(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 253 or value != value.strip():
        raise ValueError("each target must be a bounded exact host or HTTPS origin")
    if value == "workspace://current":
        return value
    if any(char in value for char in "*?\\\r\n\t") or "/" in value and "://" not in value:
        raise ValueError("wildcards, paths, queries and non-exact network ranges are not permitted")
    try:
        ipaddress.ip_network(value, strict=True)
    except ValueError:
        pass
    else:
        if "/" in value:
            raise ValueError("network ranges are not supported; list each exact authorised address")
    candidate = value if "://" in value else f"https://{value}"
    parsed = urlsplit(candidate)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {"", "/"}:
        raise ValueError("target must be an exact host or origin without credentials, path, query or fragment")
    if parsed.scheme == "http":
        try:
            address = ipaddress.ip_address(parsed.hostname)
        except ValueError as exc:
            raise ValueError("HTTP is allowed only for an exact loopback test fixture") from exc
        if not address.is_loopback:
            raise ValueError("unencrypted HTTP is allowed only for loopback test fixtures")
    host = parsed.hostname.lower()
    try:
        host = str(ipaddress.ip_address(host))
    except ValueError:
        if len(host) > 253 or not re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", host):
            raise ValueError("target hostname is invalid")
    port = parsed.port
    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        if not 1 <= port <= 65535:
            raise ValueError("target port is invalid")
        netloc += f":{port}"
    scheme = parsed.scheme
    if scheme == "http":
        return urlunsplit((scheme, netloc, "", "", ""))
    return urlunsplit((scheme, netloc, "", "", ""))


def validate_create(body: object) -> dict:
    if not isinstance(body, dict) or set(body) != {"title", "engagement", "targets", "methods", "authorization_note", "authorization_expires", "authorization_attested"}:
        raise ValueError("assessment fields are invalid")
    title, engagement, targets, methods = body["title"], body["engagement"], body["targets"], body["methods"]
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 120 or SECRET.search(title):
        raise ValueError("assessment title must be 1 to 120 characters without credentials")
    if not isinstance(engagement, str) or engagement not in {"internal", "authorised_test"}:
        raise ValueError("assessment type is invalid")
    if not isinstance(targets, list) or not 1 <= len(targets) <= 20:
        raise ValueError("assessment requires 1 to 20 exact targets")
    clean_targets = [normalize_target(target) for target in targets]
    if len(set(clean_targets)) != len(clean_targets):
        raise ValueError("assessment targets must be unique")
    if not isinstance(methods, list) or not 1 <= len(methods) <= len(METHODS) or any(not isinstance(method, str) or method not in METHODS for method in methods) or len(set(methods)) != len(methods):
        raise ValueError("assessment methods contain an unsupported or duplicate method")
    note, expires, attested = body["authorization_note"], body["authorization_expires"], body["authorization_attested"]
    if not isinstance(note, str) or len(note) > 300 or SECRET.search(note):
        raise ValueError("authorisation note is invalid or appears to contain a credential")
    if type(attested) is not bool:
        raise ValueError("authorisation attestation must be explicit")
    if attested:
        if not note.strip() or isinstance(expires, bool) or not isinstance(expires, (int, float)) or not math.isfinite(expires) or expires <= time.time() or expires > time.time() + 366 * 86400:
            raise ValueError("explicit current authorisation and expiry are required")
    elif expires is not None:
        raise ValueError("an expiry can only be saved with an explicit authorisation")
    if "workspace://current" in clean_targets and (engagement != "internal" or clean_targets != ["workspace://current"] or any(method != "source_review" for method in methods)):
        raise ValueError("the current workspace target is available only for internal source review")
    return {"title": title.strip(), "engagement": engagement, "targets": clean_targets,
            "methods": methods, "authorization_expires": float(expires) if attested else None,
            "state": "authorised" if attested else "draft"}


def review_python_source(root, relative_path: object) -> dict:
    """Run a bounded, read-only pattern review over one Python file in the local workspace."""
    from .document_intelligence import DocumentError, DocumentExtractor

    if not isinstance(relative_path, str) or not relative_path.strip() or len(relative_path) > 400 or any(ord(char) < 32 for char in relative_path):
        raise ValueError("source path must identify one workspace-relative Python file")
    try:
        source = DocumentExtractor(root).read_source_text(relative_path, max_bytes=2_000_000)
    except DocumentError as exc:
        raise ValueError(str(exc)) from exc
    lines = source.splitlines()
    matches = []
    for line_number, line in enumerate(lines, 1):
        for rule_id, severity, pattern, recommendation in PYTHON_RULES:
            if pattern.search(line):
                matches.append({
                    "title": f"Potential {rule_id} pattern",
                    "severity": severity,
                    "target": "workspace://current",
                    "source": f"OMNI-X Python pattern review v1 · line {line_number}",
                    "summary": f"Candidate rule `{rule_id}` matched source line {line_number}. The file text and matched value are not stored; confirm the behaviour in code review before treating this as a vulnerability.",
                    "recommendation": recommendation,
                    "rule_id": rule_id,
                    "line": line_number,
                })
                if len(matches) >= 50:
                    break
        if len(matches) >= 50:
            break
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    return {"path": relative_path.replace("\\", "/"), "sha256": digest, "bytes": len(source.encode("utf-8")),
            "line_count": len(lines), "rule_set": "omnix-python-patterns-v1", "findings": matches}


def validate_finding(body: object, assessment: dict) -> dict:
    fields = {"title", "severity", "target", "source", "summary", "recommendation"}
    if not isinstance(body, dict) or set(body) != fields:
        raise ValueError("finding fields are invalid")
    target = normalize_target(body["target"])
    if target not in assessment["targets"]:
        raise ValueError("finding target is outside this assessment's exact allowlist")
    for key, maximum in (("title", 160), ("source", 80), ("summary", 2000), ("recommendation", 2000)):
        value = body[key]
        if not isinstance(value, str) or not value.strip() or len(value) > maximum or SECRET.search(value):
            raise ValueError(f"finding {key} is empty, oversized or appears to contain a credential")
    severity = body["severity"]
    if not isinstance(severity, str) or severity not in SEVERITIES:
        raise ValueError("finding severity is invalid")
    return {key: body[key].strip() for key in ("title", "source", "summary", "recommendation")} | {"target": target, "severity": severity}


def report_markdown(assessment: dict) -> str:
    def redact(value: object) -> str:
        # Report text is user-entered evidence. Keep it as inert Markdown text so
        # it cannot forge headings, links or additional findings on export.
        value = html.escape(EMAIL.sub("[REDACTED EMAIL]", SECRET.sub("[REDACTED SECRET]", str(value))), quote=False)
        value = value.replace("\\", "\\\\").replace("`", "\\`").replace("[", "\\[").replace("]", "\\]")
        return "\n".join("\\" + line if line.lstrip().startswith(("#", "- ", "* ", "> ")) else line for line in value.splitlines())

    def code(value: object) -> str:
        # File names and target strings are user-controlled too. Apply the same
        # secret/PII scrubbing as prose before placing them in inline code.
        # HTML-encode delimiters because Markdown backslash escapes are ignored
        # inside code spans.
        value = EMAIL.sub("[REDACTED EMAIL]", SECRET.sub("[REDACTED SECRET]", str(value)))
        return html.escape(value, quote=False).replace("`", "&#96;").replace("\r", "").replace("\n", "")

    source_reviews = []
    for event in assessment.get("events", []):
        if event.get("kind") != "source_review_completed":
            continue
        try:
            review = json.loads(event.get("detail", "{}"))
        except (TypeError, ValueError):
            continue
        if (isinstance(review, dict) and review.get("rule_set") == "omnix-python-patterns-v1"
                and isinstance(review.get("path"), str) and len(review["path"]) <= 400
                and isinstance(review.get("sha256"), str) and re.fullmatch(r"[a-f0-9]{64}", review["sha256"])
                and isinstance(review.get("bytes"), int) and not isinstance(review["bytes"], bool) and 0 <= review["bytes"] <= 2_000_000
                and isinstance(review.get("line_count"), int) and not isinstance(review["line_count"], bool) and 0 <= review["line_count"] <= 1_000_000
                and isinstance(review.get("finding_count"), int) and not isinstance(review["finding_count"], bool) and 0 <= review["finding_count"] <= 50):
            source_reviews.append(review)
    lines = [f"# Security assessment: {redact(assessment['title'])}", "", f"- Record: `{assessment['id']}`",
             f"- Type: {assessment['engagement']}", f"- Status: {assessment['state']}",
             f"- Created: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(assessment['created']))}",
             f"- Authorisation expiry: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(assessment['authorization_expires'])) if assessment.get('authorization_expires') else 'not recorded'}",
             "", "## Authorised scope", "", *[f"- `{code(target)}`" for target in assessment["targets"]],
             "", "## Permitted methods", "", *[f"- {method}" for method in assessment["methods"]],
             "", "## Execution disclosure", ""]
    if source_reviews:
        lines.extend(["OMNI-X performed a bounded, read-only Python pattern review on the exact workspace-relative files below. It did not execute source code or contact the network. The built-in checks are heuristic and cover only a small set of patterns; they are not complete SAST, dependency analysis, DAST or penetration testing. Matches are candidates and require manual validation.", ""])
        for review in source_reviews:
            lines.append(f"- `{code(review['path'])}` · SHA-256 `{review['sha256']}` · {review['bytes']} bytes · {review['line_count']} lines · {review['finding_count']} candidate findings · `{review['rule_set']}`")
    else:
        lines.extend(["OMNI-X did not run scanners, connect to targets or perform security testing for this report. Findings below were entered into the local assessment workspace and require independent validation.", ""])
    lines.extend(["", "## Findings", ""])
    findings = assessment.get("findings", [])
    if not findings:
        lines.append("No findings have been recorded.")
    for finding in findings:
        lines.extend([f"### {finding['severity'].upper()}: {redact(finding['title'])}", "", f"- Target: `{code(finding['target'])}`",
                      f"- Source: {redact(finding['source'])}", f"- State: {finding['state']}", "", redact(finding["summary"]),
                      "", f"Recommended action: {redact(finding['recommendation'])}", ""])
    lines.extend(["## Limitations", "", "This is a local record, not a scan result, penetration-test attestation or proof of remediation. The supplied authorisation reference is not retained or included in the export; target ownership and authorisation remain the assessor's responsibility to verify independently.", ""])
    return "\n".join(lines)
