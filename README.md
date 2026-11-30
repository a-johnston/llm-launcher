# llm-launcher

Pick a local LLM preset and run its native server. The launcher changes to the preset's working directory and uses POSIX `exec`: Ctrl-C, signals, and exit status belong to the server. The default mode has no wrapper, API proxy, or runtime Python dependencies. Use `--bridge` for a persistent endpoint that serves presets on demand. Requires Python 3.12+, uv, and Linux/POSIX.

```sh
cd ~/code/llm-launcher
uv run --locked llm-launcher --list
uv run --locked llm-launcher ai3-128k --dry-run
uv run --locked llm-launcher ai3-128k --local
```

Leave out the preset ID for the numbered menu. To install the new command, use `uv tool install --editable .`. The checkout directory can keep its existing name. If you installed the old `basalt-launcher` tool, `uv tool uninstall basalt-launcher` removes its old entry point; existing Basalt run configs do not move.

## Included presets

| Presets | Native backend and configuration |
| --- | --- |
| `ai3-128k` | llamAmpere RTX 5080 build (branch `rtx5080-tuning`), Swift AI3 GGUF, Turbo6 K/V, MTP-4, `-ub 1024`, 128K and one slot, text only. Port **8080**, served model ID **`swift-ai3`**. |
| `ai3-128k-dflash` | As `ai3-128k`, with the DFlash2 block drafter (`models/dflash2/Qwen3.8-27B-DFlash2-Q2_K_S-MIX.gguf`) in place of MTP: faster on code edits and generation, slower on prose that quotes far context. Same port and model ID. |
| `ninfer-128k` | `ninfer-5080/host.sh` settings: Qwen3.8-27B `.ninfer`, Q4 KV, 128K and one slot, MTP-3, Vision enabled. Port **8091**, model ID **`qwen3.8-27b`**. No key is embedded. |
| `coder`, `exl3-166`, `gyro-coder`, `gyro-coder-l`, `gyro-s`, `swift-e3d6s` | Basalt, unchanged run configs under `~/.local/share/basalt/models/`. Port **8091** with the included machine's configs; use the model ID returned by `/v1/models`. |
| `inkling2-292`, `inkling2-226` | Basalt (`inkling2` branch, its `inkling2x` backend), Inkling 2 Mini SAGE REXL3 packs at 2.92 bpw and 2.26 bpw, 128K, with the official DSpark drafter and prompt lookup, every expert on the card (the token embedding in host memory), fp16 KV, one slot, text only. Port **8091**; use the model ID returned by `/v1/models`. |
| `inkling2-nvfp4` | Basalt (`inkling2` branch, upstream's `inkling2` backend), the official Inkling 2 Mini NVFP4-DQ8 pack (`jesdga/Inkling-2-Mini-Basalt`), 128K, fp8 KV, the DSpark drafter, images (`--vision dynamic`). The least routed experts run on the CPU from RAM: slower decode than the REXL3 packs, much faster prompts and closer to the release. Port **8091**; use the model ID returned by `/v1/models`. |

The list includes each backend and marks missing model/config files. Launcher commands pass native arguments without shell interpretation. Basalt still reads its own JSON; its relative model and profile paths are evaluated from the models directory. Its binary (`BASALT_BIN`) and server Python (`BASALT_PYTHON`) default to paths in `~/code/basalt`: the local fork's `inkling2` build, which every Basalt preset runs (described in `~/.local/share/basalt/models/ENGINE.md`; each pack's production is in its `MODEL_CARD.md` there). Override the other binaries with `LLAMAMPERE_BIN` or `NINFER_BIN`. The launcher does not build, install, or download models or engines. Stop one server before switching presets on the same GPU.

Menu timings are workload-specific, not a cross-backend ranking. Basalt's ranges were measured on 2026-11-13 at 1K, 4K, 32K, and 72K prompt depths (C++ context, 640 generated code tokens, four runs each). The AI3 notes summarize the 2026-11-17 RTX 5080 tuning runs (single slot, greedy, prompt reuse disabled except in the multi-turn soak); see the [investigation](docs/investigations/qwen38-27b-swift-atx-rtx5080.md#rtx-5080-tuning-november-17-evening). The launch presets allow reuse so chat turns can keep their common prompt prefix.

## Model and backend investigations

- [Swift Qwen3.8-27B ATX AI3 and AI2 on RTX 5080](docs/investigations/qwen38-27b-swift-atx-rtx5080.md) — training and calibration sources, NInfer comparison, KV choices, long-context fit, and coding/concurrency samples.
- [NariQ and Bonsai 2.5 quants of Qwen3.8-27B on RTX 5080](docs/investigations/qwen38-27b-nariq-bonsai25-rtx5080.md) — KLD on wikitext and on pi sessions, the NariQ GPU hang, Bonsai agent tasks next to AI3, and the llamAmpere fix Bonsai needs.

