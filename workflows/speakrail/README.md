# Speakrail

Serves [Speakrail](https://github.com/speakrail/speakrail), a full-duplex voice assistant that runs on one NVIDIA GPU, as a `pw` endpoint. Speakrail chains a streaming recognizer (Voxtral Mini 4B Realtime with a turn-taking head), Gemma 4 with a LoRA that makes the turn-taking decisions, and a streaming voice (Pocket TTS or Breeze TTS 2). The page listens while it talks: it can be interrupted, keeps talking through "mm-hmm", and waits through a pause mid-sentence.

The endpoint opens in its own browser tab, since a browser grants the microphone to a top-level HTTPS page and not to one embedded in the platform's page.

## Requirements

The host (the login node, or a compute node when submitted to the scheduler) needs x86_64 Linux, an NVIDIA GPU with 12 GB or more for the setup chosen, a working `nvidia-smi`, and Docker with the NVIDIA Container Toolkit that the user can reach. Speakrail's engines run as containers on the host network. The first launch of a setup downloads its models (15 to 25 GB) into the install directory and its container images (about 35 GB) into Docker; later launches are serving in about three minutes, the first in six to seven, because Speakrail measures the machine and renders its phrase cache once.

## Form

| Field | Effect |
|---|---|
| Setup | Speakrail config: Gemma 4 12B on a 24 GB GPU with Pocket (default, 128k context) or Breeze (16k context), or Gemma 4 E4B on a 16 GB or 12 GB GPU |
| Voice | a Pocket voice name, or a Breeze reference clip; empty uses the setup's |
| Home city, Home time zone | "home" for the weather and time tools; Speakrail's default is London |
| Subdomain | a fixed address such as `speakrail`; empty gives a random one |

Hidden: `install_dir` (default `${HOME}/pw/software/speakrail`) and `version`, the branch or tag of Speakrail installed the first time. Later launches reuse the install and run `speakrail install --config <setup>`, which fetches only what the setup is missing.

## What the run does and leaves behind

`controller.sh` checks Docker, the NVIDIA runtime and `nvidia-smi`, installs Speakrail with its own installer (everything under the install directory, the shell left alone), and writes an override of Speakrail's vLLM engine. `start-template.sh` gives every engine a free loopback port, runs `speakrail doctor`, and runs `speakrail run` behind `pw endpoints run`. The run completes when the page answers through the endpoint.

The service outlives the run. `pw endpoints delete speakrail-<run slug>` stops it; `cancel.sh` then stops any `speakrail-*` container that mounts the install directory, because Speakrail stops its containers one at a time and the endpoint's process-tree kill can land before the last one is down.

## Notes

- vLLM's engine process opens internal listeners (torch's TCPStore, gloo) on every interface, and Speakrail runs it on the host network. The override sets `VLLM_HOST_IP`, `GLOO_SOCKET_IFNAME` and `NCCL_SOCKET_IFNAME` to the loopback and preloads `app/loopback_listen.c`, compiled in the vLLM image by the controller, which rebinds any remaining wildcard listener to the loopback. Every listener Speakrail opens is then on 127.0.0.1.
- Container names are fixed by Speakrail, so one Speakrail runs per Docker host, and the 24 GB setups take nearly all of a 24 GB GPU (22.7 GB at peak).
- Speakrail's engine panel (Settings, Engines) answers 401 behind the endpoint: its control routes accept a browser only on a localhost host name. Conversations, tools and the debug page are unaffected.
- Breeze TTS 2's weights and the audio they generate are licensed for research and non-commercial use only. The Pocket setups avoid it.
- English only, one conversation at a time.

## Tests

`tests/general/a30-controller.json`: a 24 GB A30 host, Pocket setup, on the login node.
