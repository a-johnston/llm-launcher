# llm-launcher

Pick a local LLM preset and run its native server. The launcher changes to the preset's working directory and uses POSIX `exec`: Ctrl-C, signals, and exit status belong to the server. The default mode has no wrapper, API proxy, or runtime Python dependencies. Use `--bridge` for a persistent endpoint that serves presets on demand through [chat-bridge](https://github.com/a-johnston/chat-bridge). Requires Python 3.12+, uv, and Linux/POSIX.

The launcher does not build, install, or download models or engines, and it ships no presets: they live in your own [presets file](#presets-file). [examples/presets.toml](examples/presets.toml) defines backends for Basalt, llama.cpp's `llama-server` and NInfer, with a preset for each.

```sh
mkdir -p ~/.config/llm-launcher
cp examples/presets.toml ~/.config/llm-launcher/presets.toml  # then change its paths and models
uv run --locked llm-launcher --list
uv run --locked llm-launcher llama-model --dry-run
uv run --locked llm-launcher llama-model --local
```

Leave out the preset ID for the numbered menu. To install the command, use `uv tool install --editable .`.

The list includes each preset's backend and marks missing model/config files. Launcher commands pass native arguments without shell interpretation. Stop one server before switching presets on the same GPU.

## Presets file

The launcher reads `~/.config/llm-launcher/presets.toml` (or the same path under `$XDG_CONFIG_HOME`); `--config FILE` reads another file. A backend describes an engine's command line, and a preset is one way to run it. No Python code is needed for another executable:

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
- `cwd` can be set on the backend or preset. Relative `cwd` is resolved beside the presets file. Relative model/config paths and `requires` are evaluated in that working directory.
- `$name` or `${name}` substitutes a value from the preset's `values` or the backend's declared `paths`; `$$` encodes a literal dollar sign. An environment variable named like a path overrides its default, and a preset's `values` override both. Values stay in their original argv element. `env` can add non-secret native tuning settings, with preset values overriding backend values. Put credentials in the network setting, not in literal preset args or `env`.
- Without `network`, the launcher adds no listen, authentication, or CORS arguments. Configure those through the backend's native `argv`, `args`, and `env` instead. With `network`, leave the corresponding native flags out of `argv` and `args` so the launcher owns them.
- `basalt-config` names a Basalt run config. Basalt reads the JSON itself; the launcher checks that it exists, along with the model and expert-profile files it lists, which are evaluated from the working directory.

## Network and chat-bridge

A backend's `network` table sets where it listens: `default-host`, or `127.0.0.1` when that is unset. Use `--local` to bind explicitly to `127.0.0.1` without a key, or `--host ADDRESS` for a different interface. A non-loopback bind requires `--api-key KEY` or the backend's key variable (`api-key-env`, such as `LLAMA_API_KEY`). `--dry-run` needs no key and previews the command with credentials redacted. A backend with only `api-key-env` receives its key in the child environment; one with `api-key-flag` takes it as a native argument, so it can still be visible in the process list.

`--cors-origin ORIGIN` is repeatable for backends with a `cors-flag`. A server whose CORS switch takes no origins can keep it in the preset's native `args`.

For **stateful Responses** with one server you started yourself, point [chat-bridge](https://github.com/a-johnston/chat-bridge) at the server's **Chat Completions** API:

```sh
chat-bridge --profile generic --upstream http://127.0.0.1:8080/v1 --model MODEL --media ''
```

Frontends call the bridge at `http://127.0.0.1:8090/v1`. The bridge owns `previous_response_id` and replays the conversation to the backend. For an authenticated backend, set `CHAT_BRIDGE_UPSTREAM_API_KEY` to the backend's key. That is separate from the key frontend clients use to call the bridge.

### One bridge for all presets

The `bridge` extra installs chat-bridge from its GitHub repository:

```sh
uv run --locked --extra bridge llm-launcher --bridge
curl http://127.0.0.1:8090/v1/models
curl http://127.0.0.1:8090/v1/responses -H 'Content-Type: application/json' \
  -d '{"model":"llama-model","input":"Hello"}'
```

Pass preset IDs to restrict both the catalog and generation requests for this run. An explicitly requested unknown, unavailable, or non-bridge preset is a startup error; no backend is loaded until a generation request arrives. Without IDs, all installed bridge-capable presets are offered. Native launch mode still takes at most one ID.

For example, with `CHAT_BRIDGE_API_KEY` set in the environment:

```sh
uv run --locked --extra bridge llm-launcher --bridge llama-model ninfer-model \
  --host 0.0.0.0 --cors-origin https://chat.example.com
```

`--host`, `--port`, `--api-key`, and repeatable `--cors-origin` configure the **bridge**, not its backends. The default listen address is `127.0.0.1:8090`. Non-loopback binds and CORS require a client key: `--api-key` overrides `CHAT_BRIDGE_API_KEY` (prefer the environment to keep the key off the command line). `--local` explicitly selects loopback without a key, ignoring the environment key. Backends always use the launcher's `--local` settings. `--config` selects the presets file. Native launch mode needs no bridge dependencies.

The catalog lists installed presets, not just the loaded model. Responses and Chat Completions accept preset IDs; the host maps them to the first native ID from the backend's `/v1/models` (single-model presets only). The first generation starts the backend and waits up to five minutes. Switching presets stops the owned process group; shutdown stops the last one. Use one host per GPU. Overlapping generations return HTTP 409; an occupied backend port is an error, not a request to adopt or stop an unrelated server. The bridge stays up across switches so a stored `previous_response_id` can reactivate its preset. Backend KV state does not survive switching.

A preset is offered when it or its backend sets `bridge-port` to the server's **actual native listen port**, and the backend has managed `network` settings. `bridge-handler` selects chat-bridge's upstream profile: `generic` (the default), `basalt` or `ninfer`. These fields describe the server; they do not override its native port.

The catalog uses OpenRouter's model-list fields where the launcher knows them, so clients such as Guestpass, or pi through [pi-catalog-provider](https://github.com/a-johnston/pi-catalog-provider), can configure a preset before it starts. Each entry has the preset's `title` as `name`, and `supported_parameters` lists the request fields the bridge itself handles: `max_tokens`, plus `reasoning_effort` when the preset declares [reasoning efforts](#reasoning-efforts). A preset can also declare its per-request context window and supported input kinds. The catalog exposes them as `context_length` and `architecture.input_modalities`. Omit either field if unknown; use `["text"]` for a known text-only preset. These values are not inferred from the model name, native arguments, or backend defaults. `context-length` also defines `$context_length` for native arguments; if the backend has a separate run config, keep the declaration in sync with it. Each entry also carries llama.cpp router mode's `status`, `{"value": "loaded"}`, `"loading"` or `"unloaded"`, so a client waiting on a reply can tell a preset being started from a prompt being read.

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

Like `context-length`, levels are declared, not detected; keep them in sync with the model's template. A level can't set fields the bridge manages or translates, such as `max_tokens`, `temperature`, or `tools`. `backend_options` (or a Chat Completions request's own fields) can add keys to a level's objects, such as another `chat_template_kwargs` entry, but can't change the level's own keys. `reasoning` can also be set on a backend, for presets that don't set their own. Without it, the client's effort is forwarded unchanged.

## Development

```sh
uv sync --locked --extra bridge
uv run --locked --extra bridge pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check .
```

Tests exercise command previews, the example presets, credentials, and POSIX handoff using a fake executable, and the bridge against a fake server. They do not start a GPU workload. Without the `bridge` extra, the bridge tests are skipped.

To test against a local chat-bridge checkout instead of the locked commit, add `--with-editable ../chat-bridge` to `uv run`. `uv lock --upgrade-package chat-bridge` moves the lock to chat-bridge's latest commit.

## License

Apache License 2.0; see [LICENSE](LICENSE).
