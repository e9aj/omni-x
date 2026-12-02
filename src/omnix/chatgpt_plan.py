"""Official Sign in with ChatGPT plan-use transport for the local runtime.

Uses only the public Models and Responses API endpoints documented for
open-source clients. It does not use ChatGPT's private backend API and never
routes a failed plan request to a separately billed provider.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .chatgpt_oauth import ChatGPTAuthError, manager
from .pinned_http import PinnedHTTP, PinnedTransportError

API_HOST = "api.openai.com"
MODELS_PATH = "/v1/models"
RESPONSES_PATH = "/v1/responses"
MAX_CATALOG = 1_000_000
MAX_EVENT = 1_000_000
MAX_STREAM = 8_000_000


class ChatGPTPlanError(RuntimeError):
    """A safe plan-use failure without request bodies or credential material."""


def _safe_error(payload: object, status: int | None = None) -> str:
    code = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            candidate = error.get("code")
            if isinstance(candidate, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", candidate):
                code = candidate
    messages = {
        "subscription_sharing_user_not_eligible": "This ChatGPT account or workspace is not eligible for plan use.",
        "subscription_sharing_usage_limit_exceeded": "The ChatGPT plan-use limit was reached. Review the app limit in ChatGPT Usage settings.",
        "subscription_sharing_usage_unavailable": "ChatGPT plan usage is temporarily unavailable. No other billing route was tried.",
        "subscription_sharing_user_unavailable": "ChatGPT could not load the selected account or workspace. Retry later; no other billing route was tried.",
        "subscription_sharing_unsupported_capability": "The selected ChatGPT plan does not support a requested capability.",
        "subscription_sharing_route_not_supported": "This request route is not available for ChatGPT plan use.",
        "subscription_sharing_invalid_user": "The selected ChatGPT account could not be validated. Reconnect it if the account was revoked.",
        "chatpass_v2_scope_not_authorized": "The selected ChatGPT account has not authorised this plan-use capability.",
        "chatpass_v2_invalid_authorization_context": "The selected ChatGPT account has not authorised this plan-use capability.",
    }
    if code in messages:
        return messages[code]
    # Admission failures can use a {"detail": ...} payload instead of the
    # Responses API error object. Do not echo provider text, which may include
    # request data; classify only the HTTP status and keep billing behavior
    # explicit. A 403 alone does not prove subscription ineligibility.
    status_messages = {
        401: "ChatGPT did not accept this account grant (HTTP 401). Check the selected account and plan-use permission.",
        403: "ChatGPT refused this plan-use request (HTTP 403). The account, route, model or policy may not permit it.",
        429: "ChatGPT refused this plan-use request (HTTP 429). Check the app-specific usage limit before retrying.",
        503: "ChatGPT plan use is temporarily unavailable (HTTP 503). Retry later with bounded backoff.",
    }
    if status in status_messages:
        suffix = f" Provider code: {code}." if code else ""
        return f"{status_messages[status]}{suffix} No API billing fallback was attempted."
    return f"ChatGPT plan request failed (HTTP {status}). No API billing fallback was attempted." if status else "ChatGPT plan request failed. No API billing fallback was attempted."


def _token(account_id: str | None = None) -> tuple[str, str]:
    try:
        auth = manager()
        return auth.inference_access_token(account_id) if account_id is not None else auth.inference_access_token()
    except ChatGPTAuthError as exc:
        raise ChatGPTPlanError(str(exc)) from None


def list_models(account_id: str | None = None) -> list[dict[str, Any]]:
    token, _client_id = _token(account_id) if account_id is not None else _token()
    try:
        status, raw = PinnedHTTP(f"https://{API_HOST}{MODELS_PATH}", (API_HOST,), timeout=30).request(
            "GET", headers={"Authorization": f"Bearer {token}"}, max_bytes=MAX_CATALOG
        )
    except (PinnedTransportError, PermissionError, ValueError):
        raise ChatGPTPlanError("Could not securely load models for the selected ChatGPT account") from None
    if status != 200:
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            payload = None
        raise ChatGPTPlanError(_safe_error(payload, status))
    try:
        payload = json.loads(raw)
        rows = payload.get("models")
        if not isinstance(rows, list) or len(rows) > 5000:
            raise ValueError
        models = []
        seen = set()
        for row in rows:
            if not isinstance(row, dict) or row.get("visibility") != "list":
                continue
            slug, display_name = row.get("slug"), row.get("display_name")
            if (not isinstance(slug, str) or not slug or len(slug) > 200
                    or not isinstance(display_name, str) or len(display_name) > 300
                    or slug in seen):
                continue
            seen.add(slug)
            models.append({"id": slug, "owned_by": "OpenAI", "display_name": display_name,
                           "billing_source": "chatgpt-plan", "free": False,
                           "context_length": None, "capabilities": {}})
        return models
    except (ValueError, TypeError, AttributeError):
        raise ChatGPTPlanError("ChatGPT returned an invalid model catalogue") from None


def _responses_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(messages, list) or len(messages) > 512:
        raise ChatGPTPlanError("The conversation exceeded its message limit")
    result: list[dict[str, Any]] = []
    for message in messages:
        if not isinstance(message, dict):
            raise ChatGPTPlanError("The conversation contained an invalid message")
        role = message.get("role")
        if not isinstance(role, str):
            raise ChatGPTPlanError("The conversation contained an unsupported message role")
        if role in {"system", "developer", "user", "assistant"}:
            content = message.get("content")
            if content is not None:
                if not isinstance(content, str) or len(content) > 100_000:
                    raise ChatGPTPlanError("A conversation message exceeded its size limit")
                result.append({"role": role, "content": content})
        if role == "assistant":
            calls = message.get("tool_calls") or []
            if not isinstance(calls, list) or len(calls) > 64:
                raise ChatGPTPlanError("The conversation contained invalid tool calls")
            for call in calls:
                function = call.get("function") if isinstance(call, dict) else None
                call_id = call.get("id") if isinstance(call, dict) else None
                name = function.get("name") if isinstance(function, dict) else None
                arguments = function.get("arguments") if isinstance(function, dict) else None
                if not all(isinstance(value, str) and value for value in (call_id, name)) or not isinstance(arguments, str):
                    raise ChatGPTPlanError("The conversation contained an invalid function call")
                result.append({"type": "function_call", "call_id": call_id[:256],
                               "name": name[:128], "arguments": arguments[:100_000]})
        elif role == "tool":
            call_id, output = message.get("tool_call_id"), message.get("content")
            if not isinstance(call_id, str) or not call_id or not isinstance(output, str) or len(output) > 100_000:
                raise ChatGPTPlanError("The conversation contained an invalid function result")
            result.append({"type": "function_call_output", "call_id": call_id[:256], "output": output})
        elif role not in {"system", "developer", "user", "assistant"}:
            raise ChatGPTPlanError("The conversation contained an unsupported message role")
    if not result:
        raise ChatGPTPlanError("The conversation is empty")
    return result


def _responses_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if tools is not None and not isinstance(tools, list):
        raise ChatGPTPlanError("A requested tool definition was invalid")
    result = []
    for item in tools or []:
        function = item.get("function") if isinstance(item, dict) else None
        if not isinstance(function, dict):
            raise ChatGPTPlanError("A requested tool definition was invalid")
        name, schema = function.get("name"), function.get("parameters")
        if not isinstance(name, str) or not name or len(name) > 128 or not isinstance(schema, dict):
            raise ChatGPTPlanError("A requested tool definition was invalid")
        tool: dict[str, Any] = {"type": "function", "name": name, "parameters": schema, "strict": False}
        description = function.get("description")
        if isinstance(description, str):
            tool["description"] = description[:1000]
        result.append(tool)
        if len(result) > 64:
            raise ChatGPTPlanError("Too many tool definitions were requested")
    return result


def stream(model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None,
           parameters: dict[str, Any] | None = None, *, on_delta=None, cancel_event=None,
           timeout: int = 180, account_id: str | None = None) -> dict[str, Any]:
    if not isinstance(model, str) or not model or len(model) > 200:
        raise ChatGPTPlanError("The selected ChatGPT model identifier is invalid")
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Task cancelled")
    try:
        catalogue = list_models(account_id) if account_id is not None else list_models()
        available = {item["id"] for item in catalogue}
    except (ChatGPTPlanError, KeyError, TypeError):
        raise ChatGPTPlanError("Could not verify the selected model for this ChatGPT account") from None
    if model not in available:
        raise ChatGPTPlanError("The selected model is not available for this ChatGPT account")
    token, _client_id = _token(account_id) if account_id is not None else _token()
    body: dict[str, Any] = {"model": model, "input": _responses_input(messages),
                            "store": False, "stream": True}
    converted_tools = _responses_tools(tools)
    if converted_tools:
        body["tools"] = converted_tools
    output_limit = (parameters or {}).get("max_tokens", 2048)
    if isinstance(output_limit, bool) or not isinstance(output_limit, int) or not 1 <= output_limit <= 8192:
        raise ChatGPTPlanError("The requested output limit is invalid")
    body["max_output_tokens"] = output_limit
    raw_buffer = bytearray()
    total_bytes = 0
    text_parts: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    usage: dict[str, Any] = {}
    completed = False

    def consume_frame(frame: bytes) -> None:
        nonlocal completed, usage
        data_lines = [line[5:].lstrip() for line in frame.splitlines() if line.startswith(b"data:")]
        if not data_lines:
            return
        if len(data_lines) != 1 or len(data_lines[0]) > MAX_EVENT:
            raise ChatGPTPlanError("ChatGPT returned an invalid stream event")
        try:
            event = json.loads(data_lines[0])
        except (ValueError, UnicodeDecodeError):
            raise ChatGPTPlanError("ChatGPT returned an invalid stream event") from None
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            raise ChatGPTPlanError("ChatGPT returned an invalid stream event")
        event_type = event["type"]
        if event_type == "response.output_text.delta":
            delta = event.get("delta")
            if not isinstance(delta, str):
                raise ChatGPTPlanError("ChatGPT returned an invalid text event")
            if delta:
                text_parts.append(delta)
                if on_delta:
                    on_delta(delta)
        elif event_type == "response.output_item.added":
            item = event.get("item")
            index = event.get("output_index")
            if isinstance(item, dict) and item.get("type") == "function_call" and isinstance(index, int) and 0 <= index < 128:
                calls[index] = {"id": str(item.get("call_id") or "")[:256], "type": "function",
                                "function": {"name": str(item.get("name") or "")[:128], "arguments": ""}}
        elif event_type == "response.function_call_arguments.delta":
            index, delta = event.get("output_index"), event.get("delta")
            call = calls.get(index) if isinstance(index, int) else None
            if call is None or not isinstance(delta, str) or len(call["function"]["arguments"]) + len(delta) > 100_000:
                raise ChatGPTPlanError("ChatGPT returned an invalid function-call event")
            call["function"]["arguments"] += delta
        elif event_type == "response.output_item.done":
            item = event.get("item")
            index = event.get("output_index")
            if isinstance(item, dict) and item.get("type") == "function_call" and isinstance(index, int) and 0 <= index < 128:
                prior = calls.get(index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                prior["id"] = str(item.get("call_id") or prior["id"])[:256]
                prior["function"]["name"] = str(item.get("name") or prior["function"]["name"])[:128]
                final_args = item.get("arguments")
                if isinstance(final_args, str):
                    prior["function"]["arguments"] = final_args[:100_000]
                calls[index] = prior
        elif event_type in {"response.failed", "response.incomplete", "error"}:
            response = event.get("response")
            response_error = response.get("error") if isinstance(response, dict) else event.get("error")
            raise ChatGPTPlanError(_safe_error({"error": response_error}))
        elif event_type == "response.completed":
            response = event.get("response")
            raw_usage = response.get("usage") if isinstance(response, dict) else None
            if isinstance(raw_usage, dict):
                usage = {target: raw_usage[source] for source, target in
                         (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens"))
                         if type(raw_usage.get(source)) is int and raw_usage[source] >= 0}
            completed = True

    def receive(chunk: bytes) -> None:
        nonlocal total_bytes
        total_bytes += len(chunk)
        if total_bytes > MAX_STREAM:
            raise ChatGPTPlanError("ChatGPT response exceeded its size limit")
        raw_buffer.extend(chunk)
        if len(raw_buffer) > MAX_EVENT and b"\n\n" not in raw_buffer and b"\r\n\r\n" not in raw_buffer:
            raise ChatGPTPlanError("ChatGPT returned an oversized stream event")
        while True:
            marker = raw_buffer.find(b"\n\n")
            marker_size = 2
            alt = raw_buffer.find(b"\r\n\r\n")
            if alt >= 0 and (marker < 0 or alt < marker):
                marker, marker_size = alt, 4
            if marker < 0:
                break
            frame = bytes(raw_buffer[:marker])
            del raw_buffer[:marker + marker_size]
            consume_frame(frame)

    try:
        status, raw = PinnedHTTP(f"https://{API_HOST}{RESPONSES_PATH}", (API_HOST,), timeout=timeout).stream(
            "POST", json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
             "Accept": "text/event-stream"}, on_chunk=receive,
            cancel_event=cancel_event, max_bytes=MAX_STREAM
        )
    except PinnedTransportError as exc:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Task cancelled") from None
        raise ChatGPTPlanError("ChatGPT plan stream was interrupted. No API billing fallback was attempted.") from None
    except (ValueError, TypeError, PermissionError):
        raise ChatGPTPlanError("ChatGPT request could not be sent over the permitted transport") from None
    if status != 200:
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            payload = None
        raise ChatGPTPlanError(_safe_error(payload, status))
    if raw_buffer:
        consume_frame(bytes(raw_buffer))
    if not completed:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Task cancelled")
        raise ChatGPTPlanError("ChatGPT stream ended before response.completed. No API billing fallback was attempted.")
    return {"model": model, "choices": [{"message": {"role": "assistant", "content": "".join(text_parts),
             "tool_calls": [calls[index] for index in sorted(calls)]}}], "usage": usage}
