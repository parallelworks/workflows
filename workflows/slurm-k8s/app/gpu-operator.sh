#!/bin/bash
# Installs NVIDIA's GPU Operator, which makes the nodes of a GPU pool offer
# nvidia.com/gpu and provides the nvidia runtime class. Called by main.sh when a
# pool's nodes have GPUs.
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source inputs.sh
source workflows/slurm-k8s/app/lib.sh

fail() {
    echo "::error title=Error::$1"
    exit 1
}

set -x
case "$(uname -m)" in aarch64) arch=arm64 ;; *) arch=amd64 ;; esac
if [ ! -x "${state_dir}/bin/helm" ]; then
    archive="helm-${helm_version}-linux-${arch}.tar.gz"
    tmp=$(mktemp -d) || fail "No temporary directory"
    curl -sfL --retry 3 "https://get.helm.sh/${archive}" -o "${tmp}/${archive}" \
        && curl -sfL --retry 3 "https://get.helm.sh/${archive}.sha256sum" -o "${tmp}/${archive}.sha256sum" \
        && (cd "${tmp}" && sha256sum --check --quiet "${archive}.sha256sum") \
        && tar -xzf "${tmp}/${archive}" -C "${tmp}" "linux-${arch}/helm" \
        && install -m 755 "${tmp}/linux-${arch}/helm" "${state_dir}/bin/helm"
    downloaded=$?
    rm -rf "${tmp}"
    [ ${downloaded} -eq 0 ] || fail "Could not download Helm ${helm_version}"
fi

if ! helm upgrade --install gpu-operator gpu-operator --repo https://helm.ngc.nvidia.com/nvidia \
    --version "${kubernetes_gpu_operator_version}" --namespace gpu-operator --create-namespace \
    --values "${app_dir}/manifests/gpu-operator-values.yaml" --wait --timeout 10m; then
    kubectl -n gpu-operator get pods -o wide
    fail "Could not install NVIDIA GPU Operator ${kubernetes_gpu_operator_version}"
fi
