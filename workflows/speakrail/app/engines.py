"""Engine helpers for the Speakrail workflow, run with Speakrail's own Python (3.12, tomllib).

    engines.py override HOME DIR SHIM_DIR   copy the vllm-docker engine into DIR/llm/vllm-docker with its internal
                                            listeners kept on the loopback (environment + the loopback_listen shim)
    engines.py ports HOME SETUP [UI_PORT]   print shell assignments: ui_port (UI_PORT when given) and engine_params (--param flags
                                            moving every port of SETUP's engines to a free loopback port)

Speakrail reads engines from <app>/engines, <home>/engines and $SPEAKRAIL_ENGINES_PATH, later ones overriding
earlier ones, which is how the override replaces the shipped manifest without editing the installed checkout.
"""
import os
import re
import shutil
import socket
import sys
import tomllib
from pathlib import Path

LOOPBACK_ENV = {"VLLM_HOST_IP": "127.0.0.1", "GLOO_SOCKET_IFNAME": "lo", "NCCL_SOCKET_IFNAME": "lo",
                "LD_PRELOAD": "/pw-shim/loopback_listen.so"}


def die(message: str) -> None:
    print(f"::error title=Speakrail::{message}", file=sys.stderr)
    sys.exit(1)


def override(home: Path, out: Path, shim_dir: Path) -> None:
    src = home / "app" / "engines" / "llm" / "vllm-docker"
    if not (src / "engine.toml").is_file():
        die(f"{src}/engine.toml not found; the installed Speakrail has no vllm-docker engine")
    dest = out / "llm" / "vllm-docker"
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(src, dest)
    text = (dest / "engine.toml").read_text()
    env = re.findall(r"^env = \{(.*)\}$", text, flags=re.M)
    mounts = re.findall(r"^mounts = \[(.*)\]$", text, flags=re.M)
    if len(env) != 1 or len(mounts) != 1:
        die("the vllm-docker manifest changed shape (one env = {...} and one mounts = [...] line expected); update engines.py")
    extra = ", ".join(f'{k} = "{v}"' for k, v in LOOPBACK_ENV.items())
    text = re.sub(r"^env = \{(.*)\}$", lambda m: f"env = {{{m.group(1).rstrip()}, {extra} }}", text, flags=re.M)
    text = re.sub(r"^mounts = \[(.*)\]$", lambda m: f'mounts = [{m.group(1)}, "{shim_dir}:/pw-shim:ro"]', text, flags=re.M)
    (dest / "engine.toml").write_text(text)
    tomllib.loads(text)
    print(f"vllm-docker override written to {dest}")


def search_path(home: Path) -> list[Path]:
    extra = [Path(p) for p in os.environ.get("SPEAKRAIL_ENGINES_PATH", "").split(os.pathsep) if p]
    return [home / "app" / "engines", home / "engines", *extra]


def manifest(home: Path, engine_id: str) -> dict:
    found = None
    for root in search_path(home):
        f = root / engine_id / "engine.toml"
        if f.is_file():
            found = f
    if found is None:
        die(f"engine {engine_id} not found in {', '.join(map(str, search_path(home)))}")
    return tomllib.loads(found.read_text())


def ports(home: Path, setup: str, ui_port: int | None = None) -> None:
    config = None
    for root in (home / "app" / "configs", home / "configs"):
        if (root / f"{setup}.toml").is_file():
            config = root / f"{setup}.toml"
    if config is None:
        die(f"setup {setup} not found under {home}/app/configs")
    engines = tomllib.loads(config.read_text()).get("engines", {})
    wanted = [(eid, key) for eid in engines.values() for key in manifest(home, eid).get("ports", {})]
    held = []
    if ui_port is not None:
        # a fixed page port (the form's Page port): held while the engines' ports are picked, so none gets it
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)          # as the page's server binds: a closed one's TIME_WAIT is no conflict
        try:
            s.bind(("127.0.0.1", ui_port))
        except OSError:
            die(f"page port {ui_port} is in use on this host: stop what holds it, or pick another")
        held.append(s)
    for _ in range(len(wanted) + (0 if ui_port is not None else 1)):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        held.append(s)
    numbers = [s.getsockname()[1] for s in held]
    for s in held:
        s.close()
    params = " ".join(f"--param {eid}:port_{key}={n}" for (eid, key), n in zip(wanted, numbers[1:]))
    print(f"ui_port={numbers[0]}")
    print(f'engine_params="{params}"')


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "override":
        override(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    elif len(sys.argv) in (4, 5) and sys.argv[1] == "ports":
        ports(Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]) if len(sys.argv) == 5 and sys.argv[4] else None)
    else:
        die(__doc__)
