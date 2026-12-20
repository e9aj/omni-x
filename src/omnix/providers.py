from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse
from dataclasses import dataclass
from typing import Any

from .config import Settings
from .secrets import get_secret


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    key_name: str
    kind: str = "openai"
    free_eligible: bool = False


PROVIDERS = {
    "openai": Provider("openai", "https://api.openai.com/v1", "OPENAI_API_KEY"),
    # NVIDIA's hosted NIM endpoint is OpenAI-compatible, but a free prototype
    # endpoint is not a guarantee of zero-cost or continuing free access.
    "nvidia": Provider("nvidia", "https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY"),
    "nemotron-local": Provider("nemotron-local", "http://127.0.0.1:8000/v1", ""),
    "omniroute": Provider("omniroute", "http://127.0.0.1:20128/v1", "OMNIROUTE_API_KEY", free_eligible=True),
    "openrouter": Provider("openrouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "groq": Provider("groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY", free_eligible=True),
    "cerebras": Provider("cerebras", "https://api.cerebras.ai/v1", "CEREBRAS_API_KEY", free_eligible=True),
    "gemini": Provider("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", free_eligible=True),
    "mistral": Provider("mistral", "https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "together": Provider("together", "https://api.together.xyz/v1", "TOGETHER_API_KEY"),
    "deepseek": Provider("deepseek", "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY"),
    "anthropic": Provider("anthropic", "https://api.anthropic.com", "ANTHROPIC_API_KEY", "anthropic"),
    "chatgpt": Provider("chatgpt", "https://api.openai.com/v1", "", "chatgpt"),
}

NVIDIA_NEMOTRON_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"


def restricted_hosted_model(provider: str, model: str) -> bool:
    """Identify hosted routes without a verified private-data admission path."""
    # OpenRouter's free Ultra endpoint prohibits personal and confidential
    # information. Normal OMNI-X requests can include history and workspace
    # context, so the general inference path cannot safely use this endpoint.
    return provider == "openrouter" and model.casefold() == NVIDIA_NEMOTRON_MODEL + ":free"


def verified_zero_price_route(provider: str, model: str, settings: Settings) -> bool:
    """Recognise only explicitly scoped zero-price routes.

    A provider offering a free account tier does not establish that the
    configured account or model is free. Custom OpenRouter endpoints cannot
    inherit the official service's free model naming convention.
    """
    if provider == "omniroute":
        return settings.provider == provider and model in settings.free_models
    if provider == "openrouter":
        official = PROVIDERS[provider].base_url
        return (settings.provider == provider and settings.base_url.rstrip("/") in {"", official}
                and (model == "openrouter/free" or model.lower().endswith(":free")))
    # A loopback service may forward requests. Its address cannot establish
    # zero-cost eligibility for inference or shared-budget admission.
    return False


class ProviderError(RuntimeError):
    pass


def supports_reasoning_effort(provider: str, model: str) -> bool:
    """Return true only for provider/model pairs with a documented control."""
    return ((provider == "openai" and bool(re.fullmatch(r"gpt-5\.2(?:-\d{4}-\d{2}-\d{2})?", model, re.IGNORECASE)))
            or (provider == "nvidia" and model == "nvidia/nemotron-3-ultra-550b-a55b"))


def supports_tool_calling(provider: str, model: str) -> bool:
    """Fail closed for routes whose official inference schema is unverified."""
    # NVIDIA's model page advertises function calling, but the hosted Nemotron
    # 3 Ultra request schema documents text, reasoning and SSE without `tools`
    # or `tool_choice`. Keep this route disabled until that endpoint contract
    # and response handling are verified, independently of model capability.
    if provider in {"nvidia", "nemotron-local"}:
        return False
    return True


def _nvidia_text_messages(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Adapt OMNI-X text history to the documented hosted NIM role order."""
    if not isinstance(messages, list) or not 1 <= len(messages) <= 200:
        raise ProviderError("NVIDIA requires 1 to 200 text messages")
    result: list[dict[str, str]] = []
    total = 0
    saw_user = False
    for item in messages:
        if not isinstance(item, dict) or set(item) != {"role", "content"}:
            raise ProviderError("NVIDIA message must contain only a text role and content")
        role, content = item["role"], item["content"]
        if role not in {"system", "user", "assistant"} or not isinstance(content, str) or not content.strip():
            raise ProviderError("NVIDIA message role or text is unsupported")
        total += len(content)
        if total > 1_000_000:
            raise ProviderError("NVIDIA text messages exceed the local request limit")
        if role == "system":
            if saw_user:
                raise ProviderError("NVIDIA system message must precede the user")
        elif role == "assistant":
            if not saw_user:
                raise ProviderError("NVIDIA conversation must begin with a user message")
        else:
            saw_user = True
        if result and result[-1]["role"] == role:
            total += 2
            if total > 1_000_000:
                raise ProviderError("NVIDIA text messages exceed the local request limit")
            result[-1]["content"] += "\n\n" + content
        else:
            result.append({"role": role, "content": content})
    if result[-1]["role"] != "user":
        raise ProviderError("NVIDIA conversation must end with a user message")
    return result


def _nvidia_response_model(model: Any, expected: str) -> None:
    # Some compatible local servers omit the model field. When supplied, it
    # must agree with the exact advertised ID selected for this request.
    if model is not None and model != expected:
        raise ProviderError("NVIDIA response model differs from the selected model; result was not accepted")


def _nvidia_reject_tool_response(result: Any, expected: str) -> None:
    if not isinstance(result, dict):
        raise ProviderError("NVIDIA response is invalid")
    _nvidia_response_model(result.get("model"), expected)
    if "tool_calls" in result or "function_call" in result:
        raise ProviderError("NVIDIA tool-call response is unsupported; no tool was executed")
    for choice in result.get("choices", []) if isinstance(result.get("choices"), list) else []:
        if not isinstance(choice, dict):
            continue
        message = choice.get("message")
        if (choice.get("finish_reason") in ("tool_calls", "function_call")
                or isinstance(message, dict) and ("tool_calls" in message or "function_call" in message)):
            raise ProviderError("NVIDIA tool-call response is unsupported; no tool was executed")
        if choice.get("finish_reason") == "length":
            raise ProviderError("NVIDIA response reached the token limit before completion")
    choices = result.get("choices")
    if (not isinstance(choices, list) or not choices or not isinstance(choices[0], dict)
            or not isinstance(choices[0].get("message"), dict)
            or not isinstance(choices[0]["message"].get("content"), str)
            or not choices[0]["message"]["content"].strip()):
        raise ProviderError("NVIDIA response has no final text content")


def _anthropic_usage(usage: Any) -> dict[str, Any]:
    """Preserve missing usage rather than reporting fabricated zero counts."""
    if not isinstance(usage, dict):
        return {}
    return {target: usage[source] for source, target in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens")) if source in usage}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _safe_generation_parameters(parameters: dict[str, Any] | None, *, provider: str, model: str) -> dict[str, Any]:
    """Allow only bounded, provider-neutral generation controls."""
    if not parameters:
        return {}
    result: dict[str, Any] = {}
    if provider == "nvidia" and model == "nvidia/nemotron-3-ultra-550b-a55b":
        # This hosted NIM schema accepts strictly positive sampling values up
        # to 1. Reject instead of silently clamping a caller's requested value.
        for field in ("temperature", "top_p"):
            if field in parameters:
                value = parameters[field]
                if (isinstance(value, bool) or not isinstance(value, (int, float)) or
                        not math.isfinite(value) or not 0 < value <= 1):
                    raise ProviderError(f"{field} must be greater than 0 and at most 1 for NVIDIA Nemotron 3 Ultra")
    if isinstance(parameters.get("temperature"), (int, float)):
        result["temperature"] = max(0.0, min(float(parameters["temperature"]), 2.0))
    if isinstance(parameters.get("top_p"), (int, float)):
        result["top_p"] = max(0.0, min(float(parameters["top_p"]), 1.0))
    if isinstance(parameters.get("max_tokens"), int):
        result["max_tokens"] = max(1, min(parameters["max_tokens"], 8192))
    if isinstance(parameters.get("seed"), int):
        result["seed"] = parameters["seed"]
    reasoning_effort = parameters.get("reasoning_effort")
    if reasoning_effort is not None:
        if not isinstance(reasoning_effort, str) or reasoning_effort not in {"low", "medium", "high"}:
            raise ProviderError("reasoning effort must be low, medium or high")
        if not supports_reasoning_effort(provider, model):
            raise ProviderError("reasoning effort is unsupported for this provider/model route")
        # NVIDIA's documented API accepts none|medium|high. The desktop's
        # lowest setting maps to no reasoning; medium/high retain their names.
        result["reasoning_effort"] = ("none" if provider == "nvidia" and reasoning_effort == "low" else reasoning_effort)
    return result


def _validate_http_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ProviderError("provider URL must use HTTP(S)")
    if parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
        raise ProviderError("provider URL must not contain credentials, query or fragment")
    if parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ProviderError("unencrypted provider URLs are limited to loopback")
    return url


_CREDENTIAL_UNSET = object()


class ModelClient:
    def __init__(self, settings: Settings, *, plan_account_id: str | None = None, plan_usage_authorized: bool = False,
                 credential_override: str | None | object = _CREDENTIAL_UNSET):
        if settings.provider not in PROVIDERS:
            raise ProviderError(f"Unknown provider '{settings.provider}'. Supported: {', '.join(PROVIDERS)}")
        self.settings = settings
        self.provider = PROVIDERS[settings.provider]
        self.local_nemotron_endpoint = None
        self.local_nemotron_model = NVIDIA_NEMOTRON_MODEL
        if self.provider.name == "nemotron-local":
            from .nemotron_endpoint import local_nemotron_wire_model, validate_nemotron_endpoint
            from .nemotron_thinking import local_thinking_kwargs
            from .nemotron_usage import local_usage_kwargs
            if settings.model != NVIDIA_NEMOTRON_MODEL:
                raise ProviderError("Local Nemotron requires the reviewed model")
            try:
                self.local_nemotron_endpoint = validate_nemotron_endpoint(settings.base_url or settings.nemotron_local_endpoint or self.provider.base_url)
                self.local_nemotron_model = local_nemotron_wire_model(settings)
                local_thinking_kwargs(settings)
                local_usage_kwargs(settings)
                if settings.nemotron_local_endpoint and settings.nemotron_local_endpoint != self.local_nemotron_endpoint:
                    raise ValueError("local Nemotron endpoint settings disagree")
            except ValueError as exc:
                raise ProviderError(str(exc)) from None
        if self.provider.name == "nvidia" and settings.model != NVIDIA_NEMOTRON_MODEL:
            raise ProviderError("NVIDIA inference is limited to the reviewed Nemotron 3 Ultra model")
        self.plan_account_id = plan_account_id
        self.plan_usage_authorized = plan_usage_authorized is True
        # Provider credentials must not follow a user-supplied endpoint to a
        # different origin. OmniRoute is an explicitly configured gateway with
        # its own credential; direct providers use their canonical origin.
        if settings.base_url and self.provider.name not in {"omniroute", "nemotron-local"} and self.provider.kind != "anthropic":
            configured = urlparse(_validate_http_url(settings.base_url))
            canonical = urlparse(self.provider.base_url)
            if (configured.scheme.lower(), configured.hostname, configured.port) != (canonical.scheme.lower(), canonical.hostname, canonical.port):
                raise ProviderError("custom provider endpoint must use the provider's official origin")
        if credential_override is not _CREDENTIAL_UNSET and credential_override is not None and not isinstance(credential_override, str):
            raise ProviderError("Provider credential is invalid")
        self.api_key = (None if self.provider.kind == "chatgpt" or self.provider.name == "nemotron-local" else
                        (get_secret(self.provider.key_name) or os.environ.get(self.provider.key_name)
                         if credential_override is _CREDENTIAL_UNSET else credential_override))
        if not self.api_key and self.provider.name not in {"omniroute", "chatgpt", "nemotron-local"}:
            raise ProviderError(f"No credential configured for {self.provider.name}; use 'omnix config set-key {self.provider.key_name}'")

    def _require_inference_admission(self) -> None:
        # Catalogue access is separate from inference. A hosted trial does not
        # establish account pricing or an enforceable spend cap, even when a
        # caller bypasses the router. A loopback service can also forward work.
        if self.provider.name == "nvidia":
            raise ProviderError("NVIDIA hosted inference is disabled until account pricing and enforceable budget admission are verified")
        if restricted_hosted_model(self.provider.name, self.settings.model):
            raise ProviderError("This hosted model is disabled because its terms prohibit personal or confidential data")
        if self.provider.kind == "chatgpt" and (self.settings.mode == "FREE" or not self.plan_usage_authorized):
            raise ProviderError("ChatGPT plan inference requires request-level financial authorisation and is blocked in Strict Free mode")
        if self.provider.name == "nemotron-local" and self.settings.mode == "FREE":
            raise ProviderError("Strict Free mode blocks local Nemotron because zero-cost eligibility is not verified")
        if self.provider.name == "nemotron-local" and self.settings.allow_paid is not True:
            raise ProviderError("Local Nemotron inference requires explicit paid-use authorisation because the service may forward requests")
        if self.settings.mode == "FREE" and not verified_zero_price_route(self.provider.name, self.settings.model, self.settings):
            raise ProviderError("Strict Free mode blocks this provider because zero-cost eligibility is not verified")
        if (self.provider.name == "omniroute" and self.settings.allow_paid is not True
                and not verified_zero_price_route(self.provider.name, self.settings.model, self.settings)):
            raise ProviderError("Gateway model requires verified free eligibility or explicit paid-use authorisation")
        if (self.provider.kind != "chatgpt" and self.settings.allow_paid is not True
                and not verified_zero_price_route(self.provider.name, self.settings.model, self.settings)):
            raise ProviderError("Provider inference requires verified zero-cost eligibility or explicit paid-use authorisation")

    def _require_local_nemotron_transport(self, url: str, headers: dict[str, str], body=None) -> None:
        if self.provider.name != "nemotron-local":
            return
        # Catalogue inspection sends no conversation content. Inference still
        # requires explicit authorisation, including for a loopback service.
        if body is not None or self.settings.mode == "FREE":
            self._require_inference_admission()
        from .nemotron_endpoint import local_nemotron_wire_model, validate_nemotron_endpoint
        from .nemotron_thinking import local_thinking_kwargs
        from .nemotron_usage import local_usage_kwargs
        try:
            thinking = local_thinking_kwargs(self.settings)
            usage = local_usage_kwargs(self.settings)
            current_endpoint = validate_nemotron_endpoint(self.settings.base_url or self.settings.nemotron_local_endpoint or self.local_nemotron_endpoint)
            if (current_endpoint != self.local_nemotron_endpoint or
                    (self.settings.nemotron_local_endpoint and self.settings.nemotron_local_endpoint != current_endpoint) or
                    local_nemotron_wire_model(self.settings) != self.local_nemotron_model):
                raise ValueError("local Nemotron route changed; review the endpoint and model again")
        except ValueError as exc:
            raise ProviderError(str(exc)) from None
        expected = self.local_nemotron_endpoint + ("/models" if body is None else "/chat/completions")
        if (url != expected or headers or (body is not None and
                (not isinstance(body, dict) or body.get("model") != self.local_nemotron_model or
                 ("chat_template_kwargs" in body) != bool(thinking) or
                 (thinking and (not isinstance(body.get("chat_template_kwargs"), dict) or
                                set(body["chat_template_kwargs"]) != {"enable_thinking"} or
                                body["chat_template_kwargs"]["enable_thinking"] is not thinking["chat_template_kwargs"]["enable_thinking"])) or
                 ("stream_options" in body) != bool(usage and body.get("stream") is True) or
                 ("stream_options" in body and (not isinstance(body["stream_options"], dict) or
                  set(body["stream_options"]) != {"include_usage"} or body["stream_options"]["include_usage"] is not True)) or
                 any(key in body for key in ("tools", "tool_choice", "functions", "function_call"))))):
            raise ProviderError("Local Nemotron transport requires its approved loopback endpoint without credentials")

    def _verify_gateway_route(self, *, tools: bool = False) -> None:
        """Recheck free pricing and requested tool capability before inference."""
        free_required = self.settings.mode == "FREE" or self.settings.allow_paid is not True
        if self.provider.name != "omniroute" or (not free_required and not tools):
            return
        from .discovery import current_free_model, current_gateway_model
        try:
            lookup = current_free_model if free_required else current_gateway_model
            model = lookup(self.settings, self.settings.model)
        except (ValueError, OSError):
            raise ProviderError("Gateway model could not be verified; no request was sent") from None
        capabilities = model.get("capabilities")
        if tools and not (isinstance(capabilities, dict) and capabilities.get("tool_calling") is True):
            raise ProviderError("Gateway tool calling is not verified; no request was sent")

    def _require_local_nemotron_model(self) -> None:
        """Check the configured local catalogue before sending conversation content."""
        if self.provider.name == "nemotron-local":
            self._require_inference_admission()
            if not any(item["id"] == self.local_nemotron_model for item in self.list_models()):
                raise ProviderError("The local service does not list the reviewed Nemotron model; no conversation was sent")

    def _base_url(self) -> str:
        if self.provider.name == "nemotron-local":
            return self.local_nemotron_endpoint
        return self.settings.base_url or self.provider.base_url

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None,
                 parameters: dict[str, Any] | None = None) -> dict[str, Any]:
        self._require_inference_admission()
        if tools and not supports_tool_calling(self.provider.name, self.settings.model):
            raise ProviderError("tool calling is not documented for this NVIDIA NIM model; request was not sent")
        if self.provider.kind == "chatgpt":
            from .chatgpt_plan import stream
            account = {"account_id": self.plan_account_id} if self.plan_account_id is not None else {}
            return stream(self.settings.model, messages, tools, parameters,
                          timeout=min(300, max(1, int(self.settings.provider_request_timeout_seconds))),
                          **account)
        if self.provider.kind == "anthropic":
            return self._anthropic(messages, tools or [], parameters)
        url = self._base_url().rstrip("/") + "/chat/completions"
        if self.provider.name in {"nvidia", "nemotron-local"}:
            messages = _nvidia_text_messages(messages)
        body: dict[str, Any] = {"model": self.local_nemotron_model if self.provider.name == "nemotron-local" else self.settings.model, "messages": messages}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        body.update(_safe_generation_parameters(parameters, provider=self.provider.name, model=self.settings.model))
        if self.provider.name == "nemotron-local":
            from .nemotron_thinking import local_thinking_kwargs
            body.update(local_thinking_kwargs(self.settings))
        self._require_inference_admission()
        self._require_local_nemotron_model()
        self._verify_gateway_route(tools=bool(tools))
        result = self._post(url, body, self._auth_headers())
        if self.provider.name in {"nvidia", "nemotron-local"}:
            _nvidia_reject_tool_response(result, self.local_nemotron_model if self.provider.name == "nemotron-local" else self.settings.model)
        return result

    def stream(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None,
               parameters: dict[str, Any] | None = None, on_delta=None, cancel_event=None) -> dict[str, Any]:
        """Consume OpenAI-compatible SSE incrementally and reconstruct tool calls.

        No retry is attempted here: replaying a partially displayed response can
        duplicate output or actions. The runtime still owns all tool dispatch.
        """
        self._require_inference_admission()
        if tools and not supports_tool_calling(self.provider.name, self.settings.model):
            raise ProviderError("tool calling is not documented for this NVIDIA NIM model; request was not sent")
        if self.provider.kind == "chatgpt":
            from .chatgpt_plan import stream
            account = {"account_id": self.plan_account_id} if self.plan_account_id is not None else {}
            return stream(self.settings.model, messages, tools, parameters, on_delta=on_delta,
                          cancel_event=cancel_event,
                          timeout=min(300, max(1, int(self.settings.provider_request_timeout_seconds))),
                          **account)
        if self.provider.kind == "anthropic":
            return self._anthropic_stream(messages, tools or [], parameters, on_delta, cancel_event)
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Task cancelled")
        url = self._base_url().rstrip("/") + "/chat/completions"
        if self.provider.name != "nemotron-local":
            url = _validate_http_url(url)
        if self.provider.name in {"nvidia", "nemotron-local"}:
            messages = _nvidia_text_messages(messages)
        body: dict[str, Any] = {"model": self.local_nemotron_model if self.provider.name == "nemotron-local" else self.settings.model, "messages": messages, "stream": True}
        # OpenAI documents a final usage-only chunk when this option is set.
        # Other compatible endpoints may reject the option, so leave them unchanged.
        if self.provider.name == "openai" and not self.settings.base_url:
            body["stream_options"] = {"include_usage": True}
        if tools:
            body.update({"tools": tools, "tool_choice": "auto"})
        body.update(_safe_generation_parameters(parameters, provider=self.provider.name, model=self.settings.model))
        if self.provider.name == "nemotron-local":
            from .nemotron_thinking import local_thinking_kwargs
            from .nemotron_usage import local_usage_kwargs
            body.update(local_thinking_kwargs(self.settings))
            body.update(local_usage_kwargs(self.settings))
        self._require_inference_admission()
        self._require_local_nemotron_model()
        self._verify_gateway_route(tools=bool(tools))
        self._require_local_nemotron_transport(url, self._auth_headers(), body)
        request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "Accept": "text/event-stream", **self._auth_headers()}, method="POST")
        chunks: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        usage: dict[str, Any] = {}
        model = self.settings.model
        total = 0
        done = False
        try:
            opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({})] if self.provider.name == "nemotron-local" else []), _NoRedirect)
            with opener.open(request, timeout=getattr(self.settings, "provider_request_timeout_seconds", self.settings.request_timeout_seconds)) as response:  # nosec B310
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise RuntimeError("Task cancelled")
                    line = response.readline(1_000_001)
                    if not line:
                        break
                    total += len(line)
                    if total > 8_000_000 or len(line) > 1_000_000:
                        raise ProviderError("Provider stream exceeded size limit")
                    if not line.startswith(b"data:"):
                        continue
                    data = line[5:].strip()
                    if data == b"[DONE]":
                        done = True
                        break
                    try:
                        part = json.loads(data)
                        if not isinstance(part, dict):
                            raise ValueError("invalid event")
                        if part.get("error"):
                            raise ProviderError("Provider reported a streaming error")
                        if self.provider.name in {"nvidia", "nemotron-local"}:
                            _nvidia_response_model(part.get("model"), self.local_nemotron_model if self.provider.name == "nemotron-local" else self.settings.model)
                        if self.provider.name in {"nvidia", "nemotron-local"} and ("tool_calls" in part or "function_call" in part):
                            raise ProviderError("NVIDIA tool-call response is unsupported; no tool was executed")
                        model = part.get("model") or model
                        usage = part.get("usage") or usage
                        for choice in part.get("choices") or []:
                            delta = choice.get("delta") or {}
                            message = choice.get("message") or {}
                            if (self.provider.name in {"nvidia", "nemotron-local"} and
                                    ("tool_calls" in delta or "function_call" in delta
                                     or "tool_calls" in message or "function_call" in message
                                     or choice.get("finish_reason") in ("tool_calls", "function_call"))):
                                raise ProviderError("NVIDIA tool-call response is unsupported; no tool was executed")
                            if self.provider.name in {"nvidia", "nemotron-local"} and choice.get("finish_reason") == "length":
                                raise ProviderError("NVIDIA response reached the token limit before completion")
                            if choice.get("index", 0) != 0:
                                continue
                            text = delta.get("content")
                            if isinstance(text, str) and text:
                                chunks.append(text)
                                if on_delta:
                                    on_delta(text)
                            for item in delta.get("tool_calls") or []:
                                index = item.get("index")
                                if not isinstance(index, int) or index < 0 or index >= 128:
                                    raise ValueError("invalid tool call index")
                                call = calls.setdefault(index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                                call["id"] += item.get("id") or ""
                                function = item.get("function") or {}
                                call["function"]["name"] += function.get("name") or ""
                                call["function"]["arguments"] += function.get("arguments") or ""
                    except (ValueError, TypeError, AttributeError, KeyError) as exc:
                        raise ProviderError("Invalid provider stream event") from exc
        except urllib.error.HTTPError as exc:
            exc.close()
            raise ProviderError(f"Provider HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError("Provider stream failed or timed out") from exc
        if not done:
            raise ProviderError("Provider stream ended before completion")
        if self.provider.name in {"nvidia", "nemotron-local"} and not "".join(chunks).strip():
            raise ProviderError("NVIDIA response has no final text content")
        return {"model": model, "choices": [{"message": {"role": "assistant", "content": "".join(chunks), "tool_calls": [calls[i] for i in sorted(calls)]}}], "usage": usage}

    def list_models(self) -> list[dict[str, Any]]:
        if self.provider.name == "nemotron-local" and self.settings.mode == "FREE":
            raise ProviderError("Strict Free mode blocks local Nemotron because zero-cost eligibility is not verified")
        if self.provider.kind == "chatgpt":
            from .chatgpt_plan import list_models
            return list_models(self.plan_account_id) if self.plan_account_id is not None else list_models()
        if self.provider.kind == "anthropic":
            return []
        url = self._base_url().rstrip("/") + "/models"
        response = self._request_json(url, self._auth_headers())
        models = response.get("data", [])
        if self.provider.name in {"nvidia", "nemotron-local"}:
            if "data" not in response or not isinstance(models, list) or len(models) > 200:
                raise ProviderError("NVIDIA NIM catalogue response is invalid")
            seen: set[str] = set()
            for item in models:
                ident = item.get("id") if isinstance(item, dict) else None
                if (not isinstance(ident, str) or not 1 <= len(ident) <= 200 or
                        any(ord(char) < 32 or ord(char) == 127 for char in ident) or ident in seen):
                    raise ProviderError("NVIDIA NIM catalogue response is invalid")
                seen.add(ident)
        return models

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def health_check(self) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            models = self.list_models()
            return {"provider": self.provider.name, "healthy": True, "latency_ms": round((time.perf_counter() - started) * 1000, 1), "models": len(models)}
        except ProviderError as exc:
            return {"provider": self.provider.name, "healthy": False, "latency_ms": round((time.perf_counter() - started) * 1000, 1), "error": str(exc)}

    def _anthropic_body(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                        parameters: dict[str, Any] | None = None) -> dict[str, Any]:
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        converted: list[dict[str, Any]] = []
        for message in messages:
            role = message.get("role")
            if role == "system":
                continue
            if role == "tool":
                block = {"type": "tool_result", "tool_use_id": message.get("tool_call_id", ""), "content": message.get("content") or ""}
                if converted and converted[-1]["role"] == "user" and isinstance(converted[-1]["content"], list):
                    converted[-1]["content"].append(block)
                else:
                    converted.append({"role": "user", "content": [block]})
            elif role == "assistant" and message.get("tool_calls"):
                blocks = []
                if message.get("content"):
                    blocks.append({"type": "text", "text": message["content"]})
                for call in message["tool_calls"]:
                    try:
                        arguments = json.loads(call["function"].get("arguments") or "{}")
                        if not isinstance(arguments, dict):
                            raise ValueError("tool arguments must be an object")
                        blocks.append({"type": "tool_use", "id": call["id"], "name": call["function"]["name"], "input": arguments})
                    except (KeyError, TypeError, ValueError) as exc:
                        raise ProviderError("Invalid tool call in provider history") from exc
                converted.append({"role": "assistant", "content": blocks})
            elif role in {"user", "assistant"}:
                converted.append({"role": role, "content": message.get("content") or ""})
        body: dict[str, Any] = {"model": self.settings.model, "max_tokens": 4096, "messages": converted}
        if system:
            body["system"] = system
        if tools:
            body["tools"] = [{"name": t["function"]["name"], "description": t["function"].get("description", ""), "input_schema": t["function"]["parameters"]} for t in tools]
        controls = _safe_generation_parameters(parameters, provider=self.provider.name, model=self.settings.model)
        controls.pop("seed", None)
        body.update(controls)
        return body

    def _anthropic(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                   parameters: dict[str, Any] | None = None) -> dict[str, Any]:
        body = self._anthropic_body(messages, tools, parameters)
        result = self._post(self.provider.base_url + "/v1/messages", body, {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"})
        text = "".join(part.get("text", "") for part in result.get("content", []) if part.get("type") == "text")
        calls = [{"id": part.get("id", ""), "type": "function", "function": {"name": part["name"], "arguments": json.dumps(part.get("input", {}))}} for part in result.get("content", []) if part.get("type") == "tool_use"]
        usage = result.get("usage", {})
        return {"choices": [{"message": {"role": "assistant", "content": text, "tool_calls": calls}}], "usage": _anthropic_usage(usage)}

    def _anthropic_stream(self, messages, tools, parameters, on_delta, cancel_event):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Task cancelled")
        body = self._anthropic_body(messages, tools, parameters)
        body["stream"] = True
        # A generic custom endpoint may belong to another provider. Never send
        # the Anthropic credential to it implicitly when routes change.
        url = _validate_http_url(self.provider.base_url + "/v1/messages")
        request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "Accept": "text/event-stream", "x-api-key": self.api_key, "anthropic-version": "2023-06-01"}, method="POST")
        chunks, calls, usage = [], {}, {}
        model, total, done = self.settings.model, 0, False
        try:
            with urllib.request.build_opener(_NoRedirect).open(request, timeout=getattr(self.settings, "provider_request_timeout_seconds", self.settings.request_timeout_seconds)) as response:  # nosec B310
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise RuntimeError("Task cancelled")
                    line = response.readline(1_000_001)
                    if not line:
                        break
                    total += len(line)
                    if total > 8_000_000 or len(line) > 1_000_000:
                        raise ProviderError("Provider stream exceeded size limit")
                    if not line.startswith(b"data:"):
                        continue
                    try:
                        part = json.loads(line[5:].strip())
                        kind = part.get("type")
                        if kind == "error":
                            raise ProviderError("Provider reported a streaming error")
                        if kind == "message_start":
                            message = part.get("message") or {}
                            model = message.get("model") or model
                            usage.update(message.get("usage") or {})
                        elif kind == "message_delta":
                            usage.update(part.get("usage") or {})
                        elif kind == "content_block_start":
                            block, index = part.get("content_block") or {}, part.get("index")
                            if block.get("type") == "tool_use":
                                if not isinstance(index, int) or not 0 <= index < 128:
                                    raise ValueError("invalid tool index")
                                initial = block.get("input") or {}
                                if not isinstance(initial, dict):
                                    raise ValueError("invalid tool input")
                                calls[index] = {"id": block["id"], "type": "function", "function": {"name": block["name"], "arguments": json.dumps(initial) if initial else ""}}
                            elif block.get("type") == "text" and block.get("text"):
                                text = block["text"]
                                if not isinstance(text, str):
                                    raise ValueError("invalid text")
                                chunks.append(text)
                                if on_delta:
                                    on_delta(text)
                        elif kind == "content_block_delta":
                            delta = part.get("delta") or {}
                            if delta.get("type") == "text_delta":
                                text = delta.get("text") or ""
                                if not isinstance(text, str):
                                    raise ValueError("invalid text")
                                chunks.append(text)
                                if text and on_delta:
                                    on_delta(text)
                            elif delta.get("type") == "input_json_delta":
                                calls[part["index"]]["function"]["arguments"] += delta.get("partial_json") or ""
                        elif kind == "message_stop":
                            done = True
                            break
                    except (ValueError, TypeError, AttributeError, KeyError) as exc:
                        raise ProviderError("Invalid provider stream event") from exc
        except urllib.error.HTTPError as exc:
            exc.close()
            raise ProviderError(f"Provider HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError("Provider stream failed or timed out") from exc
        if not done:
            raise ProviderError("Provider stream ended before completion")
        return {"model": model, "choices": [{"message": {"role": "assistant", "content": "".join(chunks), "tool_calls": [calls[i] for i in sorted(calls)]}}], "usage": _anthropic_usage(usage)}

    def _post(self, url: str, body: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        return self._request_json(url, headers, body)

    def _request_json(self, url: str, headers: dict[str, str], body: dict[str, Any] | None = None) -> dict[str, Any]:
        self._require_local_nemotron_transport(url, headers, body)
        if self.provider.name != "nemotron-local":
            url = _validate_http_url(url)
        # A NVIDIA completion may have been accepted even when the connection
        # times out or its gateway returns an error. Replaying it can duplicate
        # a metered inference, so leave the outcome for owner review.
        retry_limit = 0 if self.provider.name in {"nvidia", "nemotron-local"} and body is not None else self.settings.retry_limit
        for attempt in range(retry_limit + 1):
            request = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json", **headers}, method="POST" if body is not None else "GET")
            try:
                opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({})] if self.provider.name == "nemotron-local" else []), _NoRedirect)
                with opener.open(request, timeout=getattr(self.settings, "provider_request_timeout_seconds", self.settings.request_timeout_seconds)) as response:  # nosec B310
                    if self.provider.name == "nvidia" and body is not None and response.status == 202:
                        raise ProviderError("NVIDIA completion is pending; outcome unconfirmed and request was not replayed")
                    payload = response.read(8_000_001)
                    if len(payload) > 8_000_000:
                        raise ProviderError("Provider response exceeded size limit")
                    try:
                        result = json.loads(payload)
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise ProviderError("Provider returned invalid JSON") from exc
                    if not isinstance(result, dict):
                        raise ProviderError("Provider returned an invalid response")
                    return result
            except urllib.error.HTTPError as exc:
                retryable = exc.code == 429 or exc.code in {500, 502, 503, 504}
                exc.close()
                if not retryable or attempt >= retry_limit:
                    label = "rate limit" if exc.code == 429 else f"HTTP {exc.code}"
                    suffix = "; outcome unconfirmed and request was not replayed" if self.provider.name == "nvidia" and body is not None else ""
                    raise ProviderError(f"Provider {label}{suffix}") from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt >= retry_limit:
                    suffix = "; outcome unconfirmed and request was not replayed" if self.provider.name == "nvidia" and body is not None else ""
                    raise ProviderError(f"Provider request failed or timed out{suffix}") from exc
            except OSError as exc:
                if self.provider.name != "nvidia" or body is None:
                    raise
                raise ProviderError("Provider request failed or timed out; outcome unconfirmed and request was not replayed") from exc
            time.sleep(min(2 ** attempt, 8))
        raise ProviderError("Provider request exhausted retry limit")
