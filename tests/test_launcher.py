import json
import shlex
from pathlib import Path
from unittest.mock import Mock

import pytest

from basalt_launcher import cli
from basalt_launcher.config import PRESETS, LaunchConfig, configurations

KEY = "test-key"
NETWORK = ["--host", "0.0.0.0", "--api-key", KEY]


def write_config(folder: Path, model: str = "pack dir/model;literal.basalt", profile: str | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    engine = {"prefill": "auto"} | ({"expert-profile": profile} if profile else {})
    path = folder / "run config.json"
    data = {"version": 2, "models": [{"model": model, "kv": "int8"}], "engine": engine, "server": {"port": 8091}}
    path.write_text(json.dumps(data))
    return path


@pytest.fixture
def preset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LaunchConfig:
    config_path = write_config(tmp_path / "models")
    pack = config_path.parent / "pack dir/model;literal.basalt"
    pack.parent.mkdir()
    pack.touch()
    config = LaunchConfig("test", "Test model", "Test preset", config_path)
    monkeypatch.setattr(cli, "configurations", lambda: (config,))
    monkeypatch.setenv("BASALT_API_KEY", KEY)
    return config


def test_presets_use_home_and_name_their_configs(tmp_path: Path) -> None:
    configs = configurations(tmp_path)
    assert [c.id for c in configs] == sorted(p[0] for p in PRESETS)
    assert len({c.id for c in configs}) == len(configs)
    for config in configs:
        assert config.config.is_relative_to(tmp_path / ".local/share/basalt/models")
        command = config.command("/e/basalt", "/e/python")
        assert command == ["/e/basalt", "serve", "--config", str(config.config), "--python", "/e/python"]


def test_required_files_follow_the_config(tmp_path: Path) -> None:
    config = LaunchConfig("t", "T", "", write_config(tmp_path, "m.basalt", "/abs/profile.prof"))
    assert config.required_files() == (config.config, tmp_path / "m.basalt", Path("/abs/profile.prof"))
    assert config.missing_files() == (tmp_path / "m.basalt", Path("/abs/profile.prof"))
    broken = LaunchConfig("b", "B", "", tmp_path / "missing.json")
    assert broken.missing_files() == (tmp_path / "missing.json",)


def test_required_files_cover_every_model_entry(tmp_path: Path) -> None:
    path = tmp_path / "two.json"
    entries = [{"model": "a.basalt"}, {"model": "b.basalt", "expert-profile": "b.prof"}]
    path.write_text(json.dumps({"version": 2, "models": entries, "engine": {"expert-profile": "/shared.prof"}}))
    config = LaunchConfig("t", "T", "", path)
    assert config.required_files() == (
        path,
        tmp_path / "a.basalt",
        tmp_path / "b.basalt",
        tmp_path / "b.prof",
        Path("/shared.prof"),
    )


def test_list_does_not_launch(preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    execute = Mock()
    monkeypatch.setattr(cli.os, "execv", execute)
    assert cli.main(["--list"]) == 0
    out = capsys.readouterr().out
    assert preset.id in out and "files missing" not in out
    execute.assert_not_called()


def test_list_layout_and_highlighted_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    configs = (
        LaunchConfig("first", "First 128K", "14.9 GiB, 140-160 tok/s", tmp_path / "missing.json", note="Watch it"),
        LaunchConfig("second", "Second 128K", "22.6 GiB, 100-150 tok/s", tmp_path / "missing.json"),
    )
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    cli.print_configurations(configs)
    assert capsys.readouterr().out.splitlines() == [
        "1: first :: First 128K [files missing]",
        "   14.9 GiB, 140-160 tok/s",
        "   Note: Watch it",
        "2: second :: Second 128K [files missing]",
        "   22.6 GiB, 100-150 tok/s",
    ]
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)
    cli.print_configurations(configs[:1])
    assert capsys.readouterr().out.startswith("1: \033[1;36mfirst\033[0m :: First 128K")
    monkeypatch.setenv("NO_COLOR", "1")
    cli.print_configurations(configs[:1])
    assert capsys.readouterr().out.startswith("1: first :: ")


def test_dry_run_needs_neither_files_nor_engine(
    preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    preset.config.unlink()
    monkeypatch.setattr(cli, "resolve_executable", Mock(side_effect=AssertionError("dry-run must not resolve")))
    monkeypatch.setenv("BASALT_BIN", "/x/basalt")
    monkeypatch.setenv("BASALT_PYTHON", "/x/python")
    assert cli.main([preset.id, "--dry-run"]) == 0
    words = shlex.split(capsys.readouterr().out.strip())
    assert words[:3] == ["cd", str(preset.config.parent), "&&"]
    assert words[3:] == preset.command("/x/basalt", "/x/python", NETWORK)


def test_launch_chdirs_and_executes_literal_argv(preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "resolve_executable", lambda: "/some directory/basalt")
    monkeypatch.setattr(cli, "resolve_python", lambda: "/py/python")
    chdir, execute = Mock(), Mock()
    monkeypatch.setattr(cli.os, "chdir", chdir)
    monkeypatch.setattr(cli.os, "execv", execute)
    assert cli.main([preset.id]) == 0
    chdir.assert_called_once_with(preset.config.parent)
    execute.assert_called_once_with("/some directory/basalt", preset.command("/some directory/basalt", "/py/python", NETWORK))


def test_missing_pack_is_actionable_and_does_not_exec(
    preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (preset.config.parent / "pack dir/model;literal.basalt").unlink()
    execute = Mock()
    monkeypatch.setattr(cli.os, "execv", execute)
    assert cli.main([preset.id]) == 1
    assert "Files missing" in capsys.readouterr().err
    execute.assert_not_called()


def test_exec_failure_is_reported(
    preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "resolve_executable", lambda: "/bin/basalt")
    monkeypatch.setattr(cli, "resolve_python", lambda: "/bin/python")
    monkeypatch.setattr(cli.os, "chdir", Mock())
    monkeypatch.setattr(cli.os, "execv", Mock(side_effect=PermissionError("not executable")))
    assert cli.main([preset.id]) == 1
    assert "not executable" in capsys.readouterr().err


def test_env_overrides_and_missing_binary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    binary = tmp_path / "basalt"
    binary.touch(mode=0o755)
    monkeypatch.setenv("BASALT_BIN", str(binary))
    assert cli.resolve_executable() == str(binary)
    binary.chmod(0o644)
    with pytest.raises(cli.LauncherError, match="Set BASALT_BIN"):
        cli.resolve_executable()
    monkeypatch.setenv("BASALT_PYTHON", str(tmp_path / "nope"))
    with pytest.raises(cli.LauncherError, match="Set BASALT_PYTHON"):
        cli.resolve_python()


def test_menu_retries_then_selects(preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    answers = iter(["invalid", "-1", "0", "2", "1"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert cli.select_configuration((preset,)) is preset


@pytest.mark.parametrize("answer", ["", "q", "QUIT"])
def test_menu_cancel(preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: answer)
    assert cli.main([]) == 0


@pytest.mark.parametrize("exception, code", [(EOFError, 0), (KeyboardInterrupt, 130)])
def test_menu_interrupted(
    preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch, exception: type[BaseException], code: int
) -> None:
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", Mock(side_effect=exception))
    assert cli.main([]) == code


def test_noninteractive_requires_preset(
    preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: False)
    assert cli.main([]) == 1
    assert "pass a preset ID" in capsys.readouterr().err


def test_unknown_preset_is_rejected(preset: LaunchConfig) -> None:
    with pytest.raises(SystemExit) as error:
        cli.main(["unknown"])
    assert error.value.code == 2


def test_serve_args_default_to_the_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BASALT_API_KEY", raising=False)
    for empty in (None, ""):
        with pytest.raises(cli.LauncherError, match="needs an API key"):
            cli.serve_args(None, empty, False)
    monkeypatch.setenv("BASALT_API_KEY", "from-env")
    assert cli.serve_args(None, None, False) == ["--host", "0.0.0.0", "--api-key", "from-env"]
    assert cli.serve_args("192.168.0.179", "given", False) == ["--host", "192.168.0.179", "--api-key", "given"]
    assert cli.serve_args(None, None, True) == []
    assert cli.serve_args(None, None, True, ["*"]) == ["--cors-origin", "*"]
    assert cli.serve_args("10.0.0.2", "k", False, ["http://a", "https://b:8443"]) == [
        "--host",
        "10.0.0.2",
        "--api-key",
        "k",
        "--cors-origin",
        "http://a",
        "--cors-origin",
        "https://b:8443",
    ]


@pytest.mark.parametrize(
    "flags, tail",
    [
        ([], NETWORK),
        (["--host", "192.168.0.179"], ["--host", "192.168.0.179", "--api-key", KEY]),
        (["--api-key", "k e y"], ["--host", "0.0.0.0", "--api-key", "k e y"]),
        (["--local"], []),
        (["--cors-origin", "*"], [*NETWORK, "--cors-origin", "*"]),
        (
            ["--cors-origin", "http://a", "--cors-origin", "https://b"],
            [*NETWORK, "--cors-origin", "http://a", "--cors-origin", "https://b"],
        ),
        (["--local", "--cors-origin", "http://localhost:5173"], ["--cors-origin", "http://localhost:5173"]),
    ],
)
def test_dry_run_passes_the_serve_flags(
    preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], flags: list[str], tail: list[str]
) -> None:
    monkeypatch.setenv("BASALT_BIN", "/x/basalt")
    monkeypatch.setenv("BASALT_PYTHON", "/x/python")
    assert cli.main([preset.id, "--dry-run", *flags]) == 0
    words = shlex.split(capsys.readouterr().out.strip())
    assert words[3:] == ["/x/basalt", "serve", "--config", str(preset.config), "--python", "/x/python", *tail]


@pytest.mark.parametrize("flags", [["--local", "--host", "0.0.0.0"], ["--local", "--api-key", "x"]])
def test_local_takes_no_network_flags(preset: LaunchConfig, flags: list[str]) -> None:
    with pytest.raises(SystemExit) as error:
        cli.main([preset.id, *flags])
    assert error.value.code == 2


@pytest.mark.parametrize("flags", [[], ["--dry-run"], ["--api-key", ""], ["--host", "0.0.0.0"]])
def test_network_without_a_key_stops_before_launching(
    preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], flags: list[str]
) -> None:
    monkeypatch.delenv("BASALT_API_KEY")
    execute = Mock()
    monkeypatch.setattr(cli.os, "execv", execute)
    assert cli.main([preset.id, *flags]) == 1
    err = capsys.readouterr().err
    assert "--api-key" in err and "BASALT_API_KEY" in err and "--local" in err
    execute.assert_not_called()


def test_menu_is_not_shown_without_a_key(preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BASALT_API_KEY")
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", Mock(side_effect=AssertionError("menu shown")))
    assert cli.main([]) == 1


def test_list_and_local_need_no_key(preset: LaunchConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BASALT_API_KEY")
    assert cli.main(["--list"]) == 0
    assert cli.main([preset.id, "--local", "--dry-run"]) == 0
