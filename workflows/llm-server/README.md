# LLM Server

Serves a language model behind an OpenAI-compatible endpoint on a cluster, with the inference engine chosen on the form. The endpoint is registered as a pw endpoint, so the platform chat, pw code, and any OpenAI client can use it.

| Engine | Model format | Runs from |
|---|---|---|
| vLLM | Hugging Face safetensors checkpoint | SIF image pulled from ghcr.io as an ORAS artifact |
| SGLang | Hugging Face safetensors checkpoint | SIF image pulled from ghcr.io as an ORAS artifact |
| llama.cpp | GGUF files | prebuilt `llama-server` tarball |

vLLM and SGLang need a GPU with enough memory for the weights and KV cache. llama.cpp serves quantized models, which fit larger models on smaller GPUs, at a lower prompt and generation speed.

## How a run works

1. The controller installs what the engine needs into the install directory: the SIF image under `containers/`, or the llama.cpp build and GGUF files under `llamacpp/`. Anything already there is reused read-only, so a model or image staged once serves every account on the system.
2. For vLLM and SGLang with a Hugging Face model, `prepare_model` downloads the checkpoint into the model cache directory, or finds it already there.
3. The service script runs on a compute node through the scheduler, or on the login node, starts the engine on a local port, waits for its `/health` check, and registers the port with `pw endpoints http --link --openai`.
4. The run completes once the endpoint answers. The server keeps running until the job's walltime ends or the endpoint is deleted with `pw endpoints delete <name>`.

A run whose engine exits before it answers, or whose model cannot be found or downloaded, ends in error.

The endpoint is named `<engine>-<run slug>` unless an endpoint name is set under Advanced settings. A fixed name keeps model ids in chat clients stable across relaunches. Launching with a name that is already listed replaces that endpoint: it is deleted, which stops its server, once the controller has installed the image or the llama.cpp build and GGUF files. The checkpoint download of vLLM and SGLang runs beside the controller, so with a model that is not cached yet the previous server can already be gone when a download fails.

## Variants

The engines, their settings and the scripts under `app/` are the same in every variant. What differs is the platform:

| Variant | Platform | Install directory | Scheduler form |
|---|---|---|---|
| `general.yaml` | activate.parallel.works and any other | `${HOME}/pw/software`, models in `~/pw/models` | partition, walltime and free directives; GPUs are requested in the directives where the scheduler tracks them |
| `hsp.yaml` | activate.hpc.mil | `$PROJECTS_HOME/hsp`, models in `models/` under it | account, partition, QoS, CPUs, nodes, node type |
| `noaa.yaml` | noaa.parallel.works | the cluster's shared software directory (`/contrib/pw` on Hera, Mercury and Ursa), models in `models/` under it; `${HOME}/pw/software` on cloud clusters | account, partition, QoS, tasks, nodes; `--gres=gpu:<number of GPUs>` and `--mem=0` are added to the job |

The NOAA form leaves the install and model cache directories empty, and an empty model cache directory resolves to `models/` under the install directory. The general and HSP forms prefill both.

## Engine notes

*SGLang:* compiled kernels are kept in `cache/sglang` under the install directory and shared by every run and account. The first start on a GPU type compiles them; later starts reuse them. Serving Inkling 2 Mini on an H100 NVL, a cold start took 531 s and a warm one 112 s. Quantized experts run only where SGLang has kernels for them: on a 24 GB A30 it expands the MXFP4 experts of gpt-oss-20b to bf16 and runs out of memory (vLLM serves the same checkpoint in 16 GB), and it refuses Inkling 2 Mini with `NVFP4 expert computation requires an SM100, SM103 or SM107 GPU`. IBM's Granite 4.2 8B runs on either; its parsers are `granite_thinking_parser` and `granite_toolcall_parser`, which read the 4.2 format (Granite 3.3 loads, but its tool calls come back as text). In bf16 its 16.4 GB leave a 24 GB GPU a window of 16K, too small for the platform chat; the FP8 checkpoint is 9 GB and leaves 64K (an A30 has no native FP8 and runs it through SGLang's weight-only fallback, at 68 tokens/s).

*vLLM:* arguments go on the command line unquoted, so JSON values such as `--speculative-config '{...}'` do not survive; use dotted keys (`--speculative-config.method dspark`).

*llama.cpp:* `--jinja` in the extra arguments is required for tool calling. The context size sets the KV cache allocation; 0 uses the model's trained maximum. For Inkling 2 Mini with the default arguments the cache costs 17 MB per 1000 tokens, so the default 128K window brings UD-Q4_K_XL and its projector to 20 GB. `--ubatch-size` sets how fast a long prompt is read: at 1024 an A30 reads a 44K-token first message in 49 s (73 s at 256, for 0.4 GB less); later messages reuse the cached prompt and answer in seconds. The server takes every GPU it sees: on a login node with unequal GPUs, name the one to use under GPU IDs. The build and the GGUF files of Inkling 2 Mini have to match: Unsloth republished the files once (2026-11-23), after which an older build stopped with `unknown model architecture`; the default build reads both layouts. What the prebuilt binary lacks on the system is placed beside it at install: the CUDA runtime from NVIDIA's PyPI wheels, and a newer libstdc++ from a `gcc` module or, where there is none (the Rocky 9 image of a cloud cluster), from conda-forge. What cannot be placed beside it is the system's own C library: the binary needs glibc 2.34 and OpenSSL 3, which RHEL 8 and SLES 15 before SP6 lack. On such a node, or anywhere with **Run llama-server in a container** on, it runs inside an engine image under `containers/` in the install directory (the vLLM one, pulled when none is staged), with the GPU driver passed through.

