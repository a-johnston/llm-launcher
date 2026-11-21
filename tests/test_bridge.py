import asyncio
import socket
import sys
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

pytest.importorskip("chat_bridge.routing", reason="requires the bridge extra")

import httpx
from chat_bridge import create_app
from chat_bridge.errors import APIError

from llm_launcher import bridge, cli
from llm_launcher.bridge import LauncherRouter
from llm_launcher.config import LaunchConfig, Network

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
            "message": {"role": "assistant", "content": str(len(body["messages"]))}}]})
HTTPServer(("127.0.0.1", int(sys.argv[1])), Server).serve_forever()
"""


@pytest.mark.parametrize(("options", "port"), [([], 8090), (["--port", "9000"], 9000)])
def test_bridge_flag(monkeypatch, tmp_path, options, port):
    overlay = tmp_path / "presets.toml"
    overlay.touch()
    serve = AsyncMock()
    monkeypatch.setattr(bridge, "serve", serve)
    assert cli.main(["--bridge", "--config", str(overlay), *options]) == 0
    serve.assert_awaited_once_with(cli.configurations(overlay), port=port)


def test_switch_resume_and_busy_port(tmp_path):
    script = tmp_path / "backend.py"
    script.write_text(SERVER)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    a = LaunchConfig(
        "a", "test", "A", tmp_path, (sys.executable, str(script), str(port)), network=Network("--host"), bridge_port=port
    )
    router = LauncherRouter(
        [a, replace(a, id="b", bridge_handler="basalt", context_length=32768, input_modalities=("text", "image"))]
    )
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
            assert (await client.get("/v1/status")).json() == {"status": "idle"}
            assert router.child is None
            try:
                first = (await client.post("/v1/responses", json={"model": "a", "input": "hello"})).json()
                assert first["model"] == "a"
                child = router.child
                chat = await client.post("/v1/chat/completions", json={"model": "b", "messages": []})
                assert chat.json()["model"] == "b"
                assert child is not None and child.returncode is not None
                assert (await client.get("/props")).json()["bridge"]["tool_media"] == "tool_message"
                async with router.acquire("b"):
                    with pytest.raises(APIError, match="active"):
                        async with router.acquire("a"):
                            pytest.fail("switched during active lease")
                resumed = await client.post("/v1/responses", json={"previous_response_id": first["id"], "input": "again"})
                assert resumed.json()["model"] == "a"
                assert resumed.json()["output"][-1]["content"][0]["text"] == "3"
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
