# NariQ and Bonsai 2.5 quants of Qwen3.8-27B on RTX 5080

Measured November 24, 2026 on one RTX 5080 (16 GB, headless, driver 620.70.06, the machine's usual undervolt profile, 360 W limit), Ryzen 7 9800X3D, 32 GB RAM. Swift AI3 is the reference throughout: it is what `ai3-128k` runs.

| Question | Finding |
|---|---|
| Replace `ninfer-128k` with NariQ 3.0 bpw? | **Not now.** Its logits are the closest to stock of the small files on coding-agent text, but it hung the GPU four times in one day, each time needing a reboot. |
| Port NariQ to llamAmpere? | **Not before the hang is understood.** The port would carry NariQ's CUDA kernels. It also has no usable drafter and reads prompts 2.4x slower than AI3. |
| Use Bonsai 2.5 (1.76 bpw) as a preset? | **Not as a main one.** It is usable for coding, which the earlier Bonsai models were not for this user, but it took 3.7x AI3's time on the agent tasks and left a memory bug in one of 12 runs. Its advantage is size: 128K with drafting peaks at 10.9 GiB. |
| `ai3-128k` | Unchanged, still the default. |

## Artifacts

| Artifact | Size | Source, pinned |
|---|--:|---|
| NariQ 3.0 bpw | 10,123,626,592 B | `nari-labs/Qwen3.8-27B-NariQ-GGUF` at `17886395`, SHA-256 `1eaad934…4419` |
| NariQ 2.5 bpw | 8,443,119,712 B | same revision, SHA-256 `2445372e…d05c` |
| Bonsai 2.5 PTQ1_0 with MTP head | 6,232,818,944 B | `prism-ml/Ternary-Bonsai-2.5-27B-GGUF` at `28a7093c`, SHA-256 `e0fc5f3d…a431` |
| Stock BF16 (reference, deleted after the bases were made) | 49,986,159,616 + 4,671,576,000 B | `unsloth/Qwen3.8-27B-GGUF` at `4af51b3542f775b0a8e4b310bfb3f17e01c306c9`, `BF16/Qwen3.8-27B-BF16-0000{1,2}-of-00002.gguf`, SHA-256 `b9966e82b7a4d87028b5eae061d578ee826305ebf8baea5bfc6e09bad0ba191f` and `92e3943c4f9bd6292a7bef82369f65fed9bfed088b9df0fb2fa2ce17c9edfa02` |
| Swift AI3 | 11,242,149,920 B | see [the AI3 card](qwen38-27b-swift-atx-rtx5080.md) |

NariQ ran on its own llama.cpp fork (`nari-labs/nari-llama.cpp`, tag `b12431-nariv0`, `9d5c990a2`), built here with nvcc 13.5 for sm_120 (the publisher qualified CUDA 12.8). Its 284 `TRELLIS` backend tests pass on CUDA0. AI3 and Bonsai ran on llamAmpere `rtx5080-tuning`.

**Formats.** NariQ stores EXL3's trellis codes and tile order with the same multiplier, but maps the states to an int8-range grid with a scale per 16 inputs, and rotates the two sides of a matrix by different block sizes (128 on one, 128 to 4,096 on the other, some permuted). Its head is 16 reordered bands. None of the local EXL3 loaders reads it. Its type IDs 44-49 also collide with llamAmpere's Turbo and ConvRot types. Bonsai 2.5 uses the PTQ1_0/PQ2_0 types and `prism.hadamard` metadata that llamAmpere already reads for Bonsai 2.

## Publisher claims (not reproduced here)

- **NariQ** ([card](https://huggingface.co/nari-labs/Qwen3.8-27B-NariQ-GGUF), [report](https://arxiv.org/abs/2611.26157)): 3.0 and 2.5 bpw match BF16 on DeepSWE v1.1 and Terminal-Bench 2.1 (DeepSWE solved per round, mean of three: 46.3 at 3.0 bpw, 47.3 at 2.5 bpw, 45.0 for BF16, of 113). The report's one-round paired differences have standard errors of 3.2-3.6 points. In the same harness, GSQ-RCO at 3.0 and 2.5 bpw solved 36 and 27 (one round each). KL from BF16 on model-written agent tokens: 0.0063 and 0.0117. The calibration and the loss count model-written tokens only. One author; no independent replication was found; no quantizer is published. The card says GeForce is untested, and the fork has one RTX 5060 Ti run.
- **Bonsai 2.5** ([card](https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF)): DeepSWE 27.0 against 30.1 for FP16, the same as GSQ-RCO IQ3_XXS in their table, which is 1.7x larger. Its three-benchmark coding average is 54.2 against that file's 55.5. Scores do not compare across labs: DeepSWE FP16 is 30.1 for PrismML, 39.8 for Nari and about 40 for Unsloth.

## Logit fidelity against stock BF16

**Wikitext** (100 chunks of 512, 25,500 positions, f16 KV, MTP off; base `qwen38-27b-bf16-base.kld`, SHA-256 `9ffb3bd9…f30`). AI3 reproduced the November 17 value, 0.07340.

| | Mean KLD | Top-1 | PPL |
|---|--:|--:|--:|
| Swift AI3 | 0.0734 | 89.0% | 7.096 |
| NariQ 3.0 | 0.0939 | 87.6% | 7.126 |
| NInfer (November 17) | 0.1417 | 83.4% | 7.639 |
| NariQ 2.5 | 0.1955 | 82.6% | 7.694 |
| Bonsai 2.5 | 0.5378 | 71.7% | 11.43 |

NariQ 3.0 gives the same score through its prefill and decode kernels (0.093882 and 0.093879), and a CPU run agreed to about four digits on the first two chunks.

**Pi sessions.** 32 windows of 32,768 tokens built from the user's saved pi sessions: the real pi system prompt and tool schemas (5K-18K tokens), then contiguous turns, rendered with the Qwen3.8 template at medium effort. Secrets were redacted and the `engine-test` sessions left out. The last 2,047 positions of each window are scored: 45,407 model-written, 19,897 tool or user, 200 template. 12 windows were written by Qwen3.8-27B through NInfer, 12 by Flash-Next, 8 by GPT. The base is stock BF16 (checked against the published wikitext base: KLD 0.00006 over 35 chunks). Intervals are 95%, bootstrapped over windows.

| Model-written tokens (45,407) | Mean KLD, 32 windows | Top-1 | vs AI3, per-window KLD |
|---|--:|--:|---|
| NariQ 3.0 | **0.0196** [0.015, 0.025] | 95.4% | median 0.33x (0.19-0.71), lower in 32 of 32 |
| NariQ 2.5 | 0.0364 [0.028, 0.047] | 93.7% | median 0.63x (0.31-1.21), lower in 28 of 32 |
| Swift AI3 | 0.0484 [0.041, 0.056] | 92.7% | |
| AI3, Turbo6 KV | 0.0488 | 92.6% | |
| Bonsai 2.5 | 0.1636 [0.136, 0.193] | 87.0% | |

- **NariQ** 3.0's windows come from three runs (each resumed after a hang); 2.5's from one. 2.5 bpw also beats AI3 here, at 1.3 GiB less on the card, and loses badly on wikitext (0.1955). That fits calibration on agent output.
- By token type, NariQ 3.0: thinking 0.0188, tool calls 0.0213, answer text 0.0158.
- **AI3** carries Swift's post-training, so its distance from stock is not only compression. **Bonsai** may differ from stock for the same reason: its whitepaper does not say how the ternary weights were obtained. These numbers cannot rank AI3 or Bonsai against NariQ for real use.
- **Excluded:** tool and user tokens. BF16 itself is confidently wrong there (PPL 678 at 1.2 nats of entropy, against 2.46 on model-written tokens), so KLD is dominated by that (AI3 4.6). A likely cause is that those spans are masked in training; not proved.
- The 27B-written windows were sampled from NInfer's quant, which favors NInfer, but NInfer was not scored: its evaluator takes 512-token windows only.

## Speed and memory

`llama-bench`, undrafted, `-ub 1024`, two repetitions; KV is bf16 for NariQ and Turbo6 for the others.

| | On-card weights | Decode, d0 / 32K | Prefill, d0 / 32K |
|---|--:|--:|--:|
| Swift AI3 | 8.88 GiB | 73.9 / 64.8 | 4,016 / 2,890 |
| NariQ 3.0 | 9.12 GiB | 70.8 / 60.2 | 1,646 / 1,325 |
| NariQ 2.5 | 7.56 GiB | 79.7 / 66.4 | 1,648 / 1,327 |
| Bonsai 2.5 PTQ1_0 | 5.79 GiB (file) | 90.3 / 77.7 | 1,641 / 1,424 |

- **NariQ 3.0 server, 128K, q8_0 KV, `-ub 512`:** 953 MiB minimum free; a 130,048-token prompt took 118.8 s and decoded at 39.3 tok/s. The released files have no MTP layer, and the fork refuses MTP and DFlash2 drafters that share a coded embedding or a banded head.
- **Bonsai, 128K, Turbo6 KV, MTP-3 (the card's setting):** peak 10,922 MiB, 4,981 MiB minimum free. Decode 58.3 tok/s at 4K and 48.0 at 127K, with 42-47% of drafts accepted; 104.5 s for a 127K prompt. Undrafted server decode is 89.0 at 4K, so **MTP is a loss here**: llamAmpere's fast PTQ1_0 verify kernel is gated to `cc == 860` (`ggml-cuda/mmvq.cu`). Not tried on sm_120.

## The NariQ hang

| Run | Where it stopped |
|---|---|
| 2.5 bpw server, q8_0 KV, `-ub 512` | in a 130K prefill, after 108,544 tokens |
| 3.0 bpw, pi windows, f16 KV, `-ub 1024` | after 26 windows of 32K, about 9 minutes |
| 3.0 bpw, the same with `GGML_CUDA_DISABLE_GRAPHS=1` | after 13 windows, about 5 minutes |
| 3.0 (19 windows) and 2.5 (32), then a 3.0 soak, graphs disabled, core-dump trigger enabled | after 20 minutes clean, 8 minutes into the soak, about 21 windows |

Each time the GPU sat at 100% utilization and about 55 W (with 0% memory utilization, checked the first time), and killing the process logged Xid 109 (CTX SWITCH TIMEOUT), then Xid 154; the card needed a reboot. The first process also ignored SIGTERM. Shorter NariQ work did not hang: wikitext scoring, `llama-bench`, and one 3.0 bpw server session with a full 130K prefill. Before the third hang it was at 237 W, 71 C, 2,745 MHz, with memory flat at 15,368 MiB. On the same day the BF16 base (over an hour), AI3 and Bonsai ran clean.

- **Not VRAM:** 2.5 GiB was free in the first hang.
- **Not CUDA graphs alone:** graphs were off in the third. An upstream report ([#27330](https://github.com/ggml-org/llama.cpp/issues/27330)) has the same GPU chip and architecture, but logs Xid 8.
- **A GPU core dump was requested at the fourth stall** (`CUDA_ENABLE_USER_TRIGGERED_COREDUMP`). A control on a healthy run takes 3 s and names the running kernel (`pf_k`, the prefill GEMM). In the hang the request got no response for 34 s, then the driver logged Xid 109 (before any kill), Xid 154, and reset-required; the dump then held no kernels or warps, so it identifies nothing. The request needs the GPU to switch the work out, and it could not. An ordinary software loop can normally be halted that way, so this leans toward a wedged hardware unit, whether from a marginal operating point (the undervolt) or the instruction mix; it is an inference.
- **Open:** NariQ's kernels or their integration, and the undervolt (not tested at stock clocks, by choice). Two Xid 109 hangs on November 11 were trellis kernels in Basalt on this card. Untested: `GGML_CUDA_PDL=0`, `GGML_CUDA_DISABLE_FUSION=1`.

## Tasks

**HumanEval+**, 29 tasks, medium effort, temperature 1.0: AI3 and Bonsai both 28/29, failing the same task. Too easy to separate them.

**Agent tasks in pi 1.6.0** (four tasks written for this, three runs each, medium effort, 64K context, bwrap sandbox without network): fix every deviation from a README; add a CLI feature from a spec; a C++20 TTL/LRU cache; extend an expression parser with exact error positions. Graded by hidden tests the reference solutions pass and the starting repositories fail. AI3 ran with MTP-4, Bonsai undrafted.

| | Bonsai 2.5 | AI3 |
|---|--:|--:|
| Solved | 11/12 | 12/12 |
| Total time | 3,010 s | 813 s |
| Output tokens | 223K | 123K |
| Turns / tool calls | 298 / 328 | 210 / 253 |
| Thinking blocks over 12K characters | 9 (longest 45K) | 3 (longest 16K) |
| Thinking blocks repeating a 12-word phrase 4+ times | 3 | 0 |

- Bonsai's miss is a use-after-free on eviction in the C++ cache. It passes all 37 checks without AddressSanitizer, and Bonsai reported "All green".
- Two Bonsai runs were disturbed and it solved both: a test it wrote ran away to 24 GB of RAM and was killed from outside, and a memory cap applied afterwards blocked AddressSanitizer in a later run (first recorded as 0/37; 37/37 when re-graded without the cap).
- In an eight-turn conversation (names, restrictions, a corrected distance, a two-sentence limit) both models kept the facts. Bonsai said 80 km reaches a camp 95 km away "with ~15 km to spare".

## llamAmpere fix

Bonsai 2.5 first loaded but produced near-uniform logits (wikitext KLD 10.35). `build_inp_embd` applied the folded embedding's inverse Hadamard twice: once through `hdmd->inv` (upstream's code) and once through `build_hadamard_inverse`, whose table is an alias of it. Removing the second call fixes it; Bonsai's scores above use the fix, and "The capital of France is" gives "Paris." Committed on `rtx5080-tuning` as `abe0d37da` (local, not pushed); `build-rtx5080` is rebuilt with it, and AI3's wikitext KLD and `llama-bench` speeds are unchanged. Upstream `main` had the same lines when checked. Bonsai 2 was not run, but shares the code.

## Local evidence

`~/code/nari-models/` (not in this repository): model files, `eval/` with the patched scorers, `run_all.sh`, `analyze.py`, per-position results, and `eval/agent/` with the tasks and runs. The pi windows and their base (`~/.local/share/basalt/gate/pi-27b-32k`) contain session text and stay local.