*SIF images:* where the kernel cannot mount one (no squashfs module, as on the hardened Rocky 9 image of the cloud clusters) the start script runs it in a user namespace, which mounts it with FUSE. Only where that is not possible either does it unpack a sandbox directory beside the image, once: 3.5 minutes and 20 GB for the vLLM image on an AWS g6.8xlarge, 5 minutes and 34 GB for the SGLang one. A sandbox that is already there is used before the user namespace. The compute nodes of those clusters have no subuid range and cannot unpack one themselves, so there the user namespace is what a run through the scheduler starts from.

## Sharing the install directory

On HSP and NOAA the install directory is shared between accounts. Whatever a run stages or uses there it leaves group-writable and readable by everyone, with setgid directories, whatever the account's umask: images, checkpoints, the llama.cpp build and GGUF files, the download tools and the SGLang kernel cache. An account that cannot write the directory still serves what is already in it, and downloads what is missing into `${HOME}/pw/software`.

Two things a run cannot do for another account: change what a third account owns, and choose the group. So after staging files by hand, or to open up a directory staged before this behaviour, run once as their owner:

```bash
cd $PROJECTS_HOME/hsp                        # /p/app/projects/hsp on Raider
chmod -R g+rwX,o+rX . && find . -type d -exec chmod g+s {} +
find . \( -type d ! -perm -o=x \) -o \( -type f ! -perm -o=r \)    # prints what others still cannot read
```

Reading needs nothing more. Adding to the directory (a new model, compiled kernels) needs the account to be in its group: `chgrp -R <group> .` if the group is not one the users share.

## Saved configurations

The saved configurations (`configurations:`) of the general yaml are one per engine, each with a model that fits a single 24 GB GPU and a window the platform chat can use: the chat sends about 33K tokens of instructions and tools with every message, so a 32K window answers `hello` with a context-size error. They set the engine and the model and leave the cluster and the scheduler to the form:

| Configuration | Engine | Model | Notes |
|---|---|---|---|
| `vLLM-gpt-oss-20b` | vLLM | `openai/gpt-oss-20b` | the model's 131K-token window; GPU memory utilization 0.90 |
| `SGLang-granite-4.2-8b-fp8` | SGLang | `ibm-granite/granite-4.2-8b-fp8` | 64K-token window (the KV cache beside 9 GB of weights holds 66.6K tokens on an L4), reasoning and tool-call parsers set |
| `llama.cpp-Inkling-2-Mini` | llama.cpp | `unsloth/Inkling-2-Mini-GGUF`, UD-Q4_K_XL | image input, 128K-token window, 20 GB of GPU memory |

Pick one on the form, or by name from the CLI for a workflow saved on the platform:

```bash
pw workflows run <saved workflow> --saved-inputs vLLM-gpt-oss-20b --input resource=pw://<user>/<cluster>
```

The configurations of the HSP and NOAA yamls start from the vLLM presets of `rag-vllm`, one per system and model, with `runtype: vllm` read as `engine: vllm` and the RAG settings dropped. The HSP yaml adds the other two engines on every system, on the node its single-GPU vLLM preset uses:

| System | GPU of that node | SGLang | llama.cpp |
|---|---|---|---|
| Makau | H100 NVL, 94 GB | Inkling 2 Mini, 1M window | Inkling 2 Mini UD-Q8_K_XL, 1M window |
| Blueback, Carpenter | L40, A40: 48 GB | Granite 4.2 8B, 131K window | Inkling 2 Mini UD-Q8_K_XL, 512K window |
| Jean, Nautilus, Raider, Wheat | A100, 40 GB | Granite 4.2 8B, 96K window | Inkling 2 Mini UD-Q8_K_XL, 256K window |

The Makau presets were measured there (the comment above them records startup and prompt speeds). The others are sized from loads on an A30 and an L4, the GPU generations of the A100/A40 and of the L40, and are not yet verified on their systems. SGLang serves Granite outside Makau because its kernels for the quantized experts of gpt-oss and Inkling 2 Mini exist only for Hopper and Blackwell GPUs.

The NOAA yaml has Ursa: its vLLM preset, and Inkling 2 Mini with SGLang and with llama.cpp on one H100 NVL of `u1-h100`. That is the GPU of Makau's `h100_nvl` nodes, so both take Makau's settings (a 1M window); they are not yet verified on Ursa.

## Tests

`tests/<variant>/` holds the recorded end-to-end tests (`tools/tests/README.md`): each engine on a small model, the scheduler path, a fixed endpoint name, and two failure paths that must end the run in error (a model path that does not exist, a model id that cannot be downloaded).

The `*-saved-*` tests of the general variant launch its saved configurations (`_test.saved_inputs`), so they add only the resource and the scheduler settings: each configuration on a lab server with an A30, and on an AWS cluster with L4 nodes both on its controller and through SLURM.

```bash
python3 tools/tests/run-workflow-test.py workflows/llm-server/tests/general/awsgpu-saved-vllm.json
```

## Relation to rag-vllm and llamacpp

This workflow generalizes the vLLM path of `rag-vllm` and the `llamacpp` workflow into one launcher. It uses the same install directory layout as `rag-vllm`, so images and models staged by either are reused. The RAG stack of `rag-vllm` is not included.
