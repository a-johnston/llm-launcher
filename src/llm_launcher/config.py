"""Declarative presets: resolve native argv, working directories, and prerequisites."""

import json
import os
import tomllib
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from string import Template
from typing import Any


class LauncherError(Exception):
    """An actionable launch or configuration failure."""


# Public reasoning efforts, weakest first. A preset maps the ones its model can tell apart.
EFFORTS = ("none", "low", "medium", "high", "xhigh")


@dataclass(frozen=True)
class Efforts:
    """A preset's reasoning efforts: the native Chat Completions fields the bridge sends for each."""

    default: str
    levels: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class Network:
    host_flag: str
    default_host: str = "127.0.0.1"
    api_key_flag: str | None = None
    api_key_env: str | None = None
    cors_flag: str | None = None
    cors_join: str | None = None


@dataclass(frozen=True)
class LaunchConfig:
    id: str
    backend: str
    title: str
    cwd: Path
    argv: tuple[str, ...]
    description: str = ""
    note: str = ""
    requires: tuple[Path, ...] = ()
    executables: tuple[str, ...] = ()
    environment: dict[str, str] = field(default_factory=dict)
    network: Network | None = None
    basalt_config: Path | None = None
    bridge_port: int | None = None
    bridge_handler: str = "generic"
    context_length: int | None = None
    input_modalities: tuple[str, ...] | None = None
    reasoning: Efforts | None = None

    def missing_files(self) -> tuple[Path, ...]:
        required = list(self.requires)
        if path := self.basalt_config:
            required.append(path)
            if path.is_file():
                try:
                    data = json.loads(path.read_text())
                except (OSError, ValueError) as error:
                    raise LauncherError(f"Cannot read Basalt run config {path}: {error}") from error
                if not isinstance(data, dict):
                    raise LauncherError(f"Basalt run config must contain a JSON object: {path}")
                entries = [entry for entry in data.get("models") or () if isinstance(entry, dict)]
                required.extend(self.cwd / model for entry in entries if (model := entry.get("model")))
                required.extend(
                    self.cwd / profile
                    for section in (*entries, data.get("engine") or {})
                    if (profile := section.get("expert-profile"))
                )
        return tuple(path for path in dict.fromkeys(required) if not path.is_file())


