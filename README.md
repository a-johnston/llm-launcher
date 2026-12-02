# llm-launcher

Helper for managing different model and backend [presets](#presets-file) on a machine. By default, `execve`s into the model backend. Additionally supports `--bridge` mode which launches [chat-bridge](https://github.com/a-johnston/chat-bridge) with a custom router to populate presets as `GET /models` options with backends launched and shutdown on-demand as requests are made for particular models. Requires Python 3.12+ and posix for `execve`. Currently supports a single backend running at a time.

See [examples/presets.yaml](examples/presets.yaml) for example configurations for Basalt, llama-server and NInfer.

```sh
git clone git@github.com:a-johnston/llm-launcher.git
uv tool install --editable  llm-launcher
mkdir -p ~/.config/llm-launcher

# Setup paths/configs for the current machine
cp llm-launcher/examples/presets.yaml ~/.config/llm-launcher/presets.yaml
llm-launcher --list
llm-launcher llama-model --dry-run
llm-launcher llama-model --local
llm-launcher --bridge
```

## Presets file

The launcher looks in `~/.config/llm-launcher/` (following `$XDG_CONFIG_HOME`) for `presets.yaml`, `presets.yml`, then `presets.toml`, using the first file it finds. Use `--config FILE` to select a file explicitly. A backend defines a reusable native command; each preset supplies the values for one way to run it:

```yaml
backends:
  myserver:
    cwd: ~/models
    argv: [$MY_SERVER_BIN, serve, --model, $model, --max-context, $context_length]
    env-defaults:
      MY_SERVER_BIN: ~/bin/my-server
    requires: [$model]
    network:
      host-flag: --listen
      port-flag: --port
      port: 8082
      api-key-env: MY_SERVER_API_KEY

presets:
  my-model:
    backend: myserver
    title: My model
    values: {model: weights/my model.gguf}
    context-length: 32768
    input-modalities: [text]
```

- `argv` is a list of strings: the executable followed by native arguments. Preset `extra-args` are appended, then any launcher-managed network flags. Quote literal numeric arguments (e.g. `'99'`); `port` and `context-length` are integers. Executables can be absolute paths, paths relative to `cwd` (use `./`), or names on `PATH`. `executables` lists any additional executable prerequisites.
- `cwd` can be set on the backend or preset. Relative `cwd` is resolved beside the presets file. Relative model/config paths and `requires` are evaluated in that working directory. A preset can add to the backend's `requires`.
- `$name` or `${name}` substitutes a value without splitting it into multiple arguments; `$$` encodes a literal dollar sign. A preset's `values` take precedence over a nonempty environment variable named in `env-defaults`, which in turn takes precedence over that backend default. `env-defaults` does not set child variables. Use `env` for non-secret child environment settings, with preset entries overriding backend entries. Put credentials in the network settings, not in template values, native arguments, or `env`.
- Without `network`, the launcher adds no listen, authentication, or CORS arguments. With `network`, leave the flags it manages out of `argv` and `extra-args`.
- `basalt-config` names a Basalt run config. Basalt reads the JSON itself; the launcher checks that it exists, along with the model and expert-profile files it lists, which are evaluated from the working directory.

**Migrating from TOML:** Existing `.toml` files still work. When converting one to YAML, rename `paths` to `env-defaults` and preset `args` to `extra-args`. Move `bridge-port` to `network.port`. If you also set `network.port-flag`, remove the corresponding flag and value from the native arguments.

## Network and chat-bridge

A backend's `network` mapping sets where it listens: `default-host`, or `127.0.0.1` when that is unset. Use `--local` to bind explicitly to `127.0.0.1` without a key, or `--host ADDRESS` for a different interface. A non-loopback bind requires `--api-key KEY` or the backend's key variable (`api-key-env`, such as `LLAMA_API_KEY`). `--dry-run` needs no key and previews the command with credentials redacted. A backend with only `api-key-env` receives its key in the child environment; one with `api-key-flag` takes it as a native argument, so it can still be visible in the process list.

`--cors-origin ORIGIN` is repeatable for backends with a `cors-flag`. A server whose CORS switch takes no origins can keep it in native `argv` or `extra-args`.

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

A preset with `network.port` and available prerequisites is offered through the bridge. If the backend sets `port-flag`, the launcher passes that flag and port on both native and bridge launches. Leave `port-flag` out when the port is set elsewhere (e.g. Basalt's run JSON), and keep `network.port` in sync with the actual listen port. A preset can override just `network.port` when it needs a different port. `bridge-handler` selects chat-bridge's upstream profile: `generic` (the default), `basalt` or `ninfer`.

The catalog uses OpenRouter's model-list fields where the launcher knows them, so clients such as Guestpass, or pi through [pi-catalog-provider](https://github.com/a-johnston/pi-catalog-provider), can configure a preset before it starts. Each entry has the preset's `title` as `name`, and `supported_parameters` lists the request fields the bridge itself handles: `max_tokens`, plus `reasoning_effort` when the preset declares [reasoning efforts](#reasoning-efforts). A preset can also declare its per-request context window and supported input kinds. The catalog exposes them as `context_length` and `architecture.input_modalities`. Omit either field if unknown; use `["text"]` for a known text-only preset. These values are not inferred from the model name, native arguments, or backend defaults. `context-length` also defines `$context_length` for native arguments; if the backend has a separate run config, keep the declaration in sync with it. Each entry also carries llama.cpp router mode's `status`, `{"value": "loaded"}`, `"loading"` or `"unloaded"`, so a client waiting on a reply can tell a preset being started from a prompt being read.

```yaml
presets:
  my-vision-model:
    backend: myserver
    values: {model: vision-model.gguf}
    context-length: 32768
    input-modalities: [text, image]
```

### Reasoning efforts

The bridge gives every backend the same effort names: `none`, `low`, `medium`, `high`, and `xhigh`. A preset lists the ones its model can tell apart and says what each one means natively. The catalog shows them in OpenRouter's `reasoning` object: `supported_efforts` (strongest first), `default_effort`, `default_enabled` (false when the default is `none`), and `mandatory` (true when `none` isn't offered). Clients select a level with `reasoning.effort` (Responses) or `reasoning_effort` (Chat Completions). A request that names no level gets the default, and the Responses reply reports the level it used. An effort the preset doesn't list returns HTTP 400 before any backend starts or switches.

`levels` is either a list of names the backend takes as `reasoning_effort`, or a mapping. In the mapping, each level is a native `reasoning_effort` string or a mapping of native request fields. Here are the two forms of `reasoning`:

```yaml
reasoning:
  default: medium
  levels: [none, low, medium, high]
```

```yaml
reasoning:
  default: medium
  levels:
    none:
      chat_template_kwargs: {enable_thinking: false}
    medium:
      chat_template_kwargs: {enable_thinking: true}
    high:
      chat_template_kwargs: {enable_thinking: true}
      thinking_budget_tokens: 16384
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
