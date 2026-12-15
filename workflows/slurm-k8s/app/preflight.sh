#!/bin/bash
# Decides what this run does on the controller node and writes it to the file
# "mode": install (no Kubernetes there), existing (check and repair the one
# there), release, remove, or none (nothing to release or remove). An
# installation is checked for before anything is installed: a run that fails here
# has touched nothing.
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source inputs.sh
source workflows/slurm-k8s/app/lib.sh

fail() {
    echo "::error title=Error::$1"
    exit 1
}

# The state of a run by its slug, empty when the platform does not tell
run_status() {
    pw workflows runs view "$1" -o json 2> /dev/null | python3 -c 'import json, sys; print(json.load(sys.stdin).get("status", ""))' 2> /dev/null
}

action=${action:-start}
# Without it a missing cluster and an unreadable one would look the same
sudo -n true 2> /dev/null || fail "${USER} has no sudo without a password on $(hostname -s), which this workflow needs"

# The cluster's files are in the home directory of the account that installed it,
# and its worker jobs are that account's: nobody else can check or remove it whole
installer=$(owner_user)
if [ -n "${installer}" ] && [ "${installer}" != "${USER}" ]; then
    fail "The Kubernetes cluster on $(hostname -s) was installed by ${installer}: only a run launched by ${installer} can check, release or remove it"
fi

if [ "${action}" != "start" ]; then
    mode=${action}
    if ! sudo test -e "${owner_file}"; then
        mode=none
        echo "::notice::$(hostname -s) has no Kubernetes cluster of this workflow: nothing to ${action}."
    elif ! sudo test -e "${ready_file}"; then
        # Only a run known to be at work holds the removal back: it is the way out
        # of every other state, an installation nobody can tell the run of included
        owner=$(owner_slug)
        status=$(run_status "${owner}")
        case "${status}" in
            "" | completed | error | canceled | failed | faulted) ;;
            *) fail "Kubernetes is being installed on $(hostname -s) by run ${owner} (${status}): wait for that run, or cancel it" ;;
        esac
    fi
    echo "${mode}" > mode
    exit 0
fi

set -x
for tool in sbatch squeue scancel sinfo curl openssl python3 systemctl sudo tar; do
    command -v ${tool} > /dev/null || fail "${tool} is not installed on $(hostname -s)"
done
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
# The cluster's files and the volumes of its storage class are on the shared filesystem
sudo test -r "${app_dir}/lib.sh" || fail "root on $(hostname -s) cannot read ${run_dir}: the home directory must not squash root"

mode=install
if sudo test -e "${owner_file}"; then
    owner=$(owner_slug)
    if sudo test -e "${ready_file}"; then
        mode=existing
    else
        status=$(run_status "${owner}")
        case "${status}" in
            completed | error | canceled | failed | faulted)
                echo "Run ${owner} (${status}) left an unfinished installation of Kubernetes on $(hostname -s): removing it"
                bash "${app_dir}/teardown.sh" || fail "Could not remove what run ${owner} left on $(hostname -s)"
                ;;
            *)
                fail "Kubernetes is being installed on $(hostname -s) by run ${owner} (${status:-status unknown}): wait for that run"
                ;;
        esac
    fi
elif systemctl cat rke2-server.service > /dev/null 2>&1 || sudo test -d "${rke2_data}"; then
    fail "$(hostname -s) has an RKE2 installation that this workflow did not make: remove it first (rke2-uninstall.sh)"
elif systemctl cat k3s.service > /dev/null 2>&1 || sudo test -d /var/lib/rancher/k3s; then
    fail "$(hostname -s) has a k3s installation: remove it first (/usr/local/bin/k3s-uninstall.sh)"
fi

if [ "${mode}" == "install" ]; then
    # The API server, RKE2's supervisor, the kubelet, etcd and the autoscaler's provider
    for port in 6443 9345 10250 2379 2380 ${provider_port}; do
        ! sudo ss -Htln "sport = :${port}" | grep -q . || fail "Port ${port} is already in use on $(hostname -s)"
    done
    python3 "${app_dir}/pools.py" check --workers workers.json || exit 1
    # The files of a cluster whose node is gone: a SLURM cluster destroyed and
    # provisioned again with a home directory that outlived it
    if [ -e "${state_dir}" ] && ! sudo test -e "${owner_file}"; then
        aside="${state_dir}.lost-$(date +%Y%m%d%H%M%S)"
        mv "${state_dir}" "${aside}" || fail "Could not move ${state_dir}, which a cluster that is gone left, out of the way"
        echo "::notice::${state_dir} held the files of a Kubernetes cluster that is no longer on $(hostname -s), its volumes included: they are now in ${aside}."
    fi
fi
echo "${mode}" > mode