def _load_manifest(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as stream:
            return tomllib.load(stream)
    except (OSError, ValueError) as error:
        raise LauncherError(f"Cannot load presets from {path}: {error}") from error


def _efforts(value: Any) -> Efforts:
    """`levels` is an array of efforts forwarded by name, or a table of effort -> native
    reasoning_effort string or table of request fields."""
    if not isinstance(value, dict) or value.keys() - {"default", "levels"}:
        raise ValueError("reasoning must be a table with default and levels")
    levels = value.get("levels")
    if not isinstance(levels, list | dict) or not levels:
        raise ValueError("reasoning.levels must be a nonempty array or table")
    if unknown := [name for name in levels if name not in EFFORTS]:
        raise ValueError(f"reasoning effort {unknown[0]!r} is not one of {', '.join(EFFORTS)}")
    if isinstance(levels, list):
        if len(set(levels)) != len(levels):
            raise ValueError("reasoning.levels repeats an effort")
        levels = {name: name for name in levels}
    if not isinstance(value.get("default"), str) or value["default"] not in levels:
        raise ValueError("reasoning.default must name one of its levels")
    native = {}
    for name in EFFORTS:  # canonical order, whatever the order in the file
        if name in levels:
            fields = levels[name]
            if isinstance(fields, str):
                fields = {"reasoning_effort": fields}
            if not isinstance(fields, dict):
                raise ValueError(f"reasoning.levels.{name} must be a string or table")
            native[name] = fields
    return Efforts(value["default"], native)


def _manifest_config(
    id_: str, entry: dict[str, Any], backend: dict[str, Any], backend_dir: Path, preset_dir: Path
) -> LaunchConfig:
    variables = {
        **{key: os.environ.get(key) or default for key, default in backend.get("paths", {}).items()},
        **entry.get("values", {}),
    }

    context_length = entry.get("context-length")
    if context_length is not None:
        if type(context_length) is not int or context_length <= 0:
            raise ValueError("context-length must be a positive integer")
        if "context_length" in variables:
            raise ValueError("context-length already defines $context_length")
        variables["context_length"] = str(context_length)
    modalities = entry.get("input-modalities")
    if modalities is not None and (
        not isinstance(modalities, list)
        or not modalities
        or any(m not in ("text", "image", "video") for m in modalities)
        or len(set(modalities)) != len(modalities)
    ):
        raise ValueError("input-modalities must be a nonempty array of distinct text, image or video entries")

    def expand(value: str) -> str:
        return os.path.expanduser(Template(value).substitute(variables))

    cwd = preset_dir / expand(entry["cwd"]) if "cwd" in entry else backend_dir / expand(backend.get("cwd", "."))
    argv = tuple(map(expand, backend["argv"] + entry.get("args", [])))
    if not argv or not argv[0]:
        raise ValueError("backend needs a nonempty argv")
    network = None
    if "network" in backend:
        network = Network(**{key.replace("-", "_"): expand(value) for key, value in backend["network"].items()})
    environment = {key: expand(value) for key, value in (backend.get("env", {}) | entry.get("env", {})).items()}
    basalt_config = backend.get("basalt-config")
    port = entry.get("bridge-port", backend.get("bridge-port"))
    if port is not None and (type(port) is not int or not 1 <= port <= 65535 or network is None):
        raise ValueError("bridge-port requires a valid port and managed network settings")
    reasoning = entry.get("reasoning", backend.get("reasoning"))
    handler = entry.get("bridge-handler", backend.get("bridge-handler", "generic"))
    if handler not in ("generic", "basalt", "ninfer"):
        raise ValueError("unknown bridge-handler")
    return LaunchConfig(
        context_length=context_length,
        input_modalities=tuple(modalities) if modalities is not None else None,
        reasoning=_efforts(reasoning) if reasoning is not None else None,
        bridge_port=port,
        bridge_handler=handler,
        id=id_,
        backend=entry["backend"],
        title=entry.get("title", id_),
        cwd=cwd,
        argv=argv,
        description=entry.get("description", ""),
        note=entry.get("note", ""),
        requires=tuple(cwd / expand(path) for path in entry.get("requires", [])),
        executables=tuple(map(expand, backend.get("executables", []))),
        environment=environment,
        network=network,
        basalt_config=cwd / expand(basalt_config) if basalt_config else None,
    )


def configurations(path: Path | None = None) -> tuple[LaunchConfig, ...]:
    """Starting from built-in presets, overlay user definitions by ID."""
    builtin = tomllib.loads(files("llm_launcher").joinpath("presets.toml").read_text())
    user = path or Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "llm-launcher/presets.toml"
    manifests = [(builtin, Path.cwd())]
    if path is not None or user.exists():
        user = user.expanduser().absolute()
        manifests.append((_load_manifest(user), user.parent))
    backends: dict[str, tuple[dict[str, Any], Path]] = {}
    presets: dict[str, tuple[dict[str, Any], Path]] = {}
    try:
        for source, location in manifests:
            backends.update({key: (value, location) for key, value in source.get("backends", {}).items()})
            presets.update({key: (value, location) for key, value in source.get("presets", {}).items()})
    except AttributeError as error:
        raise LauncherError("The presets and backends sections must be TOML tables") from error
    result = []
    for id_, (entry, preset_dir) in sorted(presets.items()):
        try:
            backend, backend_dir = backends[entry["backend"]]
            result.append(_manifest_config(id_, entry, backend, backend_dir, preset_dir))
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise LauncherError(f"Invalid preset {id_!r}: {error}") from error
    return tuple(result)
