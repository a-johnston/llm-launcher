# llm-launcher

Helper for running different model and backend [presets](#presets-file) on a machine. By default, once a preset is selected the launcher `execve`s into an appropriately configured backend for that selection. Supports a [`--bridge` mode](#bridge-mode) to serve a catalog of presets for request-driven model selection. Requires Python 3.12+ and posix for `execve`.

## Install

```sh
uv tool install git+https://github.com/a-johnston/llm-launcher.git
```

Or alternatively as an editable checkout:

```sh
git clone https://github.com/a-johnston/llm-launcher.git
uv tool install --editable llm-launcher
```

In either case, add `[bridge]` to also install the tool with bridge mode.

## Quick start

Save a copy of [examples/presets.yaml](examples/presets.yaml) as `~/.config/llm-launcher/presets.yaml` (or under `$XDG_CONFIG_HOME/llm-launcher` if set). The example includes presets for Basalt, llama-server and NInfer. Edit the paths, backends, and model settings before launching a server.

```sh
llm-launcher --list
llm-launcher 'llama-*' --dry-run
llm-launcher llama-model --local
```

Supports glob matching (`*`, `?`, `[abc]`) for the preset name. In normal mode, this must match exactly one preset. In bridge mode, this argument changes what models are listed on the API - any number of arguments can be passed and any number of presets can be matched. Note that arguments may need to be quoted.

## Presets file

The launcher reads `--config FILE` or defaults to `~/.config/llm-launcher/presets.[yaml,yml,toml]` (follows `$XDG_CONFIG_HOME`):

```yaml
backends:
  myserver:
    cwd: ~/models
    argv: [$MY_SERVER_BIN, serve, --model, $model, --max-context, $context_length]
    env-defaults:  # Just used to populate the command but not set to env; use `env` for that
      MY_SERVER_BIN: ~/bin/my-server  # Can be absolute or relative to cwd
    requires:
      - $model
    network:  # If this section is defined, these backend args are managed by the launcher
      host-flag: --listen
      port-flag: --port
      default-host: 127.0.0.1  # Default
      port: 8082
      api-key-env: MODEL_API_KEY  # Env key to pass key to backend on
      api-key-flag: --api-key  # Or CLI option to pass the key
      cors-flag: --cors  # CLI option for allowed CORS origins

presets:
  my-model:
    backend: myserver
    title: My model
    values:  # Overrides set env vars and defaults set by the backend
      model: my_model.gguf  # Can be absolute or relative to cwd
    context-length: 32768
    input-modalities: [text]
    cwd: ~/extra_models  # Overrides backend default
    extra-args: []  # Appended to the backend's argv
    requires: []  # Additional requirements on top of the backend
```

- Supports substitution with `$name` or `${name}` (expanded strings do not split; `$$` encodes `$`).
- Relative `cwd` is resolved beside the presets file. Relative `requires` paths are resolved from `cwd`.

## Launcher options

- `--local`: Bind to `127.0.0.1` without an API key.
- `--host ADDRESS`: Override the listen address. For native launches, non-loopback binds require a key from `--api-key` or the backend's configured `api-key-env` variable.
- `--generate-api-key`: Generate, print, and use a fresh API key.
- `--dry-run`: Preview the preset command with credentials redacted.
- `--cors-origin ORIGIN`: Allow a CORS origin. Repeatable; quote `'*'` to pass a wildcard.

### Bridge mode

In `--bridge` mode, the launcher runs [chat-bridge](https://github.com/a-johnston/chat-bridge) and lists launchable presets at `GET /v1/models`. It starts backends on demand and runs only one at a time. This mode requires the `bridge` extra.

```sh
# Offer all launchable presets
llm-launcher --bridge

# Offer only presets matching the given patterns
llm-launcher --bridge 'llama-*' ninfer-model
```

Bridge clients authenticate with an API key from `--api-key` or `CHAT_BRIDGE_API_KEY`, or with managed keys
from a keystore database: `--keystore` requires tokens that `chat-bridge keys add` wrote to it, and
`--keystore-path` names a store other than `$CHAT_BRIDGE_KEYSTORE` or `~/.local/state/chat-bridge/keys.db`,
which the `keys` command uses by default. Either one rules out `--api-key`; `--local` serves without either.

## Development

```sh
uv sync --locked --dev --all-extras
uv run --no-sync prek run --all-files
uv run --no-sync pytest
```

## License

Apache License 2.0; see [LICENSE](LICENSE).
