"""Select a preset, then replace this process with `basalt serve` (no shell or supervisor)."""

from __future__ import annotations

import argparse
import os
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path

from basalt_launcher import __version__
from basalt_launcher.config import LaunchConfig, configurations

# The engine build with the trellis (Gyro) and EXL3 expert formats (the fork's `exl3` branch); stock Basalt reads neither.
DEFAULT_ENGINE = "~/code/basalt/bin/basalt"
# The Python environment with the server frontend's dependencies.
DEFAULT_PYTHON = "~/code/basalt/.venv/bin/python"
# Serve the network by default (clients run on other machines). Basalt wants a key whenever it listens beyond this
# PC, so there is no default key: it comes from --api-key or BASALT_API_KEY.
DEFAULT_HOST = "0.0.0.0"


class LauncherError(Exception):
    """An actionable launch failure, displayed without a traceback."""


def serve_args(host: str | None, api_key: str | None, local: bool, cors_origins: Sequence[str] = ()) -> list[str]:
    """The `basalt serve` flags after the config: the listen address and the API key (`api_key`, else BASALT_API_KEY;
    one is required) unless `local` (the config's 127.0.0.1, no key), then one `--cors-origin` per origin, passed
    through for Basalt to check."""
    if local:
        network = []
    elif key := api_key or os.environ.get("BASALT_API_KEY"):
        network = ["--host", host or DEFAULT_HOST, "--api-key", key]
    else:
        raise LauncherError(
            "Serving the network needs an API key: pass --api-key KEY or set BASALT_API_KEY, or use --local to serve this PC only."
        )
    return [*network, *(arg for origin in cors_origins for arg in ("--cors-origin", origin))]


def _resolve(env: str, default: str, what: str) -> str:
    path = Path(os.environ.get(env) or default).expanduser()
    if path.is_file() and os.access(path, os.X_OK):
        return str(path)
    raise LauncherError(f"Cannot find {what} at {path}. Set {env} to override.")


def resolve_executable() -> str:
    return _resolve("BASALT_BIN", DEFAULT_ENGINE, "the basalt engine")


def resolve_python() -> str:
    return _resolve("BASALT_PYTHON", DEFAULT_PYTHON, "the server's Python")


def highlight(text: str) -> str:
    """Bold cyan on a terminal, so a preset ID stands out from its description; plain when piped or with NO_COLOR."""
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb" or not sys.stdout.isatty():
        return text
    return f"\033[1;36m{text}\033[0m"


def print_configurations(configs: Sequence[LaunchConfig]) -> None:
    for index, config in enumerate(configs, start=1):
        label = f"{index}: "
        indent = " " * len(label)
        unavailable = " [files missing]" if config.missing_files() else ""
        print(f"{label}{highlight(config.id)} :: {config.title}{unavailable}")
        print(f"{indent}{config.description}")
        if config.note:
            print(f"{indent}Note: {config.note}")


def select_configuration(configs: Sequence[LaunchConfig]) -> LaunchConfig | None:
    if not configs:
        raise LauncherError("No launch configurations are defined.")
    if not sys.stdin.isatty():
        raise LauncherError("Interactive selection requires a terminal. Use --list, then pass a preset ID.")
    print("Basalt launch configurations\n")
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


def launch(config: LaunchConfig, extra: Sequence[str] = ()) -> None:
    if missing := config.missing_files():
        paths = "\n".join(f"  {path}" for path in missing)
        raise LauncherError(f"Files missing for {config.id}:\n{paths}")
    command = config.command(resolve_executable(), resolve_python(), extra)
    print(f"Launching {config.title}\n(cd {shlex.quote(str(config.config.parent))} && {shlex.join(command)})", flush=True)
    sys.stderr.flush()
    # The config's model path is relative to its directory. Explicit argv preserves spaces and metacharacters; the
    # PID, terminal and signals belong to the server afterward.
    os.chdir(config.config.parent)
    os.execv(command[0], command)


def main(argv: Sequence[str] | None = None) -> int:
    configs = configurations()
    parser = argparse.ArgumentParser(description="Select a personal launch preset and exec `basalt serve`.")
    parser.add_argument(
        "preset", nargs="?", choices=[config.id for config in configs], help="skip the menu and launch this preset"
    )
    parser.add_argument("--list", action="store_true", help="list presets and file availability, then exit")
    parser.add_argument("--dry-run", action="store_true", help="print the selected command without checking files or launching")
    parser.add_argument(
        "--local", action="store_true", help="serve this PC only: keep the config's address (127.0.0.1) and send no API key"
    )
    parser.add_argument("--host", help=f"the address to listen on (default {DEFAULT_HOST}: other machines on the network too)")
    parser.add_argument("--api-key", help="the key clients must send (default: BASALT_API_KEY); required unless --local")
    parser.add_argument(
        "--cors-origin",
        action="append",
        default=[],
        metavar="ORIGIN",
        help="let web pages from ORIGIN (like https://chat.example.com, or '*' for any) call /v1/*; repeatable, passed "
        "to basalt serve, and replaces the config's cors-origin list",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    if args.local and (args.host or args.api_key):
        parser.error("--local serves this PC only and takes neither --host nor --api-key")
    if args.list:
        print_configurations(configs)
        return 0
    try:
        # Before the menu, so a missing key stops the launcher before a preset is chosen.
        extra = serve_args(args.host, args.api_key, args.local, args.cors_origin)
        config = next(config for config in configs if config.id == args.preset) if args.preset else select_configuration(configs)
        if config is None:
            return 0
        if args.dry_run:
            engine = os.environ.get("BASALT_BIN") or DEFAULT_ENGINE
            python = os.environ.get("BASALT_PYTHON") or DEFAULT_PYTHON
            command = config.command(str(Path(engine).expanduser()), str(Path(python).expanduser()), extra)
            print(f"cd {shlex.quote(str(config.config.parent))} && {shlex.join(command)}")
            return 0
        launch(config, extra)
        return 0  # execv does not return; useful when launch is replaced in tests.
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
    except (LauncherError, OSError) as error:
        print(f"basalt-launcher: {error}", file=sys.stderr)
        return 1
