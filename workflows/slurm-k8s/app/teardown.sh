#!/bin/bash
# Stops and removes what a run started: its worker jobs, the autoscaler's provider and
# the Kubernetes control plane with everything in it. It is the cleanup of the step
# that started them, and preflight.sh calls it with the slug of a run that is over and
# left its cluster behind. Every line is safe to repeat.
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source workflows/slurm-k8s/app/lib.sh
slug=${1:-${PW_RUN_SLUG}}
[ -n "${slug}" ] || exit 0

# The step's cleanup and the cluster's guard (guard.sh) may both get here
mkdir -p "${HOME}/pw"
exec 9> "${HOME}/pw/.slurm-k8s-teardown.lock"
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
    # main.sh's follower of the provider's log runs as root and outlives a killed step
    sudo pkill -f "[j]ournalctl -u ${provider_unit} --follow"
fi

# Until none is listed, for up to 150 s; a squeue that does not answer is not "none"
workers_left=true
for attempt in $(seq 1 30); do
    if jobs=$(worker_jobs "${slug}"); then
        if [ -z "${jobs}" ]; then
            workers_left=false
            break
        fi
        scancel ${jobs}
    fi
    sleep 5
done

if [ "${owner}" == "${slug}" ]; then
    # A step cancelled during the installation leaves the root install script running,
    # and what it writes after an uninstall would stay
    waited=0
    while sudo pgrep -f "[s]h ${target_dir}/k8s/install.sh" > /dev/null && [ ${waited} -lt 300 ]; do
        sleep 5
        waited=$((waited + 5))
    done
    if [ -x /usr/local/bin/k3s-uninstall.sh ]; then
        sudo /usr/local/bin/k3s-uninstall.sh > /dev/null 2>&1
    else
        # The installation was cut short before it wrote its uninstall script: k3s
        # never ran, and this is what the script lays down up to that point
        sudo rpm -e k3s-selinux 2> /dev/null
        sudo rm -f /etc/yum.repos.d/rancher-k3s-common*.repo /usr/local/bin/k3s-killall.sh \
            /etc/systemd/system/k3s.service /etc/systemd/system/k3s.service.env
        for link in kubectl crictl ctr; do
            [ "$(readlink "/usr/local/bin/${link}")" != "k3s" ] || sudo rm -f "/usr/local/bin/${link}"
        done
        sudo rm -rf "${K3S}" /var/lib/rancher/k3s /var/lib/kubelet /run/k3s
        sudo systemctl daemon-reload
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
[ "${workers_left}" == "false" ] || left="${left} worker jobs (squeue: $(worker_jobs "${slug}" 2>&1 | tr '\n' ' '))"
! pgrep -f "[j]ournalctl -u ${provider_unit} --follow" > /dev/null || [ "${owner}" != "${slug}" ] || left="${left} the provider's log follower"
! sudo grep -qs "(run ${slug})" "${unit_file}" || left="${left} ${provider_unit}.service"
if [ "${owner}" == "${slug}" ]; then
    ! pgrep -f "${K3S} (server|agent)" > /dev/null || left="${left} k3s processes"
    for path in "${K3S}" /etc/rancher/k3s /var/lib/rancher/k3s /etc/systemd/system/k3s.service; do
        ! sudo test -e "${path}" || left="${left} ${path}"
    done
    # Only a clean node gives up the mark of whose cluster it carried
    [ -n "${left}" ] || sudo rm -f "${owner_file}"
fi
if [ -n "${left}" ]; then
    echo "::error title=Error::The Kubernetes cluster of run ${slug} on $(hostname -s) was not removed completely:${left}. Run 'bash ${app_dir}/teardown.sh ${slug}' in ${run_dir} there"
    exit 1
fi
echo "Nothing of run ${slug}'s Kubernetes cluster is left on $(hostname -s)"
