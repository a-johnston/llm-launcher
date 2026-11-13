"""Exercise real POSIX exec using a tiny fake engine, without starting inference."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(os.name != "posix", reason="launcher uses POSIX process replacement")
def test_engine_inherits_pid_cwd_arguments_and_exit_status(tmp_path: Path) -> None:
    engine = tmp_path / "fake engine"
    engine.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "print(json.dumps({'pid': os.getpid(), 'cwd': os.getcwd(), 'args': sys.argv[1:]}))\n"
        "sys.exit(37)\n"
    )
    engine.chmod(0o755)
    models = tmp_path / "models dir"
    models.mkdir()
    config = models / "a config;not a shell.json"
    config.write_text(json.dumps({"server": {}, "engine": {}}))
    script = (
        "from pathlib import Path\n"
        "from basalt_launcher import cli\n"
        "from basalt_launcher.config import LaunchConfig\n"
        f"cli.resolve_executable = lambda: {str(engine)!r}\n"
        "cli.resolve_python = lambda: '/py/python'\n"
        f"cli.launch(LaunchConfig('test', 'Fake', '', Path({str(config)!r})), ['--host', '0.0.0.0', '--api-key', '1 2'])\n"
        "raise AssertionError('exec returned')\n"
    )
    with subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == 37, stderr
        result = json.loads(stdout.splitlines()[-1])
        assert result == {
            "pid": process.pid,
            "cwd": str(models),
            "args": ["serve", "--config", str(config), "--python", "/py/python", "--host", "0.0.0.0", "--api-key", "1 2"],
        }
