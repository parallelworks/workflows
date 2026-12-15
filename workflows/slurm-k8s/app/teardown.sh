#!/bin/bash
# Removes the Kubernetes cluster this workflow installed on the node: its worker
# jobs, the autoscaler's provider, the control plane with everything in it, and the
# cluster's directory with its volumes. It is the action "remove", the cleanup of
# an installation that did not finish (cleanup.sh), and what the preflight calls
# for one a past run left unfinished. Every line is safe to repeat.
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source workflows/slurm-k8s/app/lib.sh

# A cleanup and a run that removes the cluster may both get here
mkdir -p "${HOME}/pw"
exec 9> "${HOME}/pw/.slurm-k8s-teardown.lock"
flock 9
set -x

if ! sudo test -e "${owner_file}"; then
    echo "$(hostname -s) has no Kubernetes cluster of this workflow"
    exit 0
fi
# An owner file that names no run still marks a cluster to remove
tag=$(owner_slug)
tag=${tag:-unknown}
# The directory the installation named; a cluster of the workflow's first version
# kept it in its run's directory
target=$(sudo sed -n 's/^state_dir=//p' "${owner_file}" 2> /dev/null)
if [ -z "${target}" ]; then
    legacy=$(sudo sed -n 's/^run_dir=//p' "${owner_file}" 2> /dev/null)
    [ -z "${legacy}" ] || target="${legacy}/k8s"
fi
case "${target}" in
    "${HOME}"/?*) ;;
    *) target="" ;;
esac

# The provider first: a worker it was submitting would land behind the scancel
unit_file=/etc/systemd/system/${provider_unit}.service
if sudo test -e "${unit_file}"; then
    sudo systemctl disable --now ${provider_unit}.service
    sudo rm -f "${unit_file}"
    sudo systemctl daemon-reload
    sudo systemctl reset-failed ${provider_unit}.service 2> /dev/null
fi

# Until none is listed, for up to 150 s; a squeue that does not answer is not "none"
workers_left=true
for attempt in $(seq 1 30); do
    if jobs=$(worker_jobs "${tag}"); then
        if [ -z "${jobs}" ]; then
            workers_left=false
            break
        fi
        scancel ${jobs}
    fi
    sleep 5
done

# A step cancelled during the installation leaves what it ran as root running,
# and what that writes after an uninstall would stay
waited=0
while sudo pgrep -f "[s]h ${install_stage}/install.sh|[d]nf install -y ${install_stage}/" > /dev/null && [ ${waited} -lt 300 ]; do
    sleep 5
    waited=$((waited + 5))
done
log=/dev/null
[ -z "${target}" ] || [ ! -d "${target}" ] || log="${HOME}/pw/slurm-k8s-uninstall.log"
uninstall_rke2 "${target}/uninstall" "${log}"
# What RKE2's uninstall script does not know of
sudo rm -rf /etc/rancher/rke2 /etc/rancher/node /run/k3s "${install_stage}"
if sudo grep -qs "${network_manager_mark}" "${network_manager_conf}"; then
    sudo rm -f "${network_manager_conf}"
    sudo systemctl reload NetworkManager 2> /dev/null
fi
# What the uninstall leaves empty, and the pod network's chains without rules
sudo rmdir /etc/rancher /var/lib/rancher /opt/cni 2> /dev/null
sudo iptables -t nat -X FLANNEL-POSTRTG 2> /dev/null
sudo iptables -t filter -X FLANNEL-FWD 2> /dev/null
{ set +x; } 2> /dev/null

left=""
[ "${workers_left}" == "false" ] || left="${left} worker jobs (squeue: $(worker_jobs "${tag}" 2>&1 | tr '\n' ' '))"
! sudo test -e "${unit_file}" || left="${left} ${provider_unit}.service"
! pgrep -f "${RKE2} (server|agent)" > /dev/null || left="${left} RKE2 processes"
! pgrep -f "${rke2_data}/data/[^/]*/bin/containerd-shim" > /dev/null || left="${left} containers"
for path in "${RKE2}" /etc/rancher/rke2 "${rke2_data}" /var/lib/kubelet /run/k3s /usr/local/lib/systemd/system/rke2-server.service; do
    ! sudo test -e "${path}" || left="${left} ${path}"
done
! sudo grep -qs "${network_manager_mark}" "${network_manager_conf}" || left="${left} ${network_manager_conf}"
if [ -n "${left}" ]; then
    # The mark of the cluster and the uninstall scripts stay, for the next attempt
    echo "::error title=Error::The Kubernetes cluster on $(hostname -s) was not removed completely:${left}. Run this workflow with the action 'Remove the cluster' again"
    exit 1
fi
# Only a clean node gives up the cluster's files, the volumes of its storage class
# among them, and the mark of having carried it
if [ -n "${target}" ] && [ -d "${target}" ]; then
    sudo rm -rf "${target}/volumes"
    rm -rf "${target}"
fi
sudo rm -f "${ready_file}" "${owner_file}"
echo "Nothing of the Kubernetes cluster that run ${tag} installed is left on $(hostname -s)"
