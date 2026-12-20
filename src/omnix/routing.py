from __future__ import annotations

import time
import os
import json
from dataclasses import dataclass
from typing import Any

from .config import Settings
from .providers import ModelClient, ProviderError, PROVIDERS, restricted_hosted_model, supports_reasoning_effort, supports_tool_calling, verified_zero_price_route
from .provider_process import execute_provider, ProviderCleanupError
from .secrets import get_secret
from .model_ranking import evidence_rank
from .discovery import _valid_model_id
from .model_tool_routes import ordered_tool_routes, tool_probe_state


@dataclass(frozen=True)
class Route:
    provider: str
    model: str


class Router:
    def __init__(self, settings: Settings, health_provider=None, health_recorder=None, failure_recorder=None, model_health_provider=None, *, model_health_lookup=None, model_health_batch=None, plan_usage_authorized: bool = False, plan_account_id: str | None = None):
        self.settings = settings
        self.plan_usage_authorized = plan_usage_authorized is True
        self.plan_account_id = plan_account_id
        self.health_provider = health_provider or (lambda: {})
        self.health_recorder = health_recorder
        self.failure_recorder = failure_recorder
        self.model_health_provider = model_health_provider or (lambda: {})
        self.model_health_lookup = model_health_lookup
        self.model_health_batch = model_health_batch
        self.reserve_attempt = None
        self.reserve_tokens = None
        self.reserve_budget = None
        self.record_budget_usage = None
        self.record_budget_reconciled = None
        self.route_guard = None
        self.routes = self._routes()

    def _health_for_models(self, models):
        """Read only relevant evidence for small sets, or one catalogue for large sets."""
        models = list(dict.fromkeys(models))
        if self.model_health_batch is not None and 3 < len(models) <= 2001 and all(_valid_model_id(m) for m in models):
            rows = self.model_health_batch(models)
            return rows if isinstance(rows, dict) else {}
        if self.model_health_lookup is None or len(models) > 3 or not all(_valid_model_id(m) for m in models):
            health = self.model_health_provider()
            return health if isinstance(health, dict) else {}
        health = {}
        for model in models:
            rows = self.model_health_lookup(model)
            if isinstance(rows, dict) and model in rows:
                health[model] = rows[model]
        return health

    def _routes(self) -> list[Route]:
        requested = Route(self.settings.provider, self.settings.model)
        # ChatGPT plan usage is an explicit, account-scoped route. It must not
        # fall through to an API key or a different provider after any failure.
        if requested.provider in {"chatgpt", "nvidia", "nemotron-local"}:
            return [requested]
        candidates = [requested]
        if self.settings.mode in {"FREE", "SMART"} and self.settings.provider == "omniroute":
            health = self._health_for_models([requested.model, *(model for model in self.settings.free_models
                                                                 if _valid_model_id(model))])

            def failed_probe(model):
                row = health.get(model)
                if not isinstance(row, dict):
                    return False
                tested = row.get("tested")
                available = row.get("available")
                return (type(tested) in (int, float) and tested > 0
                        and not (type(available) in (int, float) and available > 0))

            # Exclude every known failed probe, including when all models
            # failed. Duplicate catalogue entries must not cause repeat calls.
            free_models = list(dict.fromkeys(model for model in self.settings.free_models
                                             if _valid_model_id(model) and not failed_probe(model)))
            free_models.sort(key=lambda model: self._model_rank(model, health), reverse=True)
            candidates = [Route("omniroute", model) for model in free_models if model != requested.model]
            if not failed_probe(requested.model):
                candidates.insert(0, requested)
        # Model identifiers and account authorisations are provider-scoped.
        # An allow-paid setting cannot establish an alternative provider's
        # model identity or request budget. Only discovered models on the
        # configured gateway may be selected automatically.
        if not candidates:
            # A sole explicitly unhealthy model must not crash construction or
            # be silently retried as a healthy route.
            return []
        requested, *fallbacks = candidates
        health = self.health_provider()
        fallbacks.sort(key=lambda route: (not health.get(route.provider, {}).get("healthy", True), health.get(route.provider, {}).get("latency_ms", float("inf"))))
        return [requested, *fallbacks]

    @staticmethod
    def _model_rank(model: str, health: dict[str, dict[str, object]]) -> tuple[int, float, float]:
        return evidence_rank(health.get(model) or {})

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None,
                 record=None, requires_tools: bool = False,
                 parameters: dict[str, Any] | None = None, on_delta=None, cancel_event=None,
                 deadline: float | None = None) -> tuple[dict[str, Any], Route]:
        errors = []
        reasoning_effort = (parameters or {}).get("reasoning_effort")
        if reasoning_effort is not None:
            if (not isinstance(reasoning_effort, str) or reasoning_effort not in {"low", "medium", "high"}
                    or not supports_reasoning_effort(self.settings.provider, self.settings.model)):
                raise ProviderError("This reasoning preference is unavailable for the selected provider/model; no request was sent")
            # An explicit model-specific parameter is not portable across
            # fallbacks. Never silently route or bill another provider.
            routes = [Route(self.settings.provider, self.settings.model)]
        else:
            routes = self.routes
            if (requires_tools or tools) and self.settings.mode == "FREE" and self.settings.provider == "omniroute":
                health = self._health_for_models(route.model for route in routes if route.provider == "omniroute")
                routes = ordered_tool_routes(routes, health, prefer_verified=True, settings=self.settings)
            routes = routes[:5]
        if not routes:
            raise ProviderError("No eligible model route is available; refresh model discovery or choose another model")
        for route in routes:
            if self.route_guard is not None and not self.route_guard(route):
                raise ProviderError("Task provider policy changed; queue the task again")
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Task cancelled")
            if deadline is not None and time.monotonic() >= deadline:
                raise RuntimeError("Task timeout exceeded")
            provider = PROVIDERS[route.provider]
            if restricted_hosted_model(route.provider, route.model):
                errors.append(f"{route.provider}: hosted model prohibits personal or confidential data")
                continue
            if (requires_tools or tools) and not supports_tool_calling(route.provider, route.model):
                errors.append(f"{route.provider}: tool calling is not verified for this model")
                continue
            chatgpt_plan = provider.kind == "chatgpt"
            route_settings = self.settings if route.provider == self.settings.provider else self.settings.__class__(
                **{**self.settings.__dict__, "provider": route.provider, "base_url": ""})
            zero_price = (route.provider not in {"omniroute", "nemotron-local"} or route.provider == self.settings.provider) and verified_zero_price_route(route.provider, route.model, route_settings)
            if self.reserve_attempt is not None or self.reserve_budget is not None:
                if not zero_price:
                    errors.append(f'{route.provider}: shared-budget swarm requires a verified free model')
                    continue
            if (requires_tools or tools) and route.provider == "omniroute":
                # Admission remains fresh for each attempted route. The store's
                # indexed lookup avoids materialising every model's history for
                # each fallback. Custom callers may still supply a full catalogue.
                health = (self.model_health_lookup(route.model) if self.model_health_lookup is not None
                          else self.model_health_provider())
                if tool_probe_state(route, health, self.settings) != "verified":
                    errors.append(f"{route.model}: tool calling is not verified; run a recorded probe")
                    continue
            if chatgpt_plan and (self.settings.mode == "FREE" or not self.plan_usage_authorized):
                errors.append("chatgpt: plan-funded inference requires explicit request-level financial authorisation and is blocked in Strict Free mode")
                continue
            if route.provider == "omniroute" and not zero_price:
                if self.settings.mode == "FREE":
                    errors.append("omniroute: model is not verified free in the configured gateway catalogue")
                    continue
                if not self.settings.allow_paid:
                    errors.append("omniroute: unverified model requires explicit paid-use authorisation")
                    continue
            if not chatgpt_plan and not zero_price and not self.settings.allow_paid:
                errors.append(f"{route.provider}: paid inference requires allow_paid=true")
                continue
            if self.settings.mode == "FREE" and route.provider == "openrouter" and not (
                    route.model == "openrouter/free" or route.model.lower().endswith(":free")):
                errors.append("openrouter: model is not explicitly marked :free")
                continue
            if self.settings.mode == "FREE" and not zero_price:
                errors.append(f"{route.provider}: Strict Free mode blocks this provider because zero-cost eligibility is not verified")
                continue
            if route.provider == "nvidia":
                # A trial-labelled endpoint and a configured max_cost_usd do
                # not provide an enforceable per-request account spend cap.
                # Keep hosted inference closed until pricing and admission can
                # be verified before a request reaches NVIDIA.
                errors.append("nvidia: hosted inference is disabled until account pricing and enforceable budget admission are verified")
                continue
            if provider.name not in {"omniroute", "chatgpt", "nemotron-local"} and not (get_secret(provider.key_name) or os.environ.get(provider.key_name)):
                errors.append(f"{route.provider}: credential unavailable")
                continue
            estimated_reservation = None
            if self.reserve_tokens is not None or self.reserve_budget is not None:
                output_limit = (parameters or {}).get('max_tokens')
                if isinstance(output_limit, bool) or not isinstance(output_limit, int) or not 1 <= output_limit <= 8192:
                    raise ProviderError('Shared token allowance requires a bounded output limit')
                # UTF-8 payload bytes conservatively estimate input units; this
                # is an admission allowance, not a provider tokenizer guarantee.
                payload_bytes = len(json.dumps({'model': route.model, 'provider': route.provider, 'stream': on_delta is not None, 'messages': messages, 'tools': tools or [], 'parameters': parameters}, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
                estimated_reservation = payload_bytes + output_limit
            if self.reserve_budget is not None:
                if not self.reserve_budget(estimated_reservation):
                    raise ProviderError('Shared provider request or estimated token allowance exhausted or unavailable')
            else:
                if self.reserve_attempt is not None and not self.reserve_attempt():
                    raise ProviderError("Shared provider request budget exhausted or unavailable")
                if self.reserve_tokens is not None and not self.reserve_tokens(estimated_reservation):
                    raise ProviderError('Shared estimated token allowance exhausted or unavailable')
            started = time.perf_counter()
            emitted = False

            def record_usage(usage):
                if self.record_budget_reconciled is not None:
                    self.record_budget_reconciled(usage, estimated_reservation)
                elif self.record_budget_usage is not None:
                    self.record_budget_usage(usage)

            def emit(text):
                nonlocal emitted
                emitted = True
                if on_delta:
                    on_delta(text)

            try:
                route_settings = {**self.settings.__dict__, "provider": route.provider, "model": route.model}
                # A custom endpoint belongs to the configured provider, not
                # to fallback providers whose credentials have different scope.
                if route.provider != self.settings.provider:
                    route_settings["base_url"] = ""
                selected_settings = self.settings.__class__(**route_settings)
                if cancel_event is not None:
                    provider_args = {"deadline": deadline}
                    if chatgpt_plan:
                        provider_args["plan_account_id"] = self.plan_account_id
                        provider_args["plan_usage_authorized"] = self.plan_usage_authorized is True
                    result = execute_provider(selected_settings, messages, tools, parameters,
                                              emit if on_delta is not None else None, cancel_event, **provider_args)
                else:
                    client = (ModelClient(selected_settings, plan_account_id=self.plan_account_id, plan_usage_authorized=True)
                              if chatgpt_plan else ModelClient(selected_settings))
                    if on_delta is not None:
                        result = client.stream(messages, tools, parameters, emit, None)
                    else:
                        result = client.complete(messages, tools, parameters)
                usage = result.get("usage", {})
                record_usage(usage)
                latency_ms = (time.perf_counter() - started) * 1000
                actual_model = result.get("model") if isinstance(result, dict) else None
                observed_route = Route(route.provider, str(actual_model or route.model))
                if self.health_recorder:
                    self.health_recorder(route.provider, True, latency_ms, None)
                if record:
                    record(observed_route, usage, latency_ms)
                return result, observed_route
            except ProviderCleanupError:
                record_usage({})
                if record:
                    record(route, {}, (time.perf_counter() - started) * 1000)
                raise
            except ProviderError as exc:
                record_usage({})
                # A failed attempt may still have consumed tokens. Mark the
                # task's evidence incomplete before trying another route.
                if record:
                    record(route, {}, (time.perf_counter() - started) * 1000)
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("Task cancelled") from exc
                if self.failure_recorder:
                    text = str(exc).lower()
                    category = "401" if "401" in text or "credential" in text else "429" if "429" in text or "rate limit" in text else "502" if "502" in text or "bad gateway" in text else "timeout" if "timeout" in text or "timed out" in text else "provider_error"
                    self.failure_recorder(route.provider, category, str(exc), (time.perf_counter() - started) * 1000)
                if self.health_recorder:
                    self.health_recorder(route.provider, False, (time.perf_counter() - started) * 1000, str(exc))
                if emitted:
                    raise ProviderError("Provider stream interrupted after partial output") from exc
                errors.append(f"{route.provider}: {exc}")
        raise ProviderError("All eligible provider routes failed: " + " | ".join(errors))