Keep new cards under `docs/investigations/`. Lead with which preset or workload the findings support, then separate publisher claims from local measurements. Record the tested artifact, backend, hardware, and workload, and link the evidence where available; leave raw logs and model files out of the repo.

## Network and chat-bridge

Built-in presets keep the LAN default (`0.0.0.0`). Use `--local` to bind explicitly to `127.0.0.1` without a key, or `--host ADDRESS` for a different interface. A non-loopback bind requires `--api-key KEY` or the selected backend's key variable: `BASALT_API_KEY`, `LLAMA_API_KEY`, or `NINFER_API_KEY`. `--dry-run` needs no key and previews the command with credentials redacted. llamAmpere receives its key in the child environment; Basalt and NInfer take it as a native argument, so it can still be visible in the process list.

`--cors-origin ORIGIN` is repeatable for Basalt and llamAmpere. The NInfer preset retains its native `--cors` switch, which does not take individual origins.

For **stateful Responses** with AI3, point [chat-bridge](../chat-bridge) at llamAmpere's **Chat Completions** API:

```sh
chat-bridge --profile generic --upstream http://127.0.0.1:8080/v1 --model swift-ai3 --media ''
```

Frontends call the bridge at `http://127.0.0.1:8090/v1`. The bridge owns `previous_response_id` and replays the conversation to the backend. llamAmpere's native `/v1/responses` exists but rejects `previous_response_id`; it is not a substitute for the bridge's stateful route. For an authenticated backend, set `CHAT_BRIDGE_UPSTREAM_API_KEY` to the backend's key. That is separate from the key frontend clients use to call the bridge.

### One bridge for all presets

With the sibling `../chat-bridge` checkout, run:

```sh
uv run --locked --extra bridge llm-launcher --bridge
curl http://127.0.0.1:8090/v1/models
curl http://127.0.0.1:8090/v1/responses -H 'Content-Type: application/json' \
  -d '{"model":"ai3-128k","input":"Hello"}'
```

Pass preset IDs to restrict both the catalog and generation requests for this run. An explicitly requested unknown, unavailable, or non-bridge preset is a startup error; no backend is loaded until a generation request arrives. Without IDs, all installed bridge-capable presets are offered. Native launch mode still takes at most one ID.

For example, with `CHAT_BRIDGE_API_KEY` set in the environment:

```sh
uv run --locked --extra bridge llm-launcher --bridge ai3-128k ninfer-128k \
  --host 0.0.0.0 --cors-origin https://chat.example.com
```

`--host`, `--port`, `--api-key`, and repeatable `--cors-origin` configure the **bridge**, not its backends. The default listen address is `127.0.0.1:8090`. Non-loopback binds and CORS require a client key: `--api-key` overrides `CHAT_BRIDGE_API_KEY` (prefer the environment to keep the key off the command line). `--local` explicitly selects loopback without a key, ignoring the environment key. Backends always use the launcher's `--local` settings. `--config` selects a preset overlay. Native launch mode needs no bridge dependencies.

The catalog lists installed presets, not just the loaded model. Responses and Chat Completions accept preset IDs; the host maps them to the first native ID from the backend's `/v1/models` (single-model presets only). The first generation starts the backend and waits up to five minutes. Switching presets stops the owned process group; shutdown stops the last one. Use one host per GPU. Overlapping generations return HTTP 409; an occupied backend port is an error, not a request to adopt or stop an unrelated server. The bridge stays up across switches so a stored `previous_response_id` can reactivate its preset. Backend KV state does not survive switching.

To opt another managed-network backend into discovery, set `bridge-port` to its **actual native listen port** and optionally `bridge-handler = "basalt"` (default `generic`). These fields can also be set per preset. They describe the server; they do not override its native port. Run the cross-project tests with `uv run --locked --extra bridge pytest`.

