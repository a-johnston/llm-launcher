import asyncio
import json
import socket
import sys
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest

pytest.importorskip("chat_bridge.routing", reason="requires the bridge extra")

import httpx
from chat_bridge import create_app
from chat_bridge.errors import APIError
from chat_bridge.keystore import KeyStore, default_keystore

from llm_launcher import bridge, cli
from llm_launcher.bridge import LauncherRouter
from llm_launcher.config import Efforts, LaunchConfig, LauncherError, Network, configurations

SERVER = """
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class Server(BaseHTTPRequestHandler):
    def reply(self, value):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(value).encode())
    def do_GET(self):
        self.reply({"data": [{"id": "native"}]})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        assert body["model"] == "native"
        self.reply({"model": "native", "choices": [{"index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": json.dumps([len(body["messages"]), body.get("chat_template_kwargs")])}}]})
HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), Server).serve_forever()
"""


@pytest.mark.parametrize(("options", "port"), [([], 8090), (["--port", "9000"], 9000)])
def test_bridge_flag(monkeypatch, tmp_path, options, port):
    overlay = tmp_path / "presets.yaml"
    overlay.touch()
    server = Mock(serve=AsyncMock())
    factory = Mock(return_value=server)
    monkeypatch.setattr(bridge.uvicorn, "Server", factory)
    assert cli.main(["--bridge", "--config", str(overlay), *options]) == 0
    config = factory.call_args.args[0]
    assert (config.host, config.port) == ("127.0.0.1", port)
    server.serve.assert_awaited_once()


@pytest.mark.parametrize("selectors", [["model-small-code", "model-medium-code"], ["model-*-code"]])
def test_bridge_network_and_allowlist(tmp_path, monkeypatch, selectors):
    a = LaunchConfig("model-small-code", "test", "A", tmp_path, (sys.executable,), network=Network("--host", port=8080))
    ids = [a.id, "model-medium-code", "model-chat", "model-large-code"]
    monkeypatch.setattr(cli, "configurations", lambda _: [replace(a, id=id_) for id_ in ids])
    monkeypatch.delenv("CHAT_BRIDGE_KEYSTORE", raising=False)
    monkeypatch.setenv("CHAT_BRIDGE_API_KEY", "env-key")
    server = Mock(return_value=Mock(serve=AsyncMock()))
    monkeypatch.setattr(bridge.uvicorn, "Server", server)
    options = ["--host", "0.0.0.0", "--api-key", "cli-key", "--cors-origin", "https://ui.test"]
    assert cli.main(["model-large-code", "--bridge", *selectors, *options]) == 0
    config = server.call_args.args[0]
    assert config.host == "0.0.0.0"
    argv, env = bridge.local_command(a)
    assert argv[-2:] == ["--host", "127.0.0.1"] and "CHAT_BRIDGE_API_KEY" not in env

    async def exercise():
        app = config.app
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bridge") as client,
        ):
            assert (await client.get("/v1/models", headers={"Authorization": "Bearer env-key"})).status_code == 401
            client.headers.update({"Authorization": "Bearer cli-key", "Origin": "https://ui.test"})
            reply = await client.get("/v1/models")
            assert reply.headers["access-control-allow-origin"] == "https://ui.test"
            assert [item["id"] for item in reply.json()["data"]] == ["model-large-code", "model-small-code", "model-medium-code"]
            denied = await client.post("/v1/responses", json={"model": "model-chat", "input": "hello"})
            assert denied.status_code == 404

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--host", "0.0.0.0"], "Non-loopback"),
        (["--cors-origin", "*"], "Bridge CORS requires"),
        (["unknown"], "Unknown preset"),
        (["ABS*"], "No presets match glob"),
        (["noport"], "no network.port"),
        (["absent"], "unavailable"),
        (["abs*"], "unavailable"),
    ],
)
def test_invalid_bridge_startup(tmp_path, monkeypatch, capsys, options, message):
    a = LaunchConfig("noport", "test", "A", tmp_path, ("./missing-server",), network=Network("--host"))
    monkeypatch.setattr(cli, "configurations", lambda _: [a, replace(a, id="absent", network=Network("--host", port=8080))])
    monkeypatch.delenv("CHAT_BRIDGE_API_KEY", raising=False)
    assert cli.main(["--bridge", *options]) == 1
    assert message in capsys.readouterr().err


def started_bridge(monkeypatch, tmp_path, options):
    """Start the launcher's bridge with uvicorn stubbed out and return its ASGI app."""
    overlay = tmp_path / "presets.yaml"
    overlay.touch()
    factory = Mock(return_value=Mock(serve=AsyncMock()))
    monkeypatch.setattr(bridge.uvicorn, "Server", factory)
    assert cli.main(["--bridge", "--config", str(overlay), *options]) == 0
    return factory.call_args.args[0].app


def get(app, path, **kwargs):
    """Send one GET to a started bridge app."""

    async def one():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client,
        ):
            return await client.get(path, **kwargs)

    return asyncio.run(one())


