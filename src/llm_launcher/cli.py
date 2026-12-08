"""Select a launch preset and hand the terminal and PID to its native server."""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import os
import secrets
import shlex
import shutil
import sys
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from llm_launcher import __version__
from llm_launcher.config import LaunchConfig, LauncherError, configurations


@dataclass
class Invocation:
    argv: list[str]
    preview_argv: list[str]
    env: dict[str, str]
    preview_env: dict[str, str]
    unset_env: list[str] = field(default_factory=list)

    def preview(self, cwd: Path) -> str:
        env_args = [arg for name in self.unset_env if name not in self.preview_env for arg in ("-u", name)]
        env_args.extend(f"{key}={value}" for key, value in self.preview_env.items())
        prefix = ["env", *env_args] if env_args else []
        return f"cd {shlex.quote(str(cwd))} && {shlex.join([*prefix, *self.preview_argv])}"


def generated_key() -> str:
    # Duplicated from chat-bridge to avoid bringing it in as a core dep for 1 line
    return "sk-" + secrets.token_urlsafe(24)


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def invocation(config: LaunchConfig, args: argparse.Namespace) -> Invocation:
    result = Invocation(list(config.argv), list(config.argv), dict(config.environment), dict(config.environment))
    network = config.network
    if network is None:
        if args.local or args.host is not None or args.api_key is not None or args.cors_origin:
            raise LauncherError(f"Backend {config.backend!r} uses native arguments and has no launcher network settings.")
        return result

    host = "127.0.0.1" if args.local else args.host or network.default_host
    tail = [network.host_flag, host]
    if network.port_flag is not None:
        tail[:0] = [network.port_flag, str(network.port)]
    result.argv.extend(tail)
    result.preview_argv.extend(tail)
    key_env = network.api_key_env
    key = None if args.local else args.api_key or (os.environ.get(key_env) if key_env else None)
    if key_env:
        result.unset_env.append(key_env)
        result.env.pop(key_env, None)
        result.preview_env.pop(key_env, None)
    if key is None and not _loopback(host):
        source = f" or set {key_env}" if key_env else ""
        if not (network.api_key_flag or key_env):
            raise LauncherError(f"Backend {config.backend!r} has no API key setting for a network bind.")
        if not args.dry_run:
            raise LauncherError(f"Serving {host} needs an API key: pass --api-key{source}, or use --local.")
    if key is not None or not _loopback(host):
        if network.api_key_flag:
            result.argv.extend((network.api_key_flag, key or ""))
            result.preview_argv.extend((network.api_key_flag, "<redacted>"))
        elif key_env:
            result.env[key_env] = key or ""
            result.preview_env[key_env] = "<redacted>"
        else:
            raise LauncherError(f"Backend {config.backend!r} has no API key setting.")
    if args.cors_origin:
        if not network.cors_flag:
            raise LauncherError(f"Backend {config.backend!r} does not support --cors-origin; use native preset arguments.")
        if network.cors_join is None:
            cors = [arg for origin in args.cors_origin for arg in (network.cors_flag, origin)]
        else:
            cors = [network.cors_flag, network.cors_join.join(args.cors_origin)]
        result.argv.extend(cors)
        result.preview_argv.extend(cors)
    return result


def _executable(value: str, cwd: Path, env: dict[str, str]) -> str:
    path = env.get("PATH", os.defpath)
    path = os.pathsep.join(str(cwd / part) for part in path.split(os.pathsep))
    candidate = str(cwd / value) if "/" in value else value
    if executable := shutil.which(candidate, path=path):
        return executable
    raise LauncherError(f"Executable not found or not executable: {candidate}. Check the backend's argv or env-defaults.")


def highlight(text: str) -> str:
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb" or not sys.stdout.isatty():
        return text
    return f"\033[1;36m{text}\033[0m"


def print_configurations(configs: Sequence[LaunchConfig]) -> None:
    for index, config in enumerate(configs, start=1):
        suffix = " [files missing]" if config.missing_files() else ""
        print(f"{index}: {highlight(config.id)} :: {config.title} [{config.backend}]{suffix}")
        indent = " " * len(f"{index}: ")
        if config.description:
            print(f"{indent}{config.description}")
        if config.note:
            print(f"{indent}Note: {config.note}")


def matching_preset_ids(selector: str, preset_ids: Collection[str]) -> list[str]:
    """Resolve a preset ID or glob in catalog order, preferring exact IDs."""
    if selector in preset_ids:
        return [selector]
    if not any(char in selector for char in "*?["):
        raise LauncherError(f"Unknown preset {selector!r}; use --list.")
    if matches := [preset for preset in preset_ids if fnmatchcase(preset, selector)]:
        return matches
    raise LauncherError(f"No presets match glob {selector!r}; use --list.")


def select_configuration(configs: Sequence[LaunchConfig]) -> LaunchConfig | None:
    if not sys.stdin.isatty():
        raise LauncherError("Interactive selection requires a terminal. Use --list, then pass a preset ID.")
    print("LLM launch presets\n")
    print_configurations(configs)
    while True:
        try:
            answer = input("\nSelect a number (Enter or q to quit): ").strip()
        except EOFError:
            return None
        if not answer or answer.lower() in {"q", "quit"}:
            return None
        try:
            index = int(answer)
        except ValueError:
            index = 0
        if 1 <= index <= len(configs):
            return configs[index - 1]
        print(f"Choose a number from 1 to {len(configs)}, or q to quit.")