The catalog uses OpenRouter's model-list fields where the launcher knows them, so clients such as Guestpass, or pi through [pi-catalog-provider](../pi-catalog-provider), can configure a preset before it starts. Each entry has the preset's `title` as `name`, and `supported_parameters` lists the request fields the bridge itself handles: `max_tokens`, plus `reasoning_effort` when the preset declares [reasoning efforts](#reasoning-efforts). A preset can also declare its per-request context window and supported input kinds. The catalog exposes them as `context_length` and `architecture.input_modalities`. Omit either field if unknown; use `["text"]` for a known text-only preset. These values are not inferred from the model name, native arguments, or backend defaults. `context-length` also defines `$context_length` for native arguments; if the backend has a separate run config, keep the declaration in sync with it. Each entry also carries llama.cpp router mode's `status`, `{"value": "loaded"}`, `"loading"` or `"unloaded"`, so a client waiting on a reply can tell a preset being started from a prompt being read.

```toml
[presets.my-vision-model]
backend = "myserver"
context-length = 32768
input-modalities = ["text", "image"]
args = ["--max-context", "$context_length"]
```

### Reasoning efforts

The bridge gives every backend the same effort names: `none`, `low`, `medium`, `high`, and `xhigh`. A preset lists the ones its model can tell apart and says what each one means natively. The catalog shows them in OpenRouter's `reasoning` object: `supported_efforts` (strongest first), `default_effort`, `default_enabled` (false when the default is `none`), and `mandatory` (true when `none` isn't offered). Clients select a level with `reasoning.effort` (Responses) or `reasoning_effort` (Chat Completions). A request that names no level gets the default, and the Responses reply reports the level it used. An effort the preset doesn't list returns HTTP 400 before any backend starts or switches.

`levels` is either an array of names the backend takes as `reasoning_effort`, or a table. In the table, each level is a native `reasoning_effort` string or a table of native request fields:

```toml
[presets.my-model]
backend = "myserver"
reasoning = { default = "medium", levels = ["none", "low", "medium", "high"] }

[presets.my-other-model.reasoning]
default = "medium"
levels.none = { chat_template_kwargs = { enable_thinking = false } }
levels.medium = { chat_template_kwargs = { enable_thinking = true } }
levels.high = { chat_template_kwargs = { enable_thinking = true }, thinking_budget_tokens = 16384 }
```

Every included preset runs a Qwen3.8 template. Each one offers `none`, `low`, `medium` (the default), and `xhigh`, which is the template's strongest level. The template has no separate `high`. Basalt and NInfer take these names as they are. The ai3 presets launch llamAmpere with `--reasoning off`, so their levels switch thinking on per request; `--reasoning off` still sets the default for native launches. The template adds the effort to the first system message, except for `medium` and `none`. So switching between `none` and `medium` keeps the backend's cached prompt, but switching to or from `low` or `xhigh` reprocesses the whole conversation.

Like `context-length`, levels are declared, not detected; keep them in sync with the model's template. An overlay preset replaces the built-in one entirely, so copy its `reasoning` table too. A level can't set fields the bridge manages or translates, such as `max_tokens`, `temperature`, or `tools`. `backend_options` (or a Chat Completions request's own fields) can add keys to a level's objects, such as another `chat_template_kwargs` entry, but can't change the level's own keys. `reasoning` can also be set on a backend, for presets that don't set their own. Without it, the client's effort is forwarded unchanged.

## Add another backend or preset

Put TOML in `~/.config/llm-launcher/presets.toml` (or under `$XDG_CONFIG_HOME`); `--config FILE` selects an alternate overlay. Definitions add to the built-ins or replace an entire backend or preset with the same ID. No Python code is needed for another executable:

```toml
[backends.myserver]
cwd = "~/models"
argv = ["$MY_SERVER_BIN", "serve", "--model", "$model"]
paths.MY_SERVER_BIN = "~/bin/my-server"  # environment override, with a default

# Optional: omit this table if you want to supply only native args and env.
[backends.myserver.network]
host-flag = "--listen"
default-host = "127.0.0.1"
api-key-env = "MY_SERVER_API_KEY"
# api-key-flag = "--api-key"           # set when the server needs argv instead of env
# cors-flag = "--cors-origin"         # repeat the flag, or set cors-join = ","

[presets.my-model]
backend = "myserver"
title = "My model"
description = "Local text server, port 8082"
values.model = "weights/my model.gguf"
requires = ["$model"]
args = ["--port", "8082"]
# env.NATIVE_TUNING_SETTING = "1"
```

- `argv` is an array with an executable followed by native arguments. Preset `args` and launcher-managed network flags follow it. Executables can be absolute paths, paths relative to `cwd` (use `./`), or names on `PATH`. `executables` can declare additional executable prerequisites.
- `cwd` can be set on the backend or preset. Relative `cwd` is resolved beside the defining TOML file. Relative model/config paths and `requires` are evaluated in that working directory.
- `$name` or `${name}` substitutes a value from the preset's `values` or the backend's declared `paths`; `$$` encodes a literal dollar sign. Values stay in their original argv element. `env` can add non-secret native tuning settings, with preset values overriding backend values. Put credentials in the network setting, not in literal preset args or `env`.
- Without `network`, the launcher adds no listen, authentication, or CORS arguments. Configure those through the backend's native `argv`, `args`, and `env` instead. With `network`, leave the corresponding native flags out of `argv` and `args` so the launcher owns them.

## Development

```sh
uv sync --locked
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check .
```

Tests exercise command previews, user presets, credentials, and POSIX handoff using a fake executable. They do not start a GPU workload.
