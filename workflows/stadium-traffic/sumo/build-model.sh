#!/bin/bash
# Build the road network, everyday traffic and signal plans once per version of the model, in
# the shared software directory (about 4 minutes), and print where they are.
#   build-model.sh <env file from install.sh> <file to write MODEL_DIR=... to>
set -e -o pipefail -x
env_file="$1"; out="$2"
. "${env_file}"
here="$(cd "$(dirname "$0")" && pwd)"
root="${service_parent_install_dir:-${HOME}/pw/software}/stadium-traffic"
# everything the model is made from: change one file and it is built again
hash="$(cd "${here}" && cat network.py background.py signals.py simulate.py graph.py common.py config.json ../common/game-day.json requirements.txt data/* | sha1sum | cut -c1-12)"
model="${root}/model-${hash}"
mkdir -p "${root}"
exec 9> "${root}/model.lock"
if command -v flock >/dev/null 2>&1; then flock 9 2>/dev/null || true; fi
if [ ! -f "${model}/.complete" ]; then
  rm -rf "${model}" "${model}.tmp"
  python "${here}/network.py" --out "${model}.tmp" --stage base
  python "${here}/background.py" --net "${model}.tmp"
  python "${here}/network.py" --out "${model}.tmp" --stage site
  python "${here}/simulate.py" "${model}.tmp"
  mv "${model}.tmp" "${model}"
  touch "${model}/.complete"
else
  echo "model already built: ${model}"
fi
echo "MODEL_DIR=${model}" > "${out}"
