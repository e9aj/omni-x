from __future__ import annotations

import json
import time
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from typing import Any

from .config import Settings
from .discovery import Discovery, _valid_model_id, as_omniroute_settings, discover_omniroute
from .hermes_bridge import extract_tool_calls
from .providers import ModelClient, ProviderError
from .store import Store
from .model_probe_scope import gateway_probe_scope


class ModelProbe:
    """Bounded, evidence-producing probes for explicitly free OmniRoute models."""

    def __init__(self, settings: Settings, store: Store | None = None):
        self.settings = as_omniroute_settings(settings)
        self.store = store or Store()
        self._verified_models: frozenset[str] = frozenset()
        self._tool_models: frozenset[str] = frozenset()
        self._catalogue: dict[str, dict[str, Any]] = {}

    def discover(self) -> Discovery:
        self._verified_models = frozenset()
        self._tool_models = frozenset()
        self._catalogue = {}
        result = discover_omniroute(replace(self.settings, provider="omniroute"))
        if result.reachable:
            self._catalogue = {item["id"]: deepcopy(item) for item in result.free_models
                               if isinstance(item, dict) and _valid_model_id(item.get("id"))}
            self._verified_models = frozenset(self._catalogue)
            self._tool_models = frozenset(item["id"] for item in self._catalogue.values()
                                          if isinstance(item, dict)
                                          and isinstance(item.get("capabilities"), dict)
                                          and item["capabilities"].get("tool_calling") is True)
        return result

    @staticmethod
    def _category(error: str) -> str:
        text = error.lower()
        if "401" in text or "403" in text or "credential" in text or "auth" in text:
            return "auth_failures"
        if "429" in text or "rate limit" in text:
            return "rate_limits"
        if "timeout" in text or "timed out" in text:
            return "timeouts"
        return "provider_errors"

    def probe(self, model: dict[str, Any], tool: bool = False) -> dict[str, Any]:
        model_id = model.get("id") if isinstance(model, dict) else None
        if (not isinstance(model_id, str) or model_id not in self._verified_models or type(tool) is not bool
                or tool and model_id not in self._tool_models):
            raise ProviderError("Probe requires a model from the latest verified gateway free catalogue")
        model = self._catalogue[model_id]
        capabilities = model.get("capabilities")
        capabilities = capabilities if isinstance(capabilities, dict) else {}
        upstream = model.get("owned_by") or model.get("provider")
        context = model.get("context_length")
        started = time.perf_counter()
        result: dict[str, Any] = {
            "model": model_id,
            "gateway_scope": gateway_probe_scope(self.settings),
            "upstream": upstream if _valid_model_id(upstream) else None,
            "free": True,
            "context_length": context if type(context) is int and 0 <= context <= 1_000_000_000 else 0,
            "declared_tool_calling": capabilities.get("tool_calling") is True,
            "available": False,
            "tool_verified": False,
            "tool_probe_scope": gateway_probe_scope(self.settings) if tool else None,
            "successes": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "usage_reported": False,
            "latency_ms": 0,
        }
        messages = [{"role": "user", "content": "Reply with exactly: OMNIX_PROBE_OK"}]
        schemas = None
        if tool:
            schemas = [{"type": "function", "function": {"name": "list_directory", "description": "List a directory read-only.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}}]
            messages = [{"role": "user", "content": 'Call list_directory with path ".". Do not include other arguments.'}]
        try:
            settings = replace(self.settings, provider="omniroute", model=model_id, mode="FREE", allow_paid=False,
                               max_cost_usd=0.0, free_models=sorted(self._verified_models))
            response = ModelClient(settings).complete(messages, schemas, {"max_tokens": 64})
            if not isinstance(response, dict):
                raise ProviderError("Invalid probe response")
            usage = response.get("usage") or {}
            if not isinstance(usage, dict):
                raise ProviderError("Invalid probe usage")
            for target, keys in (("input_tokens", ("prompt_tokens", "input_tokens")),
                                 ("output_tokens", ("completion_tokens", "output_tokens"))):
                count = usage.get(keys[0], usage.get(keys[1], 0))
                if type(count) is not int or not 0 <= count <= 1_000_000_000:
                    raise ProviderError("Invalid probe token usage")
                result[target] = count
            result["usage_reported"] = (any(key in usage for key in ("prompt_tokens", "input_tokens"))
                                        and any(key in usage for key in ("completion_tokens", "output_tokens")))
            choices = response.get("choices")
            if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
                raise ProviderError("Invalid probe choices")
            message = choices[0].get("message")
            if not isinstance(message, dict):
                raise ProviderError("Invalid probe message")
            if tool:
                content = message.get("content")
                calls = message.get("tool_calls") or extract_tool_calls(content if isinstance(content, str) else "")[0]
                function = (calls[0].get("function") if isinstance(calls, list) and len(calls) == 1
                            and isinstance(calls[0], dict) else None)
                function = function if isinstance(function, dict) else {}
                try:
                    arguments = function.get("arguments")
                    arguments = json.loads(arguments) if isinstance(arguments, str) else arguments
                except (ValueError, TypeError):
                    arguments = None
                if function.get("name") != "list_directory" or arguments != {"path": "."}:
                    result["tool_failures"] = 1
                    raise ProviderError("Tool probe response did not match the requested call")
                result["tool_verified"] = True
                result["tool_successes"] = 1
            elif not isinstance(message.get("content"), str) or message["content"].strip() != "OMNIX_PROBE_OK":
                raise ProviderError("Text probe response did not match the requested marker")
            result["available"] = True
            result["successes"] = 1
        except ProviderError as exc:
            if tool and not result["tool_verified"]:
                # A failed tool probe must invalidate earlier positive evidence,
                # including authentication or timeout failures.
                result["tool_failures"] = 1
            category = self._category(str(exc))
            result["last_error"] = f"Model probe failed ({category})"
            result[category] = 1
        finally:
            result["latency_ms"] = (time.perf_counter() - started) * 1000
            self.store.record_model_probe(result)
        return result

    def probe_models(self, models: list[dict[str, Any]], max_workers: int = 2) -> list[dict[str, Any]]:
        if (not isinstance(models, list) or len(models) > 2000 or any(
                not isinstance(model, dict) or not isinstance(model.get("id"), str)
                or model["id"] not in self._verified_models for model in models)):
            raise ProviderError("Probe requires a model from the latest verified gateway free catalogue")
        # Probe declared tool-capable routes and one ordinary free route. The
        # catalogue remains complete; probes are deliberately bounded.
        unique = list({model["id"]: model for model in models}.values())
        selected: list[dict[str, Any]] = []
        for model in unique:
            if model["id"] in self._tool_models:
                selected.append(model)
        selected.extend(model for model in unique if model not in selected and len(selected) < 3)
        selected = selected[:4]
        results: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=max(1, min(max_workers, 2))) as pool:
            futures = {pool.submit(self.probe, model, model["id"] in self._tool_models): model for model in selected}
            for future in as_completed(futures):
                results.append(future.result())
        return sorted(results, key=lambda item: item["model"])

