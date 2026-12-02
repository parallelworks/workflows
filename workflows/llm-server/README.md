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
job's walltime ends or `pw endpoints delete <name>`.

## Saved configurations

`general.yaml` has one per engine, each for a single 24 GB GPU:

| Configuration | Model | Context window |
|---|---|---|
| `vLLM-gpt-oss-20b` | `openai/gpt-oss-20b` | 131K |
| `SGLang-granite-4.2-8b-fp8` | `ibm-granite/granite-4.2-8b-fp8` | 64K |
| `llama.cpp-Inkling-2-Mini` | `unsloth/Inkling-2-Mini-GGUF`, UD-Q4_K_XL, with image input | 128K |

`hsp.yaml` and `noaa.yaml` have one per system and engine, with that system's scheduler
settings. Their SGLang and llama.cpp configurations, Makau's apart, are not yet verified
on their systems.

Pick one on the form, or by name for a workflow saved on the platform:

```bash
pw workflows run <saved workflow> --saved-inputs vLLM-gpt-oss-20b --input resource=pw://<user>/<cluster>
```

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
- **Shared install directory** (HSP, NOAA). A run leaves what it stages group-writable
  and readable by everyone. An account that cannot write there still serves what is
  staged and downloads the rest into `${HOME}/pw/software`. Files staged by hand need,
  once, from their owner:

  ```bash
  chmod -R g+rwX,o+rX <install directory> && find <install directory> -type d -exec chmod g+s {} +
  ```

## Tests

`tests/<variant>/` holds the recorded end-to-end tests (`tools/tests/README.md`):

```bash
python3 tools/tests/run-workflow-test.py workflows/llm-server/tests/general/a30-saved-vllm.json
```
