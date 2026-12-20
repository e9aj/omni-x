"""Local, scope-bound defensive assessment records; this module never scans targets."""
from __future__ import annotations

import ipaddress
import html
import json
import math
import re
import hashlib
import base64
import time
import os
import stat
import tomllib
import unicodedata
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit
from pathlib import Path

METHODS = frozenset({
    "source_review", "dependency_review", "secret_review", "website_passive",
    "api_passive", "network_discovery", "container_review", "infrastructure_review",
    "ai_agent_review", "prompt_injection_review", "permission_review", "configuration_review",
    "report_import",
})
SECRET = re.compile(r"(?i)(?:\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*\S+|\bbearer\s+[A-Za-z0-9._~+/-]{12,}|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,})")
EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
SEVERITIES = frozenset({"critical", "high", "medium", "low", "informational"})
FINDING_STATES = frozenset({"open", "triaged", "remediation_approved", "fixed", "accepted"})
REOPEN_CAUSES = frozenset({"suspected_regression", "evidence_correction", "risk_reassessment", "other"})


def validate_finding_reopen(cause: object, reason: object) -> str:
    """Require a deliberate owner explanation; retain only its fixed category."""
    if not isinstance(cause, str) or cause not in REOPEN_CAUSES:
        raise ValueError("finding reopen cause is invalid")
    if (not isinstance(reason, str) or not 20 <= len(reason.strip()) <= 300
            or SECRET.search(reason) or EMAIL.search(reason)
            or any(unicodedata.category(char) in {"Cc", "Cf"} and char not in ("\n", "\t") for char in reason)):
        raise ValueError("finding reopen reason is invalid or sensitive")
    return cause


def validate_risk_acceptance(body: object) -> dict:
    """Require a bounded owner rationale and a review date for accepted risk."""
    if not isinstance(body, dict) or set(body) != {"rationale", "review_due_date", "expected_updated"}:
        raise ValueError("risk acceptance fields are invalid")
    rationale, due, revision = body["rationale"], body["review_due_date"], body["expected_updated"]
    if (not isinstance(rationale, str) or not 20 <= len(rationale.strip()) <= 500
            or SECRET.search(rationale) or EMAIL.search(rationale)
            or any(unicodedata.category(char) in {"Cc", "Cf"} for char in rationale)):
        raise ValueError("risk acceptance rationale is invalid or sensitive")
    if not isinstance(due, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
        raise ValueError("risk acceptance review date is invalid")
    try:
        review_date = date.fromisoformat(due)
    except ValueError as exc:
        raise ValueError("risk acceptance review date is invalid") from exc
    today = datetime.now(timezone.utc).date()
    if not today <= review_date <= today + timedelta(days=366):
        raise ValueError("risk acceptance must be reviewed within one year")
    if isinstance(revision, bool) or not isinstance(revision, (int, float)) or not math.isfinite(revision) or revision <= 0:
        raise ValueError("risk acceptance revision is invalid")
    return {"rationale": rationale.strip(), "review_due_date": due, "expected_updated": float(revision)}


def validate_risk_review(body: object) -> dict:
    """Require a fresh owner attestation before renewing an accepted risk."""
    if not isinstance(body, dict) or set(body) != {"rationale", "review_due_date", "expected_updated", "owner_acknowledged"}:
        raise ValueError("risk review fields are invalid")
    if body["owner_acknowledged"] is not True:
        raise ValueError("risk review requires explicit owner acknowledgement")
    return validate_risk_acceptance({key: body[key] for key in ("rationale", "review_due_date", "expected_updated")})


def validate_remediation(body: object) -> dict:
    fields = {"owner", "due_date", "plan", "verification_note", "expected_updated"}
    if not isinstance(body, dict) or set(body) not in (fields, fields | {"due_change_reason"}):
        raise ValueError("remediation fields are invalid")
    owner, due_date, plan, note = (body[key] for key in ("owner", "due_date", "plan", "verification_note"))
    reason = body.get("due_change_reason", "")
    for label, value, limit, required in (("owner", owner, 80, True), ("plan", plan, 1000, True), ("verification note", note, 1000, False)):
        if (not isinstance(value, str) or len(value) > limit or (required and not value.strip())
                or SECRET.search(value) or EMAIL.search(value)
                or any((unicodedata.category(char) in {"Cc", "Cf"} and char not in ("\n", "\t") or label == "owner" and char in ("\n", "\t")) for char in value)):
            raise ValueError(f"remediation {label} is invalid, too long or contains sensitive data")
    if (not isinstance(reason, str) or len(reason) > 300 or SECRET.search(reason) or EMAIL.search(reason)
            or any(unicodedata.category(char) in {"Cc", "Cf"} and char not in ("\n", "\t") for char in reason)):
        raise ValueError("remediation due-date change reason is invalid or sensitive")
    if due_date is not None:
        if not isinstance(due_date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due_date):
            raise ValueError("remediation due date must be an ISO date or empty")
        try:
            date.fromisoformat(due_date)
        except ValueError as exc:
            raise ValueError("remediation due date is invalid") from exc
    revision = body["expected_updated"]
    if isinstance(revision, bool) or not isinstance(revision, (int, float)) or not math.isfinite(revision) or revision <= 0:
        raise ValueError("remediation revision is invalid")
    return {"owner": owner.strip(), "due_date": due_date, "plan": plan.strip(),
            "verification_note": note.strip(), "due_change_reason": reason.strip(),
            "expected_updated": float(revision)}
PYTHON_RULES = (
    ("python.dynamic-evaluation", "high", re.compile(r"\b(?:eval|exec)\s*\("), "Review dynamic evaluation of input."),
    ("python.pickle-deserialization", "high", re.compile(r"\bpickle\.(?:load|loads)\s*\("), "Avoid deserialising untrusted pickle data."),
    ("python.unsafe-yaml-load", "medium", re.compile(r"\byaml\.load\s*\("), "Use a safe YAML loader for untrusted data."),
    ("python.disabled-tls-verification", "high", re.compile(r"\b(?:verify\s*=\s*False|CERT_NONE)\b"), "Keep TLS certificate verification enabled."),
    ("python.shell-true", "high", re.compile(r"\bsubprocess\.(?:run|Popen|call|check_call|check_output)\s*\([^\n]*\bshell\s*=\s*True"), "Avoid shell execution or strictly separate arguments from shell interpretation."),
    ("python.os-shell", "high", re.compile(r"\bos\.(?:system|popen)\s*\("), "Avoid command-string shell execution; use a bounded argument-vector subprocess only under an approved isolation policy."),
    ("python.hardcoded-secret", "high", re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*['\"][^'\"]{8,}['\"]"), "Move credentials to the approved OS-protected secret store."),
    ("python.archive-extractall", "high", re.compile(r"\b(?:zipfile|tarfile)\.(?:ZipFile|TarFile|open)\s*\([^;\n]*\)\.extractall\s*\(|\b(?:ZipFile|TarFile)\s*\([^;\n]*\)\.extractall\s*\(|\b(?:zipfile|tarfile)\.extractall\s*\("), "Validate every extracted member against the intended destination; reject traversal and link entries."),
    ("python.weak-digest", "medium", re.compile(r"\bhashlib\.(?:md5|sha1)\s*\("), "Do not use collision-prone digests for security decisions; use a modern digest or keyed MAC."),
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


def _passive_https_findings(target: str, header_presence: dict[str, bool]) -> list[dict]:
    """Build only fixed, non-sensitive findings from the six presence flags."""
    checks = {
        "strict-transport-security": "Strict-Transport-Security",
        "x-content-type-options": "X-Content-Type-Options",
        "referrer-policy": "Referrer-Policy",
        "permissions-policy": "Permissions-Policy",
    }
    missing = [label for key, label in checks.items() if not header_presence.get(key, False)]
    if not header_presence.get("content-security-policy-frame-ancestors", False) and not header_presence.get("x-frame-options", False):
        missing.append("Content-Security-Policy frame-ancestors or X-Frame-Options control")
    return [{
        "title": f"Review signal: {label} was not observed",
        "severity": "informational",
        "target": target,
        "source": "OMNI-X passive HTTPS HEAD response-header review",
        "summary": (f"{label} was not observed in the origin's successful HEAD response. "
                    "This is a limited configuration signal, not proof of vulnerability; "
                    "headers may vary by path, response type, CDN or application route."),
        "recommendation": ("Review the applicable response configuration and verify it on the "
                           "relevant page/API routes using an authorised full assessment."),
    } for label in missing]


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
    if "workspace://current" in clean_targets and (engagement != "internal" or clean_targets != ["workspace://current"] or any(method not in {"source_review", "secret_review", "dependency_review", "report_import"} for method in methods)):
        raise ValueError("the current workspace target is available only for internal source, secret, dependency or report review")
    return {"title": title.strip(), "engagement": engagement, "targets": clean_targets,
            "methods": methods, "authorization_expires": float(expires) if attested else None,
            "state": "authorised" if attested else "draft"}


def validate_saved_assessment_create(item: object) -> dict:
    """Recheck the normalised assessment at the persistence boundary.

    The desktop API performs the separate owner-attestation review before it
    calls this path. A saved-shaped dict alone is not proof of authorisation.
    """
    fields = {"title", "engagement", "targets", "methods", "authorization_expires", "state"}
    if not isinstance(item, dict) or set(item) != fields:
        raise ValueError("saved assessment fields are invalid")
    title, engagement, targets, methods = (item[key] for key in ("title", "engagement", "targets", "methods"))
    if (not isinstance(title, str) or not title or title != title.strip()
            or len(title) > 120 or SECRET.search(title)):
        raise ValueError("saved assessment title is invalid")
    if not isinstance(engagement, str) or engagement not in {"internal", "authorised_test"}:
        raise ValueError("saved assessment type is invalid")
    if (not isinstance(targets, list) or not 1 <= len(targets) <= 20
            or any(not isinstance(target, str) or normalize_target(target) != target for target in targets)
            or len(set(targets)) != len(targets)):
        raise ValueError("saved assessment targets are invalid")
    if (not isinstance(methods, list) or not 1 <= len(methods) <= len(METHODS)
            or any(not isinstance(method, str) or method not in METHODS for method in methods)
            or len(set(methods)) != len(methods)):
        raise ValueError("saved assessment methods are invalid")
    if ("workspace://current" in targets and
            (engagement != "internal" or targets != ["workspace://current"]
             or any(method not in {"source_review", "secret_review", "dependency_review", "report_import"} for method in methods))):
        raise ValueError("saved workspace assessment scope is invalid")
    expiry, state = item["authorization_expires"], item["state"]
    if state == "draft":
        if expiry is not None:
            raise ValueError("draft assessment cannot carry an authorisation expiry")
    elif state == "authorised":
        now = time.time()
        if (isinstance(expiry, bool) or not isinstance(expiry, (int, float))
                or not math.isfinite(expiry) or not now < expiry <= now + 366 * 86400):
            raise ValueError("saved assessment requires a current bounded authorisation")
    else:
        raise ValueError("saved assessment initial state is invalid")
    return {"title": title, "engagement": engagement, "targets": list(targets),
            "methods": list(methods), "authorization_expires": float(expiry) if expiry is not None else None,
            "state": state}


def validate_authorization_renewal(body: object, *, draft: bool = False) -> dict:
    """Require fresh owner attestation to extend one exact saved scope."""
    fields = {"expected_updated", "expected_state", "expected_engagement", "expected_targets",
              "expected_methods", "authorization_note", "authorization_expires", "owner_acknowledged"}
    if not isinstance(body, dict) or set(body) != fields or body["owner_acknowledged"] is not True:
        raise ValueError("authorisation renewal requires exact scope and owner acknowledgement")
    revision = body["expected_updated"]
    if isinstance(revision, bool) or not isinstance(revision, (int, float)) or not math.isfinite(revision) or revision <= 0:
        raise ValueError("authorisation renewal revision is invalid")
    state, engagement = body["expected_state"], body["expected_engagement"]
    allowed_states = {"draft"} if draft else {"authorised", "active", "paused"}
    if (not isinstance(state, str) or state not in allowed_states
            or not isinstance(engagement, str) or engagement not in {"internal", "authorised_test"}):
        raise ValueError("authorisation renewal scope is invalid")
    targets, methods = body["expected_targets"], body["expected_methods"]
    if (not isinstance(targets, list) or not 1 <= len(targets) <= 20
            or any(not isinstance(target, str) or normalize_target(target) != target for target in targets)
            or len(set(targets)) != len(targets)
            or not isinstance(methods, list) or not 1 <= len(methods) <= len(METHODS)
            or any(not isinstance(method, str) or method not in METHODS for method in methods)
            or len(set(methods)) != len(methods)):
        raise ValueError("authorisation renewal scope is invalid")
    note, expires = body["authorization_note"], body["authorization_expires"]
    if (not isinstance(note, str) or not 1 <= len(note.strip()) <= 300
            or SECRET.search(note) or EMAIL.search(note)
            or any(unicodedata.category(char) in {"Cc", "Cf"} for char in note)):
        raise ValueError("authorisation renewal reference is invalid or sensitive")
    now = time.time()
    if (isinstance(expires, bool) or not isinstance(expires, (int, float))
            or not math.isfinite(expires) or not now < expires <= now + 366 * 86400):
        raise ValueError("authorisation renewal expiry must be future and within one year")
    return {"expected_updated": float(revision), "expected_state": state,
            "expected_engagement": engagement, "expected_targets": list(targets),
            "expected_methods": list(methods), "authorization_expires": float(expires)}


def review_passive_https_headers(target: object) -> dict:
    """Inspect security header presence with one unauthenticated, DNS-pinned HEAD."""
    from .pinned_http import PinnedHTTP, PinnedTransportError

    try:
        canonical = normalize_target(target)
    except (ValueError, TypeError):
        raise ValueError("passive website review requires an exact HTTPS origin") from None
    parsed = urlsplit(canonical)
    if target != canonical or parsed.scheme != "https" or parsed.path or parsed.query or parsed.fragment:
        raise ValueError("passive website review requires an exact HTTPS origin")
    try:
        literal = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        literal = None
    if literal is not None and not literal.is_global:
        raise ValueError("passive website review cannot target a private or loopback address")
    observed: set[str] = set()
    allowed = {"strict-transport-security", "content-security-policy", "x-content-type-options",
               "referrer-policy", "permissions-policy", "x-frame-options"}

    def collect_headers(_status: int, headers: list[tuple[str, str]]) -> None:
        # Values are deliberately discarded; only the presence of fixed header
        # names is retained, so server data cannot enter logs or the database.
        for name, value in headers:
            if not isinstance(name, str) or name.lower() not in allowed:
                continue
            key = name.lower()
            if key == "content-security-policy":
                # A CSP without frame-ancestors does not prevent framing. Parse
                # only this fixed directive and never persist the raw value.
                if isinstance(value, str) and len(value) <= 8192 and any(
                    directive.strip().split(None, 1)[0:1] and
                    directive.strip().split(None, 1)[0].casefold() == "frame-ancestors"
                    for directive in value.split(";")
                ):
                    observed.add("content-security-policy-frame-ancestors")
            else:
                observed.add(key)

    transport = PinnedHTTP(canonical, (parsed.hostname,), timeout=5)
    try:
        status, _body = transport.request(
            "HEAD", headers={"Accept": "*/*", "Accept-Encoding": "identity",
                             "User-Agent": "OMNI-X-Passive-Review/1.0"},
            max_bytes=1, on_headers=collect_headers,
        )
    except (PinnedTransportError, PermissionError):
        raise ValueError("passive HTTPS header review could not safely reach the authorised origin") from None
    if not 200 <= status < 300:
        raise ValueError("the authorised origin did not return a successful HEAD response")

    header_presence = {key: key in observed for key in (
        "strict-transport-security", "content-security-policy-frame-ancestors", "x-content-type-options",
        "referrer-policy", "permissions-policy", "x-frame-options")}
    findings = _passive_https_findings(canonical, header_presence)
    return {"target": canonical, "method": "HEAD", "status": status,
            "headers": header_presence,
            "findings": findings}


def _redacted_review_path(path: str) -> str:
    """Keep a display hint without retaining credential-shaped path segments."""
    return EMAIL.sub("[REDACTED EMAIL]", SECRET.sub("[REDACTED SECRET]", path))


def _source_pattern_finding(rule_id: str, line: int, file: str | None = None) -> dict:
    details = next(((severity, recommendation) for ident, severity, _pattern, recommendation in PYTHON_RULES
                    if ident == rule_id), None)
    if details is None or isinstance(line, bool) or not isinstance(line, int) or line < 1:
        raise ValueError("source review rule metadata is invalid")
    severity, recommendation = details
    summary = (f"Candidate rule `{rule_id}` matched source line {line}. The file text and matched value are not stored; confirm the behaviour in code review before treating this as a vulnerability."
               if file is None else
               f"Candidate rule `{rule_id}` matched workspace-relative file {file}, line {line}. File text and matched values are not stored; confirm the behaviour in code review before treating this as a vulnerability.")
    return {"title": f"Potential {rule_id} pattern", "severity": severity, "target": "workspace://current",
            "source": f"OMNI-X Python pattern review v1 · line {line}", "summary": summary,
            "recommendation": recommendation, "rule_id": rule_id, "line": line}


def review_python_source(root, relative_path: object, *, max_bytes: int = 2_000_000) -> dict:
    """Run a bounded, read-only pattern review over one Python file in the local workspace."""
    import ast
    from .document_intelligence import DocumentError, DocumentExtractor

    if not isinstance(relative_path, str) or not relative_path.strip() or len(relative_path) > 400 or any(ord(char) < 32 for char in relative_path):
        raise ValueError("source path must identify one workspace-relative Python file")
    try:
        source = DocumentExtractor(root).read_source_text(relative_path, max_bytes=max_bytes)
    except DocumentError as exc:
        raise ValueError(str(exc)) from exc
    lines = source.splitlines()
    matches = []
    for line_number, line in enumerate(lines, 1):
        for rule_id, severity, pattern, recommendation in PYTHON_RULES:
            if pattern.search(line):
                matches.append(_source_pattern_finding(rule_id, line_number))
                if len(matches) >= 50:
                    break
        if len(matches) >= 50:
            break
    # Calls split across lines otherwise hide their arguments from the line
    # patterns. Parse without executing source and retain only rule metadata.
    if len(matches) < 50:
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            tree = None
        if tree is not None:
            # Resolve only literal imports. If a name is rebound or imported
            # twice, leave it unclassified instead of guessing its runtime
            # target. This is a heuristic review, never source execution.
            known_modules = {"os", "subprocess", "pickle", "yaml", "hashlib", "ssl"}
            imported: dict[str, tuple[str, str | None, int]] = {}
            ambiguous: set[str] = set()

            def record_import(name: str, module: str, member: str | None, line: int) -> None:
                if name in imported:
                    ambiguous.add(name)
                else:
                    imported[name] = (module, member, line)

            for import_node in ast.walk(tree):
                if isinstance(import_node, ast.Import):
                    for alias in import_node.names:
                        if alias.name in known_modules:
                            record_import(alias.asname or alias.name, alias.name, None, import_node.lineno)
                elif isinstance(import_node, ast.ImportFrom) and import_node.level == 0 and import_node.module in known_modules:
                    for alias in import_node.names:
                        if alias.name != "*":
                            record_import(alias.asname or alias.name, import_node.module, alias.name, import_node.lineno)
                elif isinstance(import_node, ast.Name) and isinstance(import_node.ctx, ast.Store):
                    ambiguous.add(import_node.id)
                elif isinstance(import_node, ast.arg):
                    ambiguous.add(import_node.arg)
                elif isinstance(import_node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    ambiguous.add(import_node.name)
            for name in ambiguous:
                imported.pop(name, None)
            seen = {(finding["rule_id"], finding["line"]) for finding in matches}
            for node in ast.walk(tree):
                rule_ids: set[str] = set()
                if isinstance(node, ast.Call):
                    function = node.func
                    if isinstance(function, ast.Name) and function.id in {"eval", "exec"}:
                        rule_ids.add("python.dynamic-evaluation")
                    module = member = None
                    if isinstance(function, ast.Name):
                        resolved = imported.get(function.id)
                        if resolved is not None and resolved[2] <= node.lineno:
                            module, member, _ = resolved
                    if isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name):
                        resolved = imported.get(function.value.id)
                        module = resolved[0] if resolved is not None and resolved[1] is None and resolved[2] <= node.lineno else function.value.id
                        member = function.attr
                    if module == "subprocess" and member in {"run", "Popen", "call", "check_call", "check_output"} and any(
                        keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True
                        for keyword in node.keywords
                    ):
                        rule_ids.add("python.shell-true")
                    if module == "os" and member in {"system", "popen"}:
                        rule_ids.add("python.os-shell")
                    if module == "pickle" and member in {"load", "loads"}:
                        rule_ids.add("python.pickle-deserialization")
                    if module == "yaml" and member == "load":
                        rule_ids.add("python.unsafe-yaml-load")
                    if module == "ssl" and member == "_create_unverified_context":
                        # Require an explicit, unambiguous import for this rule.
                        name = (function.id if isinstance(function, ast.Name) else
                                function.value.id if isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name) else None)
                        if name in imported:
                            rule_ids.add("python.disabled-tls-verification")
                    if module == "hashlib" and member in {"md5", "sha1"}:
                        rule_ids.add("python.weak-digest")
                    if any(keyword.arg == "verify" and isinstance(keyword.value, ast.Constant) and keyword.value.value is False
                           for keyword in node.keywords):
                        rule_ids.add("python.disabled-tls-verification")
                elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    if len(node.value.value) >= 8 and any(
                        isinstance(target, ast.Name) and re.fullmatch(r"(?i)(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)", target.id)
                        for target in node.targets
                    ):
                        rule_ids.add("python.hardcoded-secret")
                for rule_id in sorted(rule_ids):
                    key = (rule_id, node.lineno)
                    # A line pattern may have matched an argument below the
                    # call site. Keep that finding rather than report the same
                    # call twice at two different line numbers.
                    if key in seen or any(
                        finding["rule_id"] == rule_id and node.lineno <= finding["line"] <= node.end_lineno
                        for finding in matches
                    ):
                        continue
                    matches.append(_source_pattern_finding(rule_id, node.lineno))
                    seen.add(key)
                    if len(matches) >= 50:
                        break
                if len(matches) >= 50:
                    break
    matches.sort(key=lambda finding: (finding["line"], finding["rule_id"]))
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    return {"path": relative_path.replace("\\", "/"), "sha256": digest, "bytes": len(source.encode("utf-8")),
            "line_count": len(lines), "rule_set": "omnix-python-patterns-v4", "findings": matches}


_REQUIREMENT_RULES = {
    "requirements.unpinned-version": ("medium", "Use an exact reviewed version pin for this dependency."),
    "requirements.wildcard-version": ("medium", "Replace the wildcard with an exact reviewed version pin."),
    "requirements.direct-reference": ("medium", "Review and pin this direct source reference by immutable digest."),
    "requirements.editable-install": ("medium", "Review this editable source and pin a reproducible release."),
    "requirements.index-option": ("medium", "Review the configured package source and its credential handling."),
    "requirements.nested-file": ("informational", "Review the included requirements file separately; it was not followed."),
    "requirements.unparsed-line": ("informational", "Review this unsupported requirements syntax manually."),
}
_EXACT_REQUIREMENT = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9_.-]*(?:\[[A-Za-z0-9_,.-]+\])?\s*==\s*"
    r"[A-Za-z0-9][A-Za-z0-9_.!+-]*(?:\s*;[^#]*)?(?:\s+--hash=sha256:[a-fA-F0-9]{64})*$"
)


