#!/bin/bash
# Checks the cluster before anything is installed on it: a run that fails here has
# touched nothing.
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source inputs.sh
source workflows/slurm-k8s/app/lib.sh

fail() {
    echo "::error title=Error::$1"
    exit 1
}

set -x
for tool in sbatch squeue scancel sinfo curl openssl python3 systemctl sudo tar; do
    command -v ${tool} > /dev/null || fail "${tool} is not installed on $(hostname -s)"
done
sudo -n true 2> /dev/null || fail "${USER} has no sudo without a password on $(hostname -s), which installing Kubernetes needs"
python3 -c 'import venv, ensurepip' 2> /dev/null || fail "python3 on $(hostname -s) cannot create a virtual environment (venv and ensurepip)"
[ -n "${PW_PLATFORM_HOST}" ] || fail "PW_PLATFORM_HOST is not set in this run"
if [ "${platform_register}" == "true" ]; then
    # Before anything is installed: only an organization administrator registers a cluster
    admin=$(pw api -q '.organizationAdmin' auth/session 2> /dev/null | head -n 1)
    case "${admin}" in
        true) ;;
        false) fail "${PW_USER} is not an organization administrator on ${PW_PLATFORM_HOST}, which 'Create or update the Kubernetes cluster on ACTIVATE' takes. Turn it off to run Kubernetes unconnected, or connected to a cluster an administrator registered" ;;
        *) fail "Could not tell whether ${PW_USER} is an organization administrator on ${PW_PLATFORM_HOST} (pw api auth/session gave '${admin}'), which 'Create or update the Kubernetes cluster on ACTIVATE' takes" ;;
    esac
    echo "The Kubernetes cluster on ${PW_PLATFORM_HOST} will be $(registration_name)"
fi
# The cluster's files and the volumes of its storage class are under the run's directory
sudo test -r "${app_dir}/lib.sh" || fail "root on $(hostname -s) cannot read ${run_dir}: the home directory must not squash root"

if sudo test -e "${owner_file}"; then
    owner=$(owner_slug)
    status=$(pw workflows runs view "${owner}" -o json 2> /dev/null | python3 -c 'import json, sys; print(json.load(sys.stdin).get("status", ""))' 2> /dev/null)
    case "${status}" in
        completed | error | canceled | failed | faulted)
            echo "Kubernetes on $(hostname -s) was left behind by run ${owner} (${status}): removing it"
            bash "${app_dir}/teardown.sh" "${owner}" || fail "Could not remove what run ${owner} left on $(hostname -s)"
            ;;
        *)
            fail "$(hostname -s) already runs the Kubernetes cluster of run ${owner} (${status:-status unknown}): a cluster takes one at a time, cancel that run first"
            ;;
    esac
elif systemctl cat rke2-server.service > /dev/null 2>&1 || sudo test -d "${rke2_data}"; then
    fail "$(hostname -s) has an RKE2 installation that no run of this workflow made: remove it first (rke2-uninstall.sh)"
elif systemctl cat k3s.service > /dev/null 2>&1 || sudo test -d /var/lib/rancher/k3s; then
    fail "$(hostname -s) has a k3s installation: remove it first (/usr/local/bin/k3s-uninstall.sh)"
fi

# The API server, RKE2's supervisor, the kubelet, etcd and the autoscaler's provider
for port in 6443 9345 10250 2379 2380 ${provider_port}; do
    ! sudo ss -Htln "sport = :${port}" | grep -q . || fail "Port ${port} is already in use on $(hostname -s)"
done

python3 "${app_dir}/pools.py" check --workers workers.json || exit 1
