import json
import shlex
from pathlib import Path
from unittest.mock import Mock

import pytest

from llm_launcher import cli
from llm_launcher.config import LauncherError, configurations

EXAMPLE = Path(__file__).parents[1] / "examples/presets.toml"


@pytest.fixture
def example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temporary home whose presets file links to the example, with no path overrides or keys in the environment."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    for key in (
        "BASALT_BIN",
        "BASALT_PYTHON",
        "LLAMA_SERVER_BIN",
        "NINFER_BIN",
        "BASALT_API_KEY",
        "LLAMA_API_KEY",
        "NINFER_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    folder = tmp_path / ".config/llm-launcher"
    folder.mkdir(parents=True)
    (folder / "presets.toml").symlink_to(EXAMPLE)
    return tmp_path


def test_example_presets_preview_native_commands(example: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setenv("BASALT_BIN", "/elsewhere/basalt")
    monkeypatch.setenv("BASALT_PYTHON", "/elsewhere/python")
    assert cli.main(["--list"]) == 0
    listed = capsys.readouterr().out
    for name in ("basalt-model", "llama-model", "ninfer-model"):
        assert f"{name} :: " in listed

    assert (
        cli.main(["basalt-model", "--dry-run", "--host", "0.0.0.0", "--cors-origin", "http://a", "--cors-origin", "https://b"])
        == 0
    )
    assert shlex.split(capsys.readouterr().out) == [
        "cd",
        str(example / ".local/share/basalt/models"),
        "&&",
        "env",
        "-u",
        "BASALT_API_KEY",
        "/elsewhere/basalt",
        "serve",
        "--config",
        "basalt-my-model-128k.json",
        "--python",
        "/elsewhere/python",
        "--host",
        "0.0.0.0",
        "--api-key",
        "<redacted>",
        "--cors-origin",
        "http://a",
        "--cors-origin",
        "https://b",
    ]
    args = ["--host", "0.0.0.0", "--api-key", "test-secret", "--cors-origin", "http://a", "--cors-origin", "https://b"]
    assert cli.main(["llama-model", "--dry-run", *args]) == 0
    preview = capsys.readouterr().out
    words = shlex.split(preview)
    assert "test-secret" not in preview and "LLAMA_API_KEY=<redacted>" in words
    assert "--api-key" not in words
    for flag, value in {"-c": "32768", "--port": "8080", "--host": "0.0.0.0", "--cors-origins": "http://a,https://b"}.items():
        assert words[words.index(flag) + 1] == value
    # The example's backends bind to loopback unless told otherwise, so they need no key.
    assert cli.main(["llama-model", "--dry-run"]) == 0
    words = shlex.split(capsys.readouterr().out)
    assert words[words.index("--host") + 1] == "127.0.0.1"
    assert not any(word.startswith("LLAMA_API_KEY=") for word in words)
    assert cli.main(["ninfer-model", "--dry-run", "--local"]) == 0
    words = shlex.split(capsys.readouterr().out)
    assert "--vision" in words and "--cors" in words and "--api-key" not in words
    assert words[words.index("--host") + 1] == "127.0.0.1"
    assert words[words.index("--port") + 1] == "8091"


def test_basalt_checks_native_manifest_assets(example: Path) -> None:
    cfg = next(item for item in configurations() if item.id == "basalt-model")
    path = cfg.cwd / "basalt-my-model-128k.json"
    cfg.cwd.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "models": [{"model": "a;literal.basalt"}, {"model": "b.basalt", "expert-profile": "b.prof"}],
                "engine": {"expert-profile": "shared.prof"},
            }
        )
    )
    (cfg.cwd / "b.basalt").touch()
    assert cfg.missing_files() == tuple(cfg.cwd / name for name in ("a;literal.basalt", "b.prof", "shared.prof"))