def _requirement_finding(rule_id: str, line: int) -> dict:
    if rule_id not in _REQUIREMENT_RULES or isinstance(line, bool) or not isinstance(line, int) or line < 1:
        raise ValueError("requirements review rule metadata is invalid")
    severity, recommendation = _REQUIREMENT_RULES[rule_id]
    return {"title": f"Potential {rule_id} configuration", "severity": severity,
            "target": "workspace://current", "source": f"OMNI-X local requirements review v1 · line {line}",
            "summary": (f"Heuristic rule `{rule_id}` matched requirements line {line}. "
                        "Package names, source text and values were not retained; review the line before treating this as a risk."),
            "recommendation": recommendation, "rule_id": rule_id, "line": line}


def review_python_requirements(root, relative_path: object, *, max_bytes: int = 512_000) -> dict:
    """Read one exact local requirements.txt; never resolve packages or indexes."""
    from .document_intelligence import DocumentError, DocumentExtractor

    if (not isinstance(relative_path, str) or not relative_path or len(relative_path) > 400
            or SECRET.search(relative_path) or EMAIL.search(relative_path)
            or any(unicodedata.category(char) in {"Cc", "Cf"} for char in relative_path)):
        raise ValueError("requirements review path is invalid or sensitive")
    portable = relative_path.replace("\\", "/")
    parts = portable.split("/")
    if (portable.startswith("/") or any(part in {"", ".", ".."} for part in parts)
            or ":" in portable or parts[-1].casefold() != "requirements.txt"):
        raise ValueError("requirements review requires one workspace-relative requirements.txt")
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not 1 <= max_bytes <= 512_000:
        raise ValueError("requirements review size limit is invalid")
    try:
        raw = DocumentExtractor(Path(root)).read_bytes(portable, max_bytes=max_bytes)
        source = raw.decode("utf-8-sig")
    except (DocumentError, UnicodeDecodeError) as exc:
        raise ValueError("requirements file is unavailable, redirected or not UTF-8") from exc
    if "\x00" in source:
        raise ValueError("requirements file contains unsupported control data")
    lines = source.splitlines()
    if len(lines) > 10_000:
        raise ValueError("requirements file exceeds its line limit")
    findings = []
    candidates = 0
    for number, original in enumerate(lines, 1):
        line = original.strip()
        if not line or line.startswith("#"):
            continue
        if "://" not in line:
            line = re.split(r"\s+#", line, maxsplit=1)[0].rstrip()
        if re.match(r"^(?:-r|--requirement|-c|--constraint)(?:\s|=|$)", line):
            rule = "requirements.nested-file"
        elif re.match(r"^(?:-e|--editable)(?:\s|=|$)", line):
            rule = "requirements.editable-install"
        elif re.match(r"^(?:-i|-f|--index-url|--extra-index-url|--find-links|--trusted-host)(?:\s|=|$)", line):
            rule = "requirements.index-option"
        elif "://" in line or re.search(r"\s@\s", line) or line.startswith(("git+", "hg+", "svn+")):
            rule = "requirements.direct-reference"
        elif re.search(r"==\s*[^\s;]*\*", line):
            rule = "requirements.wildcard-version"
        elif _EXACT_REQUIREMENT.fullmatch(line):
            continue
        elif re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]*(?:\[[A-Za-z0-9_,.-]+\])?(?:\s|[<>=!~]|$)", line):
            rule = "requirements.unpinned-version"
        else:
            rule = "requirements.unparsed-line"
        candidates += 1
        if len(findings) < 50:
            findings.append(_requirement_finding(rule, number))
    return {"path": portable, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
            "line_count": len(lines), "rule_set": "omnix-requirements-heuristics-v1",
            "candidate_count": candidates, "truncated": candidates > len(findings), "findings": findings}


