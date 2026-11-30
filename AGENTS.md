# AGENTS.md

llm-launcher starts local LLM servers from the presets in a TOML file and can serve them on demand behind chat-bridge.
Usage, the presets file and the bridge are in [README.md](README.md). The repository holds no presets: a machine's presets
live in its own presets file (`~/.config/llm-launcher/presets.toml`), with that machine's notes kept apart from this code.

## Rules

- **Keep the repository machine-neutral.** No presets, paths, hardware, model names or measurements from a particular
  machine in the code, README or tests. `examples/presets.toml` uses placeholder paths and models.
- **Tests start no GPU work.** They use fake executables and servers, and `examples/presets.toml` as their presets file.
  A change to the example may need one in `tests/test_launcher.py`.
- **Native arguments stay native.** argv is passed without shell interpretation. Credentials go only through a backend's
  `network` settings and are redacted from previews.
- **Catalog values are declared, not detected.** `context-length`, `input-modalities` and `reasoning` come from the presets
  file, never from model names, arguments or backend defaults.
- **chat-bridge comes from its GitHub repository** (`uv.lock` pins the commit). Test against a local checkout with
  `--with-editable ../chat-bridge`, and move the pin with `uv lock --upgrade-package chat-bridge` once chat-bridge's
  change is pushed.
- **Run the checks** under the README's "Development" before a commit.
- **No credentials** in code, examples, tests or commits.
- **Publish nothing** (pushes, releases) without the user's approval.
- **Don't write tools nobody asked for.**
