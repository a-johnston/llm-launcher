import json
import shlex
from pathlib import Path
from unittest.mock import Mock

import pytest

from llm_launcher import cli
from llm_launcher.config import LauncherError, configurations


def test_builtin_presets_preview_native_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("BASALT_BIN", "/elsewhere/basalt")
    monkeypatch.setenv("BASALT_PYTHON", "/elsewhere/python")
    for key in ("BASALT_API_KEY", "LLAMA_API_KEY", "NINFER_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    assert cli.main(["--list"]) == 0
    listed = capsys.readouterr().out
    for name in ("coder", "exl3-166", "gyro-coder", "gyro-coder-l", "gyro-s", "swift-e3d6s", "inkling2-292", "inkling2-226",
                 "inkling2-nvfp4", "ai3-128k", "ninfer-128k"):
        assert f"{name} :: " in listed

    assert cli.main(["coder", "--dry-run", "--cors-origin", "http://a", "--cors-origin", "https://b"]) == 0
    assert shlex.split(capsys.readouterr().out)[3:] == [
        "env",
        "-u",
        "BASALT_API_KEY",
        "/elsewhere/basalt",
        "serve",
        "--config",
        "basalt-coder-128k.json",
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
    assert (
        cli.main(["ai3-128k", "--dry-run", "--api-key", "test-secret", "--cors-origin", "http://a", "--cors-origin", "https://b"])
        == 0
    )
    preview = capsys.readouterr().out
    words = shlex.split(preview)
    assert "test-secret" not in preview and "LLAMA_API_KEY=<redacted>" in words
    assert "--api-key" not in words
    for flag, value in {
        "-c": "131072",
        "-ctk": "turbo6",
        "-ctv": "turbo6",
        "--alias": "swift-ai3",
        "--cors-origins": "http://a,https://b",
        "--port": "8080",
    }.items():
        assert words[words.index(flag) + 1] == value
    assert cli.main(["ninfer-128k", "--dry-run", "--local"]) == 0
    words = shlex.split(capsys.readouterr().out)
    assert "--vision" in words and "--cors" in words and "--api-key" not in words
    assert words[words.index("--host") + 1] == "127.0.0.1"
    assert words[words.index("--port") + 1] == "8091"


def test_basalt_checks_native_manifest_assets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    cfg = next(item for item in configurations() if item.id == "coder")
    path = cfg.cwd / "basalt-coder-128k.json"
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


def test_lan_key_required_and_missing_assets_reported_before_exec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("LLAMA_API_KEY", raising=False)
    (tmp_path / "code/llamAmpere").mkdir(parents=True)
    execute = Mock()
    monkeypatch.setattr(cli.os, "execve", execute)
    assert cli.main(["ai3-128k"]) == 1
    assert "LLAMA_API_KEY" in capsys.readouterr().err
    assert cli.main(["ai3-128k", "--local"]) == 1
    assert "Files missing for ai3-128k" in capsys.readouterr().err
    execute.assert_not_called()


def test_user_manifest_replaces_a_preset_and_uses_native_args(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    folder = tmp_path / "llm-launcher"
    folder.mkdir()
    (folder / "presets.toml").write_text("""
[backends.demo]
argv = ["fake-serve", "--path", "$model"]
cwd = "models dir"
[presets.ai3-128k]
backend = "demo"
title = "Replacement"
values.model = "test;literal.gguf"
args = ["--port", "9999"]
requires = ["$model"]
""")
    assert cli.main(["ai3-128k", "--dry-run"]) == 0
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
    assert cli.main(["ai3-128k", "--local"]) == 1
    assert "native arguments" in capsys.readouterr().err


def test_builtin_catalog_metadata(tmp_path):
    overlay = tmp_path / "empty.toml"
    overlay.touch()
    # Inkling 2 Mini: its own context and modalities per pack (images on the official pack only), and its template's effort
    # names (default high)
    inkling = {"inkling2-292": (131072, ("text",)), "inkling2-226": (131072, ("text",)),
               "inkling2-nvfp4": (131072, ("text", "image"))}
    for config in configurations(overlay):
        if config.id in inkling:
            assert config.backend == "basalt", config.id
            assert config.context_length == inkling[config.id][0], config.id
            assert config.input_modalities == inkling[config.id][1], config.id
            assert config.reasoning is not None and config.reasoning.default == "high", config.id
            assert config.reasoning.levels == {e: {"reasoning_effort": e} for e in ("none", "low", "medium", "high", "xhigh")}, config.id
            continue
        assert config.context_length == 131072, config.id
        assert config.input_modalities == (("text",) if config.backend == "llamampere" else ("text", "image", "video")), config.id
        if config.backend != "basalt":
            flag = "-c" if config.backend == "llamampere" else "--max-context"
            assert config.argv[config.argv.index(flag) + 1] == str(config.context_length)
        # Every other included model has the Qwen3.8 template's thinking switch and low/medium/xhigh efforts.
        assert config.reasoning is not None, config.id
        assert config.reasoning.default == "medium", config.id
        assert list(config.reasoning.levels) == ["none", "low", "medium", "xhigh"], config.id
        for effort, native in config.reasoning.levels.items():
            if config.backend == "llamampere":
                switch = {"enable_thinking": effort != "none"} | ({"reasoning_effort": effort} if effort != "none" else {})
                assert native == {"chat_template_kwargs": switch}, config.id
            else:
                assert native == {"reasoning_effort": effort}, config.id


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
    overlay = tmp_path / "bad.toml"
    overlay.write_text(f'[presets.custom]\nbackend = "llamampere"\n{field}\n')
    with pytest.raises(LauncherError, match=f"Invalid preset 'custom': {field.split()[0]}"):
        configurations(overlay)


def test_reasoning_levels_in_canonical_order(tmp_path):
    overlay = tmp_path / "custom.toml"
    overlay.write_text(
        '[presets.custom]\nbackend = "llamampere"\n'
        '[presets.custom.reasoning]\ndefault = "low"\n'
        'levels.high = { reasoning_budget = 8192 }\nlevels.low = "brief"\n'
    )
    config = next(c for c in configurations(overlay) if c.id == "custom")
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
        cli.main(["coder", "ai3-128k", "--dry-run"])
    assert exc.value.code == 2
    assert "multiple presets require --bridge" in capsys.readouterr().err


def test_menu_selects_after_invalid_input(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    inputs = iter(("999", "1"))
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    assert cli.main(["--dry-run", "--local"]) == 0
    out = capsys.readouterr().out
    assert "Choose a number" in out and "--alias swift-ai3" in out