_PYPROJECT_RULES = {
    "pyproject.direct-reference": ("medium", "Review the exact source and use a reproducible, trusted release."),
    "pyproject.unpinned-dependency": ("medium", "Review the version range and use a reproducible constraint or lockfile."),
    "pyproject.dynamic-dependencies": ("informational", "Review the build backend's generated dependencies separately; this local check cannot inspect them."),
}
_PYPROJECT_SECTIONS = frozenset({"build-system.requires", "project.dependencies", "project.optional-dependencies", "project.dynamic"})
_PYPROJECT_EXACT_PIN = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9_.-]*(?:\[[A-Za-z0-9_,.-]+\])?\s*==\s*"
    r"[A-Za-z0-9][A-Za-z0-9_.!+-]*(?:\s*;[^#]*)?$"
)


def _pyproject_finding(rule_id: str, section: str, entry: int) -> dict:
    if (rule_id not in _PYPROJECT_RULES or section not in _PYPROJECT_SECTIONS
            or type(entry) is not int or not 1 <= entry <= 500):
        raise ValueError("pyproject review rule metadata is invalid")
    severity, recommendation = _PYPROJECT_RULES[rule_id]
    return {"title": f"Potential {rule_id} configuration", "severity": severity,
            "target": "workspace://current", "source": "OMNI-X local pyproject review v1",
            "summary": (f"Heuristic rule `{rule_id}` matched declaration {entry} in [{section}]. "
                        "Dependency names and values were not retained; review the manifest before treating this as a risk."),
            "recommendation": recommendation, "rule_id": rule_id, "section": section, "entry": entry}