def test_lan_key_required_and_missing_assets_reported_before_exec(example: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    (example / "models").mkdir()
    execute = Mock()
    monkeypatch.setattr(cli.os, "execve", execute)
    assert cli.main(["llama-model", "--host", "0.0.0.0"]) == 1
    assert "LLAMA_API_KEY" in capsys.readouterr().err
    assert cli.main(["llama-model", "--local"]) == 1
    assert "Files missing for llama-model" in capsys.readouterr().err
    execute.assert_not_called()


def test_missing_presets_file_points_to_the_example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert cli.main(["--list"]) == 1
    error = capsys.readouterr().err
    assert str(tmp_path / "llm-launcher/presets.toml") in error and "examples/presets.toml" in error


def test_user_manifest_uses_native_args(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    folder = tmp_path / "llm-launcher"
    folder.mkdir()
    (folder / "presets.toml").write_text("""
[backends.demo]
argv = ["fake-serve", "--path", "$model"]
cwd = "models dir"
[presets.custom]
backend = "demo"
title = "Custom"
values.model = "test;literal.gguf"
args = ["--port", "9999"]
requires = ["$model"]
""")
    assert cli.main(["custom", "--dry-run"]) == 0
    assert shlex.split(capsys.readouterr().out) == [
        "cd",
        str(folder / "models dir"),
        "&&",
        "fake-serve",
        "--path",
        "test;literal.gguf",
        "--port",
        "9999",
    ]
    assert cli.main(["custom", "--local"]) == 1
    assert "native arguments" in capsys.readouterr().err


@pytest.mark.parametrize(
    "field",
    [
        "context-length = true",
        "context-length = -1",
        'input-modalities = "text"',
        'input-modalities = ["image", "image"]',
        'input-modalities = ["images"]',
        'reasoning = "medium"',
        'reasoning = { default = "low", levels = ["low"], budget = 1 }',
        'reasoning = { default = "low", levels = [] }',
        'reasoning = { default = "max", levels = ["low", "max"] }',
        'reasoning = { default = "low", levels = ["low", "low"] }',
        'reasoning = { levels = ["low"] }',
        'reasoning = { default = "low", levels = { low = 1 } }',
    ],
)
def test_invalid_catalog_metadata(tmp_path, field):
    manifest = tmp_path / "bad.toml"
    manifest.write_text(f'[backends.demo]\nargv = ["serve"]\n[presets.custom]\nbackend = "demo"\n{field}\n')
    with pytest.raises(LauncherError, match=f"Invalid preset 'custom': {field.split()[0]}"):
        configurations(manifest)


def test_reasoning_levels_in_canonical_order(tmp_path):
    manifest = tmp_path / "custom.toml"
    manifest.write_text(
        '[backends.demo]\nargv = ["serve"]\n[presets.custom]\nbackend = "demo"\n'
        '[presets.custom.reasoning]\ndefault = "low"\n'
        'levels.high = { reasoning_budget = 8192 }\nlevels.low = "brief"\n'
    )
    config = next(c for c in configurations(manifest) if c.id == "custom")
    assert config.reasoning is not None
    assert config.reasoning.levels == {"low": {"reasoning_effort": "brief"}, "high": {"reasoning_budget": 8192}}
    assert list(config.reasoning.levels) == ["low", "high"]


def test_invalid_manifest_is_actionable(tmp_path: Path, capsys) -> None:
    path = tmp_path / "bad.toml"
    path.write_text('[presets.bad]\nbackend = "does-not-exist"\n')
    assert cli.main(["--config", str(path), "--list"]) == 1
    assert "Invalid preset 'bad'" in capsys.readouterr().err


def test_native_launch_rejects_multiple_presets(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["a", "b", "--dry-run"])
    assert exc.value.code == 2
    assert "multiple presets require --bridge" in capsys.readouterr().err


def test_menu_selects_after_invalid_input(example: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    inputs = iter(("999", "1"))
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    assert cli.main(["--dry-run", "--local"]) == 0
    out = capsys.readouterr().out
    assert "Choose a number" in out and "--config basalt-my-model-128k.json" in out
