"""Bind an authorised Strict Free queue batch to the current runtime policy."""
import hashlib
import json


def queue_policy_sha256(settings):
    from .task_service import _task_policy

    policy = _task_policy(settings)
    # These settings affect execution limits and context. Route addresses are
    # already represented by a digest in the task policy.
    policy["limits"] = {name: getattr(settings, name) for name in (
        "max_steps", "context_token_budget", "output_token_budget", "request_timeout_seconds",
        "provider_request_timeout_seconds", "agent_execution_timeout_seconds", "child_task_timeout_seconds",
        "parent_orchestration_timeout_seconds", "retry_limit", "content_preference",
    )}
    encoded = json.dumps(policy, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def validate_queue_policy(settings, expected):
    import hmac
    import re

    if (not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
            or settings.mode != "FREE" or settings.provider == "chatgpt"
            or not hmac.compare_digest(queue_policy_sha256(settings), expected)):
        raise ValueError("The queued batch policy changed. Review the queue and authorise it again.")
