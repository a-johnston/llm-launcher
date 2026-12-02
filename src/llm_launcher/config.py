"""Declarative presets: resolve native argv, working directories, and prerequisites."""

import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Any

from ruamel.yaml import YAML, YAMLError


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
    port: int | None = None
    port_flag: str | None = None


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
    bridge_handler: str = "generic"
    context_length: int | None = None
    input_modalities: tuple[str, ...] | None = None
    reasoning: Efforts | None = None

    @property
    def bridge_port(self) -> int | None:
        return self.network.port if self.network is not None else None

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


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise ValueError(f"{name} must be a mapping with string keys")
    return value


def _strings(value: Any, name: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{name} must be a list of strings (quote numbers used as literal arguments)")
    return value


def _load_manifest(path: Path) -> dict[str, Any]:
    try:
        match path.suffix.lower():
            case ".toml":
                with path.open("rb") as stream:
                    return tomllib.load(stream)
            case ".yaml" | ".yml":
                yaml = YAML(typ="safe", pure=True)
                yaml.allow_duplicate_keys = False
                with path.open(encoding="utf-8") as stream:
                    manifest = yaml.load(stream)
                return _mapping({} if manifest is None else manifest, "the presets file")
            case _:
                raise ValueError("expected a .yaml, .yml or .toml file")
    except (OSError, ValueError, YAMLError) as error:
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


def _renamed(fields: dict[str, Any], old: str, new: str, default: Any, legacy: bool) -> Any:
    if old in fields:
        if not legacy or new in fields:
            raise ValueError(f"use {new} instead of {old}")
        return fields[old]
    return fields.get(new, default)


def _network(entry: dict[str, Any], backend: dict[str, Any], expand, *, legacy: bool) -> Network | None:
    override = _mapping(entry.get("network", {}), "preset network")
    if override.keys() - {"port"}:
        raise ValueError("a preset can override only network.port")
    settings = _mapping(backend.get("network", {}), "backend network") | override
    if "bridge-port" in entry or "bridge-port" in backend:
        if not legacy or "port" in settings:
            raise ValueError("use network.port instead of bridge-port")
        settings["port"] = entry.get("bridge-port", backend.get("bridge-port"))
    if "network" not in backend:
        if settings:
            raise ValueError("network.port requires backend network settings")
        return None
    port = None
    if "port" in settings:
        port = settings.pop("port")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("network.port must be an integer between 1 and 65535")
    network = Network(port=port, **{key.replace("-", "_"): expand(value) for key, value in settings.items()})
    if network.port_flag is not None and (not network.port_flag or port is None):
        raise ValueError("network.port-flag requires a nonempty flag and network.port")
    return network


def _manifest_config(id_: str, entry: dict[str, Any], backend: dict[str, Any], base: Path, *, legacy: bool) -> LaunchConfig:
    defaults = _mapping(_renamed(backend, "paths", "env-defaults", {}, legacy), "env-defaults")
    variables = {
        **{key: os.environ.get(key) or default for key, default in defaults.items()},
        **_mapping(entry.get("values", {}), "values"),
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

    cwd = base / expand(entry.get("cwd", backend.get("cwd", ".")))
    command = _strings(backend.get("argv", []), "argv")
    if not command or not (executable := expand(command[0])):
        raise ValueError("backend needs a nonempty argv")
    extra_args = _strings(_renamed(entry, "args", "extra-args", [], legacy), "extra-args")
    argv = (executable, *(expand(arg) for arg in command[1:] + extra_args))
    network = _network(entry, backend, expand, legacy=legacy)
    if (
        network
        and (port_flag := network.port_flag)
        and any(arg == port_flag or arg.startswith(port_flag + "=") for arg in argv[1:])
    ):
        raise ValueError(f"leave {port_flag} out of argv and extra-args when network.port-flag manages it")
    environment = {key: expand(value) for key, value in (backend.get("env", {}) | entry.get("env", {})).items()}
    basalt_config = backend.get("basalt-config")
    reasoning = entry.get("reasoning", backend.get("reasoning"))
    handler = entry.get("bridge-handler", backend.get("bridge-handler", "generic"))
    if handler not in ("generic", "basalt", "ninfer"):
        raise ValueError("unknown bridge-handler")
    return LaunchConfig(
        context_length=context_length,
        input_modalities=tuple(modalities) if modalities is not None else None,
        reasoning=_efforts(reasoning) if reasoning is not None else None,
        bridge_handler=handler,
        id=id_,
        backend=entry["backend"],
        title=entry.get("title", id_),
        cwd=cwd,
        argv=argv,
        description=entry.get("description", ""),
        note=entry.get("note", ""),
        requires=tuple(
            cwd / expand(path)
            for path in _strings(backend.get("requires", []), "backend requires")
            + _strings(entry.get("requires", []), "preset requires")
        ),
        executables=tuple(map(expand, _strings(backend.get("executables", []), "executables"))),
        environment=environment,
        network=network,
        basalt_config=cwd / expand(basalt_config) if basalt_config else None,
    )


def presets_path() -> Path:
    """The user's presets file."""
    folder = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config").expanduser() / "llm-launcher"
    for name in ("presets.yaml", "presets.yml", "presets.toml"):
        path = folder / name
        if path.exists() or path.is_symlink():
            return path
    return folder / "presets.yaml"


def configurations(path: Path | None = None) -> tuple[LaunchConfig, ...]:
    """The presets of a presets file, by default the user's. Relative paths in it are evaluated beside the file."""
    path = (path or presets_path()).expanduser().absolute()
    if not path.exists():
        raise LauncherError(
            f"No presets file at {path}. Start from examples/presets.yaml in the llm-launcher repository, or pass --config FILE."
        )
    manifest = _load_manifest(path)
    try:
        backends = _mapping(manifest.get("backends", {}), "backends")
        presets = _mapping(manifest.get("presets", {}), "presets")
    except ValueError as error:
        raise LauncherError(f"Invalid presets file {path}: {error}") from error
    result = []
    for id_, raw in sorted(presets.items()):
        try:
            entry = _mapping(raw, "preset")
            backend = _mapping(backends[entry["backend"]], "backend")
            result.append(_manifest_config(id_, entry, backend, path.parent, legacy=path.suffix.lower() == ".toml"))
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise LauncherError(f"Invalid preset {id_!r}: {error}") from error
    return tuple(result)