@pytest.fixture
def managed_key(tmp_path):
    """A key database holding one active key, as `chat-bridge keys add` leaves it."""
    path = tmp_path / "keys.db"
    _key_id, token, _expires = KeyStore(path).add(3600, "guest")
    return path, token


@pytest.fixture
def no_environment_keys(monkeypatch):
    monkeypatch.delenv("CHAT_BRIDGE_API_KEY", raising=False)
    monkeypatch.delenv("CHAT_BRIDGE_KEYSTORE", raising=False)


def test_bridge_keystore_path_alone_requires_managed_keys(no_environment_keys, managed_key, monkeypatch, tmp_path):
    path, token = managed_key
    app = started_bridge(monkeypatch, tmp_path, ["--keystore-path", str(path)])
    assert get(app, "/v1/models").status_code == 401
    rejected = get(app, "/v1/models", headers={"Authorization": "Bearer sk-not-a-key"})
    assert rejected.status_code == 401 and rejected.headers["www-authenticate"] == "Bearer"
    assert get(app, "/v1/models", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_bridge_keystore_defaults_to_the_store_the_keys_cli_uses(no_environment_keys, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    _key_id, token, _expires = KeyStore(default_keystore()).add(3600, "guest")
    app = started_bridge(monkeypatch, tmp_path, ["--keystore"])
    assert get(app, "/v1/models").status_code == 401
    assert get(app, "/v1/models", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_bridge_environment_keystore_outranks_the_environment_key(managed_key, monkeypatch, tmp_path):
    path, token = managed_key
    monkeypatch.setenv("CHAT_BRIDGE_KEYSTORE", str(path))
    monkeypatch.setenv("CHAT_BRIDGE_API_KEY", "env-key")
    app = started_bridge(monkeypatch, tmp_path, [])
    assert get(app, "/v1/models", headers={"Authorization": "Bearer env-key"}).status_code == 401
    assert get(app, "/v1/models", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_bridge_keystore_permits_a_remote_bind_and_cors(no_environment_keys, managed_key, monkeypatch, tmp_path):
    path, token = managed_key
    options = ["--host", "0.0.0.0", "--cors-origin", "https://ui.test", "--keystore-path", str(path)]
    app = started_bridge(monkeypatch, tmp_path, options)
    reply = get(app, "/v1/models", headers={"Authorization": f"Bearer {token}", "Origin": "https://ui.test"})
    assert reply.status_code == 200
    assert reply.headers["access-control-allow-origin"] == "https://ui.test"


def test_local_bridge_ignores_the_environment_keystore(managed_key, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_BRIDGE_KEYSTORE", str(managed_key[0]))
    app = started_bridge(monkeypatch, tmp_path, ["--local"])
    assert get(app, "/v1/models").status_code == 200


def test_bridge_api_key_outranks_the_environment_keystore(no_environment_keys, managed_key, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_BRIDGE_KEYSTORE", str(managed_key[0]))
    app = started_bridge(monkeypatch, tmp_path, ["--api-key", "cli-key"])
    assert get(app, "/v1/models", headers={"Authorization": "Bearer cli-key"}).status_code == 200


def test_bridge_generate_api_key_prints_a_one_time_key(no_environment_keys, monkeypatch, tmp_path, capsys):
    app = started_bridge(monkeypatch, tmp_path, ["--generate-api-key"])
    key = capsys.readouterr().out.split(": ", 1)[1].strip()
    assert key.startswith("sk-")
    assert get(app, "/v1/models").status_code == 401
    assert get(app, "/v1/models", headers={"Authorization": f"Bearer {key}"}).status_code == 200
    started_bridge(monkeypatch, tmp_path, ["--generate-api-key"])
    assert capsys.readouterr().out.split(": ", 1)[1].strip() != key


def test_bridge_generated_key_permits_a_remote_bind(no_environment_keys, monkeypatch, tmp_path, capsys):
    started_bridge(monkeypatch, tmp_path, ["--generate-api-key", "--host", "0.0.0.0"])
    assert capsys.readouterr().out.startswith("Bridge API key for this run: sk-")


def test_preset_after_the_keystore_flag_is_still_a_selector(monkeypatch, capsys):
    # `--keystore` takes no value, so the word after it stays a preset rather than becoming a path.
    monkeypatch.setattr(cli, "configurations", lambda _: [])
    monkeypatch.setattr(bridge.uvicorn, "Server", Mock(return_value=Mock(serve=AsyncMock())))
    assert cli.main(["--bridge", "--keystore", "llama-*"]) == 1
    assert "No presets match glob 'llama-*'" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--keystore"], "--keystore or --keystore-path requires --bridge"),
        (["--keystore-path", "keys.db"], "--keystore or --keystore-path requires --bridge"),
        (["--bridge", "--api-key", "k", "--generate-api-key"], "--api-key cannot be combined with --generate-api-key"),
        (["--bridge", "--local", "--generate-api-key"], "--local takes neither"),
        (["--bridge", "--keystore-path", ""], "--keystore-path needs a path"),
        (
            ["--bridge", "--api-key", "k", "--keystore-path", "keys.db"],
            "cannot be combined with --keystore or --keystore-path",
        ),
        (["--bridge", "--local", "--keystore"], "--local takes neither"),
        (["--bridge", "--local", "--keystore-path", "keys.db"], "--local takes neither"),
    ],
)
def test_invalid_keystore_options(capsys, options, message):
    with pytest.raises(SystemExit) as exc:
        cli.main(options)
    assert exc.value.code == 2
    assert message in capsys.readouterr().err


def test_exact_preset_id_takes_precedence_over_glob(tmp_path):
    config = LaunchConfig("model-*", "test", "A", tmp_path, (sys.executable,), network=Network("--host", port=8080))
    router = LauncherRouter([config, replace(config, id="model-other")], ["model-*"])
    assert list(router.configs) == ["model-*"]


def test_reasoning_levels_checked_at_startup(tmp_path):
    efforts = Efforts("low", {"low": {"max_tokens": 64}})
    a = LaunchConfig("a", "test", "A", tmp_path, (sys.executable,), network=Network("--host", port=8080), reasoning=efforts)
    with pytest.raises(LauncherError, match="Invalid preset 'a': reasoning level 'low' cannot set max_tokens"):
        LauncherRouter([a])


def test_switch_resume_and_busy_port(tmp_path):
    script = tmp_path / "backend.py"
    script.write_text(SERVER)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    manifest = tmp_path / "presets.yaml"
    manifest.write_text(f"""\
backends:
  fake:
    argv: [{json.dumps(sys.executable)}, backend.py]
    network:
      host-flag: --host
      port-flag: --port
presets:
  a:
    title: A
    backend: fake
    network: {{port: {port}}}
""")
    (a,) = configurations(manifest)
    thinking = Efforts(
        "medium",
        {
            "none": {"chat_template_kwargs": {"enable_thinking": False}},
            "medium": {"chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "medium"}},
        },
    )
    b = replace(a, id="b", bridge_handler="basalt", context_length=32768, input_modalities=("text", "image"), reasoning=thinking)
    router = LauncherRouter([a, b])
    app = create_app(router=router)

    async def exercise():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client,
        ):
            models = (await client.get("/v1/models")).json()["data"]
            assert [m["id"] for m in models] == ["a", "b"]
            assert "architecture" not in models[0] and "context_length" not in models[0]
            assert models[1]["context_length"] == 32768
            assert models[1]["architecture"]["input_modalities"] == ["text", "image"]
            assert models[0]["name"] == "A" and "reasoning" not in models[0]
            assert models[0]["supported_parameters"] == ["max_tokens"]
            assert models[1]["reasoning"] == {
                "supported_efforts": ["medium", "none"],
                "default_effort": "medium",
                "default_enabled": True,
                "mandatory": False,
            }
            assert models[1]["supported_parameters"] == ["max_tokens", "reasoning_effort"]

            async def statuses():
                return [m["status"]["value"] for m in (await client.get("/v1/models")).json()["data"]]

            assert await statuses() == ["unloaded", "unloaded"]
            assert (await client.get("/v1/status")).json() == {"status": "idle"}
            unknown = await client.post("/v1/responses", json={"model": "b", "input": "x", "reasoning": {"effort": "high"}})
            assert unknown.status_code == 400 and "none, medium" in unknown.json()["error"]["message"]
            assert router.child is None
            try:
                first = (await client.post("/v1/responses", json={"model": "a", "input": "hello"})).json()
                assert first["model"] == "a"
                child = router.child
                assert await statuses() == ["loaded", "unloaded"]
                switch = asyncio.create_task(client.post("/v1/chat/completions", json={"model": "b", "messages": []}))
                seen = []
                while not switch.done():
                    seen.append(await statuses())
                    await asyncio.sleep(0.01)
                assert ["unloaded", "loading"] in seen
                assert await statuses() == ["unloaded", "loaded"]
                chat = await switch
                assert chat.json()["model"] == "b"
                kwargs = {"enable_thinking": True, "reasoning_effort": "medium"}
                assert json.loads(chat.json()["choices"][0]["message"]["content"]) == [0, kwargs]
                off = await client.post("/v1/responses", json={"model": "b", "input": "x", "reasoning": {"effort": "none"}})
                assert off.json()["reasoning"] == {"effort": "none"}
                assert json.loads(off.json()["output"][-1]["content"][0]["text"]) == [1, {"enable_thinking": False}]
                assert child is not None and child.returncode is not None
                assert (await client.get("/props")).json()["bridge"]["tool_media"] == "tool_message"
                async with router.acquire("b"):
                    with pytest.raises(APIError, match="active"):
                        async with router.acquire("a"):
                            pytest.fail("switched during active lease")
                resumed = await client.post("/v1/responses", json={"previous_response_id": first["id"], "input": "again"})
                assert resumed.json()["model"] == "a"
                assert json.loads(resumed.json()["output"][-1]["content"][0]["text"]) == [3, None]
            finally:
                await router.stop()
            with socket.socket() as occupied:
                occupied.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                occupied.bind(("127.0.0.1", port))
                occupied.listen()
                failed = await client.post("/v1/responses", json={"model": "a", "input": "x"})
                assert failed.status_code == 503
                assert router.child is None

    asyncio.run(exercise())
