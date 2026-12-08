import shlex
from pathlib import Path
from unittest.mock import Mock

import pytest

from llm_launcher import cli
from llm_launcher.config import LauncherError, configurations

EXAMPLE = Path(__file__).parents[1] / "examples/presets.yaml"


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
    (folder / "presets.yaml").symlink_to(EXAMPLE)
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
        str(example / "models/basalt"),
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


def test_generate_api_key_mints_a_key_for_the_backend(example: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    cfg = next(item for item in configurations() if item.id == "llama-model")
    cfg.cwd.mkdir(parents=True)
    engine = cfg.cwd / "fake-llama-server"
    engine.touch(mode=0o755)
    monkeypatch.setenv("LLAMA_SERVER_BIN", str(engine))
    execute = Mock()
    monkeypatch.setattr(cli.os, "chdir", Mock())
    monkeypatch.setattr(cli.os, "execve", execute)
    # A key is disclosed only for a command that will launch.
    assert cli.main(["llama-model", "--generate-api-key", "--host", "0.0.0.0"]) == 1
    assert "sk-" not in capsys.readouterr().out
    (cfg.cwd / "my-model.gguf").touch()
    # The generated key satisfies the key a network bind needs, and reaches the backend.
    assert cli.main(["llama-model", "--generate-api-key", "--host", "0.0.0.0"]) == 0
    lines = capsys.readouterr().out.splitlines()
    key = lines[0].split(": ", 1)[1]
    assert lines[0] == f"Backend API key for this run: {key}" and key.startswith("sk-")
    assert execute.call_args.args[2]["LLAMA_API_KEY"] == key
    assert key not in "\n".join(lines[1:])  # the launch banner's preview stays redacted
    # A dry run discloses nothing either, so its output stays safe to share.
    assert cli.main(["llama-model", "--generate-api-key", "--host", "0.0.0.0", "--dry-run"]) == 0
    assert "sk-" not in capsys.readouterr().out
    # Naming a key and asking for one at once is a mistake in either mode, never a silent choice.
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["llama-model", "--api-key", "secret", "--generate-api-key"])
    assert exit_info.value.code == 2
    assert "--api-key cannot be combined with --generate-api-key" in capsys.readouterr().err


@pytest.mark.parametrize("run_config", [None, "not JSON"])
def test_basalt_leaves_native_checks_to_backend(example: Path, monkeypatch: pytest.MonkeyPatch, run_config: str | None) -> None:
    cfg = next(item for item in configurations() if item.id == "basalt-model")
    assert cfg.bridge_port == 8091
    cfg.cwd.mkdir(parents=True)
    engine = cfg.cwd / "fake-basalt"
    engine.touch(mode=0o755)
    monkeypatch.setenv("BASALT_BIN", str(engine))
    monkeypatch.setenv("BASALT_PYTHON", "./missing-python")
    if run_config is not None:
        (cfg.cwd / "basalt-my-model-128k.json").write_text(run_config)

    execute = Mock()
    monkeypatch.setattr(cli.os, "chdir", Mock())
    monkeypatch.setattr(cli.os, "execve", execute)
    assert cli.main(["basalt-model", "--local"]) == 0
    execute.assert_called_once()
    assert execute.call_args.args[1] == [
        str(engine),
        "serve",
        "--config",
        "basalt-my-model-128k.json",
        "--python",
        "./missing-python",
        "--host",
        "127.0.0.1",
    ]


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
    assert str(tmp_path / "llm-launcher/presets.yaml") in error and "examples/presets.yaml" in error