def review_python_pyproject(root, relative_path: object, *, max_bytes: int = 512_000) -> dict:
    """Parse one exact PEP 621 pyproject without resolving or installing anything."""
    from .document_intelligence import DocumentError, DocumentExtractor

    if (not isinstance(relative_path, str) or not relative_path or len(relative_path) > 400
            or SECRET.search(relative_path) or EMAIL.search(relative_path)
            or any(unicodedata.category(char) in {"Cc", "Cf"} for char in relative_path)):
        raise ValueError("pyproject review path is invalid or sensitive")
    portable = relative_path.replace("\\", "/")
    if (portable.startswith("/") or ":" in portable or portable.split("/")[-1].casefold() != "pyproject.toml"
            or any(part in {"", ".", ".."} for part in portable.split("/"))):
        raise ValueError("pyproject review requires one workspace-relative pyproject.toml")
    if type(max_bytes) is not int or not 1 <= max_bytes <= 512_000:
        raise ValueError("pyproject review size limit is invalid")
    try:
        raw = DocumentExtractor(Path(root)).read_bytes(portable, max_bytes=max_bytes, manifest_review=True)
        source = raw.decode("utf-8-sig")
        document = tomllib.loads(source)
    except (DocumentError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError("pyproject file is unavailable, redirected or invalid UTF-8 TOML") from exc
    if "\x00" in source or len(source.splitlines()) > 10_000:
        raise ValueError("pyproject file contains unsupported control data or too many lines")
    project = document.get("project", {})
    build = document.get("build-system", {})
    if not isinstance(project, dict) or not isinstance(build, dict):
        raise ValueError("pyproject dependency sections are invalid")
    optional = project.get("optional-dependencies", {})
    if not isinstance(optional, dict) or len(optional) > 50:
        raise ValueError("pyproject optional dependency groups are invalid or too numerous")
    dynamic = project.get("dynamic", [])
    if not isinstance(dynamic, list) or any(not isinstance(item, str) for item in dynamic):
        raise ValueError("pyproject dynamic declarations are invalid")
    sections = [("build-system.requires", build.get("requires", [])),
                ("project.dependencies", project.get("dependencies", []))]
    sections.extend(("project.optional-dependencies", optional[key]) for key in sorted(optional))
    entries = []
    for section, values in sections:
        if not isinstance(values, list) or len(values) > 500:
            raise ValueError("pyproject dependency declarations are invalid or too numerous")
        for value in values:
            if not isinstance(value, str) or not 1 <= len(value) <= 500 or any(unicodedata.category(char) in {"Cc", "Cf"} for char in value):
                raise ValueError("pyproject dependency declaration is invalid")
            entries.append((section, value.strip()))
    dynamic_dependencies = any(item in {"dependencies", "optional-dependencies"} for item in dynamic)
    if len(entries) + int(dynamic_dependencies) > 500 or len(dynamic) > 50:
        raise ValueError("pyproject dependency declarations are too numerous")
    if not entries and not dynamic_dependencies:
        raise ValueError("pyproject has no supported PEP 621 or build dependency declarations")
    findings = []
    candidates = 0
    for entry, (section, value) in enumerate(entries, 1):
        if "://" in value or " @ " in value or value.startswith(("git+", "hg+", "svn+")):
            rule = "pyproject.direct-reference"
        elif _PYPROJECT_EXACT_PIN.fullmatch(value):
            continue
        else:
            rule = "pyproject.unpinned-dependency"
        candidates += 1
        if len(findings) < 50:
            findings.append(_pyproject_finding(rule, section, entry))
    if dynamic_dependencies:
        candidates += 1
        if len(findings) < 50:
            findings.append(_pyproject_finding("pyproject.dynamic-dependencies", "project.dynamic", len(entries) + 1))
    return {"path": portable, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
            "line_count": len(source.splitlines()), "rule_set": "omnix-pyproject-heuristics-v1",
            "declaration_count": len(entries) + int(dynamic_dependencies),
            "candidate_count": candidates, "truncated": candidates > len(findings), "findings": findings}


_PACKAGE_JSON_RULES = {
    "npm.non-registry-reference": ("informational", "Review this package source and its integrity before installing from a trusted lockfile."),
    "npm.version-range": ("medium", "Review the allowed version range and use a reproducible lockfile in deployment."),
}
_PACKAGE_JSON_SECTIONS = frozenset({"dependencies", "devDependencies", "optionalDependencies"})
_NPM_EXACT_VERSION = re.compile(
    r"^(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
    r"(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)


def _package_json_finding(rule_id: str, section: str, entry: int) -> dict:
    if (rule_id not in _PACKAGE_JSON_RULES or section not in _PACKAGE_JSON_SECTIONS
            or type(entry) is not int or not 1 <= entry <= 500):
        raise ValueError("package.json review rule metadata is invalid")
    severity, recommendation = _PACKAGE_JSON_RULES[rule_id]
    return {"title": f"Potential {rule_id} configuration", "severity": severity,
            "target": "workspace://current", "source": "OMNI-X local package.json review v1",
            "summary": (f"Heuristic rule `{rule_id}` matched declaration {entry} in [{section}]. "
                        "Package names and values were not retained; inspect the manifest and lockfile before treating this as a risk."),
            "recommendation": recommendation, "rule_id": rule_id, "section": section, "entry": entry}


def review_npm_package_json(root, relative_path: object, *, max_bytes: int = 512_000) -> dict:
    """Review one exact package.json; never resolve, install or execute packages."""
    from .document_intelligence import DocumentError, DocumentExtractor

    if (not isinstance(relative_path, str) or not relative_path or len(relative_path) > 400
            or SECRET.search(relative_path) or EMAIL.search(relative_path)
            or any(unicodedata.category(char) in {"Cc", "Cf"} for char in relative_path)):
        raise ValueError("package.json review path is invalid or sensitive")
    portable = relative_path.replace("\\", "/")
    if (portable.startswith("/") or ":" in portable or portable.split("/")[-1].casefold() != "package.json"
            or any(part in {"", ".", ".."} for part in portable.split("/"))):
        raise ValueError("package.json review requires one workspace-relative package.json")
    if type(max_bytes) is not int or not 1 <= max_bytes <= 512_000:
        raise ValueError("package.json review size limit is invalid")

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("package.json has duplicate keys")
            result[key] = value
        return result

    def reject_constant(_value):
        raise ValueError("package.json contains unsupported numeric data")

    try:
        raw = DocumentExtractor(Path(root)).read_bytes(portable, max_bytes=max_bytes)
        source = raw.decode("utf-8-sig")
        document = json.loads(source, object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (DocumentError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("package.json is unavailable, redirected or invalid UTF-8 JSON") from exc
    if (not isinstance(document, dict) or "\x00" in source or len(source.splitlines()) > 10_000):
        raise ValueError("package.json is invalid or exceeds the line limit")
    entries = []
    for section in ("dependencies", "devDependencies", "optionalDependencies"):
        declarations = document.get(section, {})
        if not isinstance(declarations, dict) or len(declarations) > 500:
            raise ValueError("package.json dependency declarations are invalid or too numerous")
        for name in sorted(declarations):
            value = declarations[name]
            if (not isinstance(name, str) or not 1 <= len(name) <= 200
                    or not isinstance(value, str) or not 1 <= len(value) <= 500
                    or any(unicodedata.category(char) in {"Cc", "Cf"} for char in name + value)):
                raise ValueError("package.json dependency declaration is invalid")
            entries.append((section, value.strip()))
    if not 1 <= len(entries) <= 500:
        raise ValueError("package.json has no supported dependencies or exceeds the declaration limit")
    findings = []
    candidates = 0
    for entry, (section, value) in enumerate(entries, 1):
        if value.startswith(("file:", "link:", "workspace:", "git+", "github:", "http:", "https:", "npm:")) or "://" in value:
            rule = "npm.non-registry-reference"
        elif _NPM_EXACT_VERSION.fullmatch(value):
            continue
        else:
            rule = "npm.version-range"
        candidates += 1
        if len(findings) < 50:
            findings.append(_package_json_finding(rule, section, entry))
    return {"path": portable, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
            "line_count": len(source.splitlines()), "rule_set": "omnix-package-json-heuristics-v1",
            "declaration_count": len(entries), "candidate_count": candidates,
            "truncated": candidates > len(findings), "findings": findings}


_NPM_LOCK_RULES = {
    "npm-lock.root-mismatch": ("medium", "Review the manifest and lockfile root declarations, then regenerate the lockfile through an approved local workflow."),
    "npm-lock.package-missing": ("medium", "Review why this direct dependency has no package entry in the saved lockfile."),
    "npm-lock.registry-metadata-missing": ("informational", "Review the locked registry package metadata; this check cannot establish artefact integrity."),
    "npm-lock.non-registry-source": ("informational", "Review this non-registry source separately; registry integrity metadata is not expected here."),
}


def _npm_lock_finding(rule_id: str, section: str, entry: int) -> dict:
    if (rule_id not in _NPM_LOCK_RULES or section not in _PACKAGE_JSON_SECTIONS
            or type(entry) is not int or not 1 <= entry <= 500):
        raise ValueError("package-lock review rule metadata is invalid")
    severity, recommendation = _NPM_LOCK_RULES[rule_id]
    return {"title": f"Potential {rule_id} configuration", "severity": severity,
            "target": "workspace://current", "source": "OMNI-X local package-lock corroboration v1",
            "summary": (f"Heuristic rule `{rule_id}` matched declaration {entry} in [{section}]. "
                        "Package names, versions, URLs and file text were not retained. This is a static consistency signal, not proof of vulnerability or integrity."),
            "recommendation": recommendation, "rule_id": rule_id, "section": section, "entry": entry}


def review_npm_lockfile(root, manifest_path: object) -> dict:
    """Corroborate one package.json with its neighbouring v2/v3 lockfile, read-only."""
    from .document_intelligence import DocumentError, DocumentExtractor

    if (not isinstance(manifest_path, str) or not 1 <= len(manifest_path) <= 400
            or SECRET.search(manifest_path) or EMAIL.search(manifest_path)
            or any(unicodedata.category(char) in {"Cc", "Cf"} for char in manifest_path)):
        raise ValueError("package-lock review path is invalid or sensitive")
    portable = manifest_path.replace("\\", "/")
    if (portable.startswith("/") or ":" in portable or portable.split("/")[-1].casefold() != "package.json"
            or any(part in {"", ".", ".."} for part in portable.split("/"))):
        raise ValueError("package-lock review requires one workspace-relative package.json")
    lock_path = "/".join(portable.split("/")[:-1] + ["package-lock.json"])

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("manifest or lockfile has duplicate keys")
            result[key] = value
        return result

    def reject_constant(_value):
        raise ValueError("manifest or lockfile contains unsupported numeric data")

    try:
        reader = DocumentExtractor(Path(root))
        manifest_raw = reader.read_bytes(portable, max_bytes=512_000)
        lock_raw = reader.read_bytes(lock_path, max_bytes=2_000_000)
        manifest_text, lock_text = manifest_raw.decode("utf-8-sig"), lock_raw.decode("utf-8-sig")
        manifest = json.loads(manifest_text, object_pairs_hook=unique_object, parse_constant=reject_constant)
        lock = json.loads(lock_text, object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (DocumentError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("package manifest or lockfile is unavailable, redirected or invalid UTF-8 JSON") from exc
    if (not isinstance(manifest, dict) or not isinstance(lock, dict)
            or "\x00" in manifest_text or "\x00" in lock_text
            or len(manifest_text.splitlines()) > 10_000 or len(lock_text.splitlines()) > 100_000
            or type(lock.get("lockfileVersion")) is not int or lock["lockfileVersion"] not in {2, 3}
            or not isinstance(lock.get("packages"), dict) or len(lock["packages"]) > 20_000
            or not isinstance(lock["packages"].get(""), dict)):
        raise ValueError("package-lock v2/v3 root metadata is invalid or exceeds the review limit")
    root_entry = lock["packages"][""]
    entries = []
    for section in ("dependencies", "devDependencies", "optionalDependencies"):
        declared = manifest.get(section, {})
        locked = root_entry.get(section, {})
        if (not isinstance(declared, dict) or not isinstance(locked, dict)
                or len(declared) > 500 or len(locked) > 500):
            raise ValueError("package-lock root dependency declarations are invalid or too numerous")
        for name in sorted(declared):
            spec = declared[name]
            if (not isinstance(name, str) or not 1 <= len(name) <= 200
                    or not isinstance(spec, str) or not 1 <= len(spec) <= 500
                    or any(unicodedata.category(char) in {"Cc", "Cf"} for char in name + spec)):
                raise ValueError("package manifest dependency declaration is invalid")
            entries.append((section, name, spec, locked.get(name)))
    if not 1 <= len(entries) <= 500:
        raise ValueError("package manifest has no supported dependencies or exceeds the declaration limit")
    findings = []
    candidates = 0
    for entry, (section, name, spec, locked_spec) in enumerate(entries, 1):
        resolved = lock["packages"].get("node_modules/" + name)
        non_registry = spec.startswith(("file:", "link:", "workspace:", "git+", "github:", "http:", "https:", "npm:")) or "://" in spec
        if locked_spec != spec:
            rule = "npm-lock.root-mismatch"
        elif non_registry:
            rule = "npm-lock.non-registry-source"
        elif not isinstance(resolved, dict):
            rule = "npm-lock.package-missing"
        elif (not isinstance(resolved.get("version"), str) or not _NPM_EXACT_VERSION.fullmatch(resolved["version"])
              or not isinstance(resolved.get("integrity"), str)
              or not re.fullmatch(r"sha(?:256|384|512)-[A-Za-z0-9+/]+={0,2}", resolved["integrity"])):
            rule = "npm-lock.registry-metadata-missing"
        else:
            continue
        candidates += 1
        if len(findings) < 50:
            findings.append(_npm_lock_finding(rule, section, entry))
    return {"path": portable, "sha256": hashlib.sha256(manifest_raw).hexdigest(), "bytes": len(manifest_raw),
            "lock_sha256": hashlib.sha256(lock_raw).hexdigest(), "lock_bytes": len(lock_raw),
            "line_count": len(manifest_text.splitlines()), "rule_set": "omnix-package-lock-corroboration-v1",
            "declaration_count": len(entries), "candidate_count": candidates,
            "truncated": candidates > len(findings), "findings": findings}


def review_python_dependency_manifest(root, relative_path: object) -> dict:
    if isinstance(relative_path, str):
        filename = relative_path.replace("\\", "/").split("/")[-1].casefold()
        if filename == "pyproject.toml":
            return review_python_pyproject(root, relative_path)
        if filename == "package.json":
            return review_npm_package_json(root, relative_path)
    return review_python_requirements(root, relative_path)


def _dependency_review_provenance(event: dict) -> dict:
    try:
        review = json.loads(event.get("detail", ""))
    except (AttributeError, TypeError, ValueError):
        raise ValueError("assessment dependency provenance is invalid") from None
    legacy_fields = {"path", "sha256", "bytes", "line_count", "rule_set",
                     "candidate_count", "truncated", "findings_recorded"}
    lock_review = isinstance(review, dict) and review.get("rule_set") == "omnix-package-lock-corroboration-v1"
    structured = isinstance(review, dict) and review.get("rule_set") in {
        "omnix-pyproject-heuristics-v1", "omnix-package-json-heuristics-v1", "omnix-package-lock-corroboration-v1"}
    if (not isinstance(review, dict)
            or set(review) != (legacy_fields | ({"declaration_count"} if structured else set())
                                   | ({"lock_sha256", "lock_bytes"} if lock_review else set()))
            or not isinstance(review["path"], str) or not 1 <= len(review["path"]) <= 400
            or any(not char.isprintable() for char in review["path"])
            or not isinstance(review["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", review["sha256"])
            or review["rule_set"] not in {"omnix-requirements-heuristics-v1", "omnix-pyproject-heuristics-v1",
                                          "omnix-package-json-heuristics-v1", "omnix-package-lock-corroboration-v1"}
            or lock_review and (not isinstance(review["lock_sha256"], str)
                                or not re.fullmatch(r"[a-f0-9]{64}", review["lock_sha256"])
                                or type(review["lock_bytes"]) is not int or not 0 <= review["lock_bytes"] <= 2_000_000)
            or type(review["truncated"]) is not bool
            or any(type(review[key]) is not int for key in ("bytes", "line_count", "candidate_count", "findings_recorded"))
            or not 0 <= review["bytes"] <= 512_000
            or not 0 <= review["line_count"] <= 10_000
            or not 0 <= review["findings_recorded"] <= 50
            or structured and (type(review["declaration_count"]) is not int
                               or not 1 <= review["declaration_count"] <= 500)
            or not review["findings_recorded"] <= review["candidate_count"] <= (
                review["declaration_count"] if structured else review["line_count"])
            or review["truncated"] != (review["candidate_count"] > review["findings_recorded"])):
        raise ValueError("assessment dependency provenance is invalid")
    return review


def compare_saved_requirements_review(root, assessment: dict, relative_path: object) -> dict:
    """Compare the exact local file with its latest saved review without writing."""
    if (not isinstance(assessment, dict) or assessment.get("engagement") != "internal"
            or assessment.get("targets") != ["workspace://current"]
            or not isinstance(assessment.get("methods"), list)
            or "dependency_review" not in assessment["methods"]
            or assessment.get("state") not in {"authorised", "active"}
            or isinstance(assessment.get("authorization_expires"), bool)
            or not isinstance(assessment.get("authorization_expires"), (int, float))
            or not math.isfinite(assessment["authorization_expires"])
            or assessment["authorization_expires"] <= time.time()):
        raise ValueError("current internal workspace dependency-review authorisation is required")
    if ("report_events" not in assessment or not isinstance(assessment["report_events"], list)
            or "dependency_review_completed" in assessment.get("report_events_truncated", [])):
        raise ValueError("complete saved requirements-review provenance is required")
    current = review_python_dependency_manifest(root, relative_path)
    baseline = None
    for event in reversed(assessment["report_events"]):
        if not isinstance(event, dict) or event.get("kind") != "dependency_review_completed":
            continue
        candidate = _dependency_review_provenance(event)
        if candidate["path"] == current["path"] and candidate["rule_set"] == current["rule_set"]:
            baseline = candidate
            break
    if baseline is None:
        raise ValueError("a saved review of this exact requirements file is unavailable")
    unchanged = (baseline["rule_set"] == current["rule_set"]
                 and baseline["sha256"] == current["sha256"]
                 and baseline["candidate_count"] == current["candidate_count"]
                 and baseline["truncated"] == current["truncated"]
                 and ("declaration_count" not in current or baseline.get("declaration_count") == current["declaration_count"]))
    return {"path": current["path"], "rule_set": current["rule_set"],
            "baseline_sha256": baseline["sha256"], "current_sha256": current["sha256"],
            "baseline_candidate_count": baseline["candidate_count"],
            "current_candidate_count": current["candidate_count"],
            "baseline_truncated": baseline["truncated"], "current_truncated": current["truncated"],
            "status": "unchanged" if unchanged else "changed_requires_owner_review",
            "finding_states_changed": False,
            "provenance": "bounded_read_only_local_comparison_not_fix_verification"}


def compare_saved_npm_lockfile(root, assessment: dict, manifest_path: object) -> dict:
    """Re-read both exact files against saved lock corroboration; never alter findings."""
    if (not isinstance(assessment, dict) or assessment.get("engagement") != "internal"
            or assessment.get("targets") != ["workspace://current"]
            or not isinstance(assessment.get("methods"), list)
            or "dependency_review" not in assessment["methods"]
            or assessment.get("state") not in {"authorised", "active"}
            or type(assessment.get("authorization_expires")) not in {int, float}
            or not math.isfinite(assessment["authorization_expires"])
            or assessment["authorization_expires"] <= time.time()):
        raise ValueError("current internal workspace dependency-review authorisation is required")
    if (not isinstance(assessment.get("report_events"), list)
            or "dependency_review_completed" in assessment.get("report_events_truncated", [])):
        raise ValueError("complete saved lockfile-review provenance is required")
    current = review_npm_lockfile(root, manifest_path)
    baseline = None
    for event in reversed(assessment["report_events"]):
        if not isinstance(event, dict) or event.get("kind") != "dependency_review_completed":
            continue
        candidate = _dependency_review_provenance(event)
        if candidate["path"] == current["path"] and candidate["rule_set"] == current["rule_set"]:
            baseline = candidate
            break
    if baseline is None:
        raise ValueError("a saved lockfile review of this exact manifest is unavailable")
    unchanged = (baseline["sha256"] == current["sha256"]
                 and baseline["lock_sha256"] == current["lock_sha256"]
                 and baseline["declaration_count"] == current["declaration_count"]
                 and baseline["candidate_count"] == current["candidate_count"]
                 and baseline["truncated"] == current["truncated"])
    return {"path": current["path"], "rule_set": current["rule_set"],
            "baseline_sha256": baseline["sha256"], "current_sha256": current["sha256"],
            "baseline_lock_sha256": baseline["lock_sha256"], "current_lock_sha256": current["lock_sha256"],
            "baseline_candidate_count": baseline["candidate_count"], "current_candidate_count": current["candidate_count"],
            "baseline_truncated": baseline["truncated"], "current_truncated": current["truncated"],
            "status": "unchanged" if unchanged else "changed_requires_owner_review",
            "finding_states_changed": False,
            "provenance": "bounded_read_only_local_lockfile_comparison_not_integrity_or_fix_verification"}


def _secret_candidate_finding(line: int, file: str | None = None) -> dict:
    location = f"workspace-relative file {file}, line {line}" if file is not None else f"source line {line}"
    finding = {
        "title": "Potential literal credential assignment", "severity": "high",
        "target": "workspace://current", "source": f"OMNI-X local Python secret review v1 · line {line}",
        "summary": (f"Candidate rule `python.literal-secret-assignment` matched {location}. "
                    "The matched value and source text were not retained. Check whether this is a real secret before triage."),
        "recommendation": "Replace any real embedded credential with the approved OS-protected secret store and rotate it if exposed.",
        "rule_id": "python.literal-secret-assignment", "line": line,
    }
    if file is not None:
        finding["file"] = file
    return finding


def review_python_secret_candidates(root, relative_path: object, *, max_bytes: int = 512_000) -> dict:
    """Inspect one Python file locally; return metadata only, never matched values."""
    from .document_intelligence import DocumentError, DocumentExtractor
    from .guardian_isolated_worker import candidate_lines

    if (not isinstance(relative_path, str) or not relative_path.strip() or len(relative_path) > 400
            or any(ord(char) < 32 for char in relative_path) or SECRET.search(relative_path)
            or EMAIL.search(relative_path)):
        raise ValueError("secret review path is invalid")
    try:
        source = DocumentExtractor(root).read_source_text(relative_path, max_bytes=max_bytes)
    except DocumentError as exc:
        raise ValueError(str(exc)) from exc
    findings = [_secret_candidate_finding(line) for line in candidate_lines(source)]
    encoded = source.encode("utf-8")
    return {"path": relative_path.replace("\\", "/"), "sha256": hashlib.sha256(encoded).hexdigest(),
            "bytes": len(encoded), "line_count": len(source.splitlines()),
            "rule_set": "omnix-python-secret-candidates-v1", "findings": findings}


def source_review_rule_counts(findings: list, kind: str) -> dict[str, int]:
    """Count only fixed local rule identifiers, excluding paths and source text."""
    allowed = ({"python.literal-secret-assignment"} if kind == "secret"
               else {rule[0] for rule in PYTHON_RULES} if kind == "source" else set())
    if not allowed or not isinstance(findings, list) or len(findings) > 50:
        raise ValueError("source review rule metadata is invalid")
    counts = {}
    for finding in findings:
        rule = finding.get("rule_id") if isinstance(finding, dict) else None
        if not isinstance(rule, str) or rule not in allowed:
            raise ValueError("source review rule metadata is invalid")
        counts[rule] = counts.get(rule, 0) + 1
    return dict(sorted(counts.items()))


def _source_rule_deltas(baseline: dict, current: dict, kind: str) -> list[dict] | None:
    if "rule_counts" not in baseline:
        return None
    counts = baseline["rule_counts"]
    allowed = ({"python.literal-secret-assignment"} if kind == "secret" else {rule[0] for rule in PYTHON_RULES})
    if (not isinstance(counts, dict) or any(key not in allowed or type(value) is not int or not 1 <= value <= 50
                                           for key, value in counts.items())
            or sum(counts.values()) != baseline["finding_count"]):
        raise ValueError("saved source review rule counts are invalid")
    latest = source_review_rule_counts(current["findings"], kind)
    return [{"rule_id": key, "baseline": counts.get(key, 0), "current": latest.get(key, 0)}
            for key in sorted(counts.keys() | latest.keys())]


def compare_saved_python_review(root, assessment: dict, relative_path: object, kind: object) -> dict:
    """Re-read one authorised local file against its last recorded review, without writing findings."""
    if not isinstance(kind, str) or kind not in {"source", "secret"} or not isinstance(assessment, dict):
        raise ValueError("review comparison kind is invalid")
    method = "source_review" if kind == "source" else "secret_review"
    if (assessment.get("engagement") != "internal" or assessment.get("targets") != ["workspace://current"]
            or method not in assessment.get("methods", []) or assessment.get("state") not in {"authorised", "active"}
            or isinstance(assessment.get("authorization_expires"), bool)
            or not isinstance(assessment.get("authorization_expires"), (int, float))
            or not math.isfinite(assessment["authorization_expires"])
            or assessment["authorization_expires"] <= time.time()):
        raise ValueError("current internal workspace authorisation is required for review comparison")
    event_kind = "source_review_completed" if kind == "source" else "secret_review_completed"
    events = assessment.get("report_events")
    if (not isinstance(events, list) or len(events) > 200
            or event_kind in assessment.get("report_events_truncated", [])):
        raise ValueError("complete saved file-review provenance is required")
    current = (review_python_source(root, relative_path) if kind == "source"
               else review_python_secret_candidates(root, relative_path))
    baseline = None
    for event in reversed(events):
        if not isinstance(event, dict) or event.get("kind") != event_kind:
            continue
        try:
            candidate = json.loads(event.get("detail", ""))
        except (TypeError, ValueError):
            continue
        path_matches = (candidate.get("path_sha256") == hashlib.sha256(current["path"].encode("utf-8")).hexdigest()
                        if isinstance(candidate, dict) and "path_sha256" in candidate else
                        isinstance(candidate, dict) and candidate.get("path") == current["path"])
        if (isinstance(candidate, dict) and path_matches
                and candidate.get("rule_set") == current["rule_set"]
                and isinstance(candidate.get("sha256"), str) and re.fullmatch(r"[a-f0-9]{64}", candidate["sha256"])
                and isinstance(candidate.get("finding_count"), int) and not isinstance(candidate["finding_count"], bool)
                and 0 <= candidate["finding_count"] <= 50):
            baseline = candidate
            break
    if baseline is None:
        raise ValueError("a saved review of this exact file and rule set is unavailable")
    changed = current["sha256"] != baseline["sha256"] or len(current["findings"]) != baseline["finding_count"]
    return {"path": current["path"], "rule_set": current["rule_set"],
            "baseline_sha256": baseline["sha256"], "current_sha256": current["sha256"],
            "baseline_candidate_count": baseline["finding_count"], "current_candidate_count": len(current["findings"]),
            "rule_deltas": _source_rule_deltas(baseline, current, kind),
            "status": "changed_requires_owner_review" if changed else "unchanged",
            "finding_states_changed": False,
            "provenance": "bounded_read_only_local_comparison_not_fix_verification"}


def compare_saved_python_directory_review(root, assessment: dict, relative_directory: object, kind: object) -> dict:
    """Recheck the last saved bounded directory review without changing findings."""
    if not isinstance(kind, str) or kind not in {"source", "secret"} or not isinstance(assessment, dict):
        raise ValueError("directory review comparison kind is invalid")
    method = "source_review" if kind == "source" else "secret_review"
    if (assessment.get("engagement") != "internal" or assessment.get("targets") != ["workspace://current"]
            or method not in assessment.get("methods", []) or assessment.get("state") not in {"authorised", "active"}
            or isinstance(assessment.get("authorization_expires"), bool)
            or not isinstance(assessment.get("authorization_expires"), (int, float))
            or not math.isfinite(assessment["authorization_expires"])
            or assessment["authorization_expires"] <= time.time()):
        raise ValueError("current internal workspace authorisation is required for directory comparison")
    current = review_python_directory(root, relative_directory, secret_candidates=kind == "secret")
    path_digest = hashlib.sha256(current["path"].encode("utf-8")).hexdigest()
    event_kind = "source_review_completed" if kind == "source" else "secret_review_completed"
    events = assessment.get("report_events")
    if (not isinstance(events, list) or len(events) > 200
            or event_kind in assessment.get("report_events_truncated", [])):
        raise ValueError("complete saved directory-review provenance is required")
    baseline = None
    for event in reversed(events):
        if not isinstance(event, dict) or event.get("kind") != event_kind:
            continue
        try:
            candidate = json.loads(event.get("detail", ""))
        except (TypeError, ValueError):
            continue
        if (not isinstance(candidate, dict) or candidate.get("rule_set") != current["rule_set"]
                or (candidate.get("path_sha256") != path_digest if "path_sha256" in candidate
                    else candidate.get("path") != current["path"])):
            continue
        if (not isinstance(candidate.get("sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", candidate["sha256"])
                or any(isinstance(candidate.get(key), bool) or not isinstance(candidate.get(key), int)
                       or not 0 <= candidate[key] <= limit for key, limit in
                       (("finding_count", 50), ("files_scanned", 100), ("skipped_files", 100000)))
                or candidate["files_scanned"] == 0 or not isinstance(candidate.get("traversal_truncated"), bool)):
            raise ValueError("saved directory review evidence is invalid")
        baseline = candidate
        break
    if baseline is None:
        raise ValueError("a saved review of this exact directory and rule set is unavailable")
    changed = (current["sha256"] != baseline["sha256"]
               or len(current["findings"]) != baseline["finding_count"]
               or current["files_scanned"] != baseline["files_scanned"]
               or current["skipped_files"] != baseline["skipped_files"]
               or current["traversal_truncated"] != baseline["traversal_truncated"])
    partial = (current["skipped_files"] > 0 or current["traversal_truncated"]
               or baseline["skipped_files"] > 0 or baseline["traversal_truncated"])
    return {"path": current["path"], "rule_set": current["rule_set"],
            "baseline_sha256": baseline["sha256"], "current_sha256": current["sha256"],
            "baseline_candidate_count": baseline["finding_count"],
            "current_candidate_count": len(current["findings"]),
            "rule_deltas": _source_rule_deltas(baseline, current, kind),
            "baseline_files_scanned": baseline["files_scanned"], "current_files_scanned": current["files_scanned"],
            "baseline_skipped_files": baseline["skipped_files"], "current_skipped_files": current["skipped_files"],
            "baseline_traversal_truncated": baseline["traversal_truncated"],
            "current_traversal_truncated": current["traversal_truncated"],
            "status": "partial_requires_owner_review" if partial else
                      "changed_requires_owner_review" if changed else "unchanged",
            "finding_states_changed": False,
            "provenance": "bounded_read_only_local_comparison_not_fix_verification"}


def _is_link_or_reparse(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return True
    if os.name == "nt":
        return bool(getattr(info, "st_file_attributes", 0) & 0x400)
    return stat.S_ISLNK(info.st_mode)


def review_python_directory(root, relative_directory: object, *, secret_candidates: bool = False) -> dict:
    """Review a bounded Python subtree using handle-pinned, read-only file reads."""
    if (not isinstance(relative_directory, str) or not relative_directory.strip()
            or len(relative_directory) > 360 or any(ord(char) < 32 for char in relative_directory)
            or SECRET.search(relative_directory) or EMAIL.search(relative_directory)):
        raise ValueError("source review directory is invalid")
    portable = relative_directory.replace("\\", "/")
    parts = portable.split("/")
    if (portable.startswith("/") or any(part in {"", ".", ".."} for part in parts)
            or re.match(r"^[A-Za-z]:", portable)):
        raise ValueError("source review directory must be workspace-relative")

    workspace = Path(root).expanduser().resolve(strict=True)
    directory = workspace
    for part in parts:
        directory = directory / part
        if _is_link_or_reparse(directory):
            raise ValueError("source review directory cannot contain a symlink or reparse point")
    if not directory.is_dir():
        raise ValueError("source review target must be a directory")

    excluded = {".git", ".venv", "venv", "node_modules", "__pycache__", ".tox", "dist", "build", "target"}
    file_limit, byte_limit, per_file_limit, line_limit, finding_limit = 100, 4_000_000, 512_000, 1_000_000, 50
    directory_limit, per_directory_entry_limit, entry_limit = 2000, 2000, 20_000
    files: list[str] = []
    stack = [directory]
    walked_dirs = walked_entries = omitted = walk_errors = 0
    traversal_truncated = False
    while stack:
        current = stack.pop()
        walked_dirs += 1
        if walked_dirs > directory_limit or walked_entries >= entry_limit:
            traversal_truncated = True
            break
        entries = []
        try:
            with os.scandir(current) as iterator:
                for entry in iterator:
                    walked_entries += 1
                    if walked_entries > entry_limit:
                        traversal_truncated = True
                        break
                    if len(entries) >= per_directory_entry_limit:
                        traversal_truncated = True
                        break
                    entries.append(entry)
        except OSError:
            walk_errors += 1
            continue
        child_directories = []
        for entry in sorted(entries, key=lambda item: item.name):
            if entry.name.casefold() in excluded:
                continue
            candidate = Path(entry.path)
            if _is_link_or_reparse(candidate):
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    child_directories.append(candidate)
                    continue
                if not entry.is_file(follow_symlinks=False) or candidate.suffix.lower() != ".py":
                    continue
                relative = candidate.relative_to(workspace).as_posix()
            except (OSError, ValueError):
                continue
            if SECRET.search(relative) or EMAIL.search(relative):
                continue
            if len(files) >= file_limit:
                omitted += 1
                continue
            files.append(relative)
        stack.extend(reversed(child_directories))

    files.sort()
    findings: list[dict] = []
    tree_digest = hashlib.sha256()
    total_bytes = total_lines = scanned = skipped = 0
    for relative in files:
        if total_bytes >= byte_limit or len(findings) >= finding_limit:
            skipped += 1
            continue
        try:
            reader = review_python_secret_candidates if secret_candidates else review_python_source
            review = reader(workspace, relative, max_bytes=min(per_file_limit, byte_limit - total_bytes))
        except ValueError:
            skipped += 1
            continue
        if total_lines + review["line_count"] > line_limit:
            skipped += 1
            continue
        scanned += 1
        total_bytes += review["bytes"]
        total_lines += review["line_count"]
        tree_digest.update(relative.encode("utf-8")); tree_digest.update(b"\0")
        tree_digest.update(review["sha256"].encode("ascii")); tree_digest.update(b"\n")
        for finding in review["findings"]:
            if secret_candidates:
                finding.update(_secret_candidate_finding(finding["line"], relative))
            else:
                finding.update(_source_pattern_finding(finding["rule_id"], finding["line"], relative))
            findings.append(finding)
            if len(findings) >= finding_limit:
                break
    if not scanned:
        raise ValueError("source review found no readable Python files within the bounded workspace subtree")
    return {"path": portable + "/**/*.py", "sha256": tree_digest.hexdigest(), "bytes": total_bytes,
            "line_count": total_lines, "rule_set": "omnix-python-secret-candidates-v1" if secret_candidates else "omnix-python-patterns-v4", "findings": findings,
            "files_scanned": scanned, "skipped_files": skipped + omitted,
            "traversal_truncated": traversal_truncated or bool(walk_errors)}


def review_python_secret_directory(root, relative_directory: object) -> dict:
    """Review a bounded Python subtree without retaining matched values."""
    return review_python_directory(root, relative_directory, secret_candidates=True)


def validate_finding(body: object, assessment: dict) -> dict:
    fields = {"title", "severity", "target", "source", "summary", "recommendation"}
    if not isinstance(body, dict) or set(body) != fields:
        raise ValueError("finding fields are invalid")
    target = normalize_target(body["target"])
    if target not in assessment["targets"]:
        raise ValueError("finding target is outside this assessment's exact allowlist")
    for key, maximum in (("title", 160), ("source", 80), ("summary", 2000), ("recommendation", 2000)):
        value = body[key]
        if (not isinstance(value, str) or not value.strip() or len(value) > maximum
                or SECRET.search(value) or EMAIL.search(value)
                or any(unicodedata.category(char) in {"Cc", "Cf"}
                       and (key in {"title", "source"} or char not in ("\n", "\t")) for char in value)):
            raise ValueError(f"finding {key} is empty, oversized or may contain a credential, email or control text")
    severity = body["severity"]
    if not isinstance(severity, str) or severity not in SEVERITIES:
        raise ValueError("finding severity is invalid")
    return {key: body[key].strip() for key in ("title", "source", "summary", "recommendation")} | {"target": target, "severity": severity}


def import_sarif_base64(encoded: object, target: object) -> dict:
    """Extract a bounded set of untrusted SARIF metadata; never executes or trusts a scanner."""
    if not isinstance(encoded, str) or not encoded or len(encoded) > 800_000:
        raise ValueError("SARIF import must be a bounded base64 report")
    if not isinstance(target, str):
        raise ValueError("select one exact assessment target")
    clean_target = normalize_target(target)
    try:
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > 600_000:
            raise ValueError("SARIF report exceeds the 600 KB limit")
        def unique_object(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("SARIF report contains duplicate JSON fields")
                result[key] = value
            return result
        document = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith("SARIF"):
            raise
        raise ValueError("SARIF report is invalid UTF-8 JSON") from exc
    if not isinstance(document, dict) or document.get("version") != "2.1.0" or not isinstance(document.get("runs"), list) or not 1 <= len(document["runs"]) <= 5:
        raise ValueError("only SARIF 2.1.0 reports with 1 to 5 runs are supported")

    findings, results_seen = [], 0
    for run in document["runs"]:
        if not isinstance(run, dict) or not isinstance(run.get("results", []), list):
            raise ValueError("SARIF run structure is invalid")
        tool = run.get("tool", {})
        driver = tool.get("driver", {}) if isinstance(tool, dict) else None
        if not isinstance(driver, dict):
            raise ValueError("SARIF tool driver structure is invalid")
        rules = driver.get("rules", [])
        if not isinstance(rules, list) or len(rules) > 1000:
            raise ValueError("SARIF rule table exceeds its limit")
        if results_seen + len(run.get("results", [])) > 200:
            raise ValueError("SARIF report exceeds 200 findings; split the report before import so no results are omitted")
        results_seen += len(run.get("results", []))
        for result in run.get("results", []):
            if not isinstance(result, dict):
                raise ValueError("SARIF result structure is invalid")
            rule_id = result.get("ruleId")
            if rule_id is None and isinstance(result.get("ruleIndex"), int) and not isinstance(result.get("ruleIndex"), bool):
                index = result["ruleIndex"]
                if 0 <= index < len(rules) and isinstance(rules[index], dict):
                    rule_id = rules[index].get("id")
            if not isinstance(rule_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,79}", rule_id):
                raise ValueError("SARIF result has an invalid or missing rule identifier")
            level = result.get("level", "none")
            if not isinstance(level, str):
                raise ValueError("SARIF result has an unsupported level")
            severity = {"error": "high", "warning": "medium", "note": "informational", "none": "informational"}.get(level)
            if severity is None:
                raise ValueError("SARIF result has an unsupported level")
            baseline_state = result.get("baselineState")
            if baseline_state is not None and (not isinstance(baseline_state, str)
                                               or baseline_state not in {"new", "unchanged", "updated", "absent"}):
                raise ValueError("SARIF result has an unsupported baseline state")
            suppressions = result.get("suppressions")
            if suppressions is not None and (not isinstance(suppressions, list) or len(suppressions) > 20):
                raise ValueError("SARIF suppression metadata is invalid")
            suppression_statuses = set()
            for suppression in suppressions or []:
                if not isinstance(suppression, dict):
                    raise ValueError("SARIF suppression metadata is invalid")
                status = suppression.get("status", "unspecified")
                if not isinstance(status, str) or status not in {"accepted", "underReview", "rejected", "unspecified"}:
                    raise ValueError("SARIF suppression status is invalid")
                suppression_statuses.add(status)
            review_flags = ""
            if baseline_state == "absent":
                review_flags += " The report labels this result absent from the current run; verify before treating it as current."
            if suppression_statuses:
                labels = {"accepted": "accepted", "underReview": "under review", "rejected": "rejected", "unspecified": "unspecified"}
                statuses = ", ".join(labels[status] for status in ("accepted", "underReview", "rejected", "unspecified") if status in suppression_statuses)
                review_flags += f" The report includes suppression metadata ({statuses}); OMNI-X has not verified the decision."
            location_hint = ""
            locations = result.get("locations", [])
            if locations:
                if not isinstance(locations, list) or len(locations) > 20 or not isinstance(locations[0], dict):
                    raise ValueError("SARIF location structure is invalid")
                physical = locations[0].get("physicalLocation", {})
                if physical is not None and not isinstance(physical, dict):
                    raise ValueError("SARIF physical location is invalid")
                if isinstance(physical, dict):
                    artifact = physical.get("artifactLocation", {})
                    if artifact is not None and not isinstance(artifact, dict):
                        raise ValueError("SARIF artifact location is invalid")
                    uri = artifact.get("uri") if isinstance(artifact, dict) else None
                    safe_path = None
                    if isinstance(uri, str) and len(uri) <= 400 and not any(ord(char) < 32 for char in uri) and not SECRET.search(uri) and not EMAIL.search(uri):
                        candidate = uri.replace("\\", "/")
                        if (not candidate.startswith("/") and not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", candidate)
                                and all(part not in {"", ".", ".."} for part in candidate.split("/"))):
                            safe_path = candidate
                    region = physical.get("region", {})
                    line = region.get("startLine") if isinstance(region, dict) else None
                    if safe_path:
                        location_hint = f" File hint: {safe_path}"
                        if isinstance(line, int) and not isinstance(line, bool) and 1 <= line <= 2_147_483_647:
                            location_hint += f":{line}"
            findings.append({
                "title": f"Imported scanner rule {rule_id}"[:160], "severity": severity, "target": clean_target,
                "source": "Imported SARIF; provenance unverified",
                "summary": f"An external SARIF report labelled rule `{rule_id}` at level `{level}`.{location_hint}{review_flags} Scanner claims and file hints are unverified; inspect the original tool output and validate the issue independently. No scanner message, source snippet, suppression justification or evidence payload was imported.",
                "recommendation": "Review the original report and affected code or configuration manually; rerun the named scanner in its approved environment before confirming or closing this finding.",
            })
    return {"sha256": hashlib.sha256(raw).hexdigest(), "target": clean_target, "results_seen": results_seen, "findings": findings}


def compare_saved_sarif_report(assessment: dict, parsed: dict) -> dict:
    """Compare a selected local report with the last saved import for its target.

    This is metadata reconciliation only. It never imports findings, executes a
    scanner, contacts a target or treats the report's claims as verified.
    """
    if (not isinstance(assessment, dict) or not isinstance(parsed, dict)
            or assessment.get("state") not in {"authorised", "active"}
            or isinstance(assessment.get("authorization_expires"), bool)
            or not isinstance(assessment.get("authorization_expires"), (int, float))
            or not math.isfinite(assessment["authorization_expires"])
            or assessment["authorization_expires"] <= time.time()
            or "report_import" not in assessment.get("methods", [])
            or parsed.get("target") not in assessment.get("targets", [])
            or not isinstance(parsed.get("sha256"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", parsed["sha256"])
            or isinstance(parsed.get("results_seen"), bool)
            or not isinstance(parsed.get("results_seen"), int)
            or not isinstance(parsed.get("findings"), list)):
        raise ValueError("current exact-target report-import authorisation is required")
    events = assessment.get("report_events", assessment.get("events", []))
    if not isinstance(events, list) or len(events) > 1000 or assessment.get("report_events_truncated"):
        raise ValueError("saved report import history is incomplete")
    baseline = None
    for event in reversed(events):
        if not isinstance(event, dict) or event.get("kind") != "sarif_imported":
            continue
        try:
            candidate = json.loads(event.get("detail", ""))
        except (TypeError, ValueError):
            continue
        if not isinstance(candidate, dict) or candidate.get("target") != parsed["target"]:
            continue
        if (set(candidate) != {"sha256", "target", "results_seen", "findings_imported", "provenance"}
                or not isinstance(candidate["sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", candidate["sha256"])
                or any(type(candidate[key]) is not int or not 0 <= candidate[key] <= limit
                       for key, limit in (("results_seen", 500), ("findings_imported", 200)))
                or candidate["findings_imported"] > candidate["results_seen"]
                or candidate["provenance"] != "unverified"):
            raise ValueError("saved report import metadata is invalid")
        baseline = candidate
        break
    if baseline is None:
        raise ValueError("no saved SARIF import exists for this exact target")
    current_count = len(parsed["findings"])
    if not 0 <= parsed["results_seen"] <= 500 or not 0 <= current_count <= 200 or current_count > parsed["results_seen"]:
        raise ValueError("selected report metadata is invalid")
    unchanged = (baseline["sha256"] == parsed["sha256"]
                 and baseline["results_seen"] == parsed["results_seen"]
                 and baseline["findings_imported"] == current_count)
    return {"target": parsed["target"], "baseline_sha256": baseline["sha256"],
            "current_sha256": parsed["sha256"], "baseline_results_seen": baseline["results_seen"],
            "current_results_seen": parsed["results_seen"],
            "baseline_findings_imported": baseline["findings_imported"],
            "current_findings_if_imported": current_count,
            "status": "unchanged" if unchanged else "changed_requires_owner_review",
            "findings_changed": False,
            "provenance": "unverified_external_report_read_only_comparison"}


def report_markdown(assessment: dict, *, as_of: date | None = None) -> str:
    report_date = as_of if as_of is not None else datetime.now(timezone.utc).date()
    if type(report_date) is not date:
        raise ValueError("report date must be a date")
    def redact(value: object) -> str:
        # Report text is user-entered evidence. Keep it as inert Markdown text so
        # it cannot forge headings, links or additional findings on export.
        value = html.escape(EMAIL.sub("[REDACTED EMAIL]", SECRET.sub("[REDACTED SECRET]", str(value))), quote=False)
        value = value.replace("\\", "\\\\").replace("`", "\\`").replace("[", "\\[").replace("]", "\\]").replace("|", "\\|")
        value = re.sub(r"(?m)^([ \t]{0,3}\d{1,9})([.)])(?=\s)", r"\1\\\2", value)
        # Evidence may contain Markdown syntax but must not create a new
        # section, numbered list, rule, fence or table in the exported report.
        structure = re.compile(r"^(?:[ \t]{0,3})(?:[#>]\s?|[-*+]\s|(?:-{3,}|\*{3,}|_{3,})\s*$|~{3,})")
        return "\n".join("\\" + line if structure.match(line) else line for line in value.splitlines())

    def code(value: object) -> str:
        # File names and target strings are user-controlled too. Apply the same
        # secret/PII scrubbing as prose before placing them in inline code.
        # HTML-encode delimiters because Markdown backslash escapes are ignored
        # inside code spans.
        value = EMAIL.sub("[REDACTED EMAIL]", SECRET.sub("[REDACTED SECRET]", str(value)))
        return html.escape(value, quote=False).replace("`", "&#96;").replace("\r", "").replace("\n", "")

    source_reviews = []
    secret_reviews = []
    dependency_reviews = []
    reopen_records = []
    retest_records = []
    passive_reviews = []
    sarif_imports = []
    bandit_imports = []
    closure_decision = None
    authorisation_renewals = 0
    draft_attestations = 0
    if "report_events" in assessment:
        if assessment.get("report_events_truncated") or not isinstance(assessment["report_events"], list):
            raise ValueError("assessment report provenance exceeds its bounded event limit")
        report_events = assessment["report_events"]
    else:
        report_events = assessment.get("events", [])
        if not isinstance(report_events, list) or len(report_events) >= 100:
            raise ValueError("assessment report requires complete saved provenance")
    for event in report_events:
        if event.get("kind") == "draft_authorised":
            try:
                attestation = json.loads(event.get("detail", ""))
            except (TypeError, ValueError) as exc:
                raise ValueError("draft authorisation provenance is invalid") from exc
            if (not isinstance(attestation, dict)
                    or set(attestation) != {"new_expiry", "provenance", "scope_unchanged"}
                    or attestation["provenance"] != "owner_attested_unverified"
                    or attestation["scope_unchanged"] is not True
                    or isinstance(attestation["new_expiry"], bool)
                    or not isinstance(attestation["new_expiry"], (int, float))
                    or not math.isfinite(attestation["new_expiry"])
                    or attestation["new_expiry"] <= 0):
                raise ValueError("draft authorisation provenance is invalid")
            draft_attestations += 1
            if draft_attestations > 1:
                raise ValueError("draft authorisation provenance is duplicated")
            continue
        if event.get("kind") == "authorization_renewed":
            try:
                renewal = json.loads(event.get("detail", ""))
            except (TypeError, ValueError) as exc:
                raise ValueError("assessment authorisation provenance is invalid") from exc
            if (not isinstance(renewal, dict)
                    or set(renewal) != {"previous_expiry", "renewed_expiry", "provenance"}
                    or renewal["provenance"] != "owner_attested_unverified"
                    or isinstance(renewal["renewed_expiry"], bool)
                    or not isinstance(renewal["renewed_expiry"], (int, float))
                    or not math.isfinite(renewal["renewed_expiry"])
                    or renewal["renewed_expiry"] <= 0
                    or renewal["previous_expiry"] is not None and (
                        isinstance(renewal["previous_expiry"], bool)
                        or not isinstance(renewal["previous_expiry"], (int, float))
                        or not math.isfinite(renewal["previous_expiry"])
                        or renewal["previous_expiry"] <= 0
                        or renewal["renewed_expiry"] <= renewal["previous_expiry"])):
                raise ValueError("assessment authorisation provenance is invalid")
            authorisation_renewals += 1
            if authorisation_renewals > 20:
                raise ValueError("assessment authorisation provenance exceeds its bounded event limit")
            continue
        if event.get("kind") == "closure_acknowledged":
            try:
                decision = json.loads(event.get("detail", ""))
            except (TypeError, ValueError) as exc:
                raise ValueError("assessment closure provenance is invalid") from exc
            count_keys = {"total_findings", "unresolved_count", "critical_or_high_unresolved_count",
                          "accepted_reviews_due_count", "fixed_count"}
            if (isinstance(decision, dict)
                    and set(decision) == count_keys | {"as_of_utc", "snapshot_sha256", "owner_acknowledged", "provenance"}
                    and decision["owner_acknowledged"] is True
                    and decision["provenance"] == "saved_assessor_records_not_independently_verified"
                    and isinstance(decision["snapshot_sha256"], str)
                    and re.fullmatch(r"[a-f0-9]{64}", decision["snapshot_sha256"])
                    and isinstance(decision["as_of_utc"], str)
                    and re.fullmatch(r"\d{4}-\d{2}-\d{2}", decision["as_of_utc"])
                    and all(type(decision[key]) is int and 0 <= decision[key] <= 1000 for key in count_keys)):
                try:
                    date.fromisoformat(decision["as_of_utc"])
                except ValueError as exc:
                    raise ValueError("assessment closure provenance is invalid") from exc
                closure_decision = decision
            else:
                raise ValueError("assessment closure provenance is invalid")
            continue
        if event.get("kind") in {"sarif_imported", "bandit_imported"}:
            bandit = event["kind"] == "bandit_imported"
            try:
                imported = json.loads(event.get("detail", "{}"))
            except (TypeError, ValueError) as exc:
                raise ValueError("SARIF import provenance is invalid") from exc
            try:
                target = normalize_target(imported.get("target")) if isinstance(imported, dict) else None
            except (TypeError, ValueError):
                target = None
            if (not isinstance(imported, dict)
                    or set(imported) != {"sha256", "target", "results_seen", "findings_imported", "provenance"}
                    or not isinstance(imported["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", imported["sha256"])
                    or target != imported["target"] or target not in assessment.get("targets", [])
                    or type(imported["results_seen"]) is not int or not 0 <= imported["results_seen"] <= (200 if bandit else 500)
                    or type(imported["findings_imported"]) is not int
                    or not 0 <= imported["findings_imported"] <= min(200, imported["results_seen"])
                    or (bandit and imported["findings_imported"] != imported["results_seen"])
                    or imported["provenance"] != "unverified"):
                raise ValueError("SARIF import provenance is invalid")
            (bandit_imports if bandit else sarif_imports).append(imported)
            continue
        if event.get("kind") == "dependency_review_completed":
            dependency_reviews.append(_dependency_review_provenance(event))
            continue
        if event.get("kind") == "finding_reopened":
            try:
                decision = json.loads(event.get("detail", ""))
            except (TypeError, ValueError):
                raise ValueError("finding reopen provenance is invalid") from None
            if (not isinstance(decision, dict)
                    or set(decision) != {"from_state", "cause", "owner_reason_recorded", "provenance"}
                    or not isinstance(decision["from_state"], str)
                    or decision["from_state"] not in {"fixed", "accepted"}
                    or not isinstance(decision["cause"], str)
                    or decision["cause"] not in REOPEN_CAUSES
                    or decision["owner_reason_recorded"] is not True
                    or decision["provenance"] != "owner_attested_unverified"
                    or not isinstance(event.get("finding_id"), str)):
                raise ValueError("finding reopen provenance is invalid")
            reopen_records.append((event["finding_id"], decision))
            if len(reopen_records) > 20:
                raise ValueError("finding reopen provenance exceeds its bounded event limit")
            continue
        if event.get("kind") == "finding_retest_recorded":
            from .guardian_retest import retest_metadata
            if not isinstance(event.get("finding_id"), str):
                raise ValueError("finding retest provenance is invalid")
            retest_records.append((event["finding_id"], retest_metadata(event.get("detail"))))
            if len(retest_records) > 20000:
                raise ValueError("finding retest provenance exceeds its bounded event limit")
            continue
        if event.get("kind") == "passive_http_review_completed":
            try:
                review = json.loads(event.get("detail", "{}"))
            except (TypeError, ValueError):
                continue
            expected_headers = {"strict-transport-security", "content-security-policy-frame-ancestors", "x-content-type-options",
                                "referrer-policy", "permissions-policy", "x-frame-options"}
            try:
                canonical_target = normalize_target(review.get("target")) if isinstance(review, dict) else None
            except (ValueError, TypeError):
                canonical_target = None
            if (isinstance(review, dict) and review.get("method") == "HEAD"
                    and isinstance(review.get("target"), str) and canonical_target == review["target"]
                    and isinstance(review.get("status"), int) and not isinstance(review["status"], bool)
                    and 200 <= review["status"] < 300 and review.get("body_retained") is False
                    and isinstance(review.get("header_presence"), dict)
                    and set(review["header_presence"]) == expected_headers
                    and all(isinstance(value, bool) for value in review["header_presence"].values())
                    and isinstance(review.get("findings_recorded"), int) and not isinstance(review.get("findings_recorded"), bool)
                    and 0 <= review["findings_recorded"] <= 6):
                passive_reviews.append(review)
            continue
        if event.get("kind") not in {"source_review_completed", "secret_review_completed"}:
            continue
        try:
            review = json.loads(event.get("detail", "{}"))
        except (TypeError, ValueError):
            continue
        allowed_rules = {"omnix-python-secret-candidates-v1"} if event.get("kind") == "secret_review_completed" else {"omnix-python-patterns-v1", "omnix-python-patterns-v2", "omnix-python-patterns-v3", "omnix-python-patterns-v4"}
        if (isinstance(review, dict) and review.get("rule_set") in allowed_rules
                and isinstance(review.get("path"), str) and len(review["path"]) <= 400
                and ("path_sha256" not in review or isinstance(review["path_sha256"], str)
                     and re.fullmatch(r"[a-f0-9]{64}", review["path_sha256"]))
                and isinstance(review.get("sha256"), str) and re.fullmatch(r"[a-f0-9]{64}", review["sha256"])
                and isinstance(review.get("bytes"), int) and not isinstance(review["bytes"], bool) and 0 <= review["bytes"] <= 4_000_000
                and isinstance(review.get("line_count"), int) and not isinstance(review["line_count"], bool) and 0 <= review["line_count"] <= 1_000_000
                and isinstance(review.get("finding_count"), int) and not isinstance(review["finding_count"], bool) and 0 <= review["finding_count"] <= 50
                and ("files_scanned" not in review or isinstance(review["files_scanned"], int) and not isinstance(review["files_scanned"], bool) and 1 <= review["files_scanned"] <= 100)
                and ("skipped_files" not in review or isinstance(review["skipped_files"], int) and not isinstance(review["skipped_files"], bool) and 0 <= review["skipped_files"] <= 100000)
                and ("traversal_truncated" not in review or isinstance(review["traversal_truncated"], bool))):
            (secret_reviews if event.get("kind") == "secret_review_completed" else source_reviews).append(review)
    lines = [f"# Security assessment: {redact(assessment['title'])}", "", f"- Record: `{assessment['id']}`",
             f"- Type: {assessment['engagement']}", f"- Status: {assessment['state']}",
             f"- Created: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(assessment['created']))}",
             f"- Authorisation expiry: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(assessment['authorization_expires'])) if assessment.get('authorization_expires') else 'not recorded'}",
             f"- Draft authorised later: {'yes' if draft_attestations else 'no'} (owner attested; scope unchanged; permission not independently verified)",
             f"- Owner-attested renewals: {authorisation_renewals} (scope unchanged; permission not independently verified)",
             "", "## Authorised scope", "", *[f"- `{code(target)}`" for target in assessment["targets"]],
             "", "## Permitted methods", "", *[f"- {method}" for method in assessment["methods"]],
             "", "## Execution disclosure", ""]
    if source_reviews:
        lines.extend(["OMNI-X performed a bounded, read-only Python pattern review on the exact workspace-relative files below. This local source review did not execute source code or contact the network. The built-in checks are heuristic and cover only a small set of patterns; they are not complete SAST, dependency analysis, DAST or penetration testing. Matches are candidates and require manual validation.", ""])
        for review in source_reviews:
            files_text = f" · {review['files_scanned']} files scanned · {review.get('skipped_files', 0)} skipped" if "files_scanned" in review else ""
            if review.get("traversal_truncated"):
                files_text += " · traversal truncated at the configured limit"
            lines.append(f"- `{code(review['path'])}` · SHA-256 `{review['sha256']}` · {review['bytes']} bytes · {review['line_count']} lines{files_text} · {review['finding_count']} candidate findings · `{review['rule_set']}`")
    if secret_reviews:
        lines.extend(["OMNI-X performed a bounded, read-only local Python secret-candidate review. It parsed the selected file or subtree without executing source or contacting a provider/network. Only fixed rule identifiers, line numbers, workspace-relative file hints, digests and counts were retained; matched values and source text were discarded. These are heuristic candidates, not confirmation that a credential exists or was exposed.", ""])
        for review in secret_reviews:
            lines.append(f"- `{code(review['path'])}` · SHA-256 `{review['sha256']}` · {review['bytes']} bytes · {review['line_count']} lines · {review['finding_count']} candidate findings · `{review['rule_set']}`")
    if dependency_reviews:
        lines.extend(["OMNI-X read one local requirements.txt, PEP 621 pyproject.toml or package.json per entry using bounded, read-only heuristics. When explicitly requested, it also compared package.json with its neighbouring package-lock.json v2/v3 root and direct package metadata. It did not resolve or install packages, verify downloaded artefacts, evaluate version-range satisfaction, query vulnerability advisories, contact indexes or run a scanner. Package names, URLs and file text were discarded. Signals are static configuration candidates, not confirmed vulnerabilities or CVEs; included files and dynamic build output were not followed.", ""])
        for review in dependency_reviews:
            partial = " · candidate list truncated to 50" if review["truncated"] else ""
            declarations = f" · {review['declaration_count']} declarations" if "declaration_count" in review else ""
            lock = f" · neighbouring package-lock SHA-256 `{review['lock_sha256']}` · {review['lock_bytes']} bytes" if "lock_sha256" in review else ""
            lines.append(f"- `{code(review['path'])}` · SHA-256 `{review['sha256']}` · {review['bytes']} bytes · {review['line_count']} lines{lock}{declarations} · {review['candidate_count']} heuristic signals · {review['findings_recorded']} findings recorded{partial} · `{review['rule_set']}`")
    if passive_reviews:
        lines.extend(["OMNI-X did not run a scanner or active test for these requests. It sent one unauthenticated HTTPS HEAD request per recorded origin, did not follow redirects, and did not read or retain a response body or header values. The result checks only fixed header presence on one root response; it is not a website/API security assessment.", ""])
        for review in passive_reviews:
            present = sum(review["header_presence"].values())
            lines.append(f"- `{code(review['target'])}` · HTTPS HEAD status {review['status']} · {present}/6 selected headers present · {review['findings_recorded']} informational signals · response body not retained")
    if not source_reviews and not secret_reviews and not dependency_reviews and not passive_reviews:
        lines.extend(["OMNI-X did not run scanners, connect to targets or perform security testing for this report. Findings below were manually recorded or imported as unverified evidence and require independent validation.", ""])
    if sarif_imports:
        lines.extend(["External scanner reports were imported as unverified evidence only. OMNI-X did not run the scanners, validate their claims or preserve raw report content.", ""])
        if any(item["results_seen"] > item["findings_imported"] for item in sarif_imports):
            lines.extend(["Legacy partial SARIF import: one or more saved reports contain scanner results with no corresponding saved finding. The missing claims were not assessed by OMNI-X; review the original report before relying on this assessment.", ""])
        for imported in sarif_imports:
            missing = imported["results_seen"] - imported["findings_imported"]
            omission = f" · {missing} {'result' if missing == 1 else 'results'} not represented by saved findings" if missing else ""
            result_word = "result" if imported["results_seen"] == 1 else "results"
            finding_word = "finding" if imported["findings_imported"] == 1 else "findings"
            lines.append(f"- `{code(imported['target'])}` · report SHA-256 `{imported['sha256']}` · {imported['results_seen']} scanner {result_word} reported · {imported['findings_imported']} {finding_word} imported{omission} · provenance unverified")
    if bandit_imports:
        lines.extend(["Bandit JSON reports were imported as unverified evidence. OMNI-X did not run Bandit or retain report text, code or paths.", ""])
        for imported in bandit_imports:
            lines.append(f"- `{code(imported['target'])}` · Bandit JSON SHA-256 `{imported['sha256']}` · {imported['results_seen']} results · {imported['findings_imported']} findings imported · provenance unverified")
    findings = assessment.get("findings", [])
    finding_ids = {item["id"] for item in findings if isinstance(item, dict) and isinstance(item.get("id"), str)}
    reopen_by_finding = {}
    for finding_id, decision in reopen_records:
        if finding_id not in finding_ids:
            raise ValueError("finding reopen provenance refers to an unavailable finding")
        reopen_by_finding.setdefault(finding_id, []).append(decision)
    retest_by_finding = {}
    for finding_id, decision in retest_records:
        if finding_id not in finding_ids:
            raise ValueError("finding retest provenance refers to an unavailable finding")
        retest_by_finding.setdefault(finding_id, []).append(decision)
    worklist = remediation_worklist(assessment, as_of=report_date)
    unresolved = [item for item in findings if item.get("state") in {"open", "triaged", "remediation_approved"}]
    accepted_due = worklist["accepted_reviews_due_count"]
    missing_reviews = sum(item["timing"] == "missing" for item in worklist["accepted_reviews"])
    lines.extend(["", "## Finding and remediation status", "",
                  "Counts reflect saved assessor states and plans, not independently verified security outcomes.", "",
                  f"- Open or under remediation: {len(unresolved)} (critical: {sum(item.get('severity') == 'critical' for item in unresolved)}, high: {sum(item.get('severity') == 'high' for item in unresolved)})",
                  f"- Owner-marked fixed: {sum(item.get('state') == 'fixed' for item in findings)}",
                  f"- Accepted risk: {sum(item.get('state') == 'accepted' for item in findings)}",
                  f"- Accepted-risk reviews due as of {report_date.isoformat()} UTC: {accepted_due}",
                  f"- Accepted risks missing a review date: {missing_reviews}",
                  f"- Overdue unresolved plans as of {report_date.isoformat()} UTC: {worklist['overdue_count']}",
                  ""])
    if closure_decision is not None and assessment.get("state") == "closed":
        lines.extend(["## Closure decision", "",
                      "The owner acknowledged the saved finding counts below when closing this record. This is not proof that any issue was fixed or accepted safely.", "",
                      f"- Reviewed on: {closure_decision['as_of_utc']} UTC",
                      f"- Unresolved at closure: {closure_decision['unresolved_count']} (critical or high: {closure_decision['critical_or_high_unresolved_count']})",
                      f"- Accepted-risk reviews due at closure: {closure_decision['accepted_reviews_due_count']}",
                      f"- Snapshot SHA-256: `{closure_decision['snapshot_sha256']}`", ""])
    lines.extend(["## Findings", ""])
    if not findings:
        lines.append("No findings have been recorded.")
    for finding in findings:
        reported = "REPORTED " if str(finding.get("source", "")).startswith(("Imported SARIF;", "Imported Bandit JSON;")) else ""
        lines.extend([f"### {reported}{finding['severity'].upper()}: {redact(finding['title'])}", "", f"- Finding ID: `{code(finding['id'])}`", f"- Target: `{code(finding['target'])}`",
                      f"- Source: {redact(finding['source'])}", f"- State: {finding['state']}", "", redact(finding["summary"]),
                      "", f"Recommended action: {redact(finding['recommendation'])}", ""])
        if finding["id"] in reopen_by_finding:
            decisions = reopen_by_finding[finding["id"]]
            latest = decisions[-1]
            lines.extend([f"Owner-attested reopen decisions: {len(decisions)}. Latest: from {latest['from_state'].replace('_', ' ')} for {latest['cause'].replace('_', ' ')}.",
                          "An owner reason was validated and discarded; this event does not independently verify a regression or the finding.", ""])
        if finding["id"] in retest_by_finding:
            retests = retest_by_finding[finding["id"]]
            lines.extend([f"Owner-attested retests: {len(retests)}. Latest outcome: {retests[-1]['outcome']}.",
                          "Retest details remain in the local assessment. These observations are not independent verification.", ""])
        remediation = finding.get("remediation")
        if isinstance(remediation, dict):
            lines.extend([f"Remediation owner reference: {redact(remediation.get('owner', ''))}",
                          f"Due date: {code(remediation.get('due_date') or 'not set')}",
                          f"Remediation plan: {redact(remediation.get('plan', ''))}",
                          f"User-attested verification note: {redact(remediation.get('verification_note') or 'not recorded')}",
                          f"Verification current for this review: {'yes' if remediation.get('verification_current') else 'no'}",
                          f"Due-date change reason: {'recorded in the local assessment' if remediation.get('due_change_reason') else 'not recorded'}", ""])
            history = finding.get("remediation_history", [])
            if isinstance(history, list) and history:
                lines.extend([f"Saved remediation revisions: {len(history)}",
                              "The revision count records local owner edits; it does not independently verify a fix.", ""])
        if finding.get("state") == "accepted":
            acceptance = finding.get("risk_acceptance")
            if isinstance(acceptance, dict):
                lines.extend([f"Owner-attested risk rationale: {redact(acceptance.get('rationale', ''))}",
                              f"Risk review due: {code(acceptance.get('review_due_date', 'not recorded'))}",
                              f"Owner risk reviews renewed: {int(acceptance.get('review_count', 0))}",
                              "Risk renewal is an owner decision, not independent verification or remediation.", ""])
            else:
                lines.extend(["Legacy accepted risk has no recorded rationale or review date; reassess it before relying on this decision.", ""])
    lines.extend(["## Limitations", "", "This is a local record, not a scan result, penetration-test attestation or proof of remediation. The supplied authorisation reference is not retained or included in the export; target ownership and authorisation remain the assessor's responsibility to verify independently.", ""])
    return "\n".join(lines)


def remediation_worklist(assessment: dict, *, as_of: date | None = None) -> dict:
    """Summarise saved findings and their next review action without free text."""
    today = as_of if as_of is not None else datetime.now(timezone.utc).date()
    if type(today) is not date or not isinstance(assessment, dict) or not isinstance(assessment.get("id"), str):
        raise ValueError("remediation worklist input is invalid")
    findings = assessment.get("findings")
    if not isinstance(findings, list) or len(findings) > 1000:
        raise ValueError("remediation worklist exceeds its finding limit")
    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "informational": 4}
    due_order = {"overdue": 0, "due_today": 1, "upcoming": 2, "unscheduled": 3}
    items = []
    accepted_reviews = []
    for finding in findings:
        if not isinstance(finding, dict) or finding.get("state") not in FINDING_STATES or finding.get("severity") not in SEVERITIES or not isinstance(finding.get("id"), str):
            raise ValueError("remediation worklist finding is invalid")
        if finding["state"] == "accepted":
            acceptance = finding.get("risk_acceptance")
            if acceptance is not None and not isinstance(acceptance, dict):
                raise ValueError("accepted risk review record is invalid")
            due = acceptance.get("review_due_date") if acceptance else None
            if due is None:
                timing = "missing"
            else:
                if not isinstance(due, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
                    raise ValueError("accepted risk review date is invalid")
                try:
                    parsed = date.fromisoformat(due)
                except ValueError as exc:
                    raise ValueError("accepted risk review date is invalid") from exc
                timing = "overdue" if parsed < today else "due_today" if parsed == today else "upcoming"
            accepted_reviews.append({"finding_id": finding["id"], "severity": finding["severity"],
                                     "review_due_date": due, "timing": timing,
                                     "next_action": "closed_record" if assessment.get("state") == "closed" else
                                                    "monitor_risk" if timing == "upcoming" else "review_risk"})
            continue
        if finding["state"] == "fixed":
            continue
        remediation = finding.get("remediation")
        if remediation is not None and not isinstance(remediation, dict):
            raise ValueError("remediation worklist record is invalid")
        due = remediation.get("due_date") if remediation else None
        if due is None:
            timing = "unscheduled"
        else:
            if not isinstance(due, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
                raise ValueError("remediation worklist date is invalid")
            try:
                parsed = date.fromisoformat(due)
            except ValueError as exc:
                raise ValueError("remediation worklist date is invalid") from exc
            timing = "overdue" if parsed < today else "due_today" if parsed == today else "upcoming"
        if assessment.get("state") == "closed":
            action = "closed_record"
        elif finding["state"] == "open":
            action = "triage"
        elif finding["state"] == "triaged":
            action = "approve_plan" if remediation and remediation.get("owner") and remediation.get("plan") else "prepare_plan"
        else:
            if (not remediation or not remediation.get("owner") or not remediation.get("plan")
                    or remediation.get("approval_current") is not True):
                action = "review_approval"
            elif finding.get("latest_retest") and (
                    not isinstance(finding["latest_retest"], dict)
                    or finding["latest_retest"].get("outcome") != "pass"
                    or finding["latest_retest"].get("after_plan_approval") is not True):
                action = "review_retest"
            else:
                action = ("review_fix" if remediation.get("verification_note")
                          and remediation.get("verification_current") is True else "record_verification")
        items.append({"finding_id": finding["id"], "severity": finding["severity"],
                      "state": finding["state"], "due_date": due, "timing": timing, "next_action": action})
    items.sort(key=lambda item: (due_order[item["timing"]], item["due_date"] or "9999-12-31",
                                 severity_order[item["severity"]], item["finding_id"]))
    accepted_order = {"missing": 0, "overdue": 1, "due_today": 2, "upcoming": 3}
    accepted_reviews.sort(key=lambda item: (accepted_order[item["timing"]], item["review_due_date"] or "",
                                            severity_order[item["severity"]], item["finding_id"]))
    return {"assessment_id": assessment["id"], "as_of_utc": today.isoformat(),
            "provenance": "saved_assessor_records_not_independently_verified",
            "unresolved_count": len(items), "overdue_count": sum(item["timing"] == "overdue" for item in items),
            "critical_or_high_count": sum(item["severity"] in {"critical", "high"} for item in items),
            "items": items,
            "accepted_review_count": len(accepted_reviews),
            "accepted_reviews_due_count": sum(item["timing"] in {"missing", "overdue", "due_today"} for item in accepted_reviews),
            "accepted_reviews": accepted_reviews}


def assessment_closure_review(assessment: dict, *, as_of: date | None = None) -> dict:
    """Bind a closure decision to bounded, saved metadata without exposing evidence text."""
    if (not isinstance(assessment, dict) or assessment.get("state") not in {"draft", "authorised", "active", "paused"}
            or isinstance(assessment.get("updated"), bool)
            or not isinstance(assessment.get("updated"), (int, float))
            or not math.isfinite(assessment["updated"]) or assessment["updated"] <= 0):
        raise ValueError("assessment closure review requires an open saved record")
    worklist = remediation_worklist(assessment, as_of=as_of)
    findings = assessment["findings"]
    if any(not isinstance(item, dict) or isinstance(item.get("updated"), bool)
           or not isinstance(item.get("updated"), (int, float)) or not math.isfinite(item["updated"])
           or item["updated"] <= 0
           or item.get("remediation") is not None and not isinstance(item["remediation"], dict)
           or item.get("risk_acceptance") is not None and not isinstance(item["risk_acceptance"], dict)
           for item in findings):
        raise ValueError("assessment closure finding revision is invalid")
    events = assessment.get("events")
    if not isinstance(events, list) or len(events) > 100 or any(not isinstance(item, dict) for item in events):
        raise ValueError("assessment closure audit history is invalid")
    last_event_id = events[-1].get("id", 0) if events else 0
    if isinstance(last_event_id, bool) or not isinstance(last_event_id, int) or last_event_id < 0:
        raise ValueError("assessment closure audit revision is invalid")
    # Bind the decision to the actual scope, findings and supporting records.
    # Only the aggregate digest is returned or recorded in the closure event.
    metadata = {"id": assessment["id"], "state": assessment["state"], "updated": assessment["updated"],
                "as_of_utc": worklist["as_of_utc"], "last_event_id": last_event_id,
                "scope": {key: assessment.get(key) for key in
                          ("title", "engagement", "targets", "methods", "authorization_expires")},
                "findings": [{key: item.get(key) for key in
                              ("id", "title", "state", "severity", "target", "source", "summary",
                               "recommendation", "updated", "remediation", "risk_acceptance", "latest_retest")}
                             for item in findings],
                "events": events}
    try:
        encoded = json.dumps(metadata, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("assessment closure evidence is invalid") from exc
    digest = hashlib.sha256(encoded).hexdigest()
    return {"assessment_id": assessment["id"], "state": assessment["state"], "updated": assessment["updated"],
            "as_of_utc": worklist["as_of_utc"], "snapshot_sha256": digest,
            "total_findings": len(findings), "unresolved_count": worklist["unresolved_count"],
            "critical_or_high_unresolved_count": worklist["critical_or_high_count"],
            "accepted_reviews_due_count": worklist["accepted_reviews_due_count"],
            "fixed_count": sum(item["state"] == "fixed" for item in findings),
            "provenance": "saved_assessor_records_not_independently_verified"}
