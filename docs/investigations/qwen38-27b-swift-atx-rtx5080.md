# Swift Qwen3.8-27B ATX AI3 and AI2 on RTX 5080

Measured November 17, 2026 on one RTX 5080 (16 GB), headless. This card covers the Swift ATX files in llamAmpere and the local stock-Qwen NInfer-5080 artifact, not every quantization of Qwen3.8-27B.

| Workload | Start here | Evidence and limits |
|---|---|---|
| Everyday text and coding, one long session | **`llm-launcher ai3-128k`**: resident Turbo6 K/V, MTP-4 | After the [RTX 5080 tuning](#rtx-5080-tuning-november-17-evening): 61 s cold prefill after a 127K prompt; about 99 decode tok/s on prose there, and MTP-4 is [9-20% faster than MTP-3 on code](#drafters-on-prose-and-code). 877 MiB minimum free in a 4-turn soak to 125K. Small PPL change at 16K; retrieval near the context limit is unverified. |
| Edit-heavy coding, one long session | **`llm-launcher ai3-128k-dflash`**: DFlash2 block drafter (HermiHg Q2_K_S-MIX) instead of MTP | 10-25% faster than MTP-4 on code edits and generation; slower on prose turns that quote context more than 2K tokens back. 403 MiB minimum free at 128K with `-ub 1024`; a 4-turn soak to 125K did not crash. [Drafter variants](#dflash2-drafter-variants). |
| Short concurrent text requests | **AI3 at two slots; AI2 at four** | Best respective settings on a burst of eight short coding tasks. AI2 ran at eight slots; AI3 did not fit at eight with the tested Q8/MTP configuration. This does not qualify two long sessions. |
| More VRAM margin at 128K | **AI2, resident Q8 K/V** | 92.2 decode tok/s after a full 128K prompt with about 1.9 GiB free. AI2 has more distribution drift from stock BF16 than AI3; the coding pilot cannot rank their quality reliably. |
| Near-256K, one session | **AI2 with `--tiered-tq`** | A 261,120-token prompt and 384-token answer fit without streaming. Decode was 55.1 tok/s, but the cold prefill took 12m 28s. Not a good daily default. |
| Image or video input | **`llm-launcher ninfer-128k`** | The existing NInfer Vision path is available. These Swift GGUFs are text-only as installed; no projector combination was tested. |

## Artifacts, training, and calibration

| Tested artifact | Reported weight rate | Full file | Runtime |
|---|---:|---:|---|
| [Swift 1.5 Uncensored ATX AI3](https://huggingface.co/jakeatx/qwen3.8-27b-Swift1.5-Uncensored-ATX-AI3/tree/000dd3cab1af67feb4a39d3f2e1d88f974fb2370) | ≈3.0 bpw | 10.47 GiB (11.24 GB) | llamAmpere; built-in MTP |
| [Swift 1.5 Uncensored ATX AI2](https://huggingface.co/jakeatx/qwen3.8-27b-Swift1.5-Uncensored-ATX-AI2/tree/0ea1f9fe964e325a8ef6db0f7a3d9022a891ea80) | 2.319 bpw | 8.51 GiB (9.14 GB) | llamAmpere v0.6.2 or newer per card; built-in MTP |
| Local `qwen3_8_27b.ninfer`, `groupwise-int-5080` | 3.953 bpw | 15.33 GiB (16.46 GB) | NInfer-5080; ships Vision and draft weights |

File size is not GPU usage. ATX's published on-card bpw does not count the embeddings kept in host RAM; AI2's number includes the text core, head, and MTP. NInfer's number covers its main model, not the whole container. Its [memory profile](https://github.com/toddballinger/ninfer-5080/blob/main/docs/MEMORY_PROFILE.md) describes a mixed Q3/Q4/Q5 groupwise text core (64-value groups, FP16 scales). The local conversion report identifies stock `Qwen/Qwen3.8-27B`, recipe `qwen3_8_27b-v2`, and a token-frequency ranking fixture; this is not a Swift quant. It also lists a DFlash2 source, but the local serving tests used MTP only. We did not compare these quantizers on the same starting weights.

The training and calibration details below are **publisher reports**, not local reproductions:

- [UkisAI Swift 1.5](https://huggingface.co/ukisai/Swift-1.5-Qwen3.8-27b) is a reasoning-efficient post-train of the Qwen3.8 lineage. UkisAI describes scaling up reinforcement learning and on-policy distillation from Swift 1.0, with a focus on coding and long-horizon agentic tasks. [d0xin's BF16 derivative](https://huggingface.co/d0xin/Swift-1.5-Qwen3.8-27B-Uncensored-BF16) applies rank-1 residual-stream ablation, including MTP weights; its card says the vision tower was left unchanged. The ATX inference files are separate from that full BF16 checkpoint.
- **AI2** uses mixed 2/2.5/3/4/5-bit tensor encodings. Its card says the publisher froze the quantized codes and adjusted only FP16 scales and RMSNorm weights (about 28.6M values), matching BF16 activations and output probabilities. The calibration set mixed coding, agentic, and retrieval prompts answered by the teacher with samples from FineWeb-Edu, WikiText-103, and GSM8K. It excluded LiveCodeBench and the KLD test text, and held out 10% for early stopping. The publisher reports KLD improving from 0.0676 to 0.0594 after this step. This is quantization calibration, not a new coding post-train.
- **AI3** uses a different custom ATX packed layout. Its card reports the artifact, quality evaluation, and long-context small-card profile, but we did not establish its exact per-tensor bit plan or healing recipe. Do not assume it used AI2's calibration settings. Neither file is an interchangeable stock llama.cpp quant.

## Logit quality: common stock BF16 reference

Same **25,500 next-token positions** for every model: 100 WikiText-2 chunks of 512 tokens from [Basalt's saved stock Qwen3.8-27B BF16 reference](https://huggingface.co/datasets/jesdga/basalt-kld-bases/blob/main/qwen38-27b-bf16-base.kld). Reference PPL reconstructed from that file was **6.7411**. MTP was off; llamAmpere used F16 K/V and the NInfer evaluator BF16 K/V. Token strings matched by ID across the shared token vocabulary. NInfer needed an evaluator-only prefill logit capture; it checked terminal argmax against production prefill and did not modify the serving build.

| Model | Mean KL(BF16 \| model) ↓ | BF16 top-1 agreement ↑ | PPL ↓ |
|---|---:|---:|---:|
| NInfer-5080 | 0.14171 | 83.36% | 7.6391 |
| **Swift AI3** | **0.07340** | **89.04%** | **7.0964** |
| Swift AI2 | 0.14210 | 84.04% | 7.4243 |

**AI3 had about half the stock-reference KLD of NInfer in this test; AI2 was close to NInfer on KLD.** This compares deployed predictions against a common teacher, not pure weight quantization error or coding success. The publishers' **0.0270 (AI3)** and **about 0.0594 (AI2; 0.0593 in the AI3 card)** use a Swift BF16 teacher and 16,200 coding, agentic, and retrieval positions. Neither those numbers nor our results isolate the effect of Swift post-training versus encoding. They are not additive with KV compression error.

For a future backend comparison, Basalt [reports](https://github.com/jesdga95/basalt/blob/main/docs/precision/qwen38-27b.md) **0.0262 KLD** against its stock BF16 reference for the dense 27B QUASAR pack (NVFP4 projections, FP8-row head, FP16 KV). We did not rerun that pack on the 5080. Benchmark it before considering a port of the ATX formats; no port was needed to use AI2 or AI3 here.

## KV formats and filled-context performance

### AI3: KV-only perplexity

Same AI3 weights and represented text, speculation off, **12,288 scored WikiText-2 positions**: last 2,048 positions in each of six 16K windows. Scoring late exercises the tiered cache's sealed body, not just its staging tail. This sample does not establish task or retrieval quality at 128K or 256K.

| K / V | PPL ↓ | Change from Q8/Q8 |
|---|---:|---:|
| F16 / F16 | 5.2337 | +0.06% |
| Q8 / Q8 | 5.2308 | baseline |
| Q8 / Turbo6 | 5.2330 | +0.04% |
| **Turbo6 / Turbo6** | **5.2370** | **+0.12%** |
| Tiered TurboQuant | 5.2378 | +0.13% |
| Plain Turbo4 / Turbo4 | 5.2466 | +0.30% |

The tiny F16/Q8 ordering is not evidence that Q8 is better. Plain Turbo4's +0.30% is the same order as [TurboQuant+'s +0.23%](https://github.com/TheTom/turboquant_plus#quality-at-a-glance-m5-max-128gb), but with a different model, implementation, and depth. In llamAmpere, **`--tiered-tq`** is not plain Turbo4: a 128-token FP16 sink and roughly 8K Turbo6 tail surround a sealed Turbo4 body. This tiered mode is single-sequence in the tested build. See [llamAmpere's KV docs](https://github.com/JakeATX/llamAmpere/blob/16880d756/docs/KV-cache-quantization.md).

### AI3: same 128K allocation, different cache types

One slot, `-c 131072 -b 1792 -ub 256 --spec-draft-ubatch 64`, MTP-3, fully resident KV, no prefix reuse. Same prompt construction from WikiText-2 plus an instruction, 384 generated tokens per case. Depth means **actual input tokens**, not allocated context. Numbers are server-reported decode tok/s and are for one request per point; MTP acceptance can change with the answer.

| Filled prompt | Q8 / Q8 | Q8 / Turbo6 | Turbo6 / Turbo6 | Tiered TurboQuant |
|---:|---:|---:|---:|---:|
| 4,096 | 141.6 | 134.3 | 133.3 | 130.4 |
| 32,768 | 128.7 | 93.6 | 124.0 | 104.8 |
| 65,536 | 121.7 | 70.4 | 123.0 | 105.1 |
| 130,048 (~127K) | **107.4** | **48.6** | **99.1** | **86.6** |
| Cold prefill at 130,048 | 83.2 s | 85.8 s | 88.2 s | 127.3 s |
| Peak used VRAM | 15,844 MiB | 15,252 MiB | 14,556 MiB | 13,148 MiB |
| Minimum reported free | 57 MiB | 649 MiB | 1,345 MiB | 2,753 MiB |

**The mixed Q8/Turbo6 pair is the wrong tradeoff for this build.** At 127K it was 55% slower than Q8/Q8 even with *higher* draft acceptance. Width-three target verification took 48.5 ms/round versus 19.8 ms/round with Q8/Q8. The CUDA dispatch has a fused decode path for symmetric Turbo6 but does not select it for this mixed pair. Symmetric Turbo6 freed **1.26 GiB** versus Q8/Q8 while giving up about 8% decode speed at this depth. Q8/Q8 at a microbatch of 512 started but ran out of memory on the first request; the 256-row setting fit, but only narrowly. These free figures are the driver's reported values, not card capacity minus peak used.

For scale, NInfer's memory profile reports about **15,148 MiB used** at its existing 128K/Q4 service point with Vision enabled. That is a historical operating point, not a matched rerun against the AI3 text-only table.

### 256K capacity and long prefill

- **AI3:** `--tiered-tq -c 262144` with one slot, MTP-3, and a 512-row microbatch allocated the full context, used **15,424 MiB** at peak, and retrieved two values from a 13,297-token prompt. That proves allocation and medium-depth operation, **not** a near-256K fill. Plain Turbo4/Turbo4 (microbatch 256 or 512) failed at MTP initialization; Q4_0/Q4_0 (512) failed to reserve compute scratch. No host KV or LSA was used. The publisher's 12 GB `12dense headless` figures use a different single-user profile and are not multi-slot evidence.
- **AI2:** a near-limit cold fill and decode completed with `--tiered-tq`, with **13,960 MiB** peak used and **1,941 MiB** minimum free. The following uses one slot, resident KV, MTP-3, microbatch 512, 384 generated tokens, and no prefix reuse. All tiered rows use a 262,144-token allocation; Q8/Q8 uses 132,096 to leave output room beyond the 128K prompt.

| AI2 filled prompt | KV | Cold prefill | Decode |
|---:|---|---:|---:|
| 4,096 | Tiered | 2.0 s | 123.7 tok/s |
| 32,768 | Tiered | 17.6 s | 102.3 tok/s |
| 65,536 | Tiered | 39.9 s | 93.5 tok/s |
| 131,072 | Tiered | 111.4 s | 75.8 tok/s |
| 261,120 | Tiered | **748.4 s** | **55.1 tok/s** |
| 131,072 | **Q8/Q8** | **94.0 s** | **92.2 tok/s** |

Near 207K, AI2's tiered prefill went from about 4 s to 15–18 s per 1,792-token chunk, with VRAM still free. The cutoff matches the fast-path planner's default **256 MiB expansion scratch cap**; `GGML_SJKVARN_PREFILL_MIB=384` is a plausible follow-up, **not a measured fix**. Keep resident KV for the profiles above. With dense host streaming and a fixed 32K resident prefix, 128K streams 96K positions and 256K streams 224K, or 2.33× the bytes per attention pass at the same precision; fitting via RAM is not the same as keeping decode fast.

## Sample tasks and concurrent serving

One burst of eight HumanEval+ tasks per setting (IDs `4, 26, 57, 83, 94, 129, 135, 156`), greedy, MTP-3, 1,536-token output cap. Configured 4K per slot; longest input was 459 tokens. AI2/AI3 used resident **Q8 K/V** (including the draft), NInfer used **Q4-group64**. Generated Python was graded afterward in a local sandbox; all eight canonical solutions passed. These are short-prompt observations, not a benchmark of the recommended long-context Turbo6 preset.

`Burst tok/s` is total output divided by burst makespan, including queueing and prefill. `Request tok/s` is median server-reported per-request decode speed. TTFT is time to first token as seen by the client.

| Model | Slots | Passed / 8 | Burst s | Burst tok/s | Request tok/s | Worst TTFT s | Peak MiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| NInfer | 1 | 8 | 20.61 | 129.5 | 154.9 | 19.51 | 12,904 |
| NInfer | 2 | 6 | 19.42 | 144.1 | 91.1 | 14.30 | 13,138 |
| NInfer | 4 | 8 | 19.01 | 149.7 | 54.8 | 8.74 | 13,602 |
| NInfer | 8 | 7 | 19.25 | 150.8 | 39.9 | 2.81 | 14,528 |
| AI3 | 1 | 7 | 9.54 | 187.8 | 219.9 | 9.15 | 10,978 |
| **AI3** | **2** | **7** | **5.94** | **304.4** | **192.8** | **5.55** | **11,726** |
| AI3 | 4 | 7 | 6.92 | 264.9 | 97.8 | 4.17 | 13,240 |
| AI3 | 8 | — | OOM at MTP startup | — | — | — | — |
| AI2 | 1 | 8 | 13.01 | 168.6 | 206.3 | 12.18 | 8,976 |
| AI2 | 2 | 7 | 8.51 | 275.1 | 185.0 | 7.20 | 9,734 |
| **AI2** | **4** | **8** | **7.70** | **287.7** | **131.1** | **3.33** | **11,252** |
| AI2 | 8 | 8 | 8.58 | 254.5 | 92.0 | **1.06** | 14,278 |

AI3 C2 emitted 1,808 tokens vs. NInfer C2's 2,799. Its 3.3× shorter burst reflects both a higher decode rate and shorter answers. AI2 C4 delivered about 62 correct tasks/min vs. 56 at C8; C8 traded spare VRAM and throughput for lower queue delay. AI3 C8 failed on a 262.75 MiB draft vocabulary allocation even after lowering the microbatch; this is not a hard eight-slot limit for every cache or draft configuration.

**Independent code review mattered more than ranking eight pass counts.** AI3's repeatable `starts_one_ends` error counted numbers with a leading zero in the ending-in-1 subset (19 instead of 18 at `n=2`); AI2 got that case right. For `minPath`, AI3 used the correct greedy walk: unique cell values and permitted revisits make the smallest next neighbor decisive. NInfer found the same approach on passing runs but hit the output cap twice. AI2's heap search passed at four slots but was unnecessary; its two-slot exponential DFS failed. All three also passed one OpenAI tool round trip (correct function and arguments, then exact build ID from a stub). This is not a general coding or agentic quality ranking.

In a separate two-slot **16K-per-slot** synthetic pilot, each of two trials paired a ~13–14K prefill with a short request arriving 150 ms later. Short TTFT was **5.81/6.04 s on NInfer** and **1.55/4.27 s on AI3**; the AI3 short requests still took about 4.3–4.5 s to finish. A different predictable JSON-list workload in that pilot reached 390 aggregate tok/s on AI3 C2 versus 182 on NInfer C2, with near-perfect speculation. Neither result predicts latency for a 128K main session with a worker. NInfer's separate [128K concurrency qualification](https://github.com/toddballinger/ninfer-5080/blob/main/docs/CONCURRENCY_128K.md) found higher aggregate productivity at C2 but extreme TTFT outliers; the short burst here does not supersede it.

## Serving and follow-ups

- **Text and tools:** OpenAI Chat Completions and a tool round trip were exercised. llamAmpere also exposes Anthropic Messages and native OpenAI Responses. The native Responses handler rejects `previous_response_id`; `chat-bridge --profile generic --upstream http://127.0.0.1:8080/v1 --model swift-ai3 --media ''` owns history and replays it via Chat Completions. A live two-turn bridge continuation passed using `ai3-128k`. The preset enables prompt reuse; timing sweeps did not.
- **Media:** neither ATX repo supplies a vision `mmproj`; the downloaded AI3 LSA file is for sparse attention, not vision. The stock [Qwen3.8-27B F16 projector](https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/blob/main/mmproj-F16.gguf) is a candidate, not a verified Swift match. Check image/video, projector memory, and MTP interaction before adding a preset. Do not advertise audio for these checkpoints.
- **Worker and tuning:** a 128K main slot plus an 8K worker is a possible asymmetric `--slot-ctx` configuration, not a measured preset. An 8K Turbo6 worker adds roughly 208 MiB of raw KV including the draft layer, before state/workspace. Only test it when there is a real workload, e.g. whether a compaction request fits and stays responsive under long prefill. For long-context decode tuning, measure target attention/verification before retuning the ATX weight kernels; for a 256K daily profile, address the cold-prefill cliff and qualify long-context retrieval first.

## RTX 5080 tuning (November 17, evening)

The `ai3-128k` preset now sets `GGML_CUDA_AI23_MMVR_CFG=4x8`, `-b 2048 -ub 1024` and MTP-4. The llamAmpere build behind it is local branch `rtx5080-tuning` (commits `6b56c310b`, `3427c414f`; not pushed): a fused SwiGLU into the AI+ down projection's activation quantize (`GGML_CUDA_AI4_SWIGLU_FUSE=0` turns it off) and the Turbo6 verify widths 5-8 enabled on sm_120. Same preset, prompt construction and 384 greedy tokens as the table above; every A/B alternated sessions, two per arm unless noted.

| Change | 4K | 32K | 127K | Evidence and limits |
|---|---:|---:|---:|---|
| `4x8` AI+ decode launch (env only) | +2.7% decode | +2.5% | +1.7% | Output hashes identical in each pair. Prefill unchanged. The 4x6 default is the sm_86 choice. |
| Fused SwiGLU (llama-bench, pp4096) | +1.9% prefill at `-ub 256`, +3.2% at `-ub 1024` | | | Perplexity identical per chunk (6 x 2048, Turbo6); 18 new and 249 existing AI+ `test-backend-ops` cases pass. Decode +0.4%. |
| `-ub 1024 -b 2048` (was 256 / 1792) | 1.56 -> 1.20 s prefill | 14.44 -> 10.67 s | 87.3 -> **61.1 s** | One session each. Peak used 14,874 MiB, minimum free 1,027 MiB (1,345 at 256). Plain decode identical in fresh processes (74.4 tok/s); server decode moved -3% to -6% because the prompt rounding changed the greedy text and acceptance. `-ub 512`: 74.3 s at 127K, 1,233 MiB free. |
| MTP-4 on Turbo6 | 128.5 -> 138.3 decode | 87.7 -> 128.1 | 39.9 -> 99.2 | The baseline fell to a full-cache f16 conversion at verify width 5. 968 Turbo6 FA cases pass. On this prose MTP-4 does not beat MTP-3 (101.3 at 127K): the fourth draft is rarely kept. On code it is 9-20% faster ([below](#drafters-on-prose-and-code)), so the preset uses MTP-4. |

The intermittent 71.8 tok/s plain decode at `-ub 1024` appeared only when llama-bench built a second context in one process; the server builds one.

### Drafters on prose and code

Three greedy workloads per session: the prose request above; **code gen**, a C++ source context (llamAmpere `src/*.cpp`) and a request for a new Python module with tests (512 tokens); **code edit**, the same context plus a 7,000-character file to reprint with a comment above each function (512 tokens). DFlash2 is [z-lab's Q4_K_M GGUF](https://huggingface.co/z-lab/Qwen3.8-27B-DFlash2-GGUF) (1.05 GiB, trained on stock Qwen3.8-27B, block 8, `--spec-draft-n-max 7`). Decode tok/s:

| Workload @ depth | MTP-3 | MTP-4 | MTP-5 | MTP adaptive 3-5 | DFlash2 |
|---|---:|---:|---:|---:|---:|
| prose @ 4K | 129.9 | 129.0 | | | 138.7 |
| code gen @ 4K | 202.0 | 214.6 | | | **285.9** |
| code edit @ 4K | 209.3 | 242.8 | | | **295.3** |
| prose @ 28K | 127.5 | 130.0 | | | 125.0 |
| code gen @ 28K | 172.2 | 192.9 | | | **221.8** |
| code edit @ 28K | 190.4 | 222.9 | | | **262.7** |
| prose @ 88K | 110.9 | 113.2 | 101.0 | 109.8 | 114.2 |
| code gen @ 88K | 140.1 | 153.3 | 141.8 | 147.5 | **169.3** |
| code edit @ 88K | 155.9 | 186.9 | 190.5 | 184.9 | **227.2** |

4K/28K rows: `-c 32768`, two alternated rounds each, within 0.6 tok/s. 88K rows: one session each; MTP at the 128K preset, DFlash2 at `-c 98304 -ub 1024`. MTP-3 keeps 85-89% of its code drafts, so depth limits it. Code-edit output hashes matched across MTP-3, MTP-4 and DFlash2. A DFlash2 confidence cutoff (`--spec-draft-p-min` 0.3 / 0.6) lowered prose speed and helped code only at 0.6.

**Memory.** The Q4_K_M drafter adds about 1.3 GiB (weights 1,080 MiB; its K/V is a 2,048-position ring from the GGUF's sliding window). At 128K it fits only with `-ub 512` (peak 15,788 MiB, 113 MiB free); `-ub 1024` ran out of memory mid-request. The preset's 535 MiB Q2_K_S-MIX drafter fits `-ub 1024` ([variants](#dflash2-drafter-variants)). Keep `--spec-draft-ubatch 64`: it also sizes the DFlash context's compute buffer (549 MiB at the default, which fails at 128K). Repeated `--spec-*` flags now accumulate as drafter lists, so a DFlash preset must not also carry `--spec-type draft-mtp`.

**Multi-turn soak** (`soak.py`, `cache_prompt` on): turn 1 is a code edit at 100K; turns 2-4 append the reply, 6-8K more source and "explain the error handling, then revise the longest function", growing to 125K. Every configuration stayed up and reused the cached prefix every turn. Runs at the same `-ub` share the turn-1 text; the `-ub 512` columns diverge.

| Turn | MTP-4, `-ub 1024` | DFlash2 Q2_K_S-MIX, `-ub 1024` (preset) | DFlash2 Q4_K_M, `-ub 512` | AEON Q3_K_M, `-ub 1024` | Q4_K_M with an 8,192 window, `-ub 512` |
|---|---:|---:|---:|---:|---:|
| 1, code edit (100K cold prefill) | 188.3 (42.3 s) | 230.5 (43.0 s) | 235.9 (50.0 s) | **237.9** (43.0 s) | 241.8 |
| 2, explain + revise | **157.8** | 136.5 | 154.1 | 145.3 | 114.6 |
| 3 | **180.3** | 164.6 | 162.4 | 173.1 | 143.2 |
| 4 | **183.6** | 162.3 | 148.8 | 172.8 | (different text) |
| Minimum free | 877 MiB | 403 MiB | 113 MiB | 65 MiB | 67 MiB |

The explanation turns quote code from up to 8K tokens back; the DFlash2 drafter sees only its last 2,048 positions and kept 46-51% of drafts against MTP-4's 74-91%. Widening the window in the GGUF made those turns slower: the drafter does not generalize past its training window.

### DFlash2 drafter variants

Same nine requests, `-c 98304 -ub 1024`, one session per drafter, decode tok/s. AEON is [AEON-7's fine-tune](https://huggingface.co/AEON-7/AEON-DFlash2-Qwen3.8-27B) of the z-lab drafter for their own uncensored target (block 10), converted here from its bf16 safetensors with `convert_hf_to_gguf.py --target-model-dir` (the Qwen3.8-27B config and tokenizer files only) and quantized without an imatrix. Q2_K_S-MIX is [HermiHg's imatrix quant](https://huggingface.co/HermiHg/Qwen3.8-27B-DFlash2-Q2_K_S-MIX-GGUF) of the z-lab weights.

| Workload @ depth | z-lab Q4_K_M | z-lab Q2_K_S-MIX | AEON Q4_K_M | AEON Q3_K_M | AEON Q4_K_M, n-max 9 |
|---|---:|---:|---:|---:|---:|
| prose @ 4K / 28K / 88K | 138.9 / 125.1 / 114.2 | 136.1 / 120.8 / 107.7 | 142.7 / 129.6 / 116.1 | 141.3 / 132.1 / 112.8 | 74.8 / 59.3 / 46.3 |
| code gen @ 4K / 28K / 88K | 286.0 / 222.2 / 169.3 | 270.9 / 227.7 / 172.3 | 274.4 / 221.5 / 169.2 | 269.5 / 220.8 / 161.5 | 156.9 / 119.9 / 69.1 |
| code edit @ 4K / 28K / 88K | 295.4 / 262.9 / 227.3 | 292.7 / 262.6 / 214.7 | 304.9 / 271.6 / 235.1 | 289.9 / 269.8 / 222.9 | 165.6 / 134.1 / 92.1 |
| File | 1,090 MiB | 535 MiB | 1,090 MiB | 874 MiB | |
| 128K fit (soak, minimum free) | `-ub 512`, 113 MiB | `-ub 1024`, 403 MiB | `-ub 512` (not soaked) | `-ub 1024`, 65 MiB | |

At n-max 7 the drafters are within about 5% of each other; memory decides, because `-ub 1024` reads a 100K prompt in 43.0 s against 50.0 s at 512. AEON's full block of 10 halves decode: a verify width above 8 leaves the fused attention tiles and the AI+ decode kernels. The EXL3 drafters (Mia-AiLab 5.0 bpw, igor255 4.0 bpw, vcruz305 3.08-4.55 bpw) are 1.04-1.47 GB files, no smaller than Q4_K_M, and llamAmpere's EXL3 loader has no DFlash glue wiring; not tested.

## Local evidence

Tuning runs: llamAmpere branch `rtx5080-tuning`; harnesses (`preset_ab.py` and `preset_ab2.py`, which read this launcher's preset and replace its flags in place, and `soak.py` for the multi-turn soak), results and op profiles in `~/code/llamAmpere/build-rtx5080/5080-run/tuning-1117/`. Drafter files in `~/code/llamAmpere/models/dflash2/`.

llamAmpere `16880d756`, CUDA 13.4.92, `120a-real`, UI build disabled; NInfer-5080 `2c3510cd`, local `groupwise-int-5080` artifact. Benchmarks used GPU weights with host-mapped token embeddings. Run directory on this machine: `~/code/llamAmpere/build-rtx5080/5080-run/`. Useful files: `kld-full-*.log` and `kld_ninfer.cpp` (common reference), `kv-ppl/` (matched KV scoring), `ai3-context-decode/`, `ai3-context-fit/`, `ai2-context-decode/` (timing, arguments, and memory), `coding/` (graded outputs and timings), `pilot.py` and the `*-c1.json`/`*-c2.json` pilot results, and `launcher-smoke/` (bridge). Model files, corpora, and raw run output are not copied into this repository.

**Deleted on 2026-11-23**, when work on Qwen3.8-27B ended: the AI2 GGUF, every drafter except the preset's Q2_K_S-MIX (z-lab Q4_K_M, the AEON BF16/Q4_K_M/Q3_K_M conversions and the AEON Q2_K_S-MIX calibration project), and the KLD bases under `5080-run/datasets/kld/`. The logs, harnesses and results above remain. The stock BF16 base can be downloaded again from `jesdga/basalt-kld-bases` (dataset revision `a65bae55`, SHA-256 `9ffb3bd9…f30`). The preset models' sources and hashes are in their `MODEL_CARD.md` files: `~/code/llamAmpere/models/ai3/`, `models/dflash2/` and `~/code/ninfer-5080/model/`.
