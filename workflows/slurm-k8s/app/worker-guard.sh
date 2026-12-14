#!/bin/bash
# Runs as root in a unit of its own on a worker node, outside the SLURM job, which
# kills only its own processes: once the job's batch script is gone, however it
# ended, the RKE2 agent, its pods and its files go too, so the node SLURM takes
# back runs nothing of the cluster.
pid=$1
job=$2
stage=/var/lib/slurm-k8s
network_manager_conf=/etc/NetworkManager/conf.d/rke2-canal.conf

# The job's cgroup tells this batch script from a later process with the same pid
if grep -qs "job_${job}/" "/proc/${pid}/cgroup"; then
    alive() { grep -qs "job_${job}/" "/proc/${pid}/cgroup"; }
else
    alive() { [ -d "/proc/${pid}" ]; }
fi

while alive; do
    sleep 2
done

# RKE2's own uninstall: it stops the agent, ends its pods and removes its files
"${stage}/rke2-uninstall.sh"
# What the GPU Operator wrote on the node itself
if [ -e "${stage}/remove-nvidia-toolkit" ]; then
    rm -rf /usr/local/nvidia /run/nvidia
fi
rm -f /var/run/cdi/k8s.device-plugin.nvidia.com-gpu.json /var/run/cdi/management.nvidia.com-gpu.yaml
if grep -qs "slurm-k8s workflow" "${network_manager_conf}"; then
    rm -f "${network_manager_conf}"
    systemctl reload NetworkManager
fi
rm -rf /etc/rancher/rke2 /etc/rancher/node /run/k3s
# What the uninstall leaves empty, and the pod network's chain without rules
rmdir /etc/rancher /var/lib/rancher /opt/cni 2> /dev/null
iptables -t nat -X FLANNEL-POSTRTG 2> /dev/null
iptables -t filter -X FLANNEL-FWD 2> /dev/null
# The uninstall scripts stay where it did not get through: the next worker's job on
# this node runs them again before it installs
if [ -e /usr/local/bin/rke2 ] || [ -e /var/lib/rancher/rke2 ]; then
    exit 1
fi
rm -rf "${stage}"
exit 0
