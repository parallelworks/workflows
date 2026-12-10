#!/bin/bash
# Stops and removes what a run started: its worker jobs, the autoscaler's provider and
# the Kubernetes control plane with everything in it. It is the cleanup of the step
# that started them, and preflight.sh calls it with the slug of a run that is over and
# left its cluster behind. Every line is safe to repeat.
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source workflows/slurm-k8s/app/lib.sh
slug=${1:-${PW_RUN_SLUG}}

# The step's cleanup and the cluster's guard (guard.sh) may both get here
exec 9> "/tmp/slurm-k8s-teardown-${USER}.lock"
flock 9
set -x

# A cleanup only reaches what its own run started: with another run's cluster on this
# node, this run was refused before it installed anything
owner=$(owner_slug)
if [ -n "${owner}" ] && [ "${owner}" != "${slug}" ]; then
    echo "Kubernetes on $(hostname -s) belongs to run ${owner}: nothing here is this run's to stop"
    exit 0
fi
target_dir=${run_dir}
[ "${slug}" == "${PW_RUN_SLUG}" ] || target_dir=$(sudo sed -n 's/^run_dir=//p' "${owner_file}" 2> /dev/null)

# The provider first: a worker it was submitting would land behind the scancel
unit_file=/etc/systemd/system/${provider_unit}.service
if sudo grep -qs "(run ${slug})" "${unit_file}"; then
    sudo systemctl stop ${provider_unit}.service
    sudo rm -f "${unit_file}"
    sudo systemctl daemon-reload
    sudo systemctl reset-failed ${provider_unit}.service 2> /dev/null
fi

jobs=$(worker_jobs "${slug}")
if [ -n "${jobs}" ]; then
    scancel ${jobs}
    for attempt in $(seq 1 24); do
        [ -z "$(worker_jobs "${slug}")" ] && break
        sleep 5
    done
fi

if [ "${owner}" == "${slug}" ]; then
    if [ -x /usr/local/bin/k3s-uninstall.sh ]; then
        sudo /usr/local/bin/k3s-uninstall.sh > /dev/null 2>&1
    fi
    # What the uninstall script leaves: the node's k3s password and the empty parents
    sudo rm -rf /etc/rancher/k3s /etc/rancher/node
    sudo rmdir /etc/rancher /var/lib/rancher 2> /dev/null
fi

if [ -n "${target_dir}" ] && [ -d "${target_dir}/k8s" ]; then
    sudo rm -rf "${target_dir}/k8s/volumes"
    rm -rf "${target_dir}/k8s/kubeconfig" "${target_dir}/k8s/agent-token" "${target_dir}/k8s/autoscaler/tls" \
        "${target_dir}/k8s/bin" "${target_dir}/k8s/rpms" "${target_dir}/k8s"/agent-*.yaml
fi
{ set +x; } 2> /dev/null

left=""
[ -z "$(worker_jobs "${slug}")" ] || left="${left} worker jobs $(worker_jobs "${slug}" | tr '\n' ' ')"
! sudo grep -qs "(run ${slug})" "${unit_file}" || left="${left} ${provider_unit}.service"
if [ "${owner}" == "${slug}" ]; then
    ! pgrep -f "${K3S} (server|agent)" > /dev/null || left="${left} k3s processes"
    ! sudo test -e /var/lib/rancher/k3s || left="${left} /var/lib/rancher/k3s"
fi
if [ -n "${left}" ]; then
    echo "::error title=Error::The Kubernetes cluster of run ${slug} on $(hostname -s) was not removed completely:${left}. Run 'bash ${app_dir}/teardown.sh ${slug}' in ${run_dir} there"
    exit 1
fi
echo "Nothing of run ${slug}'s Kubernetes cluster is left on $(hostname -s)"
