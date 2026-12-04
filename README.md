# llm-launcher

Helper for running different model and backend [presets](#presets-file) on a machine. By default, once a preset is selected the launcher `execve`s into an appropriately configured backend for that selection. Supports a `--bridge` mode to serve a catalog of presets for request-driven model selection. Requires Python 3.12+ and posix for `execve`.

See [examples/presets.yaml](examples/presets.yaml) for example configurations for Basalt, llama-server and NInfer.

```sh
uv tool install --extra bridge git+https://github.com/a-johnston/llm-launcher.git

# or
git clone git@github.com:a-johnston/llm-launcher.git
uv tool install --extra bridge --editable llm-launcher

# Setup paths/configs for the current machine
mkdir -p ~/.config/llm-launcher
cp llm-launcher/examples/presets.yaml ~/.config/llm-launcher/presets.yaml

llm-launcher --list
llm-launcher llama-model --dry-run
llm-launcher llama-model --local
llm-launcher --bridge
```

## Presets file

The launcher reads `--config FILE` or defaults to `~/.config/llm-launcher/presets.[yaml,yml,toml]` (follows `$XDG_CONFIG_HOME`). Config files support subsitition with `$name` or `${name}` without splitting the expanded string (`$$` encodes `$`).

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
    requires: {}  # Additional requirements on top of the backend
```

- Relative `cwd` is resolved beside the presets file.
- `basalt-config` names a Basalt run config. Basalt reads the JSON itself; the launcher checks that it exists, along with the model and expert-profile files it lists, which are evaluated from the working directory.

## Launcher options

- `--local`: Bind `default-host` to 127.0.0.1 with no api key.
- `--host ADDRESS`: Bind an interface besides `default-host`. Non-loopback requires `--api-key` or `api-key-env`.
- `--dry-run`: Previews the preset command with credentials redacted.
- `--cors-origin ORIGIN`: Allowed CORS origins. Repatable and accepts `*`.

### Bridge mode

In `--bridge` mode, the launcher instead runs [chat-bridge](https://github.com/a-johnston/chat-bridge) with a custom router to populate presets as `GET /models` options with backends launched and shutdown on demand as requests are made for particular models. When launching in bridge mode, multiple models can be passed as glob matches for presets to allow over the bridge. If no model is provided, all presets are made available. Requires the `bridge` extra. Currently supports running a single backend at a time.

## Development

```sh
uv sync --dev --all-extras
prek run --all-files
pytest .
```

## License

Apache License 2.0; see [LICENSE](LICENSE).
