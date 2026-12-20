from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import subprocess
import warnings
from dataclasses import replace
from pathlib import Path

from . import __version__
from .config import Settings, load_settings, save_settings
from .providers import PROVIDERS, ProviderError
from .runtime import AgentRuntime
from .secrets import set_secret
from .secrets import get_secret, delete_secret, has_secret
from .discovery import _valid_model_id, as_omniroute_settings, discover_omniroute, choose_free_model
from .store import Store
from .task_service import TaskService


def _approve(question: str) -> bool:
    answer = input(f"OMNI-X approval required: {question} [y/N] ").strip().lower()
    return answer in {"y", "yes"}


def _hidden_secret(prompt: str) -> str:
    """Fail closed if the terminal cannot suppress credential echo."""
    if not sys.stdin.isatty():
        raise RuntimeError("credential entry requires an interactive terminal")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass(prompt)
    except getpass.GetPassWarning as exc:
        raise RuntimeError("credential entry unavailable: terminal echo cannot be disabled") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="omnix", description="OMNI-X autonomous AI agent")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    chat = sub.add_parser("chat", help="interactive agent session")
    chat.add_argument("prompt", nargs="*")
    run = sub.add_parser("run", help="run one autonomous task")
    run.add_argument("prompt")
    config = sub.add_parser("config", help="manage local configuration")
    config.add_argument("action", choices=["show", "set", "set-key"])
    config.add_argument("name", nargs="?")
    config.add_argument("value", nargs="?")
    provider_auth = sub.add_parser("provider-auth", help="manage provider API credentials locally")
    provider_auth.add_argument("action", choices=["connect", "status", "disconnect", "verify", "oauth"])
    provider_auth.add_argument("provider", choices=sorted(PROVIDERS))
    connection_auth = sub.add_parser("connection-auth", help="manage a scoped connection credential locally")
    connection_auth.add_argument("action", choices=["connect", "disconnect"])
    connection_auth.add_argument("connection_id")
    federation = sub.add_parser("federation", help="inspect an explicitly approved local agent gateway")
    federation.add_argument("kind", choices=["hermes", "openclaw"])
    federation.add_argument("port", type=int)
    memory = sub.add_parser("memory", help="manage persistent memory")
    memory.add_argument("action", choices=["remember", "recall"])
    memory.add_argument("value", nargs="*")
    skills = sub.add_parser("skills", help="browse and manage reviewed skills")
    skills.add_argument("action", nargs="?", choices=["list", "inspect", "install", "enable", "disable"], default="list")
    skills.add_argument("value", nargs="?")
    skills.add_argument("--reviewed", action="store_true", help="confirm a local skill source was reviewed")
    sub.add_parser("tools", help="list built-in tools")
    models = sub.add_parser("models", help="discover models or check provider health")
    models.add_argument("action", choices=["list", "health", "probe"], nargs="?", default="health")
    sub.add_parser("onboard", help="discover and configure a verified free OmniRoute model")
    sub.add_parser("discover", help="show provider and free-model availability without exposing credentials")
    sub.add_parser("doctor", help="check local runtime readiness")
    schedule = sub.add_parser("schedule", help="manage persistent scheduled tasks")
    schedule.add_argument("action", choices=["add", "list"])
    schedule.add_argument("prompt", nargs="?")
    schedule.add_argument("when", nargs="?")
    background = sub.add_parser("background", help="manage durable background tasks")
    background.add_argument("action", choices=["run", "list", "status", "cancel"])
    background.add_argument("value", nargs="?")
    delegate = sub.add_parser("delegate", help="delegate isolated child jobs")
    delegate.add_argument("parent_job_id")
    delegate.add_argument("prompt", nargs="+")
    sub.add_parser("worker", help="run the durable background worker host")
    args = parser.parse_args(argv)

    if args.command == "connection-auth":
        from .remote_byom import RemoteModelError, bind, connection, disconnect
        from .a2a_discovery import AgentDiscoveryError, bind_credential, connection_for_binding
        from .external_chat_agent import bind_credential as bind_chat_credential, connection_for_binding as chat_connection
        if not sys.stdin.isatty():
            parser.error("connection credential management requires an interactive terminal")
        store = Store()
        try:
            if args.action == "disconnect":
                if not _approve("Remove this connection's local credential (remote revocation is separate)"):
                    return 1
                print("Local credential removed." if disconnect(store, args.connection_id) else "No local credential found.")
                return 0
            record = next((row for row in store.custom_connections() if row.get("id") == args.connection_id), None)
            is_agent = bool(record and record.get("kind") == "agent")
            is_chat_agent = bool(is_agent and record.get("protocol") == "openai-compatible")
            item = chat_connection(store, args.connection_id) if is_chat_agent else connection_for_binding(store, args.connection_id) if is_agent else connection(store, args.connection_id)
            if not _approve(f"Bind a credential to connection {item['name']} at {item['endpoint']}"):
                return 1
            credential = _hidden_secret("Enter connection credential: ")
            try:
                if is_chat_agent:
                    bind_chat_credential(store, args.connection_id, credential)
                elif is_agent:
                    bind_credential(store, args.connection_id, credential)
                else:
                    bind(store, args.connection_id, credential)
            finally:
                credential = ""
            print("Connection credential stored locally. Remote execution requires an eligible connection policy and explicit approval; remote spending and actions cannot be guaranteed by OMNI-X.")
            return 0
        except (ValueError, RuntimeError, PermissionError, RemoteModelError, AgentDiscoveryError) as exc:
            print(f"omnix: {exc}", file=sys.stderr)
            return 1
        finally:
            store.db.close()

    if args.command == "federation":
        if not sys.stdin.isatty():
            parser.error("gateway discovery requires an interactive terminal")
        if not 1 <= args.port <= 65535:
            parser.error("gateway port must be between 1 and 65535")
        from .federation_probe import FederationProbeError, discover_local_agents
        print("The credential will be sent to the service listening on 127.0.0.1 at the specified port. Verify that you control that service.")
        try:
            credential = _hidden_secret(f"Enter {args.kind} gateway credential: ")
        except RuntimeError as exc:
            parser.error(str(exc))
        try:
            agents = discover_local_agents(kind=args.kind, port=args.port, credential=credential, approve=_approve)
        except (ValueError, PermissionError, FederationProbeError) as exc:
            print(f"omnix: {exc}", file=sys.stderr)
            return 1
        finally:
            credential = ""
        print("Advertised model identifiers (discovery only; no task delegation):")
        for agent in agents:
            print(f"  {agent}")
        return 0

    if args.command == "provider-auth":
        provider = PROVIDERS[args.provider]
        if args.action == "oauth":
            if args.provider != "openrouter" or not sys.stdin.isatty():
                parser.error("OAuth requires OpenRouter and an interactive terminal")
            print("OpenRouter will create an API key tied to your account. Inference may use your OpenRouter credits; this is not chat-subscription access.")
            if not _approve("Start OpenRouter account authorisation and replace the local OpenRouter credential if one exists"):
                print("Provider authorisation cancelled.", file=sys.stderr)
                return 1
            from .openrouter_oauth import OAuthError, new_authorisation, exchange_code
            import time
            verifier, url = new_authorisation()
            started = time.monotonic()
            print("Open this official URL in your browser, authorise OMNI-X, then copy the displayed code:")
            print(url)
            try:
                code = _hidden_secret("Authorisation code: ")
                if time.monotonic() - started > 600:
                    raise OAuthError("Authorisation expired; start again")
                key = exchange_code(code.strip(), verifier)
                try:
                    set_secret(provider.key_name, key)
                except Exception:
                    print("Could not store the new key. Revoke it in OpenRouter before retrying.", file=sys.stderr)
                    return 1
            except (RuntimeError, OAuthError) as exc:
                print(f"omnix: {exc}", file=sys.stderr)
                print("If you authorised a key, check OpenRouter and revoke it if it was created but not stored.", file=sys.stderr)
                return 1
            print("OpenRouter API credential stored locally; inference, quota and billing were not checked.")
        elif args.action == "status":
            stored = has_secret(provider.key_name)
            environment = bool(os.environ.get(provider.key_name))
            print(f"{provider.name}: {'credential record present' if stored else 'environment credential available' if environment else 'not configured'} (credential has not been decrypted or verified)")
            if stored and environment:
                print("Both local and environment credentials are present; the local record takes precedence. Neither has been verified.")
        elif args.action == "verify":
            if args.provider not in {"openai", "anthropic"}:
                print("Credential verification is unavailable for this provider.", file=sys.stderr)
                return 1
            if not sys.stdin.isatty() or not _approve(f"Send the configured {provider.name} API credential to its official models endpoint"):
                print("Provider credential check cancelled.", file=sys.stderr)
                return 1
            from .provider_auth import CredentialCheckError, verify_credential
            try:
                verify_credential(provider.name)
            except CredentialCheckError as exc:
                print(f"omnix: {exc}", file=sys.stderr)
                return 1
            print(f"{provider.name}: models endpoint accepted the credential; inference access, billing and quotas were not checked")
        elif args.action == "disconnect":
            removed = delete_secret(provider.key_name)
            print(f"{provider.name}: {'local credential removed' if removed else 'no local credential found'}; revoke the key with the provider separately")
            if os.environ.get(provider.key_name):
                print("An environment credential is still available to this process; remove it separately to stop its use.")
        else:
            if not sys.stdin.isatty():
                parser.error("provider connection requires an interactive terminal for hidden credential entry")
            print("API credentials authorise API access, which may be billed separately from a chat subscription.")
            try:
                secret = _hidden_secret(f"Enter {provider.name} API key: ")
            except RuntimeError as exc:
                parser.error(str(exc))
            if not secret or len(secret) > 8192 or any(char in secret for char in "\r\n\x00"):
                parser.error("API key must be a non-empty single line of at most 8192 characters")
            set_secret(provider.key_name, secret)
            print(f"Stored {provider.name} API credential locally; connection has not been verified")
        return 0

    if args.command == "onboard":
        settings = replace(as_omniroute_settings(load_settings()), mode="FREE")
        discovery = discover_omniroute(settings)
        selected = choose_free_model(discovery, "agent tool calling")
        if selected is None:
            if discovery.error:
                print(f"OmniRoute unavailable at {discovery.gateway}: {discovery.error}")
            elif discovery.auth_required:
                print("OmniRoute is reachable but requires its local gateway key; configure OMNIROUTE_API_KEY securely.")
            else:
                print("OmniRoute is reachable, but it returned no explicitly verified free models.")
            print("No live free endpoint was configured. Connect a provider account only when you choose to do so.")
            return 1
        settings = replace(settings, model=str(selected.get("id")), base_url=discovery.gateway, free_models=[str(model.get("id")) for model in discovery.free_models])
        save_settings(settings)
        print(f"Configured OmniRoute free model: {settings.model}")
        return 0

    if args.command == "discover":
        settings = load_settings()
        discovery = discover_omniroute(settings)
        print(f"OmniRoute: {'reachable' if discovery.reachable else 'unavailable'} ({discovery.gateway})")
        if discovery.error:
            print(f"  status: {discovery.error}")
        print(f"  explicitly verified free models: {len(discovery.free_models)}")
        for model in discovery.free_models:
            caps = model.get("capabilities")
            caps = caps if isinstance(caps, dict) else {}
            upstream = model.get("owned_by")
            context = model.get("context_length")
            print(f"  usable in FREE mode: {model.get('id')} | upstream={upstream if _valid_model_id(upstream) else 'unknown'} | tools={caps.get('tool_calling') is True} | context={context if type(context) is int and 0 <= context <= 1_000_000_000 else 'unknown'} | pricing=free catalogue")
        for name, provider in PROVIDERS.items():
            if name == "omniroute":
                continue
            key_available = bool(get_secret(provider.key_name) or __import__("os").environ.get(provider.key_name))
            print(f"{name}: {'credential available' if key_available else 'requires API key/account'}")
        return 0

    if args.command == "config":
        settings = load_settings()
        if args.action == "show":
            print(settings)
        elif args.action == "set":
            if args.name not in Settings.__dataclass_fields__ or args.value is None:
                parser.error("config set requires a supported name and value")
            current = getattr(settings, args.name)
            if isinstance(current, bool):
                value = args.value.lower() in {"1", "true", "yes", "on"}
            elif isinstance(current, int):
                value = int(args.value)
            elif isinstance(current, float):
                value = float(args.value)
            else:
                value = args.value
            if args.name == "mode" and value not in {"FREE", "SMART", "PERFORMANCE"}:
                parser.error("mode must be FREE, SMART, or PERFORMANCE")
            setattr(settings, args.name, value)
            save_settings(settings)
            print(f"Updated {args.name}")
        else:
            name = args.name or ""
            if not name:
                parser.error("config set-key requires a secret name")
            if args.value is not None:
                parser.error("do not pass a secret as a command argument; use the secure prompt")
            try:
                secret = _hidden_secret(f"Enter {name}: ")
            except RuntimeError as exc:
                parser.error(str(exc))
            set_secret(name, secret)
            print(f"Stored {name} securely")
        return 0
    if args.command == "memory":
        store = Store()
        if args.action == "remember":
            if len(args.value) < 2:
                parser.error("memory remember requires KEY VALUE")
            store.remember(args.value[0], " ".join(args.value[1:]))
            print("Memory stored")
        else:
            for item in store.recall(" ".join(args.value)):
                print(f"{item['key']}: {item['value']}")
        return 0
    if args.command == "skills":
        from .skills_manager import SkillsManager
        manager = SkillsManager(Path(os.getcwd()))
        if args.action == "install":
            if not args.value:
                parser.error("skills install requires a local skill directory or SKILL.md")
            try:
                record = manager.install(Path(args.value), reviewed=args.reviewed)
            except (OSError, ValueError, PermissionError) as exc:
                print(f"omnix: {exc}", file=sys.stderr)
                return 1
            print(f"Installed reviewed skill: {record.name} (disabled by default)")
        elif args.action in {"enable", "disable"}:
            if not args.value:
                parser.error(f"skills {args.action} requires a skill name")
            try:
                if args.action == "enable":
                    review = manager.inspect(args.value)
                    print(review["content"])
                    print("Package manifest (skills declaring dependencies cannot be enabled until verified):")
                    print(json.dumps(review["manifest"], indent=2, ensure_ascii=True))
                    for preview in review["previews"]:
                        print(json.dumps(preview, ensure_ascii=True))
                    print("Binary, large or excess text files may not be displayed; this does not provide runtime isolation.")
                    manager.validate_enable(args.value, review["sha256"])
                    if not sys.stdin.isatty() or not _approve(f"Enable reviewed skill package {args.value}, manifest SHA-256 {review['sha256']}"):
                        raise PermissionError("skill enablement denied")
                    record = manager.set_enabled(args.value, True, review["sha256"])
                else:
                    record = manager.set_enabled(args.value, False)
            except (KeyError, PermissionError, ValueError, OSError) as exc:
                print(f"omnix: {exc}", file=sys.stderr)
                return 1
            print(f"{record.name}: {'enabled' if record.enabled else 'disabled'}")
        elif args.action == "inspect":
            record = next((item for item in manager.browse() if item.name == args.value), None)
            if record is None:
                print(f"omnix: unknown skill {args.value}", file=sys.stderr)
                return 1
            print(json.dumps(record.__dict__, indent=2))
        else:
            for record in manager.browse():
                print(f"{record.name}: source={record.source} installed={record.installed} enabled={record.enabled} permissions={','.join(record.permissions) or 'none'} credentials={','.join(record.credentials) or 'none'}")
        return 0
    if args.command == "tools":
        from .tools import ToolRegistry
        for name in ToolRegistry().tools:
            print(name)
        return 0
    if args.command == "models":
        from .providers import ModelClient
        try:
            if args.action == "probe":
                from .model_probe import ModelProbe
                probe = ModelProbe(load_settings())
                discovery = probe.discover()
                if not discovery.reachable:
                    print(f"OmniRoute unavailable: {discovery.error}", file=sys.stderr)
                    return 1
                print(f"Catalogue: {len(discovery.models)} models; explicitly free: {len(discovery.free_models)}")
                for row in probe.probe_models(discovery.free_models):
                    status = "usable" if row["available"] else "unavailable"
                    tool = "tool-verified" if row.get("tool_verified") is True else "tool-unverified"
                    error = f"; {row['last_error']}" if row.get("last_error") else ""
                    print(f"{row['model']}: {status}, {tool}, {row['latency_ms']:.0f}ms{error}")
                return 0
            settings = load_settings()
            client = ModelClient(settings)
            if args.action == "health":
                from .model_probe_scope import gateway_probe_scope
                print({**client.health_check(), "model_health": Store().gateway_model_health(gateway_probe_scope(settings))})
            else:
                for model in client.list_models():
                    print(model.get("id", model))
            return 0
        except ProviderError as exc:
            print(f"omnix: {exc}", file=sys.stderr)
            return 1
    if args.command == "doctor":
        settings = load_settings()
        print(f"OMNI-X {__version__}")
        print(f"Python: {sys.version.split()[0]}")
        print(f"Provider: {settings.provider} ({'registered' if settings.provider in PROVIDERS else 'unknown'})")
        print("SQLite: available")
        print("Credentials: configured at runtime or via environment")
        return 0
    if args.command in {"schedule", "background", "delegate"}:
        service = TaskService(load_settings(), workspace=os.getcwd(), approver=_approve)
        def launch_worker(queued: str) -> bool:
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
            try:
                subprocess.Popen([sys.executable, "-m", "omnix.cli", "worker"], creationflags=flags, close_fds=True)
                return True
            except OSError:
                print(f"{queued} is queued, but the worker could not start.", file=sys.stderr)
                return False
        try:
            if args.command == "delegate":
                child_ids = service.delegate(args.parent_job_id, [{"role": "specialist", "prompt": value} for value in args.prompt], start_worker=False)
                if not launch_worker("Children " + ", ".join(child_ids)):
                    return 1
                print("Children: " + ", ".join(child_ids))
            elif args.command == "schedule" and args.action == "add":
                if not args.prompt or not args.when:
                    parser.error("schedule add requires PROMPT and ISO_TIMESTAMP or INTERVAL")
                schedule_id = service.schedule(args.prompt, args.when, start_worker=False)
                if not launch_worker(f"Schedule {schedule_id}"):
                    return 1
                print(f"Scheduled: {schedule_id}")
            elif args.command == "schedule":
                with service.store._lock:
                    rows = service.store.db.execute("SELECT id,prompt,schedule,next_run_at,enabled,missed_runs FROM schedules ORDER BY next_run_at").fetchall()
                for row in rows:
                    print(dict(row))
            elif args.action == "run":
                if not args.value:
                    parser.error("background run requires PROMPT")
                # The detached worker owns execution. Starting a foreground
                # worker here races service.close(), which cancels live jobs.
                job_id = service.enqueue(args.value, start_worker=False)
                if not launch_worker(f"Job {job_id}"):
                    return 1
                print(f"Job: {job_id}")
            elif args.action == "list":
                for row in service.status(): print(row)
            elif args.action == "status":
                if not args.value: parser.error("background status requires JOB_ID")
                print(service.status(args.value))
            else:
                if not args.value: parser.error("background cancel requires JOB_ID")
                if service.cancel(args.value):
                    print(f"Cancellation requested: {args.value}")
                else:
                    print(f"Job is not active or was not found: {args.value}", file=sys.stderr)
                    return 1
        finally:
            service.close()
        return 0
    if args.command == "worker":
        # Detached workers cannot prompt.  Tool approval remains denied unless
        # a host explicitly embeds TaskService with an approval callback.
        TaskService(load_settings(), workspace=os.getcwd(), approver=lambda _: False, settings_provider=load_settings).run_worker_forever()
        return 0
    settings = load_settings()
    if args.command in {"run", "chat"} and not (get_secret({"openai":"OPENAI_API_KEY","groq":"GROQ_API_KEY","cerebras":"CEREBRAS_API_KEY","gemini":"GEMINI_API_KEY","mistral":"MISTRAL_API_KEY","openrouter":"OPENROUTER_API_KEY","together":"TOGETHER_API_KEY","deepseek":"DEEPSEEK_API_KEY","anthropic":"ANTHROPIC_API_KEY","omniroute":"OMNIROUTE_API_KEY"}.get(settings.provider, "")) or __import__("os").environ.get({"openai":"OPENAI_API_KEY","groq":"GROQ_API_KEY","cerebras":"CEREBRAS_API_KEY","gemini":"GEMINI_API_KEY","mistral":"MISTRAL_API_KEY","openrouter":"OPENROUTER_API_KEY","together":"TOGETHER_API_KEY","deepseek":"DEEPSEEK_API_KEY","anthropic":"ANTHROPIC_API_KEY"}.get(settings.provider, ""))):
        candidate = replace(as_omniroute_settings(settings), mode="FREE")
        discovery = discover_omniroute(candidate)
        selected = choose_free_model(discovery, "agent tool calling")
        if selected:
            settings = replace(candidate, model=str(selected.get("id")), base_url=discovery.gateway, free_models=[str(model.get("id")) for model in discovery.free_models])
            save_settings(settings)
            print(f"Auto-configured verified OmniRoute free model: {settings.model}")
    try:
        runtime = AgentRuntime(settings, workspace=os.getcwd(), approver=_approve)
        if args.command == "run":
            answer, session_id = runtime.run(args.prompt)
            if answer:
                print(answer)
            print(f"Session: {session_id}")
        else:
            session_id = None
            initial = " ".join(args.prompt).strip()
            if initial:
                answer, session_id = runtime.run(initial, session_id)
                if answer:
                    print(answer)
            while True:
                try:
                    prompt = input("you> ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    break
                if prompt.lower() in {"exit", "quit"}:
                    break
                if prompt:
                    answer, session_id = runtime.run(prompt, session_id)
                    if answer:
                        print(f"omnix> {answer}")
        return 0
    except (ProviderError, RuntimeError, ValueError) as exc:
        print(f"omnix: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
