from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict, field
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("OMNIX_DATA_DIR")
    if override:
        path = Path(override).expanduser()
    elif os.name == "nt":
        path = Path(os.environ.get("APPDATA", Path.home())) / "OMNI-X"
    else:
        path = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "omnix"
    path.mkdir(parents=True, exist_ok=True)
    return path


def workspace_dir() -> Path:
    """Return the dedicated app-data workspace, never the install directory/CWD."""
    override = os.environ.get("OMNIX_DATA_DIR")
    if os.name == "nt" and not override:
        base = Path(os.environ.get("LOCALAPPDATA", os.environ.get("APPDATA", Path.home()))) / "OMNI-X"
    else:
        base = data_dir()
    path = base / "workspace"
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.chmod(0o700)
    return path.resolve()


@dataclass
class Settings:
    # The native OMNI-X runtime is the only execution authority. ``runtime``
    # remains in the schema solely to migrate old settings files.
    runtime: str = "omnix"
    provider: str = "openai"
    model: str = "gpt-4o-mini"
    base_url: str = ""
    nemotron_local_endpoint: str = ""
    nemotron_local_alias: str = ""
    nemotron_local_alias_endpoint: str = ""
    nemotron_local_thinking: str = "default"
    nemotron_local_thinking_endpoint: str = ""
    nemotron_local_thinking_model: str = ""
    nemotron_local_usage_endpoint: str = ""
    nemotron_local_usage_model: str = ""
    mode: str = "SMART"
    max_steps: int = 8
    tool_policy: str = "ask"
    max_cost_usd: float = 0.0
    allow_paid: bool = False
    request_timeout_seconds: int = 120
    provider_request_timeout_seconds: int = 120
    agent_execution_timeout_seconds: int = 300
    child_task_timeout_seconds: int = 360
    parent_orchestration_timeout_seconds: int = 420
    retry_limit: int = 2
    free_models: list[str] = field(default_factory=list)
    content_preference: str = "creative"
    context_token_budget: int = 12_000
    output_token_budget: int = 2_048


def config_path() -> Path:
    return data_dir() / "config.json"


def _validate_local_nemotron_settings(settings: Settings) -> None:
    from .nemotron_endpoint import local_nemotron_wire_model, validate_nemotron_endpoint
    from .nemotron_thinking import local_thinking_kwargs
    from .nemotron_usage import local_usage_kwargs
    local_nemotron_wire_model(settings)
    if not isinstance(settings.nemotron_local_endpoint, str):
        raise ValueError("local Nemotron endpoint setting is invalid")
    if settings.nemotron_local_endpoint:
        validate_nemotron_endpoint(settings.nemotron_local_endpoint)
    if settings.provider == "nemotron-local":
        if settings.base_url:
            validate_nemotron_endpoint(settings.base_url)
        if settings.base_url and settings.nemotron_local_endpoint and settings.base_url != settings.nemotron_local_endpoint:
            raise ValueError("local Nemotron endpoint settings disagree")
        settings.nemotron_local_endpoint = settings.nemotron_local_endpoint or settings.base_url
        settings.base_url = settings.nemotron_local_endpoint
    local_thinking_kwargs(settings)
    local_usage_kwargs(settings)


def load_settings() -> Settings:
    path = config_path()
    if not path.exists():
        return Settings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        values = {k: raw[k] for k in asdict(Settings()) if k in raw}
        settings = Settings(**values)
        _validate_local_nemotron_settings(settings)
        if settings.runtime != "omnix":
            settings.runtime = "omnix"
        return settings
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError(f"Invalid OMNI-X configuration at {path}: {exc}") from exc


def save_settings(settings: Settings) -> None:
    _validate_local_nemotron_settings(settings)
    path = config_path()
    path.write_text(json.dumps(asdict(settings), indent=2) + "\n", encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o600)
