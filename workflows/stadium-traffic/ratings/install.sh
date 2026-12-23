#!/bin/bash
# The traffic-study tool's Python environment, once per version of the tool, in the shared software
# directory, and the file the steps and jobs source to find it. Safe to run again. What this
# script makes is readable by its owner only; a folder that was already there keeps its mode. The
# tool's own directory is only read: the environment is built from a copy, the packages are the
# ones its uv.lock pins, and the Python is one uv downloads into the same folder, so that a
# compute node needs no Python of its own.
# PYTHONHASHSEED is fixed so that the same study gives the same digits in every process.
#   install.sh <Traffic-Study directory> <env file to write>
set -e -o pipefail -x
umask 077
tool_dir="$1"
env_file="$2"
root="${service_parent_install_dir:-${HOME}/pw/software}/stadium-ratings"
for f in pyproject.toml uv.lock trafficstudy/pipeline.py; do
  if [ ! -f "${tool_dir}/${f}" ]; then
    echo "::error::${tool_dir} is not the traffic-study tool: it has no ${f}"; exit 1
  fi
done
stamp="$(cd "${tool_dir}" && find trafficstudy pyproject.toml uv.lock -type f ! -name '*.pyc' -print0 | LC_ALL=C sort -z | xargs -0 sha1sum | sha1sum | cut -c1-12)"
venv="${root}/venv-${stamp}"
if [ ! -f "${venv}/.complete" ]; then
  mkdir -p "${root}"
  exec 9> "${root}/install.lock"
  locked=no
  if command -v flock >/dev/null 2>&1 && flock 9 2>/dev/null; then locked=yes; fi
  if [ ! -f "${venv}/.complete" ]; then
    rm -rf "${venv}"
    # the copy of the tool an install that was killed left: under the lock no other install is at work
    if [ "${locked}" = yes ]; then rm -rf "${root}"/build.??????; fi
    echo "::notice::installing the traffic-study tool's Python packages (several hundred MB, once per version of the tool) in ${venv}"
    export UV_CACHE_DIR="${root}/uv-cache" UV_PYTHON_INSTALL_DIR="${root}/python" UV_INSTALL_DIR="${root}/bin" UV_NO_MODIFY_PATH=1
    if [ ! -x "${root}/bin/uv" ]; then
      curl -LsSf --retry 5 https://astral.sh/uv/0.9.18/install.sh | sh
    fi
    src="$(mktemp -d "${root}/build.XXXXXX")"
    cp -r "${tool_dir}/trafficstudy" "${tool_dir}/pyproject.toml" "${tool_dir}/uv.lock" "${src}/"
    if [ -f "${tool_dir}/README.md" ]; then cp "${tool_dir}/README.md" "${src}/"; else touch "${src}/README.md"; fi
    find "${src}" -name '__pycache__' -type d -prune -exec rm -rf {} +
    "${root}/bin/uv" venv --python 3.12 --managed-python "${venv}"
    "${root}/bin/uv" export --frozen --no-dev --no-emit-project --project "${src}" -o "${src}/requirements.txt" > /dev/null
    "${root}/bin/uv" pip install --python "${venv}/bin/python" -r "${src}/requirements.txt"
    "${root}/bin/uv" pip install --python "${venv}/bin/python" --no-deps "${src}"
    rm -rf "${src}" "${UV_CACHE_DIR}"
    touch "${venv}/.complete"
  fi
fi
cat > "${env_file}" <<EOF
export PATH="${venv}/bin:\${PATH}"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 MPLBACKEND=Agg
export PYTHONHASHSEED=0
export ratings_tool="${stamp}"
EOF
. "${env_file}"
# the installed copy must be the one in use, not a trafficstudy found elsewhere on the path
python - "${venv}" <<'EOF'
import sys, trafficstudy, geopandas, scipy, docx
if not trafficstudy.__file__.startswith(sys.argv[1]):
    sys.exit(f"::error::Python found the tool in {trafficstudy.__file__}, not in the environment built for it")
print("traffic-study", trafficstudy.__version__, "ready; geopandas", geopandas.__version__, "scipy", scipy.__version__)
EOF
