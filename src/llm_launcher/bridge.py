"""Serve launchable presets behind one local chat-bridge endpoint."""

import argparse
import asyncio
import os
import signal
import socket
from contextlib import asynccontextmanager, suppress

import anyio
import httpx
import uvicorn
from chat_bridge import Settings, create_app
from chat_bridge.errors import APIError
from chat_bridge.keystore import default_keystore
from chat_bridge.routing import HttpUpstream, Reasoning, http_upstream

from .cli import _loopback, invocation, matching_preset_ids, resolve_command
from .config import EFFORTS, LaunchConfig, LauncherError


def local_command(config):
    args = argparse.Namespace(local=True, host=None, api_key=None, cors_origin=[], dry_run=False)
    call = invocation(config, args)
    executable, env = resolve_command(config, call)
    env.pop("CHAT_BRIDGE_API_KEY", None)
    return [executable, *call.argv[1:]], env


class LauncherRouter:
    def __init__(self, configs, presets=()):
        available = {c.id: c for c in configs}
        if presets:
            self.configs = {}
            selected = (preset for selector in dict.fromkeys(presets) for preset in matching_preset_ids(selector, available))
            for preset in selected:
                if preset in self.configs:
                    continue
                config = available[preset]
                if config.bridge_port is None:
                    raise LauncherError(f"Preset {preset!r} has no network.port for the bridge.")
                try:
                    local_command(config)
                except (LauncherError, OSError) as exc:
                    raise LauncherError(f"Preset {preset!r} unavailable: {exc}") from exc
                self.configs[preset] = config
        else:
            self.configs = {c.id: c for c in configs if c.bridge_port is not None}
        self.efforts = {}
        for config in self.configs.values():
            if efforts := config.reasoning:
                try:
                    self.efforts[config.id] = Reasoning(efforts.levels, efforts.default)
                except ValueError as exc:
                    raise LauncherError(f"Invalid preset {config.id!r}: {exc}") from exc
        self.child: asyncio.subprocess.Process | None = None
        self.target: HttpUpstream | None = None
        self.preset = None
        self.loading = None  # the preset being started
        self.users = 0
        self.switching = False

    async def list_models(self, fetch):
        data = []
        for config in self.configs.values():
            try:
                local_command(config)
            except (LauncherError, OSError):
                continue
            # OpenRouter's model-list fields, where the launcher knows them.
            model = {"id": config.id, "name": config.title, "object": "model", "owned_by": "llm-launcher", "created": 0}
            if config.context_length is not None:
                model["context_length"] = config.context_length
            if config.input_modalities is not None:
                model["architecture"] = {"input_modalities": list(config.input_modalities)}
            # Only the request fields the bridge itself handles; the backend may accept more.
            model["supported_parameters"] = ["max_tokens"]
            if efforts := config.reasoning:
                thinks = efforts.default != "none"
                model["reasoning"] = {
                    "supported_efforts": [effort for effort in reversed(EFFORTS) if effort in efforts.levels],
                    "default_effort": efforts.default if thinks else None,
                    "default_enabled": thinks,
                    "mandatory": "none" not in efforts.levels,
                }
                model["supported_parameters"].append("reasoning_effort")
            # llama.cpp router mode's status: a client can tell a request waiting on a load.
            model["status"] = {"value": self.status(config.id)}
            data.append(model)
        return {"object": "list", "data": data}

    def status(self, preset):
        if preset == self.loading:
            return "loading"
        if preset == self.preset and self.child is not None and self.child.returncode is None:
            return "loaded"
        return "unloaded"

    async def stop(self):
        with anyio.CancelScope(shield=True):
            await self._stop()

    async def _stop(self):
        self.target = self.preset = None
        if proc := self.child:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGTERM)
            try:
                with suppress(TimeoutError):
                    await asyncio.wait_for(proc.wait(), timeout=10)
            finally:
                # A backend can leave workers behind even after its leader exits.
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                await proc.wait()
                self.child = None

    async def activate(self, config: LaunchConfig):
        try:
            argv, env = local_command(config)
        except (LauncherError, OSError) as exc:
            raise APIError("Preset is not installed or executable.", "model", status=503) from exc
        await self.stop()
        assert config.bridge_port is not None
        url = f"http://127.0.0.1:{config.bridge_port}/v1"
        try:
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind(("127.0.0.1", config.bridge_port))
            with anyio.CancelScope(shield=True):
                self.child = child = await asyncio.create_subprocess_exec(*argv, cwd=config.cwd, env=env, start_new_session=True)
            async with httpx.AsyncClient(trust_env=False, timeout=2) as client, asyncio.timeout(300):
                while child.returncode is None:
                    try:
                        reply = await client.get(url + "/models")
                        if reply.is_success:
                            item = reply.json()["data"][0]
                            model = item["id"]
                            loading = item.get("status", {}).get("value") == "loading"
                            if isinstance(model, str) and model and not loading and child.returncode is None:
                                self.target = http_upstream(config.bridge_handler, url, model)
                                self.preset = config.id
                                return
                    except (httpx.RequestError, ValueError, KeyError, IndexError, TypeError):
                        pass
                    await asyncio.sleep(0.25)
            raise APIError("Backend exited before becoming ready.", status=503)
        except (TimeoutError, OSError) as exc:
            raise APIError("Backend failed to start; check its port and server logs.", status=503) from exc
        finally:
            if self.target is None:
                await self.stop()

    def reasoning(self, model):
        return self.efforts.get(model) if isinstance(model, str) else None

    @asynccontextmanager
    async def inspect(self):
        target = self.target if self.child and self.child.returncode is None else None
        if target:
            self.users += 1
        try:
            yield target
        finally:
            if target:
                self.users -= 1

    @asynccontextmanager
    async def acquire(self, model):
        if not isinstance(model, str) or model not in self.configs:
            raise APIError("Select a launcher preset from /v1/models.", "model", status=404)
        if self.switching or self.users:
            raise APIError("A backend request is already active.", status=409)
        self.switching = True
        try:
            if model != self.preset or self.child is None or self.child.returncode is not None:
                self.loading = model
                await self.activate(self.configs[model])
        finally:
            self.switching = False
            self.loading = None
        async with self.inspect() as target:
            if target is None:
                raise APIError("Backend exited.", status=503)
            yield target


