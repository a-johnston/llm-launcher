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


# (id, config file, title, description). Each pack's MODEL_CARD.md, next to it, says what went into it.
PRESETS = (
    (
        "gyro-coder",
        "basalt-gyro-coder-128k.json",
        "Gyro-Coder TQ2_0, 256 experts — 128K",
        "Fastest: 14.9 GiB of experts, ~146-161 tok/s. v1.0 expert set: watch tool-call tags in long sessions.",
    ),
    (
        "swift-e3d6s",
        "basalt-swift-e3d6s-128k.json",
        "Swift 1.5 coder-256, EXL3 3/6 bpw — 128K",
        "Own quant of the Swift fine-tune, calibrated on agent sessions: 21.3 GiB of experts, ~131-158 tok/s.",
    ),
    (
        "gyro-coder-l",
        "basalt-gyro-coder-l-128k.json",
        "Gyro-Coder-L v1.2 TQ3_0, 256 experts — 128K",
        "22.6 GiB of experts. Hung the GPU (Xid 109) once in the depth bench: reboot if it stalls.",
    ),
    (
        "coder",
        "basalt-coder-128k.json",
        "GSQ-RCO Coder IQ1_M (wright802 pack) — 128K",
        "ISTA-DASLab coder prune: 23.4 GiB of experts. Its config uses k8v4 KV; ~126-151 tok/s was measured with int8.",
    ),
    (
        "gyro-s",
        "basalt-gyro-s-128k.json",
        "Gyro-S TQ1_0, all 512 experts — 128K",
        "General use as well as code: 24.0 GiB of experts, KLD 0.398 to Flash-Next BF16.",
    ),
    (
        "exl3-166",
        "basalt-e166q6k.json",
        "turboderp EXL3 1.66 bpw, Q6_K dense, 512 experts — 128K",
        "22.7 GiB of experts, KLD 0.459 to Flash-Next BF16.",
    ),
)


def configurations(home: Path | None = None) -> tuple[LaunchConfig, ...]:
    home = Path.home() if home is None else home
    models = home / ".local/share/basalt/models"
    return tuple(LaunchConfig(id=i, title=t, description=d, config=models / f) for i, f, t, d in PRESETS)
