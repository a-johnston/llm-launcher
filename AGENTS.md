# AGENTS.md

llm-launcher starts local LLM servers from presets (`src/llm_launcher/presets.toml`) on one desktop: RTX 5080 16 GB
(360 W limit, about 270 W in practice under the undervolt profile), Ryzen 7 9800X3D, 32 GB RAM, Linux. It does not
build engines or download models. Usage, the preset format and the bridge are in [README.md](README.md).

## Rules

- **Read before answering.** Before stating a fact about a preset, check its entry in `presets.toml`, its run config, and
  its model's card and engine notes (below).
- **The machine is shared.** Other agents run GPU and RAM jobs here. Check `nvidia-smi` and `free -g` before a build, a
  conversion, a server start or a benchmark. Build with `nice` and a moderate `-j`, and do not hold VRAM while
  someone else's gate runs.
- **Engine builds are shared too.** Every Basalt preset runs `~/code/basalt/bin/basalt`. Rebuilding it, or checking out
  another branch there, changes what every Basalt preset runs. For an experiment, copy the binary and point
  `BASALT_BIN` at the copy.
- **Keep a preset in sync with its backend.** `context-length` must match the run config's `max-context`,
  `input-modalities` what the config enables, and `reasoning` levels the model's chat template.
- **A preset change touches four places:** `presets.toml`, the README's "Included presets" table, `tests/test_launcher.py`
  (the preset list and the catalog expectations), and the checks under the README's "Development". A changed Basalt preset
  also needs a real start: `uv run --locked llm-launcher PRESET --local`, then one request.
- **Numbers carry their conditions.** A speed or quality figure in a preset's `description`, `note` or comment gives its
  date and workload; the card gives the full method. Sanity-check results (run-to-run spread, size against speed,
  earlier runs) and report anything odd with its suspected cause.
- **No credentials** in presets, configs, cards or commits.
- **Publish nothing** (pushes of an engine fork, Hugging Face uploads) without the user's approval.
- **Don't write tools nobody asked for.**

## Where things are

| What | Where |
|---|---|
| Basalt packs, run configs and their cards | `~/.local/share/basalt/models/`: `README.md` indexes the packs, `ENGINE.md` describes the engine build, `<pack>/MODEL_CARD.md` documents each pack |
| KLD gate bases | `~/.local/share/basalt/gate/` |
| Basalt (the fork) | `~/code/basalt`, with its own `AGENTS.md` and `CONTRIBUTING.md` |
| llamAmpere and its models | `~/code/llamAmpere`; cards beside the preset models in `models/ai3/` and `models/dflash2/` |
| NInfer and its model | `~/code/ninfer-5080`; card in `model/` |
| Strata's depth bench | `~/code/Strata/tools/depth_bench.py` |
| Backend and model evaluations | `docs/investigations/` (format in the README) |
| Downloads | `~/.cache/huggingface/hub` |

## From a source model to a preset

Most work here is taking someone's weights, packing them for Basalt and offering them as a preset. Do the steps in this
order. Another backend follows the same order with its own tools.

1. **Pin the source.** Download with `hf download REPO [FILES] --revision COMMIT`. Record the repository, revision, file
   names, sizes and SHA-256s, and the license. The LFS SHA-256 is the blob's name in the Hugging Face cache, or the second
   line of `.cache/huggingface/download/FILE.metadata` under `--local-dir`. Note whose quantization it is and what they
   report, and keep that apart from what is measured here.
2. **Engine support.** Work in `~/code/basalt` under its own rules. `docs/model-file.md` describes each converter route.
   Reuse an existing route where a similar model has one. Keep fork-only work under its own names, not in upstream's files.
3. **Convert** with `tools/convert/convert.py`, writing the pack into `~/.local/share/basalt/models/<pack>/`. Keep the exact
   command and its output. A route that copies sections from another pack (`--sections-from`) makes that pack a
   dependency: the card must name it. Check the result with `convert.py --verify` where the route has it, take the
   file's SHA-256, and take the section digests (`ModelFile(path).sections` in the checkout's `tools/model_file.py`).
   A pack changed in place afterwards (a drafter attached with `--into`, a re-stamped `meta`) keeps its section digests
   but not its file hash, so the digests are what identify a rebuild.
4. **Run config:** a v2 JSON beside the packs, `basalt-<pack>-<context>.json`, with the model path relative to the
   models directory.
5. **Measure** on an idle machine, with the binary the preset will run:
   - **Quality:** KLD against a BF16 base: `basalt-bench --model PACK --quality 100 --quality-t 1 --kld-base BASE.kld`.
     Make the base with `llama-perplexity --kl-divergence-base` and keep it in `gate/`. KLD ranks packs of one model only.
   - **Speed:** `basalt-bench` fixtures for decode and prompt; Strata's depth bench for coding-agent turns; one run at the
     preset's full context. Repeat runs and report the spread.
   - **Fit:** the server's "VRAM free" start-up line, less what it allocates later (lazily loaded kernels and graphs,
     about 40 MiB; Inkling 2's checkpoint buffer, about 228 MiB).
6. **Preset:** the four places under Rules, then a real start.
7. **Card:** `<pack>/MODEL_CARD.md` (below) and the pack's row in `models/README.md`.
8. **Clean up.** Delete the sources once the card holds their revisions, hashes and the commands, since they can all be
   downloaded or recreated. That covers Hugging Face cache repos (`~/.cache/huggingface/hub/models--ORG--NAME`), GGUF and
   checkpoint downloads, BF16 references once their `.kld` base exists, test packs, work directories, and job scratch under
   `~/.claude/jobs/*/tmp`. Keep the base packs other cards name, the gate bases, and small scripts and logs (in
   `<pack>/source/`). The disk is btrfs and packs are often reflinked copies of each other, so `du` overcounts:
   `btrfs filesystem du -s PATH` shows what deleting would free.

## Model cards

Every model file a preset runs, on any backend, has a `MODEL_CARD.md` beside it. It is written so that someone can
rebuild the file from it, or follow the same process for a new revision or a similar model. Sections, in order:

- **Title and one paragraph:** what it is, whose weights, when it was packed, which backend runs it.
- **Files:** name, size (bytes and GiB), SHA-256, and section digests when the file was changed in place.
- **Config and preset.**
- **Source:** repository, revision, files with sizes and SHA-256s, and license; what the source's quantization is; any base
  pack.
- **How it was made:** the commands in order, from download to finished pack, with the engine branch and converter
  commits; what moves bit for bit and what is rounded.
- **Measured:** quality and speed with date, binary, settings and hardware; publisher claims kept separate.
- **When upstream changes:** what to redo for a new revision of the source or a new base model, and what can break.
- **License.**

A file downloaded ready-made gets local notes instead: the download command with its revision, the hash check, the
publisher's recipe as far as it is known, what was measured here, and how to update it. Examples are the Basalt packs
`wright802-coder` and `inkling2-nvfp4-dq8`, llamAmpere's AI3 GGUF and DFlash2 drafter, and NInfer's
`qwen3_8_27b.ninfer`. Measurements can point to an investigation in `docs/investigations/` rather than repeat it.

## Retiring a preset

Remove the preset, its README row and its test entries. Delete the pack, its config and its row in `models/README.md`.
If another card names the pack as its base, update that card first.
