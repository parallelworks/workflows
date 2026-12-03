# LLM Server

Serves a language model behind an OpenAI-compatible `pw` endpoint, with the inference
engine chosen on the form. The platform chat, `pw code` and any OpenAI client can use it.

| Engine | Model format | Runs from |
|---|---|---|
| vLLM | Hugging Face safetensors checkpoint | SIF image from `ghcr.io/parallelworks` |
| SGLang | Hugging Face safetensors checkpoint | SIF image from `ghcr.io/parallelworks` |
| llama.cpp | GGUF files | prebuilt `llama-server` build |

## How it works

1. `app/controller.sh` runs on the login node and installs what the engine needs under
   the install directory: the SIF image, or the llama.cpp build and the GGUF files.
   Whatever is already there is reused.
2. `app/prepare-model.sh` downloads the Hugging Face checkpoint for vLLM or SGLang into
   the model cache directory, unless it is already there.
3. `app/start-template.sh` runs on the login node or in a SLURM/PBS job (your choice on
   the form), starts the engine, waits for its `/health` check and registers the endpoint.

The run completes once the endpoint answers, and ends in error when the engine exits
first or the model cannot be found or downloaded. The server keeps running until the
endpoint is deleted or the job's walltime ends.

## Saved configurations

The workflow comes with saved configurations: select one on the form to fill it in with
tested input parameters for an engine and a model.

## Good to know

- **Context window.** The platform chat sends about 33K tokens with every message, so a
  model served for it needs a larger window than that.
- **Endpoint name.** `<engine>-<run-slug>`, unless one is set under Advanced settings. A
  fixed name keeps chat model ids stable across relaunches; launching with it again
  replaces the endpoint already running under it.
- **SGLang** serves Inkling 2 Mini only on Hopper (H100) and Blackwell GPUs, and expands
  gpt-oss-20b to bf16, which does not fit 24 GB. Elsewhere serve a bf16 or FP8 checkpoint.
- **llama.cpp** needs `--jinja` in the extra arguments for tool calling. It takes every
  GPU it sees: set GPU IDs on a login node with several. Where the system's glibc is
  older than 2.34 (RHEL 8, SLES 15) it runs inside an engine image on its own.
- **vLLM** takes its extra arguments unquoted, so JSON values do not survive: use dotted
  keys such as `--speculative-config.method dspark`.
