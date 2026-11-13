# basalt-launcher

A tiny personal launcher for Basalt, copied from [rstrata-launcher](../rstrata-launcher). Select a preset from a
numbered menu; the launcher changes to the models directory and replaces its own process with
`basalt serve --config CONFIG --python PYTHON --host 0.0.0.0 --api-key KEY` using `exec`. It does not stay running as a wrapper, so Ctrl-C, signals
and the exit status belong to the server.

Python 3.12+, uv, Linux/POSIX. There are no runtime Python dependencies.

## Install and use (fish)

```fish
cd ~/code/basalt-launcher
uv tool install --editable .
basalt-launcher
```

Without installing: `uv run basalt-launcher`.

Each preset is a Basalt v2 run config (JSON with a `models` entry plus `engine` and `server` sections; Basalt 0.3
refuses the older single-model shape) in `~/.local/share/basalt/models/`. The
port comes from the config (all of these: 8091, OpenAI and Anthropic APIs under `/v1`). Requests must name the model
as `/v1/models` reports it.

## Network

The launcher serves the network by default, because the clients run on other machines (the laptop's pi connects to
`http://192.168.0.179:8091/v1`). It adds `--host 0.0.0.0 --api-key KEY` after the config; Basalt's command line wins
over the config's `127.0.0.1`, and Basalt wants a key whenever it listens beyond this PC (a key cannot be put in a
config file). Clients send it as `Authorization: Bearer KEY`.

There is no default key: without `--local`, the launcher stops before the menu unless `--api-key` or `BASALT_API_KEY`
gives one. A fish universal variable keeps it out of each command line you type: `set -Ux BASALT_API_KEY ...`. (The
server still gets it as `--api-key KEY`, since Basalt takes a key only on its command line, so `ps` shows it.)

| Flag | Effect |
| --- | --- |
| (none) | listen on `0.0.0.0` with the key from `BASALT_API_KEY` (required) |
| `--host ADDR` | listen on `ADDR` instead (for example only the LAN address) |
| `--api-key KEY` | use `KEY` |
| `--local` | this PC only: the config's `127.0.0.1`, no key |
| `--cors-origin ORIGIN` | let web pages from `ORIGIN` call `/v1/*` (repeatable; `'*'` for any page). Passed through as Basalt's own `--cors-origin`, which replaces any `cors-origin` list in the config and works with `--local` too |

Quote `'*'` in fish, which otherwise treats it as a glob.

| ID | Config | Pack |
| --- | --- | --- |
| `coder` | `basalt-coder-128k.json` | GSQ-RCO Coder IQ1_M (wright802's pack) |
| `exl3-166` | `basalt-e166q6k.json` | turboderp EXL3 1.66 bpw, Q6_K dense, 512 experts |
| `gyro-coder` | `basalt-gyro-coder-128k.json` | Gyro-Coder TQ2_0, 256 experts |
| `gyro-coder-l` | `basalt-gyro-coder-l-128k.json` | Gyro-Coder-L v1.2 TQ3_0, 256 experts |
| `gyro-s` | `basalt-gyro-s-128k.json` | Gyro-S TQ1_0, 512 experts |
| `swift-e3d6s` | `basalt-swift-e3d6s-128k.json` | Swift 1.5 coder-256, EXL3 3 bpw experts / 6 bpw dense, session calibration |

What went into each pack, and how it measured, is in the `MODEL_CARD.md` beside it and in
`~/.local/share/basalt/models/README.md`. `--list` (and the menu) shows each preset as `N: ID :: title`, then its
experts' size and decode speed, then a note if it has one. The ID is highlighted on a terminal (`NO_COLOR` turns that
off). It also marks a preset whose config, pack or expert profile is missing. The speed range runs from the slowest
to the fastest of 1K, 4K, 32K and 72K contexts (2026-11-13: each preset's own config, C++ source as context, then
640 tokens of Python with thinking off at temperature 0.7 and end-of-turn banned, mean of 4 runs per depth). Compare
these numbers with each other only, not with the depth bench in the models README.

```fish
basalt-launcher --list
basalt-launcher swift-e3d6s --dry-run
basalt-launcher gyro-coder
basalt-launcher exl3-166 --local
basalt-launcher gyro-coder --cors-origin https://chat.example.com
```

`--dry-run` prints the command, network flags included, without checking files or the engine; it still needs a key
unless `--local`, and prints it. Edit the JSON configs to change engine flags
(context, KV format, VRAM reserve, profile); the launcher passes them through untouched.

## Engine and Python

- **Engine:** `~/code/basalt/bin/basalt`, overridable with `BASALT_BIN`. This is the `exl3` branch build of the fork
  (see `~/.local/share/basalt/models/ENGINE.md`); stock Basalt cannot read the trellis (Gyro) or EXL3 expert formats,
  only the `coder` pack. The binary is whatever was last built in that checkout, whichever branch is checked out now.
- **Python:** `~/code/basalt/.venv/bin/python`, overridable with `BASALT_PYTHON`: the environment with the server
  frontend's dependencies.

The launcher does not build, install or update either.

## Customize

Edit `PRESETS` in **`src/basalt_launcher/config.py`**: an ID, the config's file name, a title, the size and speed
line, and a note (`""` for none). With an editable install, changes apply without reinstalling.

## Development

Same conventions as rstrata-launcher: `src/` layout, hatchling, uv dependency groups, pytest, Ruff, ty, optional prek
hooks.

```fish
uv sync --locked
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check .
```

Tests use a fake engine and mock process replacement; they do not load a model or start a server.