def bridge_auth(args):
    """Resolve the bridge's client authentication into an API key and a keystore path."""
    if args.keystore or args.keystore_path is not None:
        # Managed keys replace an API key; the path falls back to the environment, then the store.
        path = args.keystore_path or os.getenv("CHAT_BRIDGE_KEYSTORE")
        return None, path or str(default_keystore())
    if args.api_key is not None:
        return args.api_key, None  # The command line overrides the environment's choice of mode.
    keystore = os.getenv("CHAT_BRIDGE_KEYSTORE")
    if keystore:
        return None, keystore
    return os.getenv("CHAT_BRIDGE_API_KEY"), None


async def serve(configs, args):
    host = args.host if args.host is not None else "127.0.0.1"
    port = 8090 if args.port is None else args.port
    key, keystore = bridge_auth(args)
    if args.local:
        key = keystore = None
    if args.cors_origin and not (key or keystore):
        raise LauncherError("Bridge CORS requires --api-key, --keystore or CHAT_BRIDGE_API_KEY.")
    try:
        settings = Settings(api_key=key, keystore=keystore, cors_origins=tuple(args.cors_origin))
    except ValueError as exc:
        raise LauncherError(str(exc)) from exc
    if not (settings.api_key or settings.keystore) and not _loopback(host):
        raise LauncherError("Non-loopback bridge binds require --api-key, --keystore or CHAT_BRIDGE_API_KEY.")
    if args.generate_api_key:
        # Printed only once the bridge will start, and to stdout so log levels cannot hide it.
        print(f"Bridge API key for this run: {key}", flush=True)
    router = LauncherRouter(configs, args.presets)
    app = create_app(settings, router=router)
    bridge_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        async with bridge_lifespan(app):
            try:
                yield
            finally:
                # Stop workers before uvicorn restores and re-raises the shutdown signal.
                await router.stop()

    app.router.lifespan_context = lifespan
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, proxy_headers=False))
    await server.serve()