def resolve_command(config: LaunchConfig, call: Invocation) -> tuple[str, dict[str, str]]:
    if not config.cwd.is_dir():
        raise LauncherError(f"Working directory for {config.id!r} not found: {config.cwd}")
    if missing := config.missing_files():
        paths = "\n".join(f"  {path}" for path in missing)
        raise LauncherError(f"Files missing for {config.id}:\n{paths}")
    env = {key: value for key, value in os.environ.items() if key not in call.unset_env} | call.env
    return _executable(call.argv[0], config.cwd, env), env


def launch(config: LaunchConfig, call: Invocation, key: str | None = None) -> None:
    executable, env = resolve_command(config, call)
    if key:
        # Disclosed only once the command is known to launch, and to stdout so log levels cannot hide it.
        print(f"Backend API key for this run: {key}", flush=True)
    print(f"Launching {config.title}\n({call.preview(config.cwd)})", flush=True)
    sys.stderr.flush()
    os.chdir(config.cwd)
    os.execve(executable, [executable, *call.argv[1:]], env)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Launch a native LLM server or serve presets through a local bridge.")
    parser.add_argument(
        "presets", metavar="PRESET", nargs="*", help="preset ID or quoted glob to launch (multiple selections with --bridge)"
    )
    parser.add_argument("--config", type=Path, help="read presets from this file instead of the default presets.yaml")
    parser.add_argument("--bridge", action="store_true", help="serve installed presets on demand through chat-bridge")
    parser.add_argument("--port", type=int, help="listen port for --bridge (default: 8090)")
    parser.add_argument("--list", action="store_true", help="list presets and file availability, then exit")
    parser.add_argument("--dry-run", action="store_true", help="preview the command without credentials or launching")
    parser.add_argument("--local", action="store_true", help="bind to 127.0.0.1 without an API key")
    parser.add_argument("--host", help="set the listen address of the backend (or bridge in --bridge mode)")
    parser.add_argument("--api-key", help="set the client API key (overrides the serving endpoint's key environment variable)")
    parser.add_argument(
        "--generate-api-key",
        action="store_true",
        help="generate a one-time API key for the backend, or the bridge, and print it at startup",
    )
    parser.add_argument(
        "--keystore",
        action="store_true",
        help="require managed keys for --bridge from CHAT_BRIDGE_KEYSTORE or the user state directory",
    )
    parser.add_argument(
        "--keystore-path",
        metavar="PATH",
        help="keystore that --keystore reads, implying it; defaults to CHAT_BRIDGE_KEYSTORE or the user state directory",
    )
    parser.add_argument(
        "--cors-origin", action="append", default=[], metavar="ORIGIN", help="allow a browser origin (repeatable)"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_intermixed_args(argv)
    if args.port is not None and not args.bridge:
        parser.error("--port requires --bridge")
    if (args.keystore or args.keystore_path is not None) and not args.bridge:
        parser.error("--keystore or --keystore-path requires --bridge")
    if args.keystore_path is not None and not args.keystore_path:
        parser.error("--keystore-path needs a path")
    if args.api_key is not None and args.generate_api_key:
        parser.error("--api-key cannot be combined with --generate-api-key")
    if args.bridge and args.api_key is not None and (args.keystore or args.keystore_path is not None):
        parser.error("--api-key cannot be combined with --keystore or --keystore-path")
    if args.bridge and (args.list or args.dry_run):
        parser.error("--bridge cannot be combined with --list or --dry-run")
    if not args.bridge and len(args.presets) > 1:
        parser.error("multiple presets require --bridge")
    authentication = args.api_key is not None or args.generate_api_key or args.keystore or args.keystore_path is not None
    if args.local and (args.host is not None or authentication):
        parser.error("--local takes neither --host, --api-key, --generate-api-key nor --keystore")
    if args.generate_api_key:
        # Sugar for --api-key with a fresh key, so native and bridge launches treat it alike.
        args.api_key = generated_key()
    try:
        configs = configurations(args.config)
        if args.bridge:
            try:
                from .bridge import serve
            except ModuleNotFoundError as exc:
                if exc.name not in {"chat_bridge", "anyio", "httpx", "uvicorn"}:
                    raise
                raise LauncherError("--bridge needs the bridge extra; run: uv run --extra bridge llm-launcher --bridge") from exc
            asyncio.run(serve(configs, args))
            return 0
        if args.list:
            print_configurations(configs)
            return 0
        if not args.presets:
            config = select_configuration(configs)
        else:
            selector = args.presets[0]
            by_id = {item.id: item for item in configs}
            try:
                matches = matching_preset_ids(selector, by_id)
            except LauncherError as error:
                parser.error(str(error))
            if len(matches) > 1:
                parser.error(
                    f"preset glob {selector!r} matches multiple presets: {', '.join(matches)}; pass an exact ID or use --bridge"
                )
            config = by_id[matches[0]]
        if config is None:
            return 0
        call = invocation(config, args)
        if args.dry_run:
            print(call.preview(config.cwd))
        else:
            launch(config, call, args.api_key if args.generate_api_key else None)
        return 0
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
    except (LauncherError, OSError) as error:
        print(f"llm-launcher: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
