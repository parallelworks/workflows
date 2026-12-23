#!/bin/bash
# Install SUMO and its Python packages once, in the shared software directory, and write the
# file the steps and jobs source to find them. Safe to run again.
#   install.sh <env file to write>
set -e -o pipefail -x
env_file="$1"
here="$(cd "$(dirname "$0")" && pwd)"
root="${service_parent_install_dir:-${HOME}/pw/software}/stadium-traffic"
stamp="$(sha1sum "${here}/requirements.txt" | cut -c1-12)"
venv="${root}/venv-${stamp}"
if [ ! -f "${venv}/.complete" ]; then
  mkdir -p "${root}"
  exec 9> "${root}/install.lock"
  if command -v flock >/dev/null 2>&1; then flock 9 2>/dev/null || true; fi
  if [ ! -f "${venv}/.complete" ]; then
    rm -rf "${venv}"
    echo "::notice::installing SUMO (about 300 MB, once per cluster) in ${venv}"
    export UV_CACHE_DIR="${root}/uv-cache" UV_PYTHON_INSTALL_DIR="${root}/python" UV_INSTALL_DIR="${root}/bin" UV_NO_MODIFY_PATH=1
    if [ ! -x "${root}/bin/uv" ]; then
      curl -LsSf --retry 5 https://astral.sh/uv/0.9.18/install.sh | sh
    fi
    # a Python that uv downloads into the same folder: a compute node needs none of its own
    "${root}/bin/uv" venv --python 3.12 --managed-python "${venv}"
    "${root}/bin/uv" pip install --python "${venv}/bin/python" -r "${here}/requirements.txt"
    rm -rf "${UV_CACHE_DIR}"
    touch "${venv}/.complete"
  fi
fi
cat > "${env_file}" <<EOF
export PATH="${venv}/bin:\${PATH}"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
EOF
# the wheel's programs need a few system libraries: fail here, with the loader's own message
. "${env_file}"
python - <<'EOF'
import subprocess, sys, sumo, numpy, scipy.sparse
for tool in ("sumo", "netconvert"):
    r = subprocess.run([f"{sumo.SUMO_HOME}/bin/{tool}", "--version"], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"::error::{tool} does not start on this node: {(r.stderr or r.stdout).strip()[-400:]}")
print(r.stdout.splitlines()[0], "ready; numpy", numpy.__version__)
EOF