def test_user_manifest_uses_native_args(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    folder = tmp_path / "llm-launcher"
    folder.mkdir()
    (folder / "presets.yml").write_text("""
backends:
  demo:
    argv: [fake-serve, --path, $model]
    cwd: models dir
presets:
  custom:
    backend: demo
    title: Custom
    values: {model: test;literal.gguf}
    extra-args: [--port, '9999']
    requires: [$model]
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
        "context-length: true",
        "context-length: -1",
        "input-modalities: text",
        "input-modalities: [image, image]",
        "input-modalities: [images]",
        "reasoning: medium",
        "reasoning: {default: low, levels: [low], budget: 1}",
        "reasoning: {default: low, levels: []}",
        "reasoning: {default: max, levels: [low, max]}",
        "reasoning: {default: low, levels: [low, low]}",
        "reasoning: {levels: [low]}",
        "reasoning: {default: low, levels: {low: 1}}",
    ],
)
def test_invalid_catalog_metadata(tmp_path, field):
    manifest = tmp_path / "bad.yaml"
    manifest.write_text(f"backends:\n  demo: {{argv: [serve]}}\npresets:\n  custom:\n    backend: demo\n    {field}\n")
    with pytest.raises(LauncherError, match=f"Invalid preset 'custom': {field.split(':')[0]}"):
        configurations(manifest)


def test_reasoning_levels_in_canonical_order(tmp_path):
    manifest = tmp_path / "custom.yaml"
    manifest.write_text("""\
backends:
  demo: {argv: [serve]}
presets:
  custom:
    backend: demo
    reasoning:
      default: low
      levels:
        high: {reasoning_budget: 8192}
        low: brief
""")
    config = next(c for c in configurations(manifest) if c.id == "custom")
    assert config.reasoning is not None
    assert config.reasoning.levels == {"low": {"reasoning_effort": "brief"}, "high": {"reasoning_budget": 8192}}
    assert list(config.reasoning.levels) == ["low", "high"]


def test_invalid_manifest_is_actionable(tmp_path: Path, capsys) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("presets:\n  bad: {backend: does-not-exist}\n")
    assert cli.main(["--config", str(path), "--list"]) == 1
    assert "Invalid preset 'bad'" in capsys.readouterr().err


def test_legacy_toml_and_default_file_priority(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("DEMO_BIN", "overridden")
    folder = tmp_path / "llm-launcher"
    folder.mkdir()
    legacy = folder / "presets.toml"
    legacy.write_text("""\
[backends.demo]
argv = ["$DEMO_BIN", "--port", "8181"]
paths.DEMO_BIN = "fake-serve"
bridge-port = 8080
network.host-flag = "--host"
[presets.old]
backend = "demo"
bridge-port = 8181
args = ["--test"]
""")
    (old,) = configurations()
    assert old.bridge_port == 8181
    assert cli.main([old.id, "--local", "--dry-run"]) == 0
    assert shlex.split(capsys.readouterr().out)[3:] == ["overridden", "--port", "8181", "--test", "--host", "127.0.0.1"]

    yml = folder / "presets.yml"
    yml.write_text("backends: {demo: {argv: [serve]}}\npresets: {new: {backend: demo}}\n")
    assert configurations()[0].id == "new"
    assert configurations(legacy) == (old,)

    yaml = folder / "presets.yaml"
    yaml.write_text("presets: {}\npresets: {}\n")
    with pytest.raises(LauncherError, match="duplicate key"):
        configurations()


@pytest.mark.parametrize(
    ("network", "extra_args", "message"),
    [
        ("host-flag: --host, port-flag: --port", "[]", "network.port-flag requires"),
        ("host-flag: --host, port: true", "[]", "network.port must be an integer"),
        ("host-flag: --host, port: 65536", "[]", "network.port must be an integer"),
        ("host-flag: --host, port-flag: --port, port: 8080", "[--port=8000]", "leave --port out"),
        ("host-flag: --host", "[--port, 8000]", "extra-args must be a list of strings"),
    ],
)
def test_invalid_network_or_args(tmp_path, network, extra_args, message):
    manifest = tmp_path / "bad.yaml"
    manifest.write_text(f"""\
backends:
  demo:
    argv: [serve]
    network: {{{network}}}
presets:
  custom:
    backend: demo
    extra-args: {extra_args}
""")
    with pytest.raises(LauncherError, match=message):
        configurations(manifest)


def test_native_launch_rejects_multiple_presets(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["a", "b", "--dry-run"])
    assert exc.value.code == 2
    assert "multiple presets require --bridge" in capsys.readouterr().err


@pytest.mark.parametrize("selector", ["llama-*", "llama-?ode[l]"])
def test_native_launch_accepts_glob_with_one_match(example: Path, capsys, selector):
    assert cli.main([selector, "--dry-run"]) == 0
    assert "my-model.gguf" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("selector", "message"),
    [
        ("missing-*", "No presets match glob 'missing-*'"),
        ("*-model", "matches multiple presets: basalt-model, llama-model, ninfer-model"),
    ],
)
def test_native_launch_rejects_glob_without_unique_match(example: Path, capsys, selector, message):
    with pytest.raises(SystemExit) as exc:
        cli.main([selector, "--dry-run"])
    assert exc.value.code == 2
    assert message in capsys.readouterr().err


def test_menu_selects_after_invalid_input(example: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    inputs = iter(("999", "1"))
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    assert cli.main(["--dry-run", "--local"]) == 0
    out = capsys.readouterr().out
    assert "Choose a number" in out and "--config basalt-my-model-128k.json" in out
