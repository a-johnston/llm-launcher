"""Exercise real POSIX exec through a user-defined backend, without inference."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("mode", ["local", "env", "override", "flag"])
def test_native_process_replacement(tmp_path: Path, mode: str) -> None:
    folder = tmp_path / "working dir"
    folder.mkdir()
    model = "a model;not a shell.gguf"
    (folder / model).touch()
    engine = folder / "fake engine"
    engine.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "print(json.dumps({'pid': os.getpid(), 'cwd': os.getcwd(), 'args': sys.argv[1:], "
        "'key': os.getenv('TEST_SERVER_KEY'), 'setting': os.getenv('TEST_BACKEND_SETTING')}))\n"
        "sys.exit(37)\n"
    )
    engine.chmod(0o755)
    manifest = tmp_path / "presets.yaml"
    manifest.write_text(f"""\
backends:
  demo:
    cwd: working dir
    argv: [./fake engine, serve, $model]
    env: {{TEST_BACKEND_SETTING: default}}
    requires: [$model]
    network:
      host-flag: --bind
      default-host: 0.0.0.0
      port-flag: --port
      port: 8765
      api-key-env: TEST_SERVER_KEY
      {"api-key-flag: --secret" if mode == "flag" else ""}
presets:
  test:
    backend: demo
    extra-args: [--capacity, '512']
    values: {{model: {model}}}
    env: {{TEST_BACKEND_SETTING: preset setting}}
""")
    flags = ["--local"] if mode == "local" else ["--api-key", "override-secret"] if mode == "override" else []
    args = [sys.executable, "-m", "llm_launcher", "--config", str(manifest), "test", *flags]
    with subprocess.Popen(
        args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=os.environ | {"TEST_SERVER_KEY": "env-secret"}
    ) as process:
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == 37, stderr
        *preview, payload = stdout.splitlines()
        assert "env-secret" not in "\n".join(preview) and "override-secret" not in "\n".join(preview)
        result = json.loads(payload)
        expected_args = [
            "serve",
            model,
            "--capacity",
            "512",
            "--port",
            "8765",
            "--bind",
            "127.0.0.1" if mode == "local" else "0.0.0.0",
        ]
        if mode == "flag":
            expected_args.extend(["--secret", "env-secret"])
        assert result == {
            "pid": process.pid,
            "cwd": str(folder),
            "args": expected_args,
            "key": {"env": "env-secret", "override": "override-secret"}.get(mode),
            "setting": "preset setting",
        }
