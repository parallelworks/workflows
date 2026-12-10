#!/bin/bash
# Runs as root in a unit of its own on a worker node, outside the SLURM job, which
# kills only its own processes: once the job's batch script is gone, however it
# ended, the k3s agent, its pods and its files go too, so the node SLURM takes
# back runs nothing of the cluster.
pid=$1
job=$2

# The job's cgroup tells this batch script from a later process with the same pid
if grep -qs "job_${job}/" "/proc/${pid}/cgroup"; then
    alive() { grep -qs "job_${job}/" "/proc/${pid}/cgroup"; }
else
    alive() { [ -d "/proc/${pid}" ]; }
fi

while alive; do
    sleep 2
done

systemctl stop k3s-agent
[ -x /usr/local/bin/k3s-agent-uninstall.sh ] && /usr/local/bin/k3s-agent-uninstall.sh
rm -rf /etc/rancher/node /usr/local/sbin/slurm-k8s-worker-guard.sh
rmdir /etc/rancher /var/lib/rancher 2> /dev/null
