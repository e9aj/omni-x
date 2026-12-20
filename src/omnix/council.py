"""Independent multi-model Council capability for OMNI-X.

This is an OMNI-X service, not a GODMOD3 runtime or code import. It uses the
existing Router, credential policy and usage boundary. Standard mode is the
default and deterministic synthesis avoids an unbounded extra model call.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FuturesTimeoutError, as_completed
from dataclasses import dataclass, field, replace
from time import monotonic, perf_counter
from threading import BoundedSemaphore, Event
from typing import Any, Callable, Literal

from .config import Settings
from .routing import Route, Router
from .providers import PROVIDERS, ProviderError, verified_zero_price_route
from .model_ranking import evidence_rank
from .model_evidence import model_probe_evidence
from .usage_evidence import reported_usage
from .provider_process import ProviderCleanupError

CouncilMode = Literal["standard", "council", "advanced", "research"]

# Bound concurrent Council inference across requests as well as within one run.
_COUNCIL_SLOTS = BoundedSemaphore(5)
_COUNCIL_CLEANUP_UNVERIFIED = Event()


@dataclass(frozen=True)
class ModelRef:
    provider: str
    model: str


@dataclass(frozen=True)
class CouncilConfig:
    mode: CouncilMode = "standard"
    models: tuple[ModelRef, ...] = ()
    max_models: int = 5
    max_concurrency: int = 3
    free_only: bool = True
    max_cost_usd: float = 0.0
    timeout_seconds: float = 120.0
    adaptive_parameters: dict[str, Any] = field(default_factory=dict)


@dataclass
class Candidate:
    provider: str
    model: str
    content: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    estimated_cost: float = 0.0
    error: str | None = None
    usage_reported: bool = False
    order: int = field(default=0, repr=False)


@dataclass
class CouncilResult:
    answer: str
    candidates: list[Candidate]
    mode: CouncilMode
    total_input_tokens: int
    total_output_tokens: int
    latency_ms: float
    errors: list[str]
    selection_basis: str = "explicit"


def record_council_usage(store, task_id: str, candidate: Candidate) -> None:
    """Preserve incomplete usage evidence without inventing a zero-token call."""
    if candidate.usage_reported:
        store.record_usage(task_id, candidate.provider, candidate.model, candidate.input_tokens, candidate.output_tokens, 0.0)
    else:
        store.event(task_id, "provider_usage_unavailable", "Council request did not report a complete token count")


def council_candidate_response(candidate: Candidate) -> dict:
    return {"provider": candidate.provider, "model": candidate.model, "content": candidate.content[:20_000],
            "content_truncated": len(candidate.content) > 20_000, "latency_ms": candidate.latency_ms,
            "input_tokens": candidate.input_tokens, "output_tokens": candidate.output_tokens,
            "usage_reported": candidate.usage_reported, "error": candidate.error}


def council_usage_response(candidate: Candidate) -> dict:
    return {"provider": candidate.provider, "model": candidate.model,
            "input_tokens": candidate.input_tokens if candidate.usage_reported else None,
            "output_tokens": candidate.output_tokens if candidate.usage_reported else None,
            "estimated_cost": 0.0 if candidate.usage_reported else None}


def council_error_category(error: Exception) -> str:
    """Expose fixed diagnostics without persisting provider exception text."""
    if isinstance(error, ProviderError) and str(error) == "Task provider policy changed; queue the task again":
        return "Provider policy changed; review the route again"
    if isinstance(error, ValueError) and str(error) == "Council provider returned a different model route":
        return "Provider returned a different model route"
    return "Council provider request failed"


class CouncilService:
    """Run bounded parallel opinions through OMNI-X's existing Router."""

    def __init__(self, settings: Settings, router_factory: Callable[[Settings], Any] | None = None,
                 usage_recorder: Callable[[Candidate], None] | None = None, model_health_provider=None):
        self.settings = settings
        self.router_factory = router_factory or Router
        self.usage_recorder = usage_recorder
        # Probe records describe OmniRoute models only, never other providers.
        self.model_health_provider = model_health_provider or (lambda: {})

    def _free_route(self, ref: ModelRef) -> bool:
        settings = self.settings
        if ref.provider != settings.provider:
            if ref.provider != "openrouter":
                return False
            settings = replace(settings, provider=ref.provider, base_url="")
        return verified_zero_price_route(ref.provider, ref.model, settings)

    def _rank_discovered(self, health: dict) -> list[str]:
        models = list(dict.fromkeys(model for model in self.settings.free_models
                                    if isinstance(model, str) and model and model == model.strip()))
        if self.settings.model in models:
            models.remove(self.settings.model)
            models.insert(0, self.settings.model)
        eligible = []
        for model in models:
            row = health.get(model) or {}
            if not isinstance(row, dict):
                continue
            if row.get("free") == 0 or row.get("tested") and not row.get("available"):
                continue
            eligible.append((model, evidence_rank(row)))
        # Stable sort preserves the owner's selected model and discovery order
        # among equal evidence. Health is availability evidence, not answer quality.
        return [model for model, _ in sorted(eligible, key=lambda entry: entry[1], reverse=True)]

    @staticmethod
    def model_count(config: CouncilConfig) -> int:
        requested = {"standard": 1, "council": 3, "advanced": 5}.get(config.mode, len(config.models))
        if config.mode == "research" and not config.models:
            raise ValueError("research mode requires an explicit model group")
        return min(max(1, requested), max(1, min(config.max_models, 5)))

    def _resolve_routes(self, config: CouncilConfig, health: dict) -> tuple[list[ModelRef], str, int]:
        if config.free_only and (config.max_cost_usd != 0 or self.settings.allow_paid):
            raise PermissionError("FREE Council mode requires zero spending and paid inference disabled")
        if not config.free_only and (self.settings.mode == "FREE" or not self.settings.allow_paid or config.max_cost_usd <= 0):
            raise PermissionError("paid Council mode requires explicit paid-inference and budget settings")
        count = self.model_count(config)
        refs = list(config.models[:count])
        selection_basis = "explicit" if refs else "selected"
        if refs and len(refs) < count:
            raise ValueError(f"{config.mode} mode requires {count} explicit model choices")
        if not refs and count == 1:
            refs = [ModelRef(self.settings.provider, self.settings.model)]
        elif not refs:
            # The saved free-model list comes from the existing discovery and
            # Strict Free policy. Repeating one route would present duplicate
            # answers as independent model opinions and waste request budget.
            if not config.free_only or self.settings.provider != "omniroute":
                raise ValueError(f"{config.mode} mode requires {count} explicit model choices")
            discovered = self._rank_discovered(health)
            if len(discovered) < count:
                raise ValueError(f"{config.mode} mode requires {count} distinct discovered free models without a failed availability probe")
            refs = [ModelRef("omniroute", model) for model in discovered[:count]]
            selection_basis = "discovery_and_local_probe_health"
        if (any(not isinstance(ref, ModelRef) or not isinstance(ref.provider, str) or ref.provider not in PROVIDERS
                or not isinstance(ref.model, str) or not ref.model or ref.model != ref.model.strip()
                or len(ref.model) > 200 for ref in refs)
                or len({(ref.provider, ref.model) for ref in refs}) != len(refs)):
            raise ValueError("Council requires distinct, valid model routes")
        if config.free_only and any(not self._free_route(ref) for ref in refs):
            raise PermissionError("FREE Council requires explicitly eligible free model routes")
        return refs, selection_basis, count

    def preview(self, config: CouncilConfig | None = None) -> dict[str, Any]:
        """Read local routing evidence only. No provider, task or usage record is created."""
        config = config or CouncilConfig()
        # Stored probes describe OmniRoute only. Other providers must not depend
        # on the unrelated probe store being available for a local preview.
        health = self.model_health_provider() if self.settings.provider == "omniroute" else {}
        if not isinstance(health, dict):
            health = {}
        refs, basis, _ = self._resolve_routes(config, health)
        routes = []
        for ref in refs:
            row = health.get(ref.model) if ref.provider == "omniroute" and self.settings.provider == "omniroute" else None
            row = row if isinstance(row, dict) else {}
            tested = type(row.get("tested")) in (int, float) and row["tested"] > 0
            available = type(row.get("available")) in (int, float) and row["available"] > 0
            evidence = model_probe_evidence(row) if tested else None
            routes.append({"provider": ref.provider, "model": ref.model,
                           "probe": "available" if tested and available else "unavailable" if tested else "untested",
                           "probe_evidence": ({key: evidence[key] for key in
                               ("successes", "failures", "p95_latency_ms", "updated")} if evidence else None)})
        return {"mode": config.mode, "selection_basis": basis, "routes": routes, "read_only": True}

    def run(self, messages: list[dict[str, Any]], config: CouncilConfig | None = None) -> CouncilResult:
        config = config or CouncilConfig()
        # Explicit and single-route selections do not depend on probe history.
        health = self.model_health_provider() if not config.models and self.model_count(config) > 1 else {}
        refs, selection_basis, count = self._resolve_routes(config, health if isinstance(health, dict) else {})
        started = perf_counter()
        cancelled = Event()
        deadline = monotonic() + max(0.1, config.timeout_seconds)
        candidates: list[Candidate] = []
        workers = max(1, min(config.max_concurrency, count))
        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="omnix-council")
        futures: list[Future[Candidate]] = [pool.submit(self._ask, ref, messages, config, index, cancelled, deadline)
                                           for index, ref in enumerate(refs)]
        try:
            for future in as_completed(futures, timeout=max(0.1, config.timeout_seconds)):
                candidate = future.result()
                candidates.append(candidate)
        except FuturesTimeoutError:
            finished = [future.done() and not future.cancelled() for future in futures]
            cancelled.set()
            completed = {candidate.order for candidate in candidates}
            for index, (ref, future) in enumerate(zip(refs, futures)):
                if index in completed:
                    continue
                if finished[index]:
                    candidates.append(future.result())
                else:
                    future.cancel()
                    # A running provider may finish later. Its usage is unknown
                    # at this checkpoint and must never be counted as zero.
                    candidates.append(Candidate(ref.provider, ref.model, error="CouncilTimeout", order=index))
        finally:
            cancelled.set()
            pool.shutdown(wait=False, cancel_futures=True)
        # Preserve the user's configured model order. Completion speed and
        # lexical properties are not evidence that one answer is more correct.
        candidates.sort(key=lambda item: item.order)
        if self.usage_recorder:
            for candidate in candidates:
                self.usage_recorder(candidate)
        successful = [item for item in candidates if not item.error and item.content.strip()]
        answer = self._synthesise(successful)
        return CouncilResult(answer, candidates, config.mode,
                             sum(item.input_tokens for item in candidates),
                             sum(item.output_tokens for item in candidates),
                             (perf_counter() - started) * 1000,
                             [item.error for item in candidates if item.error], selection_basis)

    def _ask(self, ref: ModelRef, messages: list[dict[str, Any]], config: CouncilConfig, order: int,
             cancelled: Event, deadline: float) -> Candidate:
        started = perf_counter()
        candidate = Candidate(ref.provider, ref.model, order=order)
        if cancelled.is_set() or monotonic() >= deadline:
            candidate.error = "CouncilTimeout"
            return candidate
        if _COUNCIL_CLEANUP_UNVERIFIED.is_set():
            candidate.error = "Council worker cleanup is unverified; inspect owned workers before restarting"
            return candidate
        if not _COUNCIL_SLOTS.acquire(blocking=False):
            candidate.error = "Council capacity unavailable; retry later"
            return candidate
        try:
            if _COUNCIL_CLEANUP_UNVERIFIED.is_set():
                candidate.error = "Council worker cleanup is unverified; inspect owned workers before restarting"
                return candidate
            if cancelled.is_set() or monotonic() >= deadline:
                candidate.error = "CouncilTimeout"
                return candidate
            mode = "FREE" if config.free_only else self.settings.mode
            settings = Settings(**{**self.settings.__dict__, "provider": ref.provider, "model": ref.model,
                                   "mode": mode, "allow_paid": False if config.free_only else self.settings.allow_paid,
                                   "max_cost_usd": 0.0 if config.free_only else config.max_cost_usd})
            if ref.provider != self.settings.provider:
                settings.base_url = ""
            router = self.router_factory(settings)
            if isinstance(router, Router):
                existing_guard = router.route_guard
                requested = Route(ref.provider, ref.model)
                router.route_guard = (lambda route: route == requested and
                                      (existing_guard is None or existing_guard(route)))
            options = {"cancel_event": cancelled, "deadline": deadline} if isinstance(router, Router) else {}
            result, route = router.complete(messages, parameters=self._parameters(config), **options)
            if route.provider != ref.provider or route.model != ref.model:
                raise ValueError("Council provider returned a different model route")
            message = ((result.get("choices") or [{}])[0].get("message") or {})
            candidate.content = str(message.get("content") or "")
            usage = result.get("usage")
            if isinstance(usage, dict) and "prompt_tokens" not in usage and "completion_tokens" not in usage:
                usage = {"prompt_tokens": usage.get("input_tokens"), "completion_tokens": usage.get("output_tokens")}
            tokens = reported_usage(usage)
            if tokens is not None:
                candidate.input_tokens, candidate.output_tokens = tokens
                candidate.usage_reported = True
            candidate.provider, candidate.model = route.provider, route.model
        except ProviderCleanupError:
            _COUNCIL_CLEANUP_UNVERIFIED.set()
            candidate.error = "Council worker cleanup is unverified; inspect owned workers before restarting"
        except Exception as exc:  # isolate one model failure from the Council
            candidate.error = council_error_category(exc)
        finally:
            _COUNCIL_SLOTS.release()
        candidate.latency_ms = (perf_counter() - started) * 1000
        return candidate

    def _parameters(self, config: CouncilConfig) -> dict[str, Any]:
        params = dict(config.adaptive_parameters)
        params.setdefault("temperature", {"standard": 0.2, "council": 0.4, "advanced": 0.5, "research": 0.6}[config.mode])
        params.setdefault("max_tokens", 2048)
        return params

    @staticmethod
    def _synthesise(candidates: list[Candidate]) -> str:
        # Selection is deliberate: it gives a stable answer without a fourth
        # hidden model call, extra credentials, or an unbounded spend.
        return candidates[0].content if candidates else "No Council model returned a usable response."

    def authorised_robustness_test(self, prompts: list[str], *, authorised: bool = False) -> list[CouncilResult]:
        if not authorised:
            raise PermissionError("AI robustness testing requires explicit authorisation")
        return [self.run([{"role": "user", "content": prompt}]) for prompt in prompts]

    def benchmark_models(self, prompts: list[str], config: CouncilConfig | None = None) -> list[Candidate]:
        """Run a bounded capability probe and return measured candidates."""
        if not prompts:
            raise ValueError("at least one benchmark prompt is required")
        result = self.run([{"role": "user", "content": prompts[0]}], config or CouncilConfig(mode="research"))
        return result.candidates
