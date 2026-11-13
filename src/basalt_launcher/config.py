"""Personal presets: each one names a Basalt run config (JSON) under the models directory. Edit here for now."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LaunchConfig:
    id: str
    title: str
    description: str
    config: Path
    note: str = ""

    def command(self, executable: str = "basalt", python: str = "python3", serve_args: Sequence[str] = ()) -> list[str]:
        """`serve_args` follow the config; Basalt's command line wins over the config file."""
        return [executable, "serve", "--config", str(self.config), "--python", python, *serve_args]

    def required_files(self) -> tuple[Path, ...]:
        """The config itself, plus the model packs and expert profiles it names: a v2 config's `models` entries, and
        a profile set per entry or shared in `engine`. Relative paths are taken from the config's directory, which is
        where the launcher starts the server."""
        files = [self.config]
        try:
            data = json.loads(self.config.read_text())
        except (OSError, ValueError):
            return tuple(files)
        entries = [entry for entry in data.get("models") or () if isinstance(entry, dict)]
        files += [self.config.parent / model for entry in entries if (model := entry.get("model"))]
        for section in (*entries, data.get("engine") or {}):
            if profile := section.get("expert-profile"):
                files.append(self.config.parent / profile)
        return tuple(files)

    def missing_files(self) -> tuple[Path, ...]:
        return tuple(path for path in self.required_files() if not path.is_file())


# (id, config file, title, expert GiB and decode tok/s, note or ""). The tok/s range is the slowest to the fastest of
# 1K, 4K, 32K and 72K contexts (2026-11-13: each preset's own config, 640 tokens of code at temperature 0.7 with
# thinking off and end-of-turn banned, mean of 4 runs per depth; see the README).
# Each pack's MODEL_CARD.md, next to it, says what went into it. The menu lists them by ID, so related packs sit together.
PRESETS = (
    (
        "coder",
        "basalt-coder-128k.json",
        "GSQ-RCO Coder IQ1_M (wright802 pack) 128K",
        "23.4 GiB, 174-186 tok/s",
        "ISTA-DASLab coder prune",
    ),
    (
        "exl3-166",
        "basalt-e166q6k.json",
        "turboderp EXL3 1.66 bpw Q6_K dense 512 experts 128K",
        "22.7 GiB, 288-322 tok/s",
        "KLD 0.459 to Flash-Next BF16",
    ),
    (
        "gyro-coder",
        "basalt-gyro-coder-128k.json",
        "Gyro-Coder TQ2_0 128K",
        "14.9 GiB, 222-236 tok/s",
        "v1.0 expert set: watch tool-call tags in long sessions",
    ),
    (
        "gyro-coder-l",
        "basalt-gyro-coder-l-128k.json",
        "Gyro-Coder-L v1.2 TQ3_0 128K",
        "22.6 GiB, 162-182 tok/s",
        "Hung the GPU (Xid 109) once in depth bench",
    ),
    (
        "gyro-s",
        "basalt-gyro-s-128k.json",
        "Gyro-S TQ1_0 512 experts 128K",
        "24.0 GiB, 286-310 tok/s",
        "General use as well as code; KLD 0.398 to Flash-Next BF16",
    ),
    (
        "swift-e3d6s",
        "basalt-swift-e3d6s-128k.json",
        "Swift 1.5 coder-256 EXL3 3/6 bpw 128K",
        "21.3 GiB, 193-210 tok/s",
        "Own quant of the Swift fine-tune, calibrated on agent sessions",
    ),
)


def configurations(home: Path | None = None) -> tuple[LaunchConfig, ...]:
    """The presets in ID order, whatever order PRESETS has."""
    home = Path.home() if home is None else home
    models = home / ".local/share/basalt/models"
    return tuple(LaunchConfig(id=i, title=t, description=d, config=models / f, note=n) for i, f, t, d, n in sorted(PRESETS))
